use crate::atlas::{is_symlink_escaping_root, normalize_relative_path, validate_workspace_root};
use crate::elevation::{filter_host_env, strip_windows_verbatim_prefix};
use crate::proxy::{self, is_forbidden_workspace_root, SessionState};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use tauri::{State, WebviewWindow};

pub(crate) const MAX_FILE_BYTES: u64 = 4 * 1024 * 1024;
static TMP_WRITE_SEQ: AtomicU64 = AtomicU64::new(0);

#[cfg_attr(not(any(test, target_os = "windows")), allow(dead_code))]
const WINDOWS_PICKER_ENV_KEYS: &[&str] = &[
    "SystemRoot",
    "SystemDrive",
    "WINDIR",
    "PATH",
    "USERPROFILE",
    "HOME",
    "TEMP",
    "TMP",
    "APPDATA",
    "LOCALAPPDATA",
    "COMSPEC",
];

#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
const MACOS_PICKER_ENV_KEYS: &[&str] = &["HOME", "USER", "LOGNAME", "PATH", "LANG", "TERM"];

#[cfg_attr(not(all(unix, not(target_os = "macos"))), allow(dead_code))]
const LINUX_PICKER_ENV_KEYS: &[&str] = &[
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "TERM",
    "LANG",
    "LC_ALL",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
    "DBUS_SESSION_BUS_ADDRESS",
    "XDG_RUNTIME_DIR",
];

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct WorkspaceFsEntry {
    pub name: String,
    pub path: String,
    pub is_dir: bool,
    pub size: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct WorkspaceFileContent {
    pub path: String,
    pub content: String,
    pub size: u64,
    pub eol: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct WorkspaceWriteResult {
    pub path: String,
    pub size: u64,
    pub audited: bool,
}

fn is_git_segment(seg: &str) -> bool {
    let trimmed = seg.trim_end_matches(|c| c == '.' || c == ' ');
    trimmed.eq_ignore_ascii_case(".git")
}

fn is_git_rel_path(rel: &str) -> bool {
    rel.split('/').any(is_git_segment)
}

pub(crate) fn validate_safe_workspace_root(root: &str) -> Result<PathBuf, String> {
    let canonical = validate_workspace_root(root)?;
    if is_forbidden_workspace_root(&canonical) {
        return Err("system or filesystem root cannot be accessed as a workspace".to_string());
    }
    Ok(canonical)
}

pub(crate) fn validate_rel_segments(rel_path: &str) -> Result<Vec<String>, String> {
    if rel_path.is_empty() {
        return Err("relative path must not be empty".to_string());
    }
    if rel_path.chars().any(|c| c == '\0' || c.is_control()) {
        return Err("relative path contains invalid control characters".to_string());
    }
    if rel_path.starts_with('/') || rel_path.starts_with('\\') {
        return Err("relative path must not be absolute".to_string());
    }
    for component in Path::new(rel_path).components() {
        match component {
            Component::Normal(_) => {}
            Component::ParentDir | Component::RootDir | Component::Prefix(_) | Component::CurDir => {
                return Err("relative path contains disallowed traversal component".to_string());
            }
        }
    }
    let normalized = rel_path.replace('\\', "/");
    let mut segments = Vec::new();
    for seg in normalized.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." {
            return Err("relative path contains invalid or traversal segment".to_string());
        }
        if seg.contains(':') {
            return Err("relative path contains disallowed drive or stream marker".to_string());
        }
        if is_git_segment(seg) {
            return Err("access to .git directory is forbidden".to_string());
        }
        segments.push(seg.to_string());
    }
    if segments.is_empty() {
        return Err("relative path must not be empty".to_string());
    }
    Ok(segments)
}

fn join_validated_rel(canonical_root: &Path, rel_path: &str) -> Result<(PathBuf, String), String> {
    let segments = validate_rel_segments(rel_path)?;
    let mut candidate = canonical_root.to_path_buf();
    for seg in &segments {
        candidate.push(seg);
    }
    let rel_norm = normalize_relative_path(canonical_root, &candidate)?;
    if is_git_rel_path(&rel_norm) {
        return Err("access to .git directory is forbidden".to_string());
    }
    Ok((candidate, rel_norm))
}

