use serde::Serialize;
use std::collections::BTreeMap;
use std::env;
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::time::Duration;
use tauri::WebviewWindow;

const ALLOWED_CLI_BINARIES: [&str; 6] = ["kiro", "gh", "gemini", "claude", "ollama", "cline"];

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LocalCliStatus {
    pub binary: String,
    pub detected: bool,
    pub path: Option<String>,
}

fn candidate_names(binary: &str, is_windows: bool, pathext: &str) -> Vec<String> {
    if !is_windows {
        return vec![binary.to_string()];
    }
    let mut names = vec![binary.to_string()];
    for ext in pathext.split(';') {
        let trimmed = ext.trim();
        if !trimmed.is_empty() {
            let lower = trimmed.to_ascii_lowercase();
            names.push(format!("{binary}{lower}"));
            if lower != trimmed {
                names.push(format!("{binary}{trimmed}"));
            }
        }
    }
    names
}

fn find_in_dirs(dirs: &[PathBuf], names: &[String]) -> Option<PathBuf> {
    for dir in dirs {
        for name in names {
            let full = dir.join(name);
            if full.is_file() {
                return Some(full);
            }
        }
    }
    None
}

pub(crate) fn detect_clis_in_path(
    path_var: &str,
    pathext: &str,
    is_windows: bool,
) -> BTreeMap<String, LocalCliStatus> {
    let sep = if is_windows { ';' } else { ':' };
    let dirs: Vec<PathBuf> = path_var
        .split(sep)
        .filter(|segment| !segment.trim().is_empty())
        .map(PathBuf::from)
        .collect();
    let mut out = BTreeMap::new();
    for binary in ALLOWED_CLI_BINARIES {
        let names = candidate_names(binary, is_windows, pathext);
        let found = find_in_dirs(&dirs, &names);
        out.insert(
            binary.to_string(),
            LocalCliStatus {
                binary: binary.to_string(),
                detected: found.is_some(),
                path: found.map(|p| p.display().to_string()),
            },
        );
    }
    out
}

#[tauri::command(rename_all = "snake_case")]
pub fn detect_local_clis(window: WebviewWindow) -> Result<BTreeMap<String, LocalCliStatus>, String> {
    crate::require_main_window(&window)?;
    let path_var = env::var("PATH").unwrap_or_default();
    let pathext = env::var("PATHEXT").unwrap_or_else(|_| ".EXE;.CMD;.BAT;.COM".to_string());
    let is_windows = cfg!(windows);
    let mut result = detect_clis_in_path(&path_var, &pathext, is_windows);

    if is_windows {
        if let Ok(local_app_data) = env::var("LOCALAPPDATA") {
            let kiro_bin = Path::new(&local_app_data)
                .join("Programs")
                .join("Kiro")
                .join("bin")
                .join("kiro.cmd");
            if kiro_bin.is_file() {
                if let Some(entry) = result.get_mut("kiro") {
                    if !entry.detected {
                        entry.detected = true;
                        entry.path = Some(kiro_bin.display().to_string());
                    }
                }
            }
        }
    }

    Ok(result)
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LocalOllamaStatus {
    pub reachable: bool,
    pub endpoint: String,
}

pub(crate) fn probe_tcp_loopback(port: u16, timeout_ms: u64) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(timeout_ms)).is_ok()
}

#[tauri::command(rename_all = "snake_case")]
pub fn probe_local_ollama(window: WebviewWindow) -> Result<LocalOllamaStatus, String> {
    crate::require_main_window(&window)?;
    Ok(LocalOllamaStatus {
        reachable: probe_tcp_loopback(11434, 300),
        endpoint: "http://127.0.0.1:11434".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::{AtomicU64, Ordering};

    static SEQ: AtomicU64 = AtomicU64::new(0);

    fn temp_bin_dir(label: &str) -> PathBuf {
        let seq = SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "loom_cli_detect_{label}_{}_{seq}",
            std::process::id()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn detects_allowlisted_windows_cli_without_executing_or_reading_secrets() {
        let dir = temp_bin_dir("win");
        let kiro_cmd = dir.join("kiro.cmd");
        fs::write(&kiro_cmd, "@echo off\n").unwrap();

        let results = detect_clis_in_path(&dir.display().to_string(), ".EXE;.CMD;.BAT", true);
        assert!(results["kiro"].detected);
        assert!(results["kiro"]
            .path
            .as_deref()
            .unwrap()
            .ends_with("kiro.cmd"));
        assert!(!results["gh"].detected);
        assert_eq!(results.len(), ALLOWED_CLI_BINARIES.len());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn empty_path_reports_all_missing() {
        let results = detect_clis_in_path("", ".EXE;.CMD", true);
        assert!(results.values().all(|entry| !entry.detected && entry.path.is_none()));
    }

    #[test]
    fn loopback_probe_returns_false_on_closed_port() {
        assert!(!probe_tcp_loopback(1, 50));
    }
}
