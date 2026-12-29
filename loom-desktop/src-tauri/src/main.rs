#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod atlas;
mod cli_detect;
mod elevation;
mod git_local;
mod keychain;
mod local_store;
mod proxy;
mod pty;
mod search_local;
mod workspace_fs;

use proxy::{SessionState, SseState};
use pty::PtyState;
use serde::Serialize;
use tauri::{Manager, RunEvent, WebviewWindow, WindowEvent};

pub(crate) fn require_main_window(window: &WebviewWindow) -> Result<(), String> {
    if window.label() != "main" {
        return Err("IPC command is forbidden outside the main operator window".to_string());
    }
    Ok(())
}

#[derive(Debug, Clone, Serialize)]
pub struct DesktopInfo {
    pub product: &'static str,
    pub runtime: &'static str,
    pub os: &'static str,
    pub arch: &'static str,
    pub admin_elevation_supported: bool,
}

#[tauri::command(rename_all = "snake_case")]
fn desktop_info(window: WebviewWindow) -> Result<DesktopInfo, String> {
    require_main_window(&window)?;
    Ok(DesktopInfo {
        product: "Loom",
        runtime: "tauri-v2",
        os: std::env::consts::OS,
        arch: std::env::consts::ARCH,
        admin_elevation_supported: true,
    })
}

fn main() {
    let app = tauri::Builder::default()
        .manage(PtyState::default())
        .manage(SessionState::default())
        .manage(SseState::default())
        .on_window_event(|window, event| {
            if let WindowEvent::Destroyed = event {
                if window.label() == "main" {
                    window.state::<PtyState>().close_all();
                    window.state::<SseState>().close_all();
                }
            }
        })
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
            proxy::session_login,
            proxy::session_restore,
            proxy::session_set,
            proxy::session_clear,
            proxy::api_fetch,
            proxy::api_sse_subscribe,
            proxy::api_sse_close,
            proxy::workspace_trust,
            atlas::atlas_scan_workspace,
            local_store::local_state_load,
            local_store::local_state_save,
            local_store::local_workspace_add_recent,
            cli_detect::detect_local_clis,
            cli_detect::probe_local_ollama,
            git_local::workspace_git_status,
            git_local::workspace_git_diff,
            search_local::workspace_search_text,
            workspace_fs::workspace_pick_folder,
            workspace_fs::workspace_list_dir,
            workspace_fs::workspace_read_file,
            workspace_fs::workspace_write_file,
            workspace_fs::workspace_create_entry,
            workspace_fs::workspace_rename_entry,
            workspace_fs::workspace_delete_entry,
        ])
        .build(tauri::generate_context!())
        .expect("error while building Loom Desktop IDE");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            app_handle.state::<PtyState>().close_all();
            app_handle.state::<SseState>().close_all();
        }
    });
}