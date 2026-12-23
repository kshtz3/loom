use crate::proxy::{self, SessionState};
use serde::Serialize;
use serde_json::json;
use std::path::{Path, PathBuf};
use std::process::Command;
use tauri::{AppHandle, State, WebviewWindow};

#[cfg_attr(not(any(test, target_os = "windows")), allow(dead_code))]
const WINDOWS_SAFE_ENV_KEYS: &[&str] = &[
    "SystemRoot",
    "SystemDrive",
    "WINDIR",
    "PATH",
    "USERPROFILE",
    "HOME",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
];

#[cfg_attr(not(any(test, target_os = "macos")), allow(dead_code))]
const MACOS_SAFE_ENV_KEYS: &[&str] = &["HOME", "USER", "LOGNAME", "PATH", "LANG", "TERM"];

#[cfg_attr(not(any(test, all(unix, not(target_os = "macos")))), allow(dead_code))]
const LINUX_SAFE_ENV_KEYS: &[&str] = &[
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

#[derive(Debug, Clone, Serialize)]
pub struct ElevationResult {
    pub launched: bool,
    pub os: String,
    pub method: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct ElevationCommandSpec {
    pub program: String,
    pub args: Vec<String>,
    pub cwd: PathBuf,
    pub env_allowlist: Vec<(String, String)>,
    pub method: &'static str,
}

pub(crate) fn base64_encode(input: &[u8]) -> String {
    const ALPHABET: &[u8; 64] =
        b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(((input.len() + 2) / 3) * 4);
    for chunk in input.chunks(3) {
        let b0 = chunk[0];
        let b1 = *chunk.get(1).unwrap_or(&0);
        let b2 = *chunk.get(2).unwrap_or(&0);
        let i0 = (b0 >> 2) as usize;
        let i1 = (((b0 & 0x03) << 4) | (b1 >> 4)) as usize;
        let i2 = (((b1 & 0x0f) << 2) | (b2 >> 6)) as usize;
        let i3 = (b2 & 0x3f) as usize;
        out.push(ALPHABET[i0] as char);
        out.push(ALPHABET[i1] as char);
        out.push(if chunk.len() > 1 {
            ALPHABET[i2] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            ALPHABET[i3] as char
        } else {
            '='
        });
    }
    out
}

pub(crate) fn encode_powershell_command(script: &str) -> String {
    let mut utf16le = Vec::with_capacity(script.len() * 2);
    for unit in script.encode_utf16() {
        utf16le.extend_from_slice(&unit.to_le_bytes());
    }
    base64_encode(&utf16le)
}

pub(crate) fn strip_windows_verbatim_prefix(path: &Path) -> String {
    let raw = path.to_string_lossy();
    if let Some(unc) = raw.strip_prefix(r"\\?\UNC\") {
        return format!(r"\\{unc}");
    }
    if let Some(stripped) = raw.strip_prefix(r"\\?\") {
        return stripped.to_string();
    }
    raw.into_owned()
}

pub(crate) fn filter_host_env(
    source: &[(String, String)],
    allowlist: &[&str],
) -> Vec<(String, String)> {
    let mut filtered = Vec::new();
    for (key, value) in source {
        if value.contains('\0') {
            continue;
        }
        if let Some(canonical) = allowlist
            .iter()
            .find(|allowed| key.eq_ignore_ascii_case(allowed))
        {
            filtered.push(((*canonical).to_string(), value.clone()));
        }
    }
    filtered
}

pub(crate) fn validate_elevation_cwd(cwd: Option<String>) -> Result<PathBuf, String> {
    let candidate = match cwd {
        Some(value) if !value.trim().is_empty() => {
            if value.chars().any(|c| c == '\0' || c.is_control()) {
                return Err("working directory contains invalid control characters".to_string());
            }
            PathBuf::from(value.trim())
        }
        _ => std::env::current_dir()
            .map_err(|e| format!("unable to resolve current directory: {e}"))?,
    };
    let canonical = std::fs::canonicalize(&candidate)
        .map_err(|e| format!("invalid working directory: {e}"))?;
    if !canonical.is_dir() {
        return Err("working directory is not a directory".to_string());
    }
    Ok(canonical)
}

#[cfg_attr(not(any(test, target_os = "windows")), allow(dead_code))]
fn windows_powershell_path(system_root: Option<&str>) -> String {
    let root = system_root
        .filter(|r| !r.trim().is_empty() && !r.chars().any(|c| c == '\0' || c.is_control()))
        .map(|r| r.trim().trim_end_matches(|c| c == '\\' || c == '/'))
        .unwrap_or(r"C:\Windows");
    format!(r"{root}\System32\WindowsPowerShell\v1.0\powershell.exe")
}

#[cfg_attr(not(any(test, target_os = "windows")), allow(dead_code))]
pub(crate) fn build_windows_elevation_spec(
    canonical_cwd: &Path,
    system_root: Option<&str>,
    host_env: &[(String, String)],
) -> ElevationCommandSpec {
    let display_path = strip_windows_verbatim_prefix(canonical_cwd);
    let path_b64 = base64_encode(display_path.as_bytes());
    let inner_script = format!(
        "$p = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{path_b64}')); Set-Location -LiteralPath $p"
    );
    let inner_encoded = encode_powershell_command(&inner_script);

    let ps_exe = windows_powershell_path(system_root);
    let exe_b64 = base64_encode(ps_exe.as_bytes());
    let outer_script = format!(
        "$exe = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{exe_b64}')); Start-Process -FilePath $exe -Verb RunAs -ArgumentList @('-NoProfile','-NoExit','-EncodedCommand','{inner_encoded}')"
    );
    let outer_encoded = encode_powershell_command(&outer_script);

    ElevationCommandSpec {
        program: ps_exe,
        args: vec![
            "-NoProfile".to_string(),
            "-NonInteractive".to_string(),
            "-EncodedCommand".to_string(),
            outer_encoded,
        ],
        cwd: canonical_cwd.to_path_buf(),
        env_allowlist: filter_host_env(host_env, WINDOWS_SAFE_ENV_KEYS),
        method: "uac_runas",
    }
}

#[cfg_attr(not(any(test, target_os = "macos")), allow(dead_code))]
pub(crate) fn build_macos_elevation_spec(
    canonical_cwd: &Path,
    host_env: &[(String, String)],
) -> ElevationCommandSpec {
    let target_dir = canonical_cwd.to_string_lossy().into_owned();
    ElevationCommandSpec {
        program: "/usr/bin/osascript".to_string(),
        args: vec![
            "-e".to_string(),
            "on run argv".to_string(),
            "-e".to_string(),
            "set targetDir to item 1 of argv".to_string(),
            "-e".to_string(),
            "do shell script \"/usr/bin/open -a Terminal \" & quoted form of targetDir with administrator privileges".to_string(),
            "-e".to_string(),
            "end run".to_string(),
            "--".to_string(),
            target_dir,
        ],
        cwd: canonical_cwd.to_path_buf(),
        env_allowlist: filter_host_env(host_env, MACOS_SAFE_ENV_KEYS),
        method: "osascript_admin",
    }
}

#[cfg_attr(not(any(test, all(unix, not(target_os = "macos")))), allow(dead_code))]
pub(crate) fn build_linux_elevation_spec(
    canonical_cwd: &Path,
    host_env: &[(String, String)],
) -> ElevationCommandSpec {
    ElevationCommandSpec {
        program: "/usr/bin/pkexec".to_string(),
        args: vec![
            "/usr/bin/env".to_string(),
            "TERM=xterm-256color".to_string(),
            "/bin/bash".to_string(),
            "--login".to_string(),
        ],
        cwd: canonical_cwd.to_path_buf(),
        env_allowlist: filter_host_env(host_env, LINUX_SAFE_ENV_KEYS),
        method: "pkexec",
    }
}

fn select_elevation_spec(canonical_cwd: &Path) -> ElevationCommandSpec {
    let host_env: Vec<(String, String)> = std::env::vars().collect();
    #[cfg(target_os = "windows")]
    {
        let sys_root = std::env::var("SystemRoot").ok();
        build_windows_elevation_spec(canonical_cwd, sys_root.as_deref(), &host_env)
    }
    #[cfg(target_os = "macos")]
    {
        build_macos_elevation_spec(canonical_cwd, &host_env)
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        build_linux_elevation_spec(canonical_cwd, &host_env)
    }
}

fn execute_elevation(spec: ElevationCommandSpec) -> Result<(), String> {
    let mut cmd = Command::new(&spec.program);
    cmd.args(&spec.args)
        .current_dir(&spec.cwd)
        .env_clear()
        .envs(spec.env_allowlist);
    let status = cmd
        .status()
        .map_err(|e| format!("failed to invoke OS elevation helper: {e}"))?;
    if !status.success() {
        return Err("OS elevation was cancelled or failed".to_string());
    }
    Ok(())
}

/// Launch a human-operated elevated terminal using OS-native elevation prompts.
/// Never callable by loom-agent containers, preview windows, or loom-mcp tools (ADR-013).
#[tauri::command(rename_all = "snake_case")]
pub async fn launch_admin_terminal(
    window: WebviewWindow,
    _app: AppHandle,
    session_state: State<'_, SessionState>,
    cwd: Option<String>,
    confirmed: bool,
) -> Result<ElevationResult, String> {
    crate::require_main_window(&window)?;
    let session = session_state.inner().clone();
    let raw_cwd_display = cwd.clone().unwrap_or_default();

    if !confirmed {
        let _ = proxy::audit_desktop_event(
            &session,
            "desktop.terminal.elevated_denied",
            &raw_cwd_display,
            json!({
                "reason": "operator_confirmation_missing",
                "os": std::env::consts::OS,
            }),
        )
        .await;
        return Err(
            "explicit operator confirmation is required for admin terminal elevation".to_string(),
        );
    }

    let canonical_cwd = match validate_elevation_cwd(cwd) {
        Ok(path) => path,
        Err(err) => {
            let _ = proxy::audit_desktop_event(
                &session,
                "desktop.terminal.elevated_denied",
                &raw_cwd_display,
                json!({
                    "reason": "invalid_cwd",
                    "os": std::env::consts::OS,
                }),
            )
            .await;
            return Err(err);
        }
    };

    let cwd_display = strip_windows_verbatim_prefix(&canonical_cwd);
    let spec = select_elevation_spec(&canonical_cwd);
    let method = spec.method;

    // Fail-closed pre-elevation audit when connected to an AIDE control plane server.
    proxy::audit_desktop_event(
        &session,
        "desktop.terminal.elevated_requested",
        &cwd_display,
        json!({
            "cwd": &cwd_display,
            "os": std::env::consts::OS,
            "method": method,
        }),
    )
    .await?;

    let exec_result = tokio::task::spawn_blocking(move || execute_elevation(spec))
        .await
        .map_err(|e| format!("elevation worker failed: {e}"))?;

    if let Err(err) = exec_result {
        let _ = proxy::audit_desktop_event(
            &session,
            "desktop.terminal.elevated_denied",
            &cwd_display,
            json!({
                "cwd": &cwd_display,
                "os": std::env::consts::OS,
                "method": method,
                "reason": "elevation_cancelled_or_failed",
            }),
        )
        .await;
        return Err(err);
    }

    proxy::audit_desktop_event(
        &session,
        "desktop.terminal.elevated",
        &cwd_display,
        json!({
            "cwd": &cwd_display,
            "os": std::env::consts::OS,
            "method": method,
            "elevated": true,
        }),
    )
    .await?;

    Ok(ElevationResult {
        launched: true,
        os: std::env::consts::OS.to_string(),
        method: method.to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_encodes_rfc4648_vectors() {
        assert_eq!(base64_encode(b""), "");
        assert_eq!(base64_encode(b"f"), "Zg==");
        assert_eq!(base64_encode(b"fo"), "Zm8=");
        assert_eq!(base64_encode(b"foo"), "Zm9v");
        assert_eq!(base64_encode(b"foobar"), "Zm9vYmFy");
    }

    #[test]
    fn windows_spec_encodes_malicious_paths_with_zero_interpolation() {
        let malicious = Path::new(r"C:\work\'; rm -rf /; $(whoami) & calc.exe `id`");
        let env = vec![
            ("SystemRoot".to_string(), r"C:\Windows".to_string()),
            ("OPENAI_API_KEY".to_string(), "sk-leak".to_string()),
        ];
        let spec = build_windows_elevation_spec(malicious, Some(r"C:\Windows"), &env);
        assert_eq!(spec.method, "uac_runas");
        assert_eq!(
            spec.program,
            r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        );
        assert_eq!(spec.args[0], "-NoProfile");
        assert_eq!(spec.args[1], "-NonInteractive");
        assert_eq!(spec.args[2], "-EncodedCommand");
        let encoded = &spec.args[3];
        assert!(encoded
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/' | b'=')));
        assert!(!encoded.contains("whoami"));
        assert!(!encoded.contains("rm -rf"));
        assert!(!spec
            .env_allowlist
            .iter()
            .any(|(k, _)| k == "OPENAI_API_KEY"));
    }

    #[test]
    fn macos_spec_uses_on_run_argv_without_interpolation() {
        let malicious = Path::new("/tmp/'; rm -rf /; $(whoami) \"quoted\" `id`");
        let env = vec![
            ("HOME".to_string(), "/Users/dev".to_string()),
            ("ANTHROPIC_API_KEY".to_string(), "sk-ant-leak".to_string()),
        ];
        let spec = build_macos_elevation_spec(malicious, &env);
        assert_eq!(spec.program, "/usr/bin/osascript");
        assert_eq!(spec.method, "osascript_admin");
        assert_eq!(spec.args.last().map(String::as_str), Some("/tmp/'; rm -rf /; $(whoami) \"quoted\" `id`"));
        for script_arg in &spec.args[..spec.args.len() - 2] {
            assert!(!script_arg.contains("whoami"));
            assert!(!script_arg.contains("rm -rf"));
        }
        assert!(spec.args.iter().any(|a| a == "on run argv"));
        assert!(spec.args.iter().any(|a| a.contains("quoted form of targetDir")));
        assert!(!spec
            .env_allowlist
            .iter()
            .any(|(k, _)| k == "ANTHROPIC_API_KEY"));
    }

    #[test]
    fn linux_spec_uses_pkexec_discrete_argv_and_current_dir() {
        let malicious = Path::new("/tmp/'; rm -rf /; $(whoami)");
        let env = vec![
            ("DISPLAY".to_string(), ":0".to_string()),
            ("GEMINI_API_KEY".to_string(), "secret".to_string()),
        ];
        let spec = build_linux_elevation_spec(malicious, &env);
        assert_eq!(spec.program, "/usr/bin/pkexec");
        assert_eq!(
            spec.args,
            vec!["/usr/bin/env", "TERM=xterm-256color", "/bin/bash", "--login"]
        );
        assert_eq!(spec.cwd, malicious);
        assert!(!spec
            .env_allowlist
            .iter()
            .any(|(k, _)| k == "GEMINI_API_KEY"));
        assert!(spec.env_allowlist.iter().any(|(k, _)| k == "DISPLAY"));
    }

    #[test]
    fn strip_windows_verbatim_prefix_handles_drive_and_unc() {
        assert_eq!(
            strip_windows_verbatim_prefix(Path::new(r"\\?\C:\Projects\aide")),
            r"C:\Projects\aide"
        );
        assert_eq!(
            strip_windows_verbatim_prefix(Path::new(r"\\?\UNC\server\share\dir")),
            r"\\server\share\dir"
        );
        assert_eq!(
            strip_windows_verbatim_prefix(Path::new("/home/dev/aide")),
            "/home/dev/aide"
        );
    }

    #[test]
    fn validate_elevation_cwd_rejects_control_chars_and_missing_dirs() {
        assert!(validate_elevation_cwd(Some("bad\ndir".to_string())).is_err());
        assert!(validate_elevation_cwd(Some("bad\0dir".to_string())).is_err());
        assert!(validate_elevation_cwd(Some("/nonexistent/aide/elev/dir".to_string())).is_err());
        let resolved =
            validate_elevation_cwd(Some(std::env::temp_dir().to_string_lossy().to_string()))
                .unwrap();
        assert!(resolved.is_dir());
    }
}
