use keyring::Entry;
use tauri::WebviewWindow;

pub(crate) const SERVICE_NAME: &str = "dev.aide.desktop";
pub(crate) const LEGACY_SERVICE_NAME: &str = "dev.loom.desktop";
const SESSION_SERVICE_NAME: &str = "dev.aide.desktop.session";
const INTERNAL_TOKEN_KEY: &str = "operator_session_token";
const INTERNAL_SERVER_URL_KEY: &str = "operator_server_url";
const MAX_KEY_LEN: usize = 256;

const RESERVED_KEYS: &[&str] = &[
    "session_token",
    "operator_token",
    "bearer_token",
    "operator_session_token",
    "operator_server_url",
    "server_url",
];

pub(crate) fn validate_public_key(key: &str) -> Result<String, String> {
    let trimmed = key.trim();
    if trimmed.is_empty() {
        return Err("keychain key must not be empty".to_string());
    }
    if trimmed.len() > MAX_KEY_LEN {
        return Err("keychain key exceeds maximum length".to_string());
    }
    if trimmed.chars().any(|c| c.is_control() || c == '\0') {
        return Err("keychain key contains invalid control characters".to_string());
    }
    let lower = trimmed.to_ascii_lowercase();
    if lower.starts_with("__aide_")
        || lower.starts_with("__internal_")
        || RESERVED_KEYS.iter().any(|reserved| *reserved == lower)
    {
        return Err("keychain key is reserved for internal session custody".to_string());
    }
    Ok(trimmed.to_string())
}

fn validate_value(value: &str) -> Result<(), String> {
    if value.contains('\0') {
        return Err("keychain value contains NUL byte".to_string());
    }
    Ok(())
}

fn get_entry(service: &str, key: &str) -> Result<Option<String>, String> {
    let entry = Entry::new(service, key).map_err(|e| e.to_string())?;
    match entry.get_password() {
        Ok(val) => Ok(Some(val)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(err) => Err(err.to_string()),
    }
}

fn set_entry(service: &str, key: &str, value: &str) -> Result<(), String> {
    let entry = Entry::new(service, key).map_err(|e| e.to_string())?;
    entry.set_password(value).map_err(|e| e.to_string())
}

fn delete_entry(service: &str, key: &str) -> Result<(), String> {
    let entry = Entry::new(service, key).map_err(|e| e.to_string())?;
    match entry.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(err) => Err(err.to_string()),
    }
}

pub(crate) fn get_with_migration<FG, FS, FD>(
    key: &str,
    mut read_fn: FG,
    mut write_fn: FS,
    mut delete_fn: FD,
) -> Result<Option<String>, String>
where
    FG: FnMut(&str, &str) -> Result<Option<String>, String>,
    FS: FnMut(&str, &str, &str) -> Result<(), String>,
    FD: FnMut(&str, &str) -> Result<(), String>,
{
    if let Some(current) = read_fn(SERVICE_NAME, key)? {
        return Ok(Some(current));
    }
    if let Some(legacy) = read_fn(LEGACY_SERVICE_NAME, key)? {
        write_fn(SERVICE_NAME, key, &legacy)?;
        let _ = delete_fn(LEGACY_SERVICE_NAME, key);
        return Ok(Some(legacy));
    }
    Ok(None)
}

pub(crate) fn store_session_credentials(server_url: &str, token: &str) -> Result<(), String> {
    set_entry(SESSION_SERVICE_NAME, INTERNAL_SERVER_URL_KEY, server_url)?;
    set_entry(SESSION_SERVICE_NAME, INTERNAL_TOKEN_KEY, token)?;
    Ok(())
}

pub(crate) fn load_session_credentials() -> Result<Option<(String, String)>, String> {
    let url = get_entry(SESSION_SERVICE_NAME, INTERNAL_SERVER_URL_KEY)?;
    let token = get_entry(SESSION_SERVICE_NAME, INTERNAL_TOKEN_KEY)?;
    match (url, token) {
        (Some(u), Some(t)) if !u.trim().is_empty() && !t.trim().is_empty() => Ok(Some((u, t))),
        _ => Ok(None),
    }
}

