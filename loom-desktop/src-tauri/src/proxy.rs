use crate::atlas::validate_workspace_root;
use crate::elevation::strip_windows_verbatim_prefix;
use crate::keychain;
use reqwest::redirect::Policy;
use reqwest::{Client, Method};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::collections::{HashMap, HashSet};
use std::fmt;
use std::net::{Ipv4Addr, Ipv6Addr};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::ipc::Channel;
use tauri::{State, WebviewWindow};
use tokio::sync::watch;

const MAX_API_PATH_BYTES: usize = 2048;
const MAX_TOKEN_BYTES: usize = 8192;
const MAX_LAST_EVENT_ID_BYTES: usize = 256;
const MAX_RESPONSE_BYTES: usize = 16 * 1024 * 1024;
const MAX_SSE_BUFFER_BYTES: usize = 4 * 1024 * 1024;
const MAX_SSE_SUBSCRIPTIONS: usize = 16;
const CONNECT_TIMEOUT_SECS: u64 = 10;
const REQUEST_TIMEOUT_SECS: u64 = 30;

const ALLOWED_AUDIT_ACTIONS: &[&str] = &[
    "desktop.terminal.elevated_requested",
    "desktop.terminal.elevated",
    "desktop.terminal.elevated_denied",
    "desktop.workspace.trusted",
    "desktop.file.saved",
];

const METADATA_HOSTS: &[&str] = &[
    "metadata",
    "metadata.google.internal",
    "metadata.azure.internal",
];

