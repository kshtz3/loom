use crate::atlas::normalize_relative_path;
use crate::workspace_fs::validate_safe_workspace_root;
use serde::{Deserialize, Serialize};
use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Component, Path, PathBuf};
use tauri::WebviewWindow;

const IGNORED_DIRS: &[&str] = &[
    ".git",
    "node_modules",
    "target",
    "dist",
    "__pycache__",
    ".venv",
];
const MAX_FILE_BYTES: u64 = 512 * 1024;
const DEFAULT_MAX_RESULTS: usize = 100;
const HARD_MAX_RESULTS: usize = 250;
const MAX_PREVIEW_CHARS: usize = 200;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SearchHit {
    pub path: String,
    pub line: usize,
    pub col: usize,
    pub preview: String,
}

fn validate_search_root(root: &str) -> Result<PathBuf, String> {
    let trimmed = root.trim();
    if trimmed.is_empty() {
        return Err("workspace root must not be empty".to_string());
    }
    if trimmed.chars().any(|c| c == '\0' || c.is_control()) {
        return Err("workspace root contains invalid control characters".to_string());
    }
    if Path::new(trimmed)
        .components()
        .any(|c| matches!(c, Component::ParentDir))
    {
        return Err("workspace root must not contain parent traversal segments".to_string());
    }
    validate_safe_workspace_root(trimmed)
}

fn is_ignored_dir(name: &OsStr) -> bool {
    IGNORED_DIRS.iter().any(|ignored| name == OsStr::new(ignored))
}

fn clamp_max_results(max_results: Option<usize>) -> usize {
    max_results
        .unwrap_or(DEFAULT_MAX_RESULTS)
        .clamp(1, HARD_MAX_RESULTS)
}

fn truncate_preview(line: &str) -> String {
    let trimmed = line.trim();
    if trimmed.chars().count() <= MAX_PREVIEW_CHARS {
        return trimmed.to_string();
    }
    trimmed.chars().take(MAX_PREVIEW_CHARS).collect()
}

fn find_match_col(line: &str, needle: &str, case_sensitive: bool) -> Option<usize> {
    if case_sensitive {
        return line
            .find(needle)
            .map(|byte_idx| line[..byte_idx].chars().count() + 1);
    }
    if line.is_ascii() && needle.is_ascii() {
        let hay_bytes = line.as_bytes();
        let needle_bytes = needle.as_bytes();
        return hay_bytes
            .windows(needle_bytes.len())
            .position(|window| window.eq_ignore_ascii_case(needle_bytes))
            .map(|idx| idx + 1);
    }
    let lowered = line.to_lowercase();
    lowered
        .find(needle)
        .map(|byte_idx| lowered[..byte_idx].chars().count() + 1)
}

fn read_searchable_text(path: &Path) -> Option<String> {
    let metadata = fs::metadata(path).ok()?;
    if !metadata.is_file() || metadata.len() > MAX_FILE_BYTES {
        return None;
    }
    let file = File::open(path).ok()?;
    let mut bytes = Vec::with_capacity(metadata.len() as usize);
    file.take(MAX_FILE_BYTES + 1).read_to_end(&mut bytes).ok()?;
    if bytes.len() as u64 > MAX_FILE_BYTES || bytes.contains(&0u8) {
        return None;
    }
    String::from_utf8(bytes).ok()
}

fn search_file(
    canonical_root: &Path,
    path: &Path,
    needle: &str,
    case_sensitive: bool,
    limit: usize,
    hits: &mut Vec<SearchHit>,
) {
    if hits.len() >= limit {
        return;
    }
    let Some(content) = read_searchable_text(path) else {
        return;
    };
    let Ok(rel_path) = normalize_relative_path(canonical_root, path) else {
        return;
    };
    for (idx, line) in content.lines().enumerate() {
        if hits.len() >= limit {
            break;
        }
        if let Some(col) = find_match_col(line, needle, case_sensitive) {
            hits.push(SearchHit {
                path: rel_path.clone(),
                line: idx + 1,
                col,
                preview: truncate_preview(line),
            });
        }
    }
}

fn walk_and_search(
    canonical_root: &Path,
    dir: &Path,
    needle: &str,
    case_sensitive: bool,
    limit: usize,
    hits: &mut Vec<SearchHit>,
) {
    if hits.len() >= limit {
        return;
    }
    let Ok(read_dir) = fs::read_dir(dir) else {
        return;
    };
    let mut entries: Vec<_> = read_dir.filter_map(Result::ok).collect();
    entries.sort_by_key(|entry| entry.file_name());

    for entry in entries {
        if hits.len() >= limit {
            break;
        }
        let Ok(file_type) = entry.file_type() else {
            continue;
        };
        if file_type.is_symlink() {
            continue;
        }
        let path = entry.path();
        if file_type.is_dir() {
            if !is_ignored_dir(&entry.file_name()) {
                walk_and_search(canonical_root, &path, needle, case_sensitive, limit, hits);
            }
        } else if file_type.is_file() {
            search_file(canonical_root, &path, needle, case_sensitive, limit, hits);
        }
    }
}

pub(crate) fn search_workspace_text_impl(
    root: &str,
    query: &str,
    max_results: Option<usize>,
    case_sensitive: Option<bool>,
) -> Result<Vec<SearchHit>, String> {
    let canonical_root = validate_search_root(root)?;
    if query.trim().is_empty() {
        return Ok(Vec::new());
    }
    let is_case_sensitive = case_sensitive.unwrap_or(false);
    let needle = if is_case_sensitive {
        query.to_string()
    } else {
        query.to_lowercase()
    };
    let limit = clamp_max_results(max_results);
    let mut hits = Vec::new();
    walk_and_search(&canonical_root, &canonical_root, &needle, is_case_sensitive, limit, &mut hits);
    Ok(hits)
}