pub(crate) fn clear_session_credentials() -> Result<(), String> {
    let r1 = delete_entry(SESSION_SERVICE_NAME, INTERNAL_SERVER_URL_KEY);
    let r2 = delete_entry(SESSION_SERVICE_NAME, INTERNAL_TOKEN_KEY);
    let _ = delete_entry(LEGACY_SERVICE_NAME, "server_url");
    let _ = delete_entry(LEGACY_SERVICE_NAME, "session_token");
    let _ = delete_entry(SERVICE_NAME, "server_url");
    let _ = delete_entry(SERVICE_NAME, "session_token");
    r1.and(r2)
}

#[tauri::command(rename_all = "snake_case")]
pub fn keychain_set(window: WebviewWindow, key: String, value: String) -> Result<(), String> {
    crate::require_main_window(&window)?;
    let clean_key = validate_public_key(&key)?;
    validate_value(&value)?;
    set_entry(SERVICE_NAME, &clean_key, &value)
}

#[tauri::command(rename_all = "snake_case")]
pub fn keychain_get(window: WebviewWindow, key: String) -> Result<Option<String>, String> {
    crate::require_main_window(&window)?;
    let clean_key = validate_public_key(&key)?;
    get_with_migration(&clean_key, get_entry, set_entry, delete_entry)
}

#[tauri::command(rename_all = "snake_case")]
pub fn keychain_delete(window: WebviewWindow, key: String) -> Result<(), String> {
    crate::require_main_window(&window)?;
    let clean_key = validate_public_key(&key)?;
    let primary = delete_entry(SERVICE_NAME, &clean_key);
    let legacy = delete_entry(LEGACY_SERVICE_NAME, &clean_key);
    primary.and(legacy)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::collections::HashMap;

    #[test]
    fn public_key_blocks_reserved_session_names() {
        for bad in [
            "session_token",
            "SESSION_TOKEN",
            "operator_token",
            "bearer_token",
            "server_url",
            "operator_session_token",
            "__aide_secret",
            "__internal_key",
            "",
            "   ",
            "bad\nkey",
            "bad\0key",
        ] {
            assert!(
                validate_public_key(bad).is_err(),
                "expected key '{bad}' to be rejected"
            );
        }
        assert_eq!(
            validate_public_key("editor_theme").unwrap(),
            "editor_theme"
        );
    }

    #[test]
    fn public_key_rejects_oversized_names() {
        let long_key = "a".repeat(MAX_KEY_LEN + 1);
        assert!(validate_public_key(&long_key).is_err());
    }

    #[test]
    fn legacy_service_entry_migrates_to_aide_namespace() {
        let store: RefCell<HashMap<(String, String), String>> = RefCell::new(HashMap::new());
        store.borrow_mut().insert(
            (LEGACY_SERVICE_NAME.to_string(), "ui_pref".to_string()),
            "dark".to_string(),
        );

        let val = get_with_migration(
            "ui_pref",
            |svc, k| {
                Ok(store
                    .borrow()
                    .get(&(svc.to_string(), k.to_string()))
                    .cloned())
            },
            |svc, k, v| {
                store
                    .borrow_mut()
                    .insert((svc.to_string(), k.to_string()), v.to_string());
                Ok(())
            },
            |svc, k| {
                store
                    .borrow_mut()
                    .remove(&(svc.to_string(), k.to_string()));
                Ok(())
            },
        )
        .unwrap();

        assert_eq!(val.as_deref(), Some("dark"));
        assert_eq!(
            store
                .borrow()
                .get(&(SERVICE_NAME.to_string(), "ui_pref".to_string())),
            Some(&"dark".to_string())
        );
        assert!(!store
            .borrow()
            .contains_key(&(LEGACY_SERVICE_NAME.to_string(), "ui_pref".to_string())));
    }

    #[test]
    fn primary_service_entry_takes_precedence_over_legacy() {
        let mut store: HashMap<(String, String), String> = HashMap::new();
        store.insert(
            (SERVICE_NAME.to_string(), "ui_pref".to_string()),
            "new-val".to_string(),
        );
        store.insert(
            (LEGACY_SERVICE_NAME.to_string(), "ui_pref".to_string()),
            "old-val".to_string(),
        );

        let val = get_with_migration(
            "ui_pref",
            |svc, k| Ok(store.get(&(svc.to_string(), k.to_string())).cloned()),
            |_, _, _| panic!("must not overwrite primary entry"),
            |_, _| panic!("must not delete when primary entry matched"),
        )
        .unwrap();

        assert_eq!(val.as_deref(), Some("new-val"));
    }
}
