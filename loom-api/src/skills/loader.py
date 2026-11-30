"""Read a Skill directory from disk: SKILL.md, resource files and a content checksum.

Every byte read here is untrusted (BR-SKILL-001.5). The loader never executes anything, refuses
symbolic links, and bounds the number and size of the files it reads.
"""
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from skills.validator import SkillValidationError, ValidatedSkill, validate_skill_text

SKILL_FILE = "SKILL.md"
RESOURCE_DIRS = {"scripts": "script", "references": "reference", "assets": "asset"}
MAX_SKILL_FILE_BYTES = 256 * 1024
MAX_RESOURCE_BYTES = 512 * 1024
MAX_RESOURCES = 200
CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class LoadedResource:
    relative_path: str
    kind: str
    content: bytes
    sha256: str


@dataclass(frozen=True)
class LoadedSkill:
    skill: ValidatedSkill
    body: str
    checksum: str
    resources: list[LoadedResource] = field(default_factory=list)

    @property
    def body_tokens_estimate(self) -> int:
        return -(-len(self.body) // CHARS_PER_TOKEN)


def _read_limited(path: Path, limit: int, label: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise SkillValidationError(label, "must be a regular file, not a link or directory")
    if path.stat().st_size > limit:
        raise SkillValidationError(label, f"is larger than {limit} bytes")
    return path.read_bytes()


def _resource_paths(root: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for folder, kind in RESOURCE_DIRS.items():
        base = root / folder
        if not base.exists() and not base.is_symlink():
            continue
        if base.is_symlink() or not base.is_dir():
            raise SkillValidationError(folder, "must be a plain directory")
        for entry in sorted(base.iterdir()):
            if entry.is_dir() and not entry.is_symlink():
                raise SkillValidationError(f"{folder}/{entry.name}", "nested folders are not supported")
            found.append((entry, kind))
    if len(found) > MAX_RESOURCES:
        raise SkillValidationError("resources", f"a Skill may hold at most {MAX_RESOURCES} resource files")
    return found


def _load_resources(root: Path) -> list[LoadedResource]:
    loaded = []
    for path, kind in _resource_paths(root):
        relative = f"{path.parent.name}/{path.name}"
        data = _read_limited(path, MAX_RESOURCE_BYTES, relative)
        loaded.append(LoadedResource(relative, kind, data, hashlib.sha256(data).hexdigest()))
    return loaded


def content_checksum(skill_file: bytes, resources: list[LoadedResource]) -> str:
    """SHA-256 over SKILL.md and every resource path and digest, in path order."""
    digest = hashlib.sha256()
    digest.update(hashlib.sha256(skill_file).digest())
    for item in sorted(resources, key=lambda r: r.relative_path):
        digest.update(b"\0" + item.relative_path.encode("utf-8") + b"\0" + item.sha256.encode("ascii"))
    return digest.hexdigest()


def load_skill_directory(directory: Path) -> LoadedSkill:
    """Validate and read one Skill directory. Raises SkillValidationError naming the failing field."""
    root = directory.resolve()
    if not root.is_dir():
        raise SkillValidationError("directory", "is not a directory")
    raw = _read_limited(root / SKILL_FILE, MAX_SKILL_FILE_BYTES, SKILL_FILE)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillValidationError(SKILL_FILE, "is not valid UTF-8 text") from exc
    skill, body = validate_skill_text(text, root.name)
    resources = _load_resources(root)
    return LoadedSkill(skill, body, content_checksum(raw, resources), resources)