fn verify_in_root_canonical(canonical_root: &Path, target: &Path) -> Result<String, String> {
    let rel = normalize_relative_path(canonical_root, target)?;
    if is_git_rel_path(&rel) {
        return Err("access to .git directory is forbidden".to_string());
    }
    Ok(rel)
}

fn resolve_existing_path(canonical_root: &Path, rel_path: &str) -> Result<(PathBuf, PathBuf, String), String> {
    let (candidate, _) = join_validated_rel(canonical_root, rel_path)?;
    fs::symlink_metadata(&candidate).map_err(|e| format!("path not found: {e}"))?;
    if is_symlink_escaping_root(canonical_root, &candidate) {
        return Err("path escapes workspace root via symlink or junction".to_string());
    }
    let canonical_target =
        fs::canonicalize(&candidate).map_err(|e| format!("failed to canonicalize path: {e}"))?;
    let canonical_rel = verify_in_root_canonical(canonical_root, &canonical_target)?;
    Ok((candidate, canonical_target, canonical_rel))
}

fn resolve_writable_anchor(
    canonical_root: &Path,
    rel_path: &str,
) -> Result<(PathBuf, String, PathBuf, Vec<String>), String> {
    let (candidate, rel_norm) = join_validated_rel(canonical_root, rel_path)?;
    let mut cur = candidate.clone();
    let mut missing = Vec::new();
    while cur != canonical_root && fs::symlink_metadata(&cur).is_err() {
        let name = cur
            .file_name()
            .ok_or_else(|| "invalid target path segment".to_string())?
            .to_string_lossy()
            .into_owned();
        missing.push(name);
        cur = cur
            .parent()
            .ok_or_else(|| "target path escaped workspace root".to_string())?
            .to_path_buf();
    }
    missing.reverse();
    if cur != canonical_root {
        if is_symlink_escaping_root(canonical_root, &cur) {
            return Err("target path escapes workspace root via symlink or junction".to_string());
        }
        let canonical_cur =
            fs::canonicalize(&cur).map_err(|e| format!("failed to canonicalize ancestor: {e}"))?;
        if canonical_cur != canonical_root {
            verify_in_root_canonical(canonical_root, &canonical_cur)?;
        }
        return Ok((candidate, rel_norm, canonical_cur, missing));
    }
    Ok((candidate, rel_norm, canonical_root.to_path_buf(), missing))
}

fn ensure_parent_dir(
    canonical_root: &Path,
    canonical_anchor: &Path,
    parent_segments: &[String],
) -> Result<PathBuf, String> {
    if !canonical_anchor.is_dir() {
        return Err("parent path is not a directory".to_string());
    }
    let mut parent = canonical_anchor.to_path_buf();
    for seg in parent_segments {
        parent.push(seg);
    }
    if !parent_segments.is_empty() {
        fs::create_dir_all(&parent).map_err(|e| format!("failed to create parent directories: {e}"))?;
    }
    let canonical_parent =
        fs::canonicalize(&parent).map_err(|e| format!("failed to verify parent directory: {e}"))?;
    if canonical_parent != canonical_root {
        verify_in_root_canonical(canonical_root, &canonical_parent)?;
    }
    if !canonical_parent.is_dir() {
        return Err("parent path is not a directory".to_string());
    }
    Ok(canonical_parent)
}

fn is_case_only_same_entry(old_rel: &str, new_rel: &str) -> bool {
    if old_rel == new_rel || !old_rel.eq_ignore_ascii_case(new_rel) {
        return false;
    }
    let old_parent = old_rel.rsplit_once('/').map(|(p, _)| p).unwrap_or("");
    let new_parent = new_rel.rsplit_once('/').map(|(p, _)| p).unwrap_or("");
    old_parent == new_parent
}

fn atomic_write_bytes(target: &Path, bytes: &[u8]) -> Result<(), String> {
    let parent = target
        .parent()
        .ok_or_else(|| "target file has no parent directory".to_string())?;
    let seq = TMP_WRITE_SEQ.fetch_add(1, Ordering::Relaxed);
    let tmp_path = parent.join(format!(".aide-tmp-{}-{seq}", std::process::id()));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&tmp_path)
        .map_err(|e| format!("failed to create temporary file: {e}"))?;
    let write_res = (|| -> Result<(), String> {
        file.write_all(bytes)
            .map_err(|e| format!("failed to write temporary file: {e}"))?;
        file.sync_all()
            .map_err(|e| format!("failed to flush temporary file: {e}"))?;
        Ok(())
    })();
    drop(file);
    if let Err(err) = write_res {
        let _ = fs::remove_file(&tmp_path);
        return Err(err);
    }
    if let Err(err) = fs::rename(&tmp_path, target) {
        let _ = fs::remove_file(&tmp_path);
        return Err(format!("failed to replace target file atomically: {err}"));
    }
    Ok(())
}