const DANGEROUS_ENCODED_TOKENS: &[&str] = &[
    "%2e", "%2f", "%5c", "%40", "%00", "%0a", "%0d", "%23",
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApiProxyResponse {
    pub status: u16,
    pub body: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct DesktopSseFrame {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub event: Option<String>,
    pub data: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct WorkspaceTrustStatus {
    pub path: String,
    pub trusted: bool,
    pub reason: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct DesktopSessionInfo {
    pub authenticated: bool,
    pub server_url: String,
}

#[derive(Clone)]
pub(crate) struct SessionCredentials {
    pub server_url: String,
    pub token: String,
}

impl fmt::Debug for SessionCredentials {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("SessionCredentials")
            .field("server_url", &self.server_url)
            .field("token", &"<redacted>")
            .finish()
    }
}

#[derive(Clone)]
pub struct SessionState {
    creds: Arc<Mutex<Option<SessionCredentials>>>,
    trusted_roots: Arc<Mutex<HashSet<PathBuf>>>,
    http_client: Client,
    sse_client: Client,
}

impl Default for SessionState {
    fn default() -> Self {
        let http_client = Client::builder()
            .redirect(Policy::none())
            .connect_timeout(Duration::from_secs(CONNECT_TIMEOUT_SECS))
            .timeout(Duration::from_secs(REQUEST_TIMEOUT_SECS))
            .build()
            .expect("failed to construct hardened HTTP client");
        let sse_client = Client::builder()
            .redirect(Policy::none())
            .connect_timeout(Duration::from_secs(CONNECT_TIMEOUT_SECS))
            .build()
            .expect("failed to construct hardened SSE client");
        Self {
            creds: Arc::new(Mutex::new(None)),
            trusted_roots: Arc::new(Mutex::new(HashSet::new())),
            http_client,
            sse_client,
        }
    }
}

impl SessionState {
    pub(crate) fn snapshot(&self) -> Option<SessionCredentials> {
        match self.creds.lock() {
            Ok(guard) => guard.clone(),
            Err(poisoned) => poisoned.into_inner().clone(),
        }
    }
}

#[derive(Default, Clone)]
pub struct SseState {
    subscriptions: Arc<Mutex<HashMap<String, watch::Sender<bool>>>>,
    counter: Arc<Mutex<u64>>,
}

impl SseState {
    pub fn close_all(&self) {
        let drained: Vec<watch::Sender<bool>> = match self.subscriptions.lock() {
            Ok(mut guard) => guard.drain().map(|(_, tx)| tx).collect(),
            Err(poisoned) => poisoned.into_inner().drain().map(|(_, tx)| tx).collect(),
        };
        for tx in drained {
            let _ = tx.send(true);
        }
    }
}

struct SubGuard {
    subscriptions: Arc<Mutex<HashMap<String, watch::Sender<bool>>>>,
    id: String,
}

impl Drop for SubGuard {
    fn drop(&mut self) {
        match self.subscriptions.lock() {
            Ok(mut guard) => {
                guard.remove(&self.id);
            }
            Err(poisoned) => {
                poisoned.into_inner().remove(&self.id);
            }
        }
    }
}

pub(crate) fn redact_secret(text: &str, secret: &str) -> String {
    if secret.is_empty() {
        return text.to_string();
    }
    text.replace(secret, "[REDACTED]")
}

fn truncate_chars(text: &str, max_chars: usize) -> String {
    text.chars().take(max_chars).collect()
}

fn is_forbidden_ipv4(ip: Ipv4Addr) -> bool {
    ip.is_link_local() || ip.is_unspecified()
}

fn ipv4_mapped(ip: Ipv6Addr) -> Option<Ipv4Addr> {
    let s = ip.segments();
    if s[0] == 0 && s[1] == 0 && s[2] == 0 && s[3] == 0 && s[4] == 0 && s[5] == 0xffff {
        Some(Ipv4Addr::new(
            (s[6] >> 8) as u8,
            (s[6] & 0xff) as u8,
            (s[7] >> 8) as u8,
            (s[7] & 0xff) as u8,
        ))
    } else {
        None
    }
}

fn is_forbidden_ipv6(ip: Ipv6Addr) -> bool {
    let seg0 = ip.segments()[0];
    let is_link_local = (seg0 & 0xffc0) == 0xfe80;
    if ip.is_unspecified() || is_link_local {
        return true;
    }
    if let Some(mapped) = ipv4_mapped(ip) {
        return is_forbidden_ipv4(mapped);
    }
    false
}

fn is_valid_hostname(host: &str) -> bool {
    if host.is_empty() || host.len() > 253 || host.contains("..") {
        return false;
    }
    if host.starts_with('.') || host.ends_with('.') || host.starts_with('-') || host.ends_with('-')
    {
        return false;
    }
    host.bytes()
        .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-')
}

fn parse_port(port_text: &str) -> Result<(), String> {
    let port: u16 = port_text
        .parse()
        .map_err(|_| "server URL port is invalid".to_string())?;
    if port == 0 {
        return Err("server URL port must be greater than zero".to_string());
    }
    Ok(())
}

fn validate_authority_host(scheme: &str, authority: &str) -> Result<(), String> {
    if authority.starts_with('[') {
        let close = authority
            .find(']')
            .ok_or_else(|| "server URL contains malformed IPv6 host".to_string())?;
        let host_str = &authority[1..close];
        let rest = &authority[close + 1..];
        if !rest.is_empty() {
            let port_str = rest
                .strip_prefix(':')
                .ok_or_else(|| "server URL contains unexpected authority suffix".to_string())?;
            parse_port(port_str)?;
        }
        let ip: Ipv6Addr = host_str
            .parse()
            .map_err(|_| "server URL IPv6 address is invalid".to_string())?;
        if is_forbidden_ipv6(ip) {
            return Err("server URL targets a forbidden link-local or unspecified host".to_string());
        }
        let is_loopback = ip.is_loopback()
            || ipv4_mapped(ip)
                .map(|v4| v4.is_loopback())
                .unwrap_or(false);
        if scheme == "http" && !is_loopback {
            return Err("plaintext http:// is permitted only for loopback hosts".to_string());
        }
        return Ok(());
    }

    let mut parts = authority.split(':');
    let host = parts.next().unwrap_or("");
    if let Some(port_str) = parts.next() {
        parse_port(port_str)?;
    }
    if parts.next().is_some() {
        return Err("server URL contains malformed host or port".to_string());
    }
    let lower_host = host.to_ascii_lowercase();
    if METADATA_HOSTS.iter().any(|m| *m == lower_host) {
        return Err("server URL targets a forbidden metadata host".to_string());
    }
    if let Ok(ip) = host.parse::<Ipv4Addr>() {
        if is_forbidden_ipv4(ip) {
            return Err("server URL targets a forbidden link-local or unspecified host".to_string());
        }
        if scheme == "http" && !ip.is_loopback() {
            return Err("plaintext http:// is permitted only for loopback hosts".to_string());
        }
        return Ok(());
    }
    if !is_valid_hostname(host) {
        return Err("server URL hostname is invalid".to_string());
    }
    if scheme == "http" && lower_host != "localhost" {
        return Err("plaintext http:// is permitted only for loopback hosts".to_string());
    }
    Ok(())
}

pub(crate) fn validate_server_url(raw: &str) -> Result<String, String> {
    if raw.is_empty() {
        return Err("server URL must not be empty".to_string());
    }
    if raw.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return Err("server URL must not contain whitespace or control characters".to_string());
    }
    if raw.contains('?') || raw.contains('#') || raw.contains('\\') || raw.contains('@') || raw.contains('%') {
        return Err("server URL contains forbidden characters".to_string());
    }
    let sep = raw
        .find("://")
        .ok_or_else(|| "server URL must include http:// or https:// scheme".to_string())?;
    let scheme = raw[..sep].to_ascii_lowercase();
    if scheme != "http" && scheme != "https" {
        return Err("server URL scheme must be http or https".to_string());
    }
    let rest = &raw[sep + 3..];
    let authority = rest.strip_suffix('/').unwrap_or(rest);
    if authority.is_empty() || authority.contains('/') {
        return Err("server URL must be an origin without a path prefix".to_string());
    }
    validate_authority_host(&scheme, authority)?;
    Ok(format!("{}://{}", scheme, authority.to_ascii_lowercase()))
}

pub(crate) fn validate_bearer_token(raw: &str) -> Result<String, String> {
    if raw.is_empty() || raw.len() > MAX_TOKEN_BYTES {
        return Err("bearer token length is invalid".to_string());
    }
    if raw.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return Err("bearer token contains invalid whitespace or control characters".to_string());
    }
    Ok(raw.to_string())
}

pub(crate) fn validate_last_event_id(raw: &str) -> Result<String, String> {
    if raw.len() > MAX_LAST_EVENT_ID_BYTES {
        return Err("Last-Event-ID exceeds maximum length".to_string());
    }
    if raw.chars().any(|c| c.is_control() || c == '\0') {
        return Err("Last-Event-ID contains invalid control characters".to_string());
    }
    Ok(raw.to_string())
}

pub(crate) fn validate_api_path(raw: &str) -> Result<String, String> {
    if raw.is_empty() || raw.len() > MAX_API_PATH_BYTES {
        return Err("API path length is invalid".to_string());
    }
    if raw.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return Err("API path contains invalid whitespace or control characters".to_string());
    }
    if raw.contains('\\') || raw.contains('@') || raw.contains('#') || raw.contains("..") {
        return Err("API path contains forbidden traversal or host-override token".to_string());
    }
    let lower_raw = raw.to_ascii_lowercase();
    if lower_raw.contains("://") || raw.starts_with("//") {
        return Err("API path must not override scheme or host".to_string());
    }
    let path_part = match raw.find('?') {
        Some(idx) => &raw[..idx],
        None => raw,
    };
    if path_part.contains("//") {
        return Err("API path must not contain duplicate slashes".to_string());
    }
    let lower_path = path_part.to_ascii_lowercase();
    if DANGEROUS_ENCODED_TOKENS
        .iter()
        .any(|tok| lower_path.contains(tok))
    {
        return Err("API path contains forbidden percent-encoded sequence".to_string());
    }
    let allowed = path_part.starts_with("/api/")
        || path_part == "/health"
        || path_part.starts_with("/health/");
    if !allowed {
        return Err("API path must start with /api/ or /health".to_string());
    }
    Ok(raw.to_string())
}

pub(crate) fn validate_http_method(raw: &str) -> Result<Method, String> {
    match raw.trim().to_ascii_uppercase().as_str() {
        "GET" => Ok(Method::GET),
        "POST" => Ok(Method::POST),
        "PUT" => Ok(Method::PUT),
        "PATCH" => Ok(Method::PATCH),
        "DELETE" => Ok(Method::DELETE),
        "HEAD" => Ok(Method::HEAD),
        _ => Err(format!("unsupported HTTP method: {raw}")),
    }
}

pub(crate) fn is_forbidden_workspace_root(canonical: &Path) -> bool {
    if canonical.parent().is_none() {
        return true;
    }
    let display = strip_windows_verbatim_prefix(canonical);
    let lower = display.to_ascii_lowercase().replace('\\', "/");
    let trimmed = lower.trim_end_matches('/');

    let unix_forbidden = [
        "/etc", "/usr", "/bin", "/sbin", "/var", "/proc", "/sys", "/dev", "/system", "/library",
    ];
    if unix_forbidden
        .iter()
        .any(|p| trimmed == *p || trimmed.starts_with(&format!("{p}/")))
    {
        return true;
    }

    if trimmed.len() >= 2 && trimmed.as_bytes()[1] == b':' {
        let win_suffix = &trimmed[2..];
        if win_suffix.is_empty() {
            return true;
        }
        let win_forbidden = ["/windows", "/program files", "/program files (x86)"];
        if win_forbidden
            .iter()
            .any(|p| win_suffix == *p || win_suffix.starts_with(&format!("{p}/")))
        {
            return true;
        }
    }
    false
}

