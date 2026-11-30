"""License gate for Skill enablement (BR-SKILL-001.4), read from the approved licenses list."""
from pathlib import Path

from config import settings


def parse_approved(text: str) -> frozenset[str]:
    """SPDX identifiers from the list text, lower-cased. Blank lines and `#` comments are ignored."""
    found = set()
    for line in text.splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#"):
            found.add(entry.lower())
    return frozenset(found)


def load_approved(path: str | None = None) -> frozenset[str]:
    """Approved identifiers from `path`. A missing or unreadable file approves nothing."""
    target = Path(path or settings.approved_licenses_file)
    try:
        return parse_approved(target.read_text(encoding="utf-8"))
    except OSError:
        return frozenset()


def is_enableable(in_house: bool, license_id: str | None, approved: frozenset[str]) -> bool:
    """True when the Skill is in-house or declares a license on the approved list."""
    if in_house:
        return True
    return bool(license_id) and license_id.strip().lower() in approved