pub(crate) fn list_dir_impl(root: &str, rel_path: Option<&str>) -> Result<Vec<WorkspaceFsEntry>, String> {
    let canonical_root = validate_safe_workspace_root(root)?;
    let target_dir = match rel_path.map(str::trim) {
        None | Some("") | Some(".") => canonical_root.clone(),
        Some(rel) => {
            let (_, canonical_target, _) = resolve_existing_path(&canonical_root, rel)?;
            canonical_target
        }
    };
    if !target_dir.is_dir() {
        return Err("target path is not a directory".to_string());
    }
    let read_dir = fs::read_dir(&target_dir).map_err(|e| format!("failed to read directory: {e}"))?;
    let mut entries = Vec::new();
    for item in read_dir {
        let entry = match item {
            Ok(e) => e,
            Err(_) => continue,
        };
        let name = entry.file_name().to_string_lossy().into_owned();
        if is_git_segment(&name) {
            continue;
        }
        let entry_path = entry.path();
        if is_symlink_escaping_root(&canonical_root, &entry_path) {
            continue;
        }
        let Ok(canonical_entry) = fs::canonicalize(&entry_path) else {
            continue;
        };
        if verify_in_root_canonical(&canonical_root, &canonical_entry).is_err() {
            continue;
        }
        let Ok(display_rel) = normalize_relative_path(&canonical_root, &entry_path) else {
            continue;
        };
        if is_git_rel_path(&display_rel) {
            continue;
        }
        let Ok(ft) = entry.file_type() else {
            continue;
        };
        let is_symlink = ft.is_symlink();
        let is_dir = !is_symlink && ft.is_dir();
        let size = if is_dir || is_symlink {
            0
        } else {
            entry.metadata().map(|m| m.len()).unwrap_or(0)
        };
        entries.push(WorkspaceFsEntry {
            name,
            path: display_rel,
            is_dir,
            size,
        });
    }
    entries.sort_by(|a, b| {
        b.is_dir
            .cmp(&a.is_dir)
            .then_with(|| a.name.to_ascii_lowercase().cmp(&b.name.to_ascii_lowercase()))
            .then_with(|| a.name.cmp(&b.name))
    });
    Ok(entries)
}

pub(crate) fn read_file_impl(root: &str, rel_path: &str) -> Result<WorkspaceFileContent, String> {
    let canonical_root = validate_safe_workspace_root(root)?;
    let (_, canonical_target, canonical_rel) = resolve_existing_path(&canonical_root, rel_path)?;
    let file = File::open(&canonical_target).map_err(|e| format!("failed to open file: {e}"))?;
    let meta = file.metadata().map_err(|e| format!("failed to stat file: {e}"))?;
    if !meta.is_file() {
        return Err("target path is not a regular file".to_string());
    }
    if meta.len() > MAX_FILE_BYTES {
        return Err("file exceeds maximum allowed size of 4 MiB".to_string());
    }
    let mut bytes = Vec::new();
    file.take(MAX_FILE_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| format!("failed to read file: {e}"))?;
    if bytes.len() as u64 > MAX_FILE_BYTES {
        return Err("file exceeds maximum allowed size of 4 MiB".to_string());
    }
    if bytes.contains(&0u8) {
        return Err("binary file cannot be opened as UTF-8 text".to_string());
    }
    let content =
        String::from_utf8(bytes).map_err(|_| "file is not valid UTF-8 text".to_string())?;
    let eol = if content.contains("\r\n") { "crlf" } else { "lf" };
    Ok(WorkspaceFileContent {
        path: canonical_rel,
        size: content.len() as u64,
        content,
        eol: eol.to_string(),
    })
}