#[derive(Default)]
pub(crate) struct SseParser {
    buffer: Vec<u8>,
    cur_id: Option<String>,
    cur_event: Option<String>,
    cur_data: Vec<String>,
    event_bytes: usize,
}

impl SseParser {
    pub(crate) fn push(&mut self, chunk: &[u8]) -> Result<Vec<DesktopSseFrame>, String> {
        if self.buffer.len().saturating_add(chunk.len()) > MAX_SSE_BUFFER_BYTES {
            return Err("SSE stream buffer exceeded maximum size".to_string());
        }
        self.buffer.extend_from_slice(chunk);

        let mut frames = Vec::new();
        while let Some(pos) = self.buffer.iter().position(|b| *b == b'\n') {
            let mut line_bytes: Vec<u8> = self.buffer.drain(..=pos).collect();
            line_bytes.pop();
            if line_bytes.ends_with(b"\r") {
                line_bytes.pop();
            }
            let line = String::from_utf8_lossy(&line_bytes).into_owned();
            if let Some(frame) = self.process_line(&line)? {
                frames.push(frame);
            }
        }
        Ok(frames)
    }

    fn process_line(&mut self, line: &str) -> Result<Option<DesktopSseFrame>, String> {
        if line.is_empty() {
            let frame = if !self.cur_data.is_empty() {
                Some(DesktopSseFrame {
                    id: self.cur_id.take(),
                    event: self.cur_event.take(),
                    data: self.cur_data.join("\n"),
                })
            } else {
                self.cur_id = None;
                self.cur_event = None;
                None
            };
            self.cur_data.clear();
            self.event_bytes = 0;
            return Ok(frame);
        }
        if line.starts_with(':') {
            return Ok(None);
        }
        let (field, raw_value) = match line.find(':') {
            Some(idx) => {
                let value = &line[idx + 1..];
                (&line[..idx], value.strip_prefix(' ').unwrap_or(value))
            }
            None => (line, ""),
        };
        match field {
            "id" => {
                if !raw_value.contains('\0') {
                    self.cur_id = Some(raw_value.to_string());
                }
            }
            "event" => {
                self.cur_event = Some(raw_value.to_string());
            }
            "data" => {
                self.event_bytes = self.event_bytes.saturating_add(raw_value.len() + 1);
                if self.event_bytes > MAX_SSE_BUFFER_BYTES {
                    return Err("SSE event payload exceeded maximum size".to_string());
                }
                self.cur_data.push(raw_value.to_string());
            }
            _ => {}
        }
        Ok(None)
    }
}

pub(crate) async fn audit_desktop_event(
    state: &SessionState,
    action: &str,
    path: &str,
    details: serde_json::Value,
) -> Result<(), String> {
    if !ALLOWED_AUDIT_ACTIONS.iter().any(|allowed| *allowed == action) {
        return Err(format!("unsupported desktop audit action: {action}"));
    }
    let creds = match state.snapshot() {
        Some(c) => c,
        None => return Ok(()),
    };
    let url = format!("{}/api/audit/desktop-event", creds.server_url);
    let payload = json!({
        "action": action,
        "path": truncate_chars(path, 500),
        "details": details,
    });
    let body_json = serde_json::to_string(&payload)
        .map_err(|e| format!("failed to serialize desktop audit event: {e}"))?;
    let resp = state
        .http_client
        .post(&url)
        .header("Authorization", format!("Bearer {}", creds.token))
        .header("Content-Type", "application/json")
        .body(body_json)
        .send()
        .await
        .map_err(|e| {
            format!(
                "desktop audit call failed (fail-closed): {}",
                redact_secret(&e.to_string(), &creds.token)
            )
        })?;
    if !resp.status().is_success() {
        return Err(format!(
            "desktop audit call rejected with HTTP {} (fail-closed)",
            resp.status().as_u16()
        ));
    }
    Ok(())
}

pub(crate) fn extract_access_token(body: &str) -> Option<String> {
    let parsed: serde_json::Value = serde_json::from_str(body).ok()?;
    let direct = parsed.get("access_token").and_then(|v| v.as_str());
    let wrapped = parsed
        .get("data")
        .and_then(|d| d.get("access_token"))
        .and_then(|v| v.as_str());
    direct
        .or(wrapped)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
}

