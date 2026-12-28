use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use tauri::{AppHandle, Manager, WebviewWindow};

const STATE_FILE_NAME: &str = "state.json";
const MAX_RECENT_WORKSPACES: usize = 20;
const FORBIDDEN_PREF_MARKERS: [&str; 5] = [
    "api_key",
    "apikey",
    "password",
    "secret",
    "token",
];

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct LayoutState {
    pub left_width: u32,
    pub right_width: u32,
    pub bottom_height: u32,
}

impl Default for LayoutState {
    fn default() -> Self {
        Self {
            left_width: 260,
            right_width: 380,
            bottom_height: 240,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
pub struct LocalAppState {
    #[serde(default)]
    pub recent_workspaces: Vec<String>,
    #[serde(default)]
    pub open_tabs: BTreeMap<String, Vec<String>>,
    #[serde(default)]
    pub active_theme: String,
    #[serde(default)]
    pub layout: LayoutState,
    #[serde(default)]
    pub preferences: BTreeMap<String, serde_json::Value>,
}

fn validate_no_secret_keys(prefs: &BTreeMap<String, serde_json::Value>) -> Result<(), String> {
    for key in prefs.keys() {
        let lower = key.to_ascii_lowercase();
        if FORBIDDEN_PREF_MARKERS.iter().any(|m| lower.contains(m)) {
            return Err(format!(
                "preference key '{key}' is rejected in local state; store secrets in OS keychain"
            ));
        }
    }
    Ok(())
}

pub(crate) fn load_state_from(path: &Path) -> Result<LocalAppState, String> {
    if !path.exists() {
        return Ok(LocalAppState::default());
    }
    let raw = fs::read_to_string(path)
        .map_err(|err| format!("failed to read local state {}: {err}", path.display()))?;
    let state: LocalAppState = serde_json::from_str(&raw)
        .map_err(|err| format!("failed to parse local state {}: {err}", path.display()))?;
    validate_no_secret_keys(&state.preferences)?;
    Ok(state)
}

pub(crate) fn save_state_to(path: &Path, state: &LocalAppState) -> Result<(), String> {
    validate_no_secret_keys(&state.preferences)?;
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|err| format!("failed to create local state dir: {err}"))?;
    }
    let encoded = serde_json::to_string_pretty(state)
        .map_err(|err| format!("failed to serialize local state: {err}"))?;
    let tmp_path = path.with_extension(format!("json.tmp.{}", std::process::id()));
    let mut file = fs::File::create(&tmp_path)
        .map_err(|err| format!("failed to create temp state file: {err}"))?;
    file.write_all(encoded.as_bytes())
        .and_then(|_| file.sync_all())
        .map_err(|err| format!("failed to write temp state file: {err}"))?;
    drop(file);
    fs::rename(&tmp_path, path)
        .map_err(|err| format!("failed to commit local state file: {err}"))?;
    Ok(())
}

pub(crate) fn add_recent_workspace(state: &mut LocalAppState, workspace_path: &str) -> Vec<String> {
    let trimmed = workspace_path.trim();
    if !trimmed.is_empty() {
        state.recent_workspaces.retain(|item| item != trimmed);
        state.recent_workspaces.insert(0, trimmed.to_string());
        state.recent_workspaces.truncate(MAX_RECENT_WORKSPACES);
    }
    state.recent_workspaces.clone()
}

fn state_file_path(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|err| format!("failed to resolve app config dir: {err}"))?;
    Ok(dir.join(STATE_FILE_NAME))
}

#[tauri::command(rename_all = "snake_case")]
pub fn local_state_load(app: AppHandle, window: WebviewWindow) -> Result<LocalAppState, String> {
    crate::require_main_window(&window)?;
    load_state_from(&state_file_path(&app)?)
}

#[tauri::command(rename_all = "snake_case")]
pub fn local_state_save(
    app: AppHandle,
    window: WebviewWindow,
    state: LocalAppState,
) -> Result<LocalAppState, String> {
    crate::require_main_window(&window)?;
    let path = state_file_path(&app)?;
    save_state_to(&path, &state)?;
    Ok(state)
}

#[tauri::command(rename_all = "snake_case")]
pub fn local_workspace_add_recent(
    app: AppHandle,
    window: WebviewWindow,
    workspace_path: String,
) -> Result<Vec<String>, String> {
    crate::require_main_window(&window)?;
    let path = state_file_path(&app)?;
    let mut state = load_state_from(&path)?;
    let recent = add_recent_workspace(&mut state, &workspace_path);
    save_state_to(&path, &state)?;
    Ok(recent)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    static SEQ: AtomicU64 = AtomicU64::new(0);

    fn temp_state_path(label: &str) -> PathBuf {
        let seq = SEQ.fetch_add(1, Ordering::Relaxed);
        std::env::temp_dir()
            .join(format!("loom_local_store_{label}_{}_{seq}", std::process::id()))
            .join(STATE_FILE_NAME)
    }

    #[test]
    fn missing_file_returns_default_state() {
        let path = temp_state_path("default");
        let state = load_state_from(&path).unwrap();
        assert!(state.recent_workspaces.is_empty());
        assert_eq!(state.layout, LayoutState::default());
    }

    #[test]
    fn save_and_load_round_trip_is_atomic() {
        let path = temp_state_path("roundtrip");
        let mut state = LocalAppState {
            recent_workspaces: vec!["D:/repos/loom".to_string()],
            active_theme: "amethyst".to_string(),
            layout: LayoutState { left_width: 300, right_width: 420, bottom_height: 280 },
            ..LocalAppState::default()
        };
        state
            .preferences
            .insert("font_size".to_string(), serde_json::json!(14));
        save_state_to(&path, &state).unwrap();
        let loaded = load_state_from(&path).unwrap();
        assert_eq!(loaded, state);
        let _ = fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn secret_preference_keys_are_rejected() {
        let path = temp_state_path("secrets");
        let mut state = LocalAppState::default();
        state
            .preferences
            .insert("openai_api_key".to_string(), serde_json::json!("sk-nope"));
        let err = save_state_to(&path, &state).unwrap_err();
        assert!(err.contains("OS keychain"));
    }

    #[test]
    fn recent_workspaces_deduplicate_and_cap() {
        let mut state = LocalAppState::default();
        for idx in 0..25 {
            add_recent_workspace(&mut state, &format!("D:/ws/{idx}"));
        }
        assert_eq!(state.recent_workspaces.len(), MAX_RECENT_WORKSPACES);
        assert_eq!(state.recent_workspaces[0], "D:/ws/24");
        add_recent_workspace(&mut state, "D:/ws/20");
        assert_eq!(state.recent_workspaces[0], "D:/ws/20");
        assert_eq!(state.recent_workspaces.len(), MAX_RECENT_WORKSPACES);
    }
}
