use serde::Serialize;
use std::path::Path;
use std::process::Command;
use tauri::WebviewWindow;

const MAX_DIFF_BYTES: usize = 200_000;

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LocalGitFileChange {
    pub status: String,
    pub path: String,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LocalGitStatus {
    pub is_repo: bool,
    pub branch: String,
    pub changes: Vec<LocalGitFileChange>,
}

fn run_git(root: &Path, args: &[&str]) -> Result<String, String> {
    let output = Command::new("git")
        .arg("-C")
        .arg(root)
        .args(args)
        .output()
        .map_err(|err| format!("failed to run git: {err}"))?;
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
        return Err(if stderr.is_empty() {
            "git command failed".to_string()
        } else {
            stderr
        });
    }
    Ok(String::from_utf8_lossy(&output.stdout).into_owned())
}

pub(crate) fn parse_porcelain_status(output: &str) -> Vec<LocalGitFileChange> {
    let mut changes = Vec::new();
    for line in output.lines() {
        if line.len() < 4 {
            continue;
        }
        let status = line[..2].trim().to_string();
        let path = line[3..].trim().to_string();
        if !path.is_empty() {
            changes.push(LocalGitFileChange { status, path });
        }
    }
    changes
}

pub(crate) fn read_git_status_for(root: &Path) -> Result<LocalGitStatus, String> {
    if !root.is_dir() {
        return Err("workspace root directory does not exist".to_string());
    }
    let check = Command::new("git")
        .arg("-C")
        .arg(root)
        .args(["rev-parse", "--is-inside-work-tree"])
        .output();
    let Ok(out) = check else {
        return Ok(LocalGitStatus {
            is_repo: false,
            branch: String::new(),
            changes: Vec::new(),
        });
    };
    if !out.status.success() {
        return Ok(LocalGitStatus {
            is_repo: false,
            branch: String::new(),
            changes: Vec::new(),
        });
    }
    let branch = run_git(root, &["rev-parse", "--abbrev-ref", "HEAD"])
        .unwrap_or_else(|_| "HEAD".to_string())
        .trim()
        .to_string();
    let raw = run_git(root, &["status", "--porcelain"])?;
    Ok(LocalGitStatus {
        is_repo: true,
        branch,
        changes: parse_porcelain_status(&raw),
    })
}

pub(crate) fn read_git_diff_for(root: &Path, rel_path: Option<&str>) -> Result<String, String> {
    if !root.is_dir() {
        return Err("workspace root directory does not exist".to_string());
    }
    let mut args = vec!["diff", "--no-color"];
    if let Some(p) = rel_path.map(str::trim).filter(|s| !s.is_empty()) {
        if p.contains("..") || Path::new(p).is_absolute() {
            return Err("invalid relative path for git diff".to_string());
        }
        args.push("--");
        args.push(p);
    }
    let mut diff = run_git(root, &args)?;
    if diff.len() > MAX_DIFF_BYTES {
        diff.truncate(MAX_DIFF_BYTES);
        diff.push_str("\n... [diff truncated]\n");
    }
    Ok(diff)
}

#[tauri::command(rename_all = "snake_case")]
pub fn workspace_git_status(window: WebviewWindow, root: String) -> Result<LocalGitStatus, String> {
    crate::require_main_window(&window)?;
    read_git_status_for(Path::new(&root))
}

#[tauri::command(rename_all = "snake_case")]
pub fn workspace_git_diff(
    window: WebviewWindow,
    root: String,
    rel_path: Option<String>,
) -> Result<String, String> {
    crate::require_main_window(&window)?;
    read_git_diff_for(Path::new(&root), rel_path.as_deref())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::{AtomicU64, Ordering};

    static SEQ: AtomicU64 = AtomicU64::new(0);

    #[test]
    fn parses_porcelain_status_lines() {
        let parsed = parse_porcelain_status(" M src/app.tsx\n?? new.md\nD  old.ts\n");
        assert_eq!(parsed.len(), 3);
        assert_eq!(parsed[0], LocalGitFileChange { status: "M".into(), path: "src/app.tsx".into() });
        assert_eq!(parsed[1], LocalGitFileChange { status: "??".into(), path: "new.md".into() });
        assert_eq!(parsed[2], LocalGitFileChange { status: "D".into(), path: "old.ts".into() });
    }

    #[test]
    fn non_repo_folder_returns_is_repo_false() {
        let seq = SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("loom_git_local_{}_{seq}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let status = read_git_status_for(&dir).unwrap();
        assert!(!status.is_repo);
        assert!(status.changes.is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn rejects_parent_traversal_in_diff_path() {
        let dir = std::env::temp_dir();
        let err = read_git_diff_for(&dir, Some("../secret.txt")).unwrap_err();
        assert!(err.contains("invalid relative path"));
    }
}