pub(crate) fn write_file_impl(
    root: &str,
    rel_path: &str,
    content: &str,
) -> Result<(String, String, u64), String> {
    if content.len() as u64 > MAX_FILE_BYTES {
        return Err("content exceeds maximum allowed size of 4 MiB".to_string());
    }
    let canonical_root = validate_safe_workspace_root(root)?;
    let (_, _, anchor, remaining) = resolve_writable_anchor(&canonical_root, rel_path)?;
    let write_target = if remaining.is_empty() {
        if anchor.is_dir() {
            return Err("cannot overwrite a directory".to_string());
        }
        anchor
    } else {
        let parent = ensure_parent_dir(&canonical_root, &anchor, &remaining[..remaining.len() - 1])?;
        parent.join(&remaining[remaining.len() - 1])
    };
    let canonical_rel = verify_in_root_canonical(&canonical_root, &write_target)?;
    let bytes = content.as_bytes();
    atomic_write_bytes(&write_target, bytes)?;
    let display_root = strip_windows_verbatim_prefix(&canonical_root);
    Ok((display_root, canonical_rel, bytes.len() as u64))
}

pub(crate) fn create_entry_impl(root: &str, rel_path: &str, is_dir: bool) -> Result<(), String> {
    let canonical_root = validate_safe_workspace_root(root)?;
    let (candidate, _, anchor, remaining) = resolve_writable_anchor(&canonical_root, rel_path)?;
    if remaining.is_empty() || fs::symlink_metadata(&candidate).is_ok() {
        return Err("entry already exists".to_string());
    }
    let parent = ensure_parent_dir(&canonical_root, &anchor, &remaining[..remaining.len() - 1])?;
    let final_path = parent.join(&remaining[remaining.len() - 1]);
    verify_in_root_canonical(&canonical_root, &final_path)?;
    if fs::symlink_metadata(&final_path).is_ok() {
        return Err("entry already exists".to_string());
    }
    if is_dir {
        fs::create_dir(&final_path).map_err(|e| format!("failed to create directory: {e}"))?;
    } else {
        OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&final_path)
            .map_err(|e| format!("failed to create file: {e}"))?;
    }
    Ok(())
}

pub(crate) fn rename_entry_impl(
    root: &str,
    old_rel_path: &str,
    new_rel_path: &str,
) -> Result<(), String> {
    let canonical_root = validate_safe_workspace_root(root)?;
    let (old_candidate, _, old_rel) = resolve_existing_path(&canonical_root, old_rel_path)?;
    let (new_candidate, new_rel, new_anchor, new_remaining) =
        resolve_writable_anchor(&canonical_root, new_rel_path)?;
    let old_norm = normalize_relative_path(&canonical_root, &old_candidate)?;
    if old_norm == new_rel {
        return Ok(());
    }
    if new_rel.starts_with(&format!("{old_norm}/")) || new_rel.starts_with(&format!("{old_rel}/")) {
        return Err("cannot rename a directory into its own descendant".to_string());
    }
    let dest_exists = new_remaining.is_empty() || fs::symlink_metadata(&new_candidate).is_ok();
    if dest_exists && !is_case_only_same_entry(&old_norm, &new_rel) {
        return Err("destination entry already exists".to_string());
    }
    let final_dest = if new_remaining.is_empty() {
        new_candidate
    } else {
        let parent = ensure_parent_dir(
            &canonical_root,
            &new_anchor,
            &new_remaining[..new_remaining.len() - 1],
        )?;
        parent.join(&new_remaining[new_remaining.len() - 1])
    };
    verify_in_root_canonical(&canonical_root, &final_dest)?;
    fs::rename(&old_candidate, &final_dest).map_err(|e| format!("failed to rename entry: {e}"))
}

pub(crate) fn delete_entry_impl(root: &str, rel_path: &str) -> Result<(), String> {
    let canonical_root = validate_safe_workspace_root(root)?;
    let (candidate, _, _) = resolve_existing_path(&canonical_root, rel_path)?;
    let meta = fs::symlink_metadata(&candidate).map_err(|e| format!("path not found: {e}"))?;
    if meta.file_type().is_symlink() {
        if fs::remove_file(&candidate).is_err() {
            fs::remove_dir(&candidate).map_err(|e| format!("failed to remove symlink: {e}"))?;
        }
        return Ok(());
    }
    if meta.is_dir() {
        fs::remove_dir_all(&candidate).map_err(|e| format!("failed to delete directory: {e}"))
    } else {
        fs::remove_file(&candidate).map_err(|e| format!("failed to delete file: {e}"))
    }
}