#[tauri::command(rename_all = "snake_case")]
pub fn workspace_search_text(
    window: WebviewWindow,
    root: String,
    query: String,
    max_results: Option<usize>,
    case_sensitive: Option<bool>,
) -> Result<Vec<SearchHit>, String> {
    crate::require_main_window(&window)?;
    search_workspace_text_impl(&root, &query, max_results, case_sensitive)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    static TEST_DIR_SEQ: AtomicU64 = AtomicU64::new(0);

    struct TempWorkspace(PathBuf);

    impl TempWorkspace {
        fn new(label: &str) -> Self {
            let seq = TEST_DIR_SEQ.fetch_add(1, Ordering::Relaxed);
            let dir = std::env::temp_dir().join(format!(
                "loom-search-local-{label}-{}-{seq}",
                std::process::id()
            ));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).expect("create temp workspace");
            Self(dir)
        }

        fn write(&self, rel: &str, bytes: &[u8]) {
            let target = self.0.join(rel);
            if let Some(parent) = target.parent() {
                fs::create_dir_all(parent).expect("create parent dir");
            }
            fs::write(target, bytes).expect("write fixture file");
        }

        fn path_str(&self) -> String {
            self.0.to_string_lossy().into_owned()
        }
    }

    impl Drop for TempWorkspace {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn finds_matches_with_relative_paths_and_case_options() {
        let ws = TempWorkspace::new("matches");
        ws.write("src/app.rs", b"fn main() {\n    let target = \"Needle\";\n}\n");
        ws.write("README.md", b"  needle in readme  \n");

        let ci_hits = search_workspace_text_impl(&ws.path_str(), "needle", None, Some(false))
            .expect("case-insensitive search");
        assert_eq!(ci_hits.len(), 2);
        assert_eq!(ci_hits[0].path, "README.md");
        assert_eq!(ci_hits[0].line, 1);
        assert_eq!(ci_hits[0].col, 3);
        assert_eq!(ci_hits[0].preview, "needle in readme");
        assert_eq!(ci_hits[1].path, "src/app.rs");
        assert_eq!(ci_hits[1].line, 2);
        assert_eq!(ci_hits[1].col, 19);

        let cs_hits = search_workspace_text_impl(&ws.path_str(), "Needle", None, Some(true))
            .expect("case-sensitive search");
        assert_eq!(cs_hits.len(), 1);
        assert_eq!(cs_hits[0].path, "src/app.rs");
    }

    #[test]
    fn skips_ignored_directories() {
        let ws = TempWorkspace::new("ignored");
        for dir in IGNORED_DIRS {
            ws.write(&format!("{dir}/hidden.txt"), b"findme\n");
        }
        ws.write("src/visible.txt", b"findme\n");

        let hits =
            search_workspace_text_impl(&ws.path_str(), "findme", None, Some(false)).expect("search");
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].path, "src/visible.txt");
    }

    #[test]
    fn skips_binary_and_oversized_files() {
        let ws = TempWorkspace::new("binary");
        ws.write("nul.bin", b"findme\0binary");
        let oversized = format!("{}findme", "a".repeat(MAX_FILE_BYTES as usize + 1));
        ws.write("huge.txt", oversized.as_bytes());
        ws.write("ok.txt", b"findme here\n");

        let hits =
            search_workspace_text_impl(&ws.path_str(), "findme", None, Some(false)).expect("search");
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].path, "ok.txt");
    }

    #[test]
    fn respects_max_results_and_hard_cap() {
        let ws = TempWorkspace::new("cap");
        let mut lines = String::new();
        for i in 0..300 {
            lines.push_str(&format!("match line {i}\n"));
        }
        ws.write("many.txt", lines.as_bytes());

        let default_hits =
            search_workspace_text_impl(&ws.path_str(), "match line", None, None).expect("default");
        assert_eq!(default_hits.len(), DEFAULT_MAX_RESULTS);

        let custom_hits = search_workspace_text_impl(&ws.path_str(), "match line", Some(7), None)
            .expect("custom cap");
        assert_eq!(custom_hits.len(), 7);

        let capped_hits = search_workspace_text_impl(&ws.path_str(), "match line", Some(999), None)
            .expect("hard cap");
        assert_eq!(capped_hits.len(), HARD_MAX_RESULTS);
    }

    #[test]
    fn returns_empty_for_empty_query_and_trims_long_preview() {
        let ws = TempWorkspace::new("empty-preview");
        let long_line = format!("   needle {}   ", "x".repeat(250));
        ws.write("long.txt", long_line.as_bytes());

        let empty = search_workspace_text_impl(&ws.path_str(), "", None, None).expect("empty");
        assert!(empty.is_empty());
        let blank = search_workspace_text_impl(&ws.path_str(), "   ", None, None).expect("blank");
        assert!(blank.is_empty());

        let hits = search_workspace_text_impl(&ws.path_str(), "needle", None, None).expect("long");
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].preview.chars().count(), MAX_PREVIEW_CHARS);
        assert!(hits[0].preview.starts_with("needle"));
    }

    #[test]
    fn rejects_parent_escaping_root() {
        let ws = TempWorkspace::new("escape");
        let escaping = ws.0.join("..").to_string_lossy().into_owned();
        let err = search_workspace_text_impl(&escaping, "needle", None, None)
            .expect_err("parent traversal root must be rejected");
        assert!(err.contains("parent traversal"));
    }
}
