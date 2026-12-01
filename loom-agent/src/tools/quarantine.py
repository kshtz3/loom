"""CaMeL Quarantined Explorer guard: read-only tool enforcement and untrusted provenance tagging."""
from __future__ import annotations

from prompting.actions import Action
from prompting.untrusted import untrusted_message
from tools.permissions import PermissionDenied, Permissions

READ_ONLY_TOOLS = frozenset({"file_read", "file_list"})
UNTRUSTED_REPO_PROVENANCE = "untrusted_repo"


class QuarantinedExplorerGuard:
    """Enforces CaMeL-style privilege separation for a quarantined repository explorer.

    Only read-only filesystem tools are permitted (zero write, exec, or network tools),
    and all repository or tool observations are tagged with `provenance=untrusted_repo`.
    """

    def __init__(self, provenance: str = UNTRUSTED_REPO_PROVENANCE) -> None:
        self.provenance = provenance

    def restrict_permissions(self, permissions: Permissions) -> Permissions:
        """Narrow `permissions` to read-only tools only."""
        return permissions.restrict_to(READ_ONLY_TOOLS)

    def check_action(self, action: Action) -> None:
        """Raise PermissionDenied if `action` is not a strictly read-only tool."""
        if action.name not in READ_ONLY_TOOLS:
            raise PermissionDenied(
                f"tool {action.name} is blocked in quarantined_explorer mode; only read-only tools are allowed"
            )

    def wrap_output(self, source: str, text: str, limit: int = 20000) -> dict[str, str]:
        """Wrap untrusted repository or tool output with `provenance=untrusted_repo`."""
        return untrusted_message(source, text, limit, provenance=self.provenance)
