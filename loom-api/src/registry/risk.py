"""Default risk classification from BR-APPR-001.1. The migration seeds the same rows."""

RISK_LEVELS: tuple[str, ...] = ("low", "medium", "high")

DEFAULT_RISK_CLASSES: dict[str, tuple[str, str]] = {
    "read_files": ("low", "Reading files"),
    "research": ("low", "Research"),
    "planning": ("low", "Planning"),
    "source_change": ("medium", "Source changes"),
    "branch_create": ("medium", "Branch creation"),
    "dependency_install": ("medium", "Approved dependency installs"),
    "config_change": ("medium", "Configuration changes"),
    "deployment": ("high", "Deployments"),
    "delete_persistent_data": ("high", "Deleting persistent data"),
    "credential_change": ("high", "Credential changes"),
    "security_policy_change": ("high", "Security policy changes"),
    "destructive_infrastructure": ("high", "Destructive infrastructure operations"),
    "external_publish": ("high", "External publishing"),
}