#[cfg_attr(not(any(test, target_os = "windows")), allow(dead_code))]
pub(crate) fn build_windows_picker_command(
    system_root: Option<&str>,
    host_env: &[(String, String)],
) -> (String, Vec<String>, Vec<(String, String)>) {
    let root = system_root
        .filter(|r| !r.trim().is_empty() && !r.chars().any(|c| c == '\0' || c.is_control()))
        .map(|r| r.trim().trim_end_matches(|c| c == '\\' || c == '/'))
        .unwrap_or(r"C:\Windows");
    let program = format!(r"{root}\System32\WindowsPowerShell\v1.0\powershell.exe");
    let script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $app = New-Object -ComObject Shell.Application; $f = $app.BrowseForFolder(0, 'Select Workspace Folder for AIDE', 0x51, 0); if ($null -ne $f) { [Console]::Out.Write($f.Self.Path) }";
    let args = vec![
        "-NoProfile".to_string(),
        "-STA".to_string(),
        "-Command".to_string(),
        script.to_string(),
    ];
    let env = filter_host_env(host_env, WINDOWS_PICKER_ENV_KEYS);
    (program, args, env)
}

fn pick_folder_raw() -> Result<Option<String>, String> {
    let host_env: Vec<(String, String)> = std::env::vars().collect();
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let sys_root = std::env::var("SystemRoot").ok();
        let (program, args, env) = build_windows_picker_command(sys_root.as_deref(), &host_env);
        let output = std::process::Command::new(program)
            .args(args)
            .env_clear()
            .envs(env)
            .creation_flags(CREATE_NO_WINDOW)
            .output()
            .map_err(|e| format!("failed to launch folder picker: {e}"))?;
        if !output.status.success() {
            return Err("folder picker failed to complete".to_string());
        }
        let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
        return Ok(if selected.is_empty() { None } else { Some(selected) });
    }
    #[cfg(target_os = "macos")]
    {
        let env = filter_host_env(&host_env, MACOS_PICKER_ENV_KEYS);
        let output = std::process::Command::new("/usr/bin/osascript")
            .args([
                "-e",
                "try",
                "-e",
                "POSIX path of (choose folder with prompt \"Select Workspace Folder for AIDE\")",
                "-e",
                "on error number -128",
                "-e",
                "return \"\"",
                "-e",
                "end try",
            ])
            .env_clear()
            .envs(env)
            .output()
            .map_err(|e| format!("failed to launch folder picker: {e}"))?;
        if !output.status.success() {
            return Err("folder picker failed to complete".to_string());
        }
        let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
        return Ok(if selected.is_empty() { None } else { Some(selected) });
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let env = filter_host_env(&host_env, LINUX_PICKER_ENV_KEYS);
        let output = if Path::new("/usr/bin/zenity").exists() {
            std::process::Command::new("/usr/bin/zenity")
                .args([
                    "--file-selection",
                    "--directory",
                    "--title=Select Workspace Folder for AIDE",
                ])
                .env_clear()
                .envs(env)
                .output()
        } else if Path::new("/usr/bin/kdialog").exists() {
            let home = std::env::var("HOME").unwrap_or_else(|_| "/".to_string());
            std::process::Command::new("/usr/bin/kdialog")
                .args(["--getexistingdirectory", &home, "--title", "Select Workspace Folder for AIDE"])
                .env_clear()
                .envs(env)
                .output()
        } else {
            return Err("no supported folder picker found (install zenity or kdialog)".to_string());
        }
        .map_err(|e| format!("failed to launch folder picker: {e}"))?;
        if output.status.code() == Some(1) {
            return Ok(None);
        }
        if !output.status.success() {
            return Err("folder picker failed to complete".to_string());
        }
        let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
        return Ok(if selected.is_empty() { None } else { Some(selected) });
    }
}