async fn verify_token_against_server(
    client: &Client,
    clean_url: &str,
    clean_token: &str,
) -> Result<u16, String> {
    let probe_url = format!("{clean_url}/api/projects");
    let resp = client
        .get(&probe_url)
        .header("Authorization", format!("Bearer {clean_token}"))
        .send()
        .await
        .map_err(|e| redact_secret(&e.to_string(), clean_token))?;
    Ok(resp.status().as_u16())
}

#[tauri::command(rename_all = "snake_case")]
pub async fn session_login(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    server_url: String,
    secret: String,
) -> Result<DesktopSessionInfo, String> {
    crate::require_main_window(&window)?;
    let clean_url = validate_server_url(&server_url)?;
    let trimmed = secret.trim();
    if trimmed.is_empty() || trimmed.len() > MAX_TOKEN_BYTES {
        return Err("credentials must not be empty".to_string());
    }
    if trimmed.chars().any(|c| c.is_control()) {
        return Err("credentials contain invalid control characters".to_string());
    }

    let session = state.inner().clone();
    let login_url = format!("{clean_url}/api/auth/login");
    let mut resolved_token: Option<String> = None;

    if let Ok(resp) = session
        .http_client
        .post(&login_url)
        .header("Content-Type", "application/json")
        .body(json!({ "password": trimmed }).to_string())
        .send()
        .await
    {
        let status = resp.status().as_u16();
        let body = resp.text().await.unwrap_or_default();
        if (200..300).contains(&status) {
            resolved_token = extract_access_token(&body);
        }
    }

    if resolved_token.is_none() {
        let candidate = validate_bearer_token(trimmed)
            .map_err(|_| "authentication failed: invalid password or token".to_string())?;
        let status = verify_token_against_server(&session.http_client, &clean_url, &candidate).await?;
        if (200..300).contains(&status) {
            resolved_token = Some(candidate);
        } else {
            return Err(format!("authentication refused by server (HTTP {status})"));
        }
    }

    let token = resolved_token.ok_or_else(|| "login succeeded without access_token".to_string())?;
    let clean_token = validate_bearer_token(&token)?;
    keychain::store_session_credentials(&clean_url, &clean_token)?;
    {
        let mut guard = match state.creds.lock() {
            Ok(g) => g,
            Err(p) => p.into_inner(),
        };
        *guard = Some(SessionCredentials {
            server_url: clean_url.clone(),
            token: clean_token,
        });
    }
    Ok(DesktopSessionInfo {
        authenticated: true,
        server_url: clean_url,
    })
}

#[tauri::command(rename_all = "snake_case")]
pub async fn session_restore(
    window: WebviewWindow,
    state: State<'_, SessionState>,
) -> Result<DesktopSessionInfo, String> {
    crate::require_main_window(&window)?;
    let default_url = "http://127.0.0.1:7060".to_string();
    let stored = match state.snapshot() {
        Some(c) => Some((c.server_url, c.token)),
        None => keychain::load_session_credentials().ok().flatten(),
    };
    let Some((raw_url, raw_token)) = stored else {
        return Ok(DesktopSessionInfo {
            authenticated: false,
            server_url: default_url,
        });
    };
    let Ok(clean_url) = validate_server_url(&raw_url) else {
        let _ = keychain::clear_session_credentials();
        return Ok(DesktopSessionInfo {
            authenticated: false,
            server_url: default_url,
        });
    };
    let Ok(clean_token) = validate_bearer_token(&raw_token) else {
        let _ = keychain::clear_session_credentials();
        return Ok(DesktopSessionInfo {
            authenticated: false,
            server_url: clean_url,
        });
    };

    match verify_token_against_server(&state.http_client, &clean_url, &clean_token).await {
        Ok(status) if (200..300).contains(&status) => {
            let mut guard = match state.creds.lock() {
                Ok(g) => g,
                Err(p) => p.into_inner(),
            };
            *guard = Some(SessionCredentials {
                server_url: clean_url.clone(),
                token: clean_token,
            });
            Ok(DesktopSessionInfo {
                authenticated: true,
                server_url: clean_url,
            })
        }
        Ok(401) | Ok(403) => {
            {
                let mut guard = match state.creds.lock() {
                    Ok(g) => g,
                    Err(p) => p.into_inner(),
                };
                *guard = None;
            }
            let _ = keychain::clear_session_credentials();
            Ok(DesktopSessionInfo {
                authenticated: false,
                server_url: clean_url,
            })
        }
        _ => Ok(DesktopSessionInfo {
            authenticated: false,
            server_url: clean_url,
        }),
    }
}

