"""Repository-wide secret scan over tracked files (task 11.2).

The patterns cover shapes that must never be committed. Fake fixtures use the obvious marker words below.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {"node_modules", "backups", ".git"}
TEXT_SUFFIXES = {".py", ".md", ".toml", ".yml", ".yaml", ".json", ".js", ".mjs", ".ts", ".tsx", ".txt", ".ini",
                 ".cfg", ".sh", ".ps1", ".env", ".example", ".html", ".css"}
FAKE_MARKERS = ("fake", "test", "example", "placeholder", "dummy", "hygiene", "changeme", "xxxx", "sample")
# Redaction and clone fixtures that need a credential-shaped string to prove it is masked.
FIXTURE_FILES = frozenset({"loom-api/tests/test_envelope_logging.py", "loom-api/tests/test_workspace_clone.py"})
PATTERNS = {
    "private key block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "provider api key": re.compile(r"\b(?:sk|nvapi)-[A-Za-z0-9_\-]{32,}"),
    "slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}"),
}


def _tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    paths = [ROOT / name for name in out.decode("utf-8").split("\0") if name]
    return [p for p in paths if not SKIP_PARTS & set(p.relative_to(ROOT).parts)
            and p.suffix in TEXT_SUFFIXES and p.is_file() and p.stat().st_size < 2_000_000]


def _is_fake(line: str) -> bool:
    lowered = line.lower()
    return any(marker in lowered for marker in FAKE_MARKERS)


def test_no_tracked_file_holds_a_real_looking_secret() -> None:
    findings = []
    for path in _tracked_files():
        if path.relative_to(ROOT).parts[:2] == ("tests", "security") and path.name == "test_secret_scan.py":
            continue
        if path.relative_to(ROOT).as_posix() in FIXTURE_FILES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            for label, pattern in PATTERNS.items():
                if pattern.search(line) and not _is_fake(line):
                    findings.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {label}")
    assert not findings, "possible secrets: " + "; ".join(findings[:20])


def test_scanner_flags_a_planted_secret() -> None:
    planted = "token = 'ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8" + "'"
    assert any(p.search(planted) for p in PATTERNS.values()) and not _is_fake(planted)
