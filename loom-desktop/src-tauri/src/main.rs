#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod elevation;
mod keychain;
mod pty;

use pty::PtyState;

#[tauri::command]
fn desktop_info() -> serde_json::Value {
    serde_json::json!({
        "runtime": "tauri-v2",
        "os": std::env::consts::OS,
        "arch": std::env::consts::ARCH,
        "admin_elevation_supported": true
    })
}

fn main() {
    tauri::Builder::default()
        .manage(PtyState::default())
        .invoke_handler(tauri::generate_handler![
            desktop_info,
            pty::pty_spawn,
            pty::pty_write,
            pty::pty_resize,
            pty::pty_close,
            elevation::launch_admin_terminal,
            keychain::keychain_set,
            keychain::keychain_get,
            keychain::keychain_delete,
        ])
        .run(tauri::generate_context!())
        .expect("error while running Loom Desktop IDE");
}
