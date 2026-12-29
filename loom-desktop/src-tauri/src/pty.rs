use portable_pty::{native_pty_system, Child, CommandBuilder, MasterPty, PtySize};
use serde::Serialize;
use std::collections::HashMap;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use tauri::ipc::Channel;
use tauri::{State, WebviewWindow};

const MAX_PTY_SESSIONS: usize = 32;
const DEFAULT_PTY_COLS: u16 = 110;
const DEFAULT_PTY_ROWS: u16 = 28;
const MAX_PTY_COLS: u16 = 500;
const MAX_PTY_ROWS: u16 = 300;
const READ_BUF_BYTES: usize = 4096;

pub(crate) const SAFE_ENV_KEYS: &[&str] = &[
    "PATH",
    "HOME",
    "USERPROFILE",
    "SystemRoot",
    "COMSPEC",
    "TERM",
    "SHELL",
    "LANG",
];

pub struct PtySession {
    master: Box<dyn MasterPty + Send>,
    writer: Box<dyn Write + Send>,
    child: Box<dyn Child + Send + Sync>,
    reaped: bool,
}

impl PtySession {
    fn reap(&mut self) {
        if !self.reaped {
            self.reaped = true;
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

impl Drop for PtySession {
    fn drop(&mut self) {
        self.reap();
    }
}

#[derive(Default)]
pub struct PtyState {
    sessions: Arc<Mutex<HashMap<String, PtySession>>>,
    counter: Arc<Mutex<u64>>,
}

impl PtyState {
    pub fn close_all(&self) {
        let drained: Vec<PtySession> = match self.sessions.lock() {
            Ok(mut guard) => guard.drain().map(|(_, s)| s).collect(),
            Err(poisoned) => poisoned.into_inner().drain().map(|(_, s)| s).collect(),
        };
        for mut session in drained {
            session.reap();
        }
    }
}

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct PtyChunk {
    pub session_id: String,
    pub data: Vec<u8>,
}

pub(crate) fn build_sanitized_env(source: &[(String, String)]) -> Vec<(String, String)> {
    let mut result = Vec::new();
    let mut has_term = false;

    for (key, value) in source {
        if value.contains('\0') {
            continue;
        }
        if let Some(canonical) = SAFE_ENV_KEYS
            .iter()
            .find(|allowed| key.eq_ignore_ascii_case(allowed))
        {
            if *canonical == "TERM" {
                has_term = true;
            }
            result.push(((*canonical).to_string(), value.clone()));
        }
    }

    if !has_term {
        result.push(("TERM".to_string(), "xterm-256color".to_string()));
    }
    result
}

pub(crate) fn clamp_pty_size(cols: Option<u16>, rows: Option<u16>) -> (u16, u16) {
    (
        cols.unwrap_or(DEFAULT_PTY_COLS).clamp(1, MAX_PTY_COLS),
        rows.unwrap_or(DEFAULT_PTY_ROWS).clamp(1, MAX_PTY_ROWS),
    )
}

pub(crate) fn validate_cwd(cwd: Option<String>) -> Result<Option<PathBuf>, String> {
    let raw = match cwd {
        Some(value) if !value.trim().is_empty() => value,
        _ => return Ok(None),
    };
    if raw.contains('\0') {
        return Err("working directory contains NUL byte".to_string());
    }
    let trimmed = raw.trim();
    if let Ok(canonical) = std::fs::canonicalize(trimmed) {
        if canonical.is_dir() {
            return Ok(Some(canonical));
        }
        return Err("working directory is not a directory".to_string());
    }
    // Docker container paths (e.g. /projects/loom) do not exist on Windows host.
    if cfg!(windows) && trimmed.starts_with("/projects/") {
        if let Ok(home) = std::env::var("USERPROFILE") {
            if let Ok(canon_home) = std::fs::canonicalize(&home) {
                if canon_home.is_dir() {
                    return Ok(Some(canon_home));
                }
            }
        }
        return Ok(None);
    }
    Err(format!("invalid working directory: path not found ({trimmed})"))
}

pub(crate) fn validate_session_id(session_id: &str) -> Result<(), String> {
    if session_id.len() > 64 {
        return Err("invalid pty session id".to_string());
    }
    let suffix = session_id
        .strip_prefix("pty-")
        .ok_or_else(|| "invalid pty session id".to_string())?;
    if suffix.is_empty() || !suffix.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid pty session id".to_string());
    }
    Ok(())
}

fn default_shell() -> String {
    #[cfg(target_os = "windows")]
    {
        if let Ok(root) = std::env::var("SystemRoot") {
            let candidate = Path::new(&root)
                .join("System32")
                .join("WindowsPowerShell")
                .join("v1.0")
                .join("powershell.exe");
            if candidate.is_file() {
                return candidate.to_string_lossy().to_string();
            }
        }
        if let Ok(comspec) = std::env::var("COMSPEC") {
            if !comspec.trim().is_empty() && Path::new(&comspec).is_file() {
                return comspec;
            }
        }
        "powershell.exe".to_string()
    }
    #[cfg(not(target_os = "windows"))]
    {
        if let Ok(shell) = std::env::var("SHELL") {
            let path = Path::new(&shell);
            if path.is_absolute() && path.is_file() {
                return shell;
            }
        }
        if Path::new("/bin/bash").is_file() {
            "/bin/bash".to_string()
        } else {
            "/bin/sh".to_string()
        }
    }
}

fn kill_and_wait(child: &mut Box<dyn Child + Send + Sync>) {
    let _ = child.kill();
    let _ = child.wait();
}

#[tauri::command(rename_all = "snake_case")]
pub fn pty_spawn(
    window: WebviewWindow,
    state: State<'_, PtyState>,
    cwd: Option<String>,
    cols: Option<u16>,
    rows: Option<u16>,
    on_data: Channel<PtyChunk>,
) -> Result<String, String> {
    crate::require_main_window(&window)?;
    {
        let sessions = state.sessions.lock().map_err(|e| e.to_string())?;
        if sessions.len() >= MAX_PTY_SESSIONS {
            return Err("maximum concurrent PTY sessions reached".to_string());
        }
    }

    let validated_cwd = validate_cwd(cwd)?;
    let (safe_cols, safe_rows) = clamp_pty_size(cols, rows);
    let pty_system = native_pty_system();
    let size = PtySize {
        rows: safe_rows,
        cols: safe_cols,
        pixel_width: 0,
        pixel_height: 0,
    };
    let pair = pty_system.openpty(size).map_err(|e| e.to_string())?;

    let mut cmd = CommandBuilder::new(default_shell());
    cmd.env_clear();
    let host_env: Vec<(String, String)> = std::env::vars().collect();
    for (k, v) in build_sanitized_env(&host_env) {
        cmd.env(k, v);
    }
    if let Some(ref dir) = validated_cwd {
        cmd.cwd(dir);
    }

    let mut child = pair.slave.spawn_command(cmd).map_err(|e| e.to_string())?;
    drop(pair.slave);

    let mut reader = match pair.master.try_clone_reader() {
        Ok(r) => r,
        Err(err) => {
            kill_and_wait(&mut child);
            return Err(err.to_string());
        }
    };
    let writer = match pair.master.take_writer() {
        Ok(w) => w,
        Err(err) => {
            kill_and_wait(&mut child);
            return Err(err.to_string());
        }
    };

    let id = {
        let mut num = state.counter.lock().map_err(|e| {
            kill_and_wait(&mut child);
            e.to_string()
        })?;
        *num += 1;
        format!("pty-{}", *num)
    };

    {
        let mut sessions = state.sessions.lock().map_err(|e| {
            kill_and_wait(&mut child);
            e.to_string()
        })?;
        if sessions.len() >= MAX_PTY_SESSIONS {
            kill_and_wait(&mut child);
            return Err("maximum concurrent PTY sessions reached".to_string());
        }
        sessions.insert(
            id.clone(),
            PtySession {
                master: pair.master,
                writer,
                child,
                reaped: false,
            },
        );
    }

    let stream_id = id.clone();
    std::thread::spawn(move || {
        let mut buf = [0u8; READ_BUF_BYTES];
        while let Ok(n) = reader.read(&mut buf) {
            if n == 0 {
                break;
            }
            let chunk = PtyChunk {
                session_id: stream_id.clone(),
                data: buf[..n].to_vec(),
            };
            if on_data.send(chunk).is_err() {
                break;
            }
        }
    });

    Ok(id)
}

#[tauri::command(rename_all = "snake_case")]
pub fn pty_write(
    window: WebviewWindow,
    state: State<'_, PtyState>,
    session_id: String,
    data: String,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    validate_session_id(&session_id)?;
    let mut sessions = state.sessions.lock().map_err(|e| e.to_string())?;
    let session = sessions.get_mut(&session_id).ok_or("unknown pty session")?;
    session
        .writer
        .write_all(data.as_bytes())
        .map_err(|e| e.to_string())?;
    session.writer.flush().map_err(|e| e.to_string())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pty_resize(
    window: WebviewWindow,
    state: State<'_, PtyState>,
    session_id: String,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    validate_session_id(&session_id)?;
    let (safe_cols, safe_rows) = clamp_pty_size(Some(cols), Some(rows));
    let sessions = state.sessions.lock().map_err(|e| e.to_string())?;
    let session = sessions.get(&session_id).ok_or("unknown pty session")?;
    session
        .master
        .resize(PtySize {
            rows: safe_rows,
            cols: safe_cols,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| e.to_string())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pty_close(
    window: WebviewWindow,
    state: State<'_, PtyState>,
    session_id: String,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    validate_session_id(&session_id)?;
    let removed = state
        .sessions
        .lock()
        .map_err(|e| e.to_string())?
        .remove(&session_id);
    if let Some(mut session) = removed {
        session.reap();
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn env_scrub_strips_provider_and_cloud_secrets() {
        let input = vec![
            ("OPENAI_API_KEY".to_string(), "sk-secret".to_string()),
            ("ANTHROPIC_API_KEY".to_string(), "sk-ant-secret".to_string()),
            ("GEMINI_API_KEY".to_string(), "AIza-secret".to_string()),
            ("LOOM_SESSION_TOKEN".to_string(), "jwt-secret".to_string()),
            ("AWS_SECRET_ACCESS_KEY".to_string(), "aws-secret".to_string()),
            ("GITHUB_TOKEN".to_string(), "ghp-secret".to_string()),
            ("DATABASE_URL".to_string(), "postgres://pw@host/db".to_string()),
            ("PATH_SECRET".to_string(), "lookalike".to_string()),
            ("PATH".to_string(), "/usr/bin".to_string()),
            ("HOME".to_string(), "/home/dev".to_string()),
        ];

        let sanitized = build_sanitized_env(&input);
        let keys: Vec<&str> = sanitized.iter().map(|(k, _)| k.as_str()).collect();
        assert!(keys.contains(&"PATH"));
        assert!(keys.contains(&"HOME"));
        assert!(keys.contains(&"TERM"));
        assert!(!keys.contains(&"OPENAI_API_KEY"));
        assert!(!keys.contains(&"ANTHROPIC_API_KEY"));
        assert!(!keys.contains(&"GEMINI_API_KEY"));
        assert!(!keys.contains(&"LOOM_SESSION_TOKEN"));
        assert!(!keys.contains(&"AWS_SECRET_ACCESS_KEY"));
        assert!(!keys.contains(&"GITHUB_TOKEN"));
        assert!(!keys.contains(&"DATABASE_URL"));
        assert!(!keys.contains(&"PATH_SECRET"));
    }

    #[test]
    fn env_scrub_canonicalizes_case_and_drops_nul_values() {
        let input = vec![
            ("path".to_string(), "C:\\Windows\\System32".to_string()),
            ("comspec".to_string(), "C:\\Windows\\System32\\cmd.exe".to_string()),
            ("USERPROFILE".to_string(), "C:\\Users\\bad\0val".to_string()),
            ("TERM".to_string(), "xterm".to_string()),
        ];

        let sanitized = build_sanitized_env(&input);
        assert!(sanitized.contains(&("PATH".to_string(), "C:\\Windows\\System32".to_string())));
        assert!(sanitized.contains(&("COMSPEC".to_string(), "C:\\Windows\\System32\\cmd.exe".to_string())));
        assert!(sanitized.contains(&("TERM".to_string(), "xterm".to_string())));
        assert!(!sanitized.iter().any(|(k, _)| k == "USERPROFILE"));
    }

    #[test]
    fn clamp_pty_size_bounds_extreme_values() {
        assert_eq!(clamp_pty_size(None, None), (DEFAULT_PTY_COLS, DEFAULT_PTY_ROWS));
        assert_eq!(clamp_pty_size(Some(0), Some(0)), (1, 1));
        assert_eq!(clamp_pty_size(Some(9999), Some(9999)), (MAX_PTY_COLS, MAX_PTY_ROWS));
    }

    #[test]
    fn validate_cwd_canonicalizes_and_rejects_invalid_paths() {
        assert_eq!(validate_cwd(None).unwrap(), None);
        assert_eq!(validate_cwd(Some("   ".to_string())).unwrap(), None);
        assert!(validate_cwd(Some("bad\0dir".to_string())).is_err());
        assert!(validate_cwd(Some("/nonexistent/aide/path/xyz".to_string())).is_err());

        let temp = std::env::temp_dir();
        let resolved = validate_cwd(Some(temp.to_string_lossy().to_string()))
            .unwrap()
            .unwrap();
        assert!(resolved.is_dir());

        let file_path = temp.join(format!("aide_pty_test_{}.tmp", std::process::id()));
        std::fs::write(&file_path, b"not a dir").unwrap();
        let file_res = validate_cwd(Some(file_path.to_string_lossy().to_string()));
        let _ = std::fs::remove_file(&file_path);
        assert!(file_res.is_err());
    }

    #[test]
    fn validate_session_id_enforces_format() {
        assert!(validate_session_id("pty-1").is_ok());
        assert!(validate_session_id("pty-42").is_ok());
        assert!(validate_session_id("pty-").is_err());
        assert!(validate_session_id("../pty-1").is_err());
        assert!(validate_session_id("sse-1").is_err());
        assert!(validate_session_id("pty-1a").is_err());
    }
}
