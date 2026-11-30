"""Validate SKILL.md frontmatter against the Open Agent Skills format (BR-SKILL-001.1, BR-SKILL-001.2).

The check is pure. It stops at the first failing field, in the order name, description, license,
compatibility, metadata, allowed-tools, then any field the format does not define.
"""
import re
from dataclasses import dataclass, field

from skills.frontmatter import FrontmatterError, parse_skill_file

NAME_MAX = 64
DESCRIPTION_MAX = 1024
LICENSE_MAX = 200
COMPATIBILITY_MAX = 500
KNOWN_FIELDS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")
NAME_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class SkillValidationError(ValueError):
    """Frontmatter failed validation. `field` is the first failing field."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


@dataclass(frozen=True)
class ValidatedSkill:
    name: str
    description: str
    license: str | None
    compatibility: str | None
    metadata: dict[str, str] = field(default_factory=dict)
    allowed_tools: str | None = None

    def frontmatter(self) -> dict:
        """Normalized frontmatter as stored on a Skill_Version."""
        data: dict = {"name": self.name, "description": self.description}
        if self.license is not None:
            data["license"] = self.license
        if self.compatibility is not None:
            data["compatibility"] = self.compatibility
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        if self.allowed_tools is not None:
            data["allowed-tools"] = self.allowed_tools
        return data


def _text(data: dict, key: str, low: int, high: int) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise SkillValidationError(key, "must be text")
    value = value.strip()
    if not low <= len(value) <= high:
        raise SkillValidationError(key, f"must be {low} to {high} characters, got {len(value)}")
    return value


def _check_name(data: dict, directory_name: str) -> str:
    if "name" not in data:
        raise SkillValidationError("name", "is required")
    name = data["name"]
    if not isinstance(name, str) or not 1 <= len(name) <= NAME_MAX:
        raise SkillValidationError("name", f"must be 1 to {NAME_MAX} characters")
    if NAME_PATTERN.fullmatch(name) is None:
        raise SkillValidationError(
            "name", "may use only lowercase letters a-z, digits and single hyphens, "
                    "with no leading or trailing hyphen")
    if name != directory_name:
        raise SkillValidationError("name", f"must equal the directory name '{directory_name}'")
    return name


def _optional_text(data: dict, key: str, high: int) -> str | None:
    if key not in data:
        return None
    return _text(data, key, 1, high)


def _check_metadata(data: dict) -> dict[str, str]:
    if "metadata" not in data:
        return {}
    value = data["metadata"]
    if value == "":
        return {}
    if not isinstance(value, dict):
        raise SkillValidationError("metadata", "must be a map of text keys to text values")
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise SkillValidationError("metadata", "keys and values must both be text")
    return dict(value)


def validate_frontmatter(data: dict, directory_name: str) -> ValidatedSkill:
    """Return the validated Skill, or raise SkillValidationError naming the first failing field."""
    if not isinstance(data, dict):
        raise SkillValidationError("frontmatter", "must be a map of fields")
    name = _check_name(data, directory_name)
    if "description" not in data:
        raise SkillValidationError("description", "is required")
    description = _text(data, "description", 1, DESCRIPTION_MAX)
    license_text = _optional_text(data, "license", LICENSE_MAX)
    compatibility = _optional_text(data, "compatibility", COMPATIBILITY_MAX)
    metadata = _check_metadata(data)
    tools = _optional_text(data, "allowed-tools", 4000)
    for key in data:
        if key not in KNOWN_FIELDS:
            raise SkillValidationError(str(key), "is not a field of the Agent Skills format")
    return ValidatedSkill(name, description, license_text, compatibility, metadata, tools)


def validate_skill_text(text: str, directory_name: str) -> tuple[ValidatedSkill, str]:
    """Parse and validate a whole SKILL.md document. Returns the Skill and its Markdown body."""
    try:
        parsed = parse_skill_file(text)
    except FrontmatterError as exc:
        raise SkillValidationError(exc.field, exc.message) from exc
    return validate_frontmatter(parsed.fields, directory_name), parsed.body
