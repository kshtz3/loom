use serde::Serialize;
use std::process::Command;

#[derive(Serialize)]
pub struct ElevationResult {
    pub launched: bool,
    pub os: String,
    pub method: String,
}

/// Launch a human-operated elevated terminal using OS-native elevation prompts.
/// Never callable by loom-agent containers or loom-mcp tools (ADR-013).
#[tauri::command]
pub fn launch_admin_terminal(cwd: Option<String>, confirmed: bool) -> Result<ElevationResult, String> {
    if !confirmed {
        return Err("explicit operator confirmation is required for admin terminal elevation".to_string());
    }
    let workdir = cwd.unwrap_or_else(|| ".".to_string());

    #[cfg(target_os = "windows")]
    {
        let escaped = workdir.replace('\'', "''");
        let arg = format!("Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoExit','-Command','Set-Location ''{}'''", escaped);
        let status = Command::new("powershell.exe")
            .args(["-NoProfile", "-Command", &arg])
            .status()
            .map_err(|e| e.to_string())?;
        if !status.success() {
            return Err("UAC elevation was cancelled or failed".to_string());
        }
        return Ok(ElevationResult {
            launched: true,
            os: "windows".to_string(),
            method: "uac_runas".to_string(),
        });
    }

    #[cfg(target_os = "macos")]
    {
        let script = format!(
            "do shell script \"open -a Terminal '{}'\" with administrator privileges",
            workdir.replace('"', "\\\"")
        );
        let status = Command::new("osascript")
            .args(["-e", &script])
            .status()
            .map_err(|e| e.to_string())?;
        if !status.success() {
            return Err("macOS administrator authorization cancelled or failed".to_string());
        }
        return Ok(ElevationResult {
            launched: true,
            os: "macos".to_string(),
            method: "osascript_admin".to_string(),
        });
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let status = Command::new("pkexec")
            .args(["env", "TERM=xterm-256color", "/bin/bash", "-l"])
            .current_dir(&workdir)
            .status()
            .map_err(|e| e.to_string())?;
        if !status.success() {
            return Err("pkexec elevation cancelled or failed".to_string());
        }
        return Ok(ElevationResult {
            launched: true,
            os: "linux".to_string(),
            method: "pkexec".to_string(),
        });
    }
}