#[tauri::command(rename_all = "snake_case")]
pub fn session_set(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    server_url: String,
    token: String,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    let clean_url = validate_server_url(&server_url)?;
    let clean_token = validate_bearer_token(&token)?;
    keychain::store_session_credentials(&clean_url, &clean_token)?;
    let mut guard = match state.creds.lock() {
        Ok(g) => g,
        Err(p) => p.into_inner(),
    };
    *guard = Some(SessionCredentials {
        server_url: clean_url,
        token: clean_token,
    });
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub fn session_clear(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    sse_state: State<'_, SseState>,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    {
        let mut guard = match state.creds.lock() {
            Ok(g) => g,
            Err(p) => p.into_inner(),
        };
        *guard = None;
    }
    sse_state.close_all();
    keychain::clear_session_credentials()
}

#[tauri::command(rename_all = "snake_case")]
pub async fn api_fetch(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    method: String,
    path: String,
    body: Option<String>,
) -> Result<ApiProxyResponse, String> {
    crate::require_main_window(&window)?;
    let session = state.inner().clone();
    let creds = session
        .snapshot()
        .ok_or_else(|| "no active desktop session".to_string())?;
    let http_method = validate_http_method(&method)?;
    let clean_path = validate_api_path(&path)?;
    let url = format!("{}{}", creds.server_url, clean_path);

    let mut req = session
        .http_client
        .request(http_method, &url)
        .header("Authorization", format!("Bearer {}", creds.token));
    if let Some(payload) = body.filter(|b| !b.is_empty()) {
        req = req
            .header("Content-Type", "application/json")
            .body(payload);
    }

    let mut resp = req
        .send()
        .await
        .map_err(|e| redact_secret(&e.to_string(), &creds.token))?;
    let status = resp.status().as_u16();
    let mut buf = Vec::new();
    while let Some(chunk) = resp
        .chunk()
        .await
        .map_err(|e| redact_secret(&e.to_string(), &creds.token))?
    {
        if buf.len().saturating_add(chunk.len()) > MAX_RESPONSE_BYTES {
            return Err("API proxy response exceeded maximum allowed size".to_string());
        }
        buf.extend_from_slice(chunk.as_ref());
    }
    Ok(ApiProxyResponse {
        status,
        body: String::from_utf8_lossy(&buf).into_owned(),
    })
}

#[tauri::command(rename_all = "snake_case")]
pub async fn api_sse_subscribe(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    sse_state: State<'_, SseState>,
    path: String,
    last_event_id: Option<String>,
    on_event: Channel<DesktopSseFrame>,
) -> Result<String, String> {
    crate::require_main_window(&window)?;
    let session = state.inner().clone();
    let sse = sse_state.inner().clone();
    let creds = session
        .snapshot()
        .ok_or_else(|| "no active desktop session".to_string())?;
    let clean_path = validate_api_path(&path)?;
    let clean_last_id = match last_event_id {
        Some(id) if !id.is_empty() => Some(validate_last_event_id(&id)?),
        _ => None,
    };

    {
        let subs = sse.subscriptions.lock().map_err(|e| e.to_string())?;
        if subs.len() >= MAX_SSE_SUBSCRIPTIONS {
            return Err("maximum concurrent SSE subscriptions reached".to_string());
        }
    }

    let url = format!("{}{}", creds.server_url, clean_path);
    let mut req = session
        .sse_client
        .get(&url)
        .header("Accept", "text/event-stream")
        .header("Cache-Control", "no-cache")
        .header("Authorization", format!("Bearer {}", creds.token));
    if let Some(id) = clean_last_id {
        req = req.header("Last-Event-ID", id);
    }

    let mut resp = req
        .send()
        .await
        .map_err(|e| redact_secret(&e.to_string(), &creds.token))?;
    if !resp.status().is_success() {
        return Err(format!(
            "SSE subscription rejected with HTTP {}",
            resp.status().as_u16()
        ));
    }

    let sub_id = {
        let mut num = sse.counter.lock().map_err(|e| e.to_string())?;
        *num += 1;
        format!("sse-{}", *num)
    };
    let (cancel_tx, mut cancel_rx) = watch::channel(false);
    {
        let mut subs = sse.subscriptions.lock().map_err(|e| e.to_string())?;
        if subs.len() >= MAX_SSE_SUBSCRIPTIONS {
            return Err("maximum concurrent SSE subscriptions reached".to_string());
        }
        subs.insert(sub_id.clone(), cancel_tx);
    }

    let guard_id = sub_id.clone();
    let guard_map = Arc::clone(&sse.subscriptions);
    tokio::spawn(async move {
        let _guard = SubGuard {
            subscriptions: guard_map,
            id: guard_id,
        };
        let mut parser = SseParser::default();
        loop {
            tokio::select! {
                _ = cancel_rx.changed() => {
                    break;
                }
                chunk_res = resp.chunk() => {
                    match chunk_res {
                        Ok(Some(bytes)) => {
                            let frames = match parser.push(bytes.as_ref()) {
                                Ok(f) => f,
                                Err(_) => break,
                            };
                            for frame in frames {
                                if on_event.send(frame).is_err() {
                                    return;
                                }
                            }
                        }
                        Ok(None) | Err(_) => break,
                    }
                }
            }
        }
    });

    Ok(sub_id)
}

