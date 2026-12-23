use ignore::{WalkBuilder, WalkState};
use serde::{Deserialize, Serialize};
use std::ffi::OsStr;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;
use tauri::WebviewWindow;

pub(crate) const DEFAULT_MAX_ENTRIES: usize = 100_000;
pub(crate) const HARD_MAX_ENTRIES: usize = 100_000;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct AtlasEntry {
    pub path: String,
    pub is_dir: bool,
    pub size: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AtlasScanResult {
    pub root: String,
    pub entries: Vec<AtlasEntry>,
    pub total_entries: usize,
    pub total_dirs: usize,
    pub total_files: usize,
    pub truncated: bool,
    pub elapsed_ms: u64,
}

pub(crate) fn validate_workspace_root(root: &str) -> Result<PathBuf, String> {
    let trimmed = root.trim();
    if trimmed.is_empty() {
        return Err("workspace root must not be empty".to_string());
    }
    if trimmed.chars().any(|c| c == '\0' || c.is_control()) {
        return Err("workspace root contains invalid control characters".to_string());
    }
    let canonical = std::fs::canonicalize(trimmed)
        .map_err(|e| format!("invalid workspace root: {e}"))?;
    if !canonical.is_dir() {
        return Err("workspace root is not a directory".to_string());
    }
    Ok(canonical)
}

pub(crate) fn normalize_relative_path(
    canonical_root: &Path,
    entry_path: &Path,
) -> Result<String, String> {
    let relative = entry_path
        .strip_prefix(canonical_root)
        .map_err(|_| "entry path escaped workspace root".to_string())?;
    let mut parts = Vec::new();
    for component in relative.components() {
        match component {
            Component::Normal(seg) => {
                let text = seg.to_string_lossy();
                if text.is_empty() || text.contains('\0') {
                    return Err("entry path contains invalid segment".to_string());
                }
                parts.push(text.into_owned());
            }
            Component::ParentDir
            | Component::RootDir
            | Component::Prefix(_)
            | Component::CurDir => {
                return Err("entry path contains disallowed traversal component".to_string());
            }
        }
    }
    if parts.is_empty() {
        return Err("entry path matches workspace root".to_string());
    }
    Ok(parts.join("/"))
}

pub(crate) fn is_symlink_escaping_root(canonical_root: &Path, entry_path: &Path) -> bool {
    match std::fs::canonicalize(entry_path) {
        Ok(target) => !target.starts_with(canonical_root),
        Err(_) => true,
    }
}

pub(crate) fn scan_workspace_impl(
    root: &str,
    max_entries: Option<usize>,
) -> Result<AtlasScanResult, String> {
    let started = Instant::now();
    let canonical_root = validate_workspace_root(root)?;
    let limit = max_entries
        .unwrap_or(DEFAULT_MAX_ENTRIES)
        .clamp(1, HARD_MAX_ENTRIES);
    let threads = std::thread::available_parallelism()
        .map(|n| n.get().clamp(1, 8))
        .unwrap_or(4);

    let entries = Arc::new(Mutex::new(Vec::<AtlasEntry>::new()));
    let count = Arc::new(AtomicUsize::new(0));
    let truncated = Arc::new(AtomicBool::new(false));
    let root_arc = Arc::new(canonical_root.clone());

    WalkBuilder::new(&canonical_root)
        .hidden(false)
        .git_ignore(true)
        .git_global(true)
        .git_exclude(true)
        .ignore(true)
        .require_git(false)
        .follow_links(false)
        .threads(threads)
        .filter_entry(|entry| entry.depth() == 0 || entry.file_name() != OsStr::new(".git"))
        .build_parallel()
        .run(|| {
            let entries_t = Arc::clone(&entries);
            let count_t = Arc::clone(&count);
            let truncated_t = Arc::clone(&truncated);
            let root_t = Arc::clone(&root_arc);

            Box::new(move |result| {
                let entry = match result {
                    Ok(item) => item,
                    Err(_) => return WalkState::Continue,
                };
                if entry.depth() == 0 {
                    return WalkState::Continue;
                }
                if count_t.load(Ordering::Relaxed) >= limit {
                    truncated_t.store(true, Ordering::Relaxed);
                    return WalkState::Quit;
                }

                let file_type = match entry.file_type() {
                    Some(ft) => ft,
                    None => return WalkState::Continue,
                };
                let is_symlink = file_type.is_symlink();
                if is_symlink && is_symlink_escaping_root(&root_t, entry.path()) {
                    return WalkState::Continue;
                }

                let rel_path = match normalize_relative_path(&root_t, entry.path()) {
                    Ok(p) => p,
                    Err(_) => return WalkState::Continue,
                };
                if rel_path == ".git"
                    || rel_path.starts_with(".git/")
                    || rel_path.ends_with("/.git")
                    || rel_path.contains("/.git/")
                {
                    return WalkState::Continue;
                }
                let is_dir = !is_symlink && file_type.is_dir();
                let size = if is_dir || is_symlink {
                    0
                } else {
                    entry.metadata().map(|m| m.len()).unwrap_or(0)
                };

                let mut guard = match entries_t.lock() {
                    Ok(g) => g,
                    Err(poisoned) => poisoned.into_inner(),
                };
                if guard.len() >= limit {
                    truncated_t.store(true, Ordering::Relaxed);
                    return WalkState::Quit;
                }
                guard.push(AtlasEntry {
                    path: rel_path,
                    is_dir,
                    size,
                });
                count_t.store(guard.len(), Ordering::Relaxed);
                WalkState::Continue
            })
        });

    let mut collected = match entries.lock() {
        Ok(mut guard) => std::mem::take(&mut *guard),
        Err(poisoned) => std::mem::take(&mut *poisoned.into_inner()),
    };
    collected.sort_by(|a, b| a.path.cmp(&b.path));

    let total_dirs = collected.iter().filter(|e| e.is_dir).count();
    let total_files = collected.len() - total_dirs;
    let total_entries = collected.len();
    let elapsed_ms = started.elapsed().as_millis() as u64;

    Ok(AtlasScanResult {
        root: crate::elevation::strip_windows_verbatim_prefix(&canonical_root),
        entries: collected,
        total_entries,
        total_dirs,
        total_files,
        truncated: truncated.load(Ordering::Relaxed),
        elapsed_ms,
    })
}

#[tauri::command(rename_all = "snake_case")]
pub async fn atlas_scan_workspace(
    window: WebviewWindow,
    root: String,
    max_entries: Option<usize>,
) -> Result<AtlasScanResult, String> {
    crate::require_main_window(&window)?;
    tokio::task::spawn_blocking(move || scan_workspace_impl(&root, max_entries))
        .await
        .map_err(|e| format!("atlas scan task failed: {e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicU64;

    static TEST_SEQ: AtomicU64 = AtomicU64::new(0);

    fn make_temp_dir(label: &str) -> PathBuf {
        let seq = TEST_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "aide_atlas_{label}_{}_{seq}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn normalize_relative_path_blocks_traversal_and_outside_paths() {
        let root = make_temp_dir("norm");
        let canonical = std::fs::canonicalize(&root).unwrap();
        assert_eq!(
            normalize_relative_path(&canonical, &canonical.join("src").join("main.rs")).unwrap(),
            "src/main.rs"
        );
        assert!(normalize_relative_path(&canonical, &canonical.join("..").join("secret")).is_err());
        assert!(normalize_relative_path(&canonical, Path::new("/etc/passwd")).is_err());
        assert!(normalize_relative_path(&canonical, &canonical).is_err());
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn scan_respects_gitignore_and_excludes_git_dir() {
        let root = make_temp_dir("gitignore");
        std::fs::create_dir_all(root.join(".git")).unwrap();
        std::fs::write(root.join(".git").join("config"), b"internal").unwrap();
        std::fs::write(root.join(".gitignore"), b"ignored.log\nbuild/\n").unwrap();
        std::fs::write(root.join("ignored.log"), b"skip me").unwrap();
        std::fs::create_dir_all(root.join("build")).unwrap();
        std::fs::write(root.join("build").join("out.bin"), b"skip dir").unwrap();
        std::fs::create_dir_all(root.join("src")).unwrap();
        std::fs::write(root.join("src").join("lib.rs"), b"pub fn ok() {}").unwrap();

        let result = scan_workspace_impl(&root.to_string_lossy(), Some(100)).unwrap();
        let paths: Vec<&str> = result.entries.iter().map(|e| e.path.as_str()).collect();
        assert!(paths.contains(&"src"));
        assert!(paths.contains(&"src/lib.rs"));
        assert!(!paths.iter().any(|p| *p == ".git" || p.starts_with(".git/")));
        assert!(!paths.contains(&"ignored.log"));
        assert!(!paths.iter().any(|p| p.starts_with("build")));
        assert_eq!(result.total_entries, result.total_dirs + result.total_files);
        assert!(!result.truncated);
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn scan_enforces_max_entries_and_sets_truncated() {
        let root = make_temp_dir("limit");
        for idx in 0..10 {
            std::fs::write(root.join(format!("file_{idx}.txt")), b"hello").unwrap();
        }
        let result = scan_workspace_impl(&root.to_string_lossy(), Some(3)).unwrap();
        assert_eq!(result.entries.len(), 3);
        assert_eq!(result.total_entries, 3);
        assert!(result.truncated);
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn scan_rejects_missing_or_file_root_and_nul() {
        assert!(validate_workspace_root("").is_err());
        assert!(validate_workspace_root("bad\0root").is_err());
        assert!(validate_workspace_root("/nonexistent/aide/workspace/xyz").is_err());

        let root = make_temp_dir("file_root");
        let file = root.join("not_a_dir.txt");
        std::fs::write(&file, b"abc").unwrap();
        assert!(validate_workspace_root(&file.to_string_lossy()).is_err());
        let _ = std::fs::remove_dir_all(&root);
    }

    #[cfg(unix)]
    #[test]
    fn scan_skips_escaping_symlink() {
        use std::os::unix::fs::symlink;
        let root = make_temp_dir("sym_root");
        let outside = make_temp_dir("sym_outside");
        let outside_file = outside.join("secret.txt");
        std::fs::write(&outside_file, b"secret").unwrap();
        std::fs::write(root.join("safe.txt"), b"ok").unwrap();
        symlink(&outside_file, root.join("escape_link")).unwrap();

        let result = scan_workspace_impl(&root.to_string_lossy(), Some(50)).unwrap();
        let paths: Vec<&str> = result.entries.iter().map(|e| e.path.as_str()).collect();
        assert!(paths.contains(&"safe.txt"));
        assert!(!paths.contains(&"escape_link"));
        let _ = std::fs::remove_dir_all(&root);
        let _ = std::fs::remove_dir_all(&outside);
    }

    #[test]
    fn is_symlink_escaping_root_detects_outside_and_dangling() {
        let root = make_temp_dir("escape_check");
        let outside = make_temp_dir("escape_target");
        let canonical_root = std::fs::canonicalize(&root).unwrap();
        assert!(is_symlink_escaping_root(&canonical_root, &outside));
        assert!(is_symlink_escaping_root(
            &canonical_root,
            &root.join("does_not_exist")
        ));
        assert!(!is_symlink_escaping_root(&canonical_root, &root));
        let _ = std::fs::remove_dir_all(&root);
        let _ = std::fs::remove_dir_all(&outside);
    }
}
