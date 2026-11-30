"""Run every hygiene check and report each finding with file and line."""
from __future__ import annotations

import sys
from pathlib import Path

from hygiene import (
    check_adr,
    check_dashes,
    check_dependency_register,
    check_docs_index,
    check_env_access,
    check_file_length,
    check_function_length,
    check_layering,
    check_layout,
    check_legacy_name,
    check_licenses,
    check_mcp_docs,
    check_migrations,
    check_no_inline_css,
    check_nosonar,
    check_openapi,
    check_root_files,
    check_routes,
    check_traceability,
)
from hygiene.common import load_limits

CHECKS = [
    check_dashes,
    check_root_files,
    check_layout,
    check_file_length,
    check_function_length,
    check_env_access,
    check_routes,
    check_layering,
    check_dependency_register,
    check_licenses,
    check_legacy_name,
    check_traceability,
    check_docs_index,
    check_openapi,
    check_mcp_docs,
    check_migrations,
    check_no_inline_css,
    check_nosonar,
    check_adr,
]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]).resolve() if args else Path.cwd()
    limits = load_limits()
    total = 0
    for module in CHECKS:
        findings = module.check(root, limits)
        for finding in findings:
            print(finding.render())
        total += len(findings)
    print(f"hygiene: {total} finding(s)")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