pub(crate) fn validate_picked_folder(raw: Option<String>) -> Result<Option<String>, String> {
    let Some(path) = raw.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()) else {
        return Ok(None);
    };
    let canonical = validate_safe_workspace_root(&path)?;
    Ok(Some(strip_windows_verbatim_prefix(&canonical)))
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_pick_folder(window: WebviewWindow) -> Result<Option<String>, String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(|| {
        let picked = pick_folder_raw()?;
        validate_picked_folder(picked)
    })
    .await
    .map_err(|e| format!("folder picker task failed: {e}"))?
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_list_dir(
    window: WebviewWindow,
    root: String,
    rel_path: Option<String>,
) -> Result<Vec<WorkspaceFsEntry>, String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(move || list_dir_impl(&root, rel_path.as_deref()))
        .await
        .map_err(|e| format!("workspace list_dir task failed: {e}"))?
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_read_file(
    window: WebviewWindow,
    root: String,
    rel_path: String,
) -> Result<WorkspaceFileContent, String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(move || read_file_impl(&root, &rel_path))
        .await
        .map_err(|e| format!("workspace read_file task failed: {e}"))?
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_write_file(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    root: String,
    rel_path: String,
    content: String,
) -> Result<WorkspaceWriteResult, String> {
    crate::require_main_window(&window)?;
    let session = state.inner().clone();
    let (display_root, canonical_rel, size) =
        tokio::task::spawn_blocking(move || write_file_impl(&root, &rel_path, &content))
            .await
            .map_err(|e| format!("workspace write_file task failed: {e}"))??;
    let audited = if session.snapshot().is_some() {
        proxy::audit_desktop_event(
            &session,
            "desktop.file.saved",
            &canonical_rel,
            json!({
                "root": &display_root,
                "path": &canonical_rel,
                "bytes": size,
            }),
        )
        .await
        .is_ok()
    } else {
        false
    };
    Ok(WorkspaceWriteResult {
        path: canonical_rel,
        size,
        audited,
    })
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_create_entry(
    window: WebviewWindow,
    root: String,
    rel_path: String,
    is_dir: bool,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(move || create_entry_impl(&root, &rel_path, is_dir))
        .await
        .map_err(|e| format!("workspace create_entry task failed: {e}"))?
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_rename_entry(
    window: WebviewWindow,
    root: String,
    old_rel_path: String,
    new_rel_path: String,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(move || rename_entry_impl(&root, &old_rel_path, &new_rel_path))
        .await
        .map_err(|e| format!("workspace rename_entry task failed: {e}"))?
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_delete_entry(
    window: WebviewWindow,
    root: String,
    rel_path: String,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(move || delete_entry_impl(&root, &rel_path))
        .await
        .map_err(|e| format!("workspace delete_entry task failed: {e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;

    static TEST_SEQ: AtomicU64 = AtomicU64::new(0);

    fn make_temp_dir(label: &str) -> PathBuf {
        let seq = TEST_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "aide_wsfs_{label}_{}_{seq}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn rejects_traversal_absolute_ads_and_git_paths() {
        for bad in [
            "",
            ".",
            "..",
            "../secret.txt",
            "src/../../etc/passwd",
            "src\\..\\secret.txt",
            "/etc/passwd",
            "\\windows\\system32",
            "C:/Windows/win.ini",
            "file.txt:stream",
            "bad\0name.txt",
            ".git",
            ".GIT",
            ".git/config",
            ".git./hooks/pre-commit",
            "sub/.git/HEAD",
            "src//main.rs",
        ] {
            assert!(
                validate_rel_segments(bad).is_err(),
                "expected rel path '{bad}' to be rejected"
            );
        }
        assert_eq!(
            validate_rel_segments("src/app/main.rs").unwrap(),
            vec!["src", "app", "main.rs"]
        );
    }

    #[test]
    fn crud_and_list_dir_sort_and_hide_git() {
        let root = make_temp_dir("crud");
        let root_str = root.to_string_lossy().to_string();
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::write(root.join(".git").join("config"), b"secret").unwrap();

        create_entry_impl(&root_str, "src", true).unwrap();
        assert!(create_entry_impl(&root_str, "src", true).is_err());
        create_entry_impl(&root_str, "src/b.ts", false).unwrap();
        assert!(create_entry_impl(&root_str, "src/b.ts", false).is_err());
        write_file_impl(&root_str, "README.md", "hello\r\nworld").unwrap();
        write_file_impl(&root_str, "README.md", "updated\nline").unwrap();
        write_file_impl(&root_str, "src/a/nested.txt", "nested ok").unwrap();

        let top = list_dir_impl(&root_str, None).unwrap();
        assert_eq!(top.len(), 2);
        assert_eq!(top[0].name, "src");
        assert!(top[0].is_dir);
        assert_eq!(top[1].name, "README.md");
        assert!(!top[1].is_dir);
        assert!(!top.iter().any(|e| e.name == ".git" || e.name.starts_with(".aide-tmp-")));

        let readme = read_file_impl(&root_str, "README.md").unwrap();
        assert_eq!(readme.content, "updated\nline");
        assert_eq!(readme.eol, "lf");
        assert_eq!(readme.size, 12);

        rename_entry_impl(&root_str, "src/a/nested.txt", "src/moved.txt").unwrap();
        assert_eq!(read_file_impl(&root_str, "src/moved.txt").unwrap().content, "nested ok");
        assert!(rename_entry_impl(&root_str, "src", "src/sub/src").is_err());
        assert!(rename_entry_impl(&root_str, "src/moved.txt", "src/b.ts").is_err());
        rename_entry_impl(&root_str, "src/moved.txt", "src/Moved.txt").unwrap();

        delete_entry_impl(&root_str, "src/Moved.txt").unwrap();
        assert!(read_file_impl(&root_str, "src/Moved.txt").is_err());
        delete_entry_impl(&root_str, "src").unwrap();
        assert!(list_dir_impl(&root_str, Some("src")).is_err());

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn enforces_git_size_binary_root_and_overwrite_guards() {
        let root = make_temp_dir("guards");
        let root_str = root.to_string_lossy().to_string();
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::write(root.join(".git").join("config"), b"x").unwrap();
        fs::create_dir_all(root.join("adir")).unwrap();
        fs::write(root.join("bin.dat"), b"abc\0def").unwrap();
        fs::write(root.join("huge.txt"), vec![b'a'; (MAX_FILE_BYTES as usize) + 1]).unwrap();
        fs::write(root.join("bad_utf8.txt"), [0xffu8, 0xfeu8]).unwrap();

        assert!(list_dir_impl(&root_str, Some(".git")).is_err());
        assert!(read_file_impl(&root_str, ".git/config").is_err());
        assert!(write_file_impl(&root_str, ".git/hooks/pwn", "x").is_err());
        assert!(create_entry_impl(&root_str, ".git/new", false).is_err());
        assert!(rename_entry_impl(&root_str, "bin.dat", ".git/x").is_err());
        assert!(delete_entry_impl(&root_str, ".git").is_err());
        assert!(delete_entry_impl(&root_str, "").is_err());
        assert!(delete_entry_impl(&root_str, ".").is_err());

        assert!(read_file_impl(&root_str, "bin.dat").is_err());
        assert!(read_file_impl(&root_str, "huge.txt").is_err());
        assert!(read_file_impl(&root_str, "bad_utf8.txt").is_err());
        assert!(read_file_impl(&root_str, "adir").is_err());
        assert!(write_file_impl(&root_str, "adir", "nope").is_err());
        assert!(write_file_impl(&root_str, "bin.dat/child.txt", "nope").is_err());
        let oversized = "x".repeat((MAX_FILE_BYTES as usize) + 1);
        assert!(write_file_impl(&root_str, "too_big.txt", &oversized).is_err());
        assert!(validate_picked_folder(None).unwrap().is_none());
        assert!(validate_picked_folder(Some("   ".to_string())).unwrap().is_none());
        #[cfg(windows)]
        assert!(validate_picked_folder(Some(r"C:\".to_string())).is_err());
        #[cfg(unix)]
        assert!(validate_picked_folder(Some("/etc".to_string())).is_err());

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn windows_picker_command_strips_secrets_and_uses_sta() {
        let env = vec![
            ("SystemRoot".to_string(), r"C:\Windows".to_string()),
            ("OPENAI_API_KEY".to_string(), "sk-secret".to_string()),
        ];
        let (program, args, filtered) = build_windows_picker_command(Some(r"C:\Windows"), &env);
        assert_eq!(
            program,
            r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        );
        assert!(args.iter().any(|a| a == "-STA"));
        assert!(!filtered.iter().any(|(k, _)| k == "OPENAI_API_KEY"));
        assert!(is_case_only_same_entry("src/foo.rs", "src/Foo.rs"));
        assert!(!is_case_only_same_entry("src/foo.rs", "src/bar.rs"));
        assert!(!is_case_only_same_entry("Src/foo.rs", "src/Foo.rs"));
    }

    #[cfg(unix)]
    #[test]
    fn blocks_symlink_escape_and_git_symlink_across_all_ops() {
        use std::os::unix::fs::symlink;
        let root = make_temp_dir("sym_root");
        let outside = make_temp_dir("sym_outside");
        let root_str = root.to_string_lossy().to_string();
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::write(root.join(".git").join("config"), b"internal").unwrap();
        fs::write(outside.join("secret.txt"), b"outside").unwrap();
        symlink(&outside, root.join("esc_dir")).unwrap();
        symlink(outside.join("secret.txt"), root.join("esc_file")).unwrap();
        symlink(root.join(".git").join("config"), root.join("git_link")).unwrap();

        let listed = list_dir_impl(&root_str, None).unwrap();
        assert!(listed.is_empty());
        assert!(list_dir_impl(&root_str, Some("esc_dir")).is_err());
        assert!(read_file_impl(&root_str, "esc_file").is_err());
        assert!(read_file_impl(&root_str, "esc_dir/secret.txt").is_err());
        assert!(read_file_impl(&root_str, "git_link").is_err());
        assert!(write_file_impl(&root_str, "esc_dir/pwn.txt", "x").is_err());
        assert!(write_file_impl(&root_str, "git_link", "x").is_err());
        assert!(create_entry_impl(&root_str, "esc_dir/new.txt", false).is_err());
        assert!(rename_entry_impl(&root_str, "esc_file", "stolen.txt").is_err());
        assert!(delete_entry_impl(&root_str, "esc_dir").is_err());

        let _ = fs::remove_dir_all(&root);
        let _ = fs::remove_dir_all(&outside);
    }

    #[cfg(windows)]
    #[test]
    fn blocks_junction_escape_and_git_junction_across_all_ops() {
        let root = make_temp_dir("junc_root");
        let outside = make_temp_dir("junc_outside");
        let root_str = root.to_string_lossy().to_string();
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::write(root.join(".git").join("config"), b"internal").unwrap();
        fs::write(outside.join("secret.txt"), b"outside").unwrap();

        let esc_link = root.join("esc_dir");
        let git_link = root.join("git_dir");
        let s1 = std::process::Command::new("cmd.exe")
            .args(["/C", "mklink", "/J"])
            .arg(&esc_link)
            .arg(&outside)
            .status()
            .unwrap();
        let s2 = std::process::Command::new("cmd.exe")
            .args(["/C", "mklink", "/J"])
            .arg(&git_link)
            .arg(root.join(".git"))
            .status()
            .unwrap();
        assert!(s1.success() && s2.success(), "mklink /J must succeed on Windows");

        let listed = list_dir_impl(&root_str, None).unwrap();
        assert!(listed.is_empty(), "expected escaping/git junctions to be hidden: {listed:?}");
        assert!(list_dir_impl(&root_str, Some("esc_dir")).is_err());
        assert!(read_file_impl(&root_str, "esc_dir/secret.txt").is_err());
        assert!(read_file_impl(&root_str, "git_dir/config").is_err());
        assert!(write_file_impl(&root_str, "esc_dir/pwn.txt", "x").is_err());
        assert!(write_file_impl(&root_str, "git_dir/config", "x").is_err());
        assert!(create_entry_impl(&root_str, "esc_dir/new.txt", false).is_err());
        assert!(rename_entry_impl(&root_str, "esc_dir/secret.txt", "stolen.txt").is_err());
        assert!(delete_entry_impl(&root_str, "esc_dir").is_err());
        assert!(delete_entry_impl(&root_str, "git_dir").is_err());
        assert!(outside.join("secret.txt").exists());
        assert!(!outside.join("pwn.txt").exists());
        assert!(!outside.join("new.txt").exists());

        let _ = fs::remove_dir(&esc_link);
        let _ = fs::remove_dir(&git_link);
        let _ = fs::remove_dir_all(&root);
        let _ = fs::remove_dir_all(&outside);
    }
}
