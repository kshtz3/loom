"""Example Execution_Profiles shipped with Loom (BR-WS-001.2). Operators may edit or delete them."""

DEFAULT_PROFILE_NAME = "general-development"

# Egress is default-deny: only the gateway, MCP and the mirrors listed here are reachable.
SHIPPED_PROFILES: tuple[dict, ...] = (
    {"id": "prf_research", "name": "research", "image": "loom-agent:base", "cpu_limit": 1.0,
     "memory_limit_mb": 2048, "disk_limit_mb": 4096,
     "description": "Read-only investigation: search, read files and fetch documentation.",
     "tools": ["read_file", "search", "web_fetch"], "mirrors": []},
    {"id": "prf_general_development", "name": DEFAULT_PROFILE_NAME, "image": "loom-agent:base",
     "cpu_limit": 2.0, "memory_limit_mb": 4096, "disk_limit_mb": 8192,
     "description": "Everyday coding: edit files, run commands and tests, use Git.",
     "tools": ["read_file", "write_file", "search", "run_command", "git"],
     "mirrors": ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]},
    {"id": "prf_full_stack", "name": "full-stack", "image": "loom-agent:fullstack", "cpu_limit": 4.0,
     "memory_limit_mb": 8192, "disk_limit_mb": 16384,
     "description": "Backend and frontend work with Python and Node toolchains.",
     "tools": ["read_file", "write_file", "search", "run_command", "git"],
     "mirrors": ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]},
    {"id": "prf_heavy_build_test", "name": "heavy-build-test", "image": "loom-agent:build", "cpu_limit": 8.0,
     "memory_limit_mb": 16384, "disk_limit_mb": 32768,
     "description": "Large builds and long test suites.",
     "tools": ["read_file", "write_file", "search", "run_command", "git"],
     "mirrors": ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org"]},
    {"id": "prf_browser_automation", "name": "browser-automation", "image": "loom-agent:browser",
     "cpu_limit": 4.0, "memory_limit_mb": 8192, "disk_limit_mb": 8192,
     "description": "Headless browser for UI checks and end-to-end tests.",
     "tools": ["read_file", "write_file", "run_command", "browser"], "mirrors": []},
    {"id": "prf_documentation", "name": "documentation", "image": "loom-agent:base", "cpu_limit": 1.0,
     "memory_limit_mb": 2048, "disk_limit_mb": 4096,
     "description": "Writing and checking documentation.",
     "tools": ["read_file", "write_file", "search"], "mirrors": []},
)