#[tauri::command(rename_all = "snake_case")]
pub fn api_sse_close(
    window: WebviewWindow,
    sse_state: State<'_, SseState>,
    subscription_id: String,
) -> Result<(), String> {
    crate::require_main_window(&window)?;
    let removed = match sse_state.subscriptions.lock() {
        Ok(mut guard) => guard.remove(&subscription_id),
        Err(poisoned) => poisoned.into_inner().remove(&subscription_id),
    };
    if let Some(tx) = removed {
        let _ = tx.send(true);
    }
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub async fn workspace_trust(
    window: WebviewWindow,
    state: State<'_, SessionState>,
    path: String,
) -> Result<WorkspaceTrustStatus, String> {
    crate::require_main_window(&window)?;
    let session = state.inner().clone();
    let canonical = validate_workspace_root(&path)?;
    let display = strip_windows_verbatim_prefix(&canonical);

    if is_forbidden_workspace_root(&canonical) {
        return Ok(WorkspaceTrustStatus {
            path: display,
            trusted: false,
            reason: "system or filesystem root cannot be trusted as a workspace".to_string(),
        });
    }

    audit_desktop_event(
        &session,
        "desktop.workspace.trusted",
        &display,
        json!({ "path": &display }),
    )
    .await?;

    let mut guard = match session.trusted_roots.lock() {
        Ok(g) => g,
        Err(p) => p.into_inner(),
    };
    guard.insert(canonical);

    Ok(WorkspaceTrustStatus {
        path: display,
        trusted: true,
        reason: "verified_operator_workspace".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn server_url_enforces_https_remote_and_blocks_metadata_and_userinfo() {
        assert_eq!(
            validate_server_url("https://aide.example.com:8443/").unwrap(),
            "https://aide.example.com:8443"
        );
        for bad in [
            "http://aide.example.com:7060",
            "http://10.0.0.5:7060",
            "https://169.254.169.254",
            "http://169.254.169.254",
            "https://[::ffff:169.254.169.254]",
            "https://0.0.0.0:7060",
            "https://metadata.google.internal",
            "https://trusted.example@evil.example",
            "https://aide.example.com/api",
            "https://aide.example.com?redirect=http://evil",
            "https://aide.example.com#frag",
            "ftp://127.0.0.1:21",
            "https://127.0.0.1:0",
            "https://127.0.0.1\r\nX-Injected: 1",
        ] {
            assert!(
                validate_server_url(bad).is_err(),
                "expected server_url '{bad}' to be rejected"
            );
        }
    }

    #[test]
    fn server_url_allows_loopback_http_and_ipv6() {
        assert_eq!(
            validate_server_url("http://127.0.0.1:7060").unwrap(),
            "http://127.0.0.1:7060"
        );
        assert_eq!(
            validate_server_url("http://localhost:7060/").unwrap(),
            "http://localhost:7060"
        );
        assert_eq!(
            validate_server_url("http://[::1]:7060").unwrap(),
            "http://[::1]:7060"
        );
    }

    #[test]
    fn api_path_blocks_ssrf_host_override_traversal_and_encoded_bypasses() {
        for bad in [
            "",
            "/metrics",
            "/healthz",
            "/api2/projects",
            "http://evil.com/api/projects",
            "https://169.254.169.254/latest/meta-data",
            "//evil.com/api/projects",
            "/api//evil.com",
            "/api/projects/../../etc/passwd",
            "/api/projects/%2e%2e/secret",
            "/api/projects/%2Fsecret",
            "/api/projects\\evil",
            "/api/projects@evil.com",
            "/api/projects?next=http://evil.com",
            "/api/projects?a=b@evil.com",
            "/api/projects#frag",
            "/api/projects\r\nX-Evil: 1",
        ] {
            assert!(
                validate_api_path(bad).is_err(),
                "expected api path '{bad}' to be rejected"
            );
        }
    }

    #[test]
    fn api_path_allows_valid_api_and_health_routes() {
        assert_eq!(
            validate_api_path("/api/projects").unwrap(),
            "/api/projects"
        );
        assert_eq!(
            validate_api_path("/api/v1/events?project_id=p1").unwrap(),
            "/api/v1/events?project_id=p1"
        );
        assert_eq!(validate_api_path("/health").unwrap(), "/health");
        assert_eq!(validate_api_path("/health/ready").unwrap(), "/health/ready");
    }

    #[test]
    fn http_method_enforces_allowlist() {
        assert_eq!(validate_http_method("get").unwrap(), Method::GET);
        assert_eq!(validate_http_method("POST").unwrap(), Method::POST);
        assert_eq!(validate_http_method("delete").unwrap(), Method::DELETE);
        assert!(validate_http_method("TRACE").is_err());
        assert!(validate_http_method("CONNECT").is_err());
    }

    #[test]
    fn bearer_token_and_last_event_id_reject_crlf_and_nul() {
        assert!(validate_bearer_token("valid.jwt.token").is_ok());
        assert!(validate_bearer_token("").is_err());
        assert!(validate_bearer_token("tok\r\nX-Evil: 1").is_err());
        assert!(validate_bearer_token("tok with space").is_err());
        assert!(validate_last_event_id("evt-123").is_ok());
        assert!(validate_last_event_id("evt\n123").is_err());
        assert!(validate_last_event_id("evt\0123").is_err());
    }

    #[test]
    fn sse_parser_handles_chunk_boundaries_heartbeats_and_multiline_data() {
        let mut parser = SseParser::default();
        assert!(parser.push(b": heartbeat\n\n").unwrap().is_empty());
        assert!(parser.push(b"id: 7\nevent: mission\nda").unwrap().is_empty());
        let frames = parser
            .push(b"ta: line1\ndata: line2\r\n\r\n")
            .unwrap();
        assert_eq!(
            frames,
            vec![DesktopSseFrame {
                id: Some("7".to_string()),
                event: Some("mission".to_string()),
                data: "line1\nline2".to_string(),
            }]
        );
    }

    #[test]
    fn sse_parser_ignores_nul_id_and_rejects_oversized_buffer() {
        let mut parser = SseParser::default();
        let frames = parser.push(b"id: bad\0id\ndata: ok\n\n").unwrap();
        assert_eq!(frames.len(), 1);
        assert_eq!(frames[0].id, None);
        assert_eq!(frames[0].data, "ok");

        let mut big_parser = SseParser::default();
        let huge = vec![b'a'; MAX_SSE_BUFFER_BYTES + 1];
        assert!(big_parser.push(&huge).is_err());
    }

    #[test]
    fn redact_secret_and_credentials_debug_hide_tokens() {
        let creds = SessionCredentials {
            server_url: "http://127.0.0.1:7060".to_string(),
            token: "super-secret-jwt".to_string(),
        };
        let dbg = format!("{creds:?}");
        assert!(!dbg.contains("super-secret-jwt"));
        assert!(dbg.contains("<redacted>"));
        assert_eq!(
            redact_secret("failed with super-secret-jwt here", "super-secret-jwt"),
            "failed with [REDACTED] here"
        );
    }

    #[test]
    fn forbidden_workspace_root_blocks_system_and_fs_roots() {
        assert!(is_forbidden_workspace_root(Path::new("/")));
        assert!(is_forbidden_workspace_root(Path::new("/etc")));
        assert!(is_forbidden_workspace_root(Path::new("/usr/bin")));
        assert!(is_forbidden_workspace_root(Path::new(r"C:\")));
        assert!(is_forbidden_workspace_root(Path::new(r"C:\Windows\System32")));
        assert!(!is_forbidden_workspace_root(Path::new("/home/dev/project")));
        assert!(!is_forbidden_workspace_root(Path::new(r"D:\Studies\Project\Git\loom")));
    }

    #[test]
    fn extract_access_token_supports_direct_and_enveloped_login() {
        assert_eq!(
            extract_access_token(r#"{"access_token":"tok-direct"}"#).as_deref(),
            Some("tok-direct")
        );
        assert_eq!(
            extract_access_token(r#"{"ok":true,"data":{"access_token":"tok-env"}}"#).as_deref(),
            Some("tok-env")
        );
        assert_eq!(extract_access_token(r#"{"access_token":"   "}"#), None);
        assert_eq!(extract_access_token("not-json"), None);
    }
}
