# Dependency Register

Every direct dependency of every Loom service and the console has one row here. The columns are fixed because `hygiene/check_dependency_register.py` parses them.

- Decision is one of `adopt`, `adapt` or `avoid`.
- A row with decision `avoid` records a considered option. Such a package must not appear in any requirements file or image.
- License is an SPDX identifier and must be listed in `approved_licenses.txt` for any `adopt` or `adapt` row.
- Version is the pinned version for `adopt` and `adapt` rows, or `n/a` for `avoid` rows.
- Adding a dependency without a row fails Hygiene_CI. Task 3.2 populates the rows named in the design. Add rows in the same change as any new dependency.

| Name | Version | License | Purpose | Decision |
|---|---|---|---|---|
| fastapi | 0.115.12 | MIT | API framework for loom-api, loom-mcp and loom-gateway | adopt |
| uvicorn | 0.34.2 | BSD-3-Clause | ASGI server that runs the FastAPI services | adopt |
| pydantic | 2.11.4 | MIT | Schema validation (Pydantic v2) | adopt |
| pydantic-settings | 2.9.1 | MIT | Typed settings loading inside the config module | adopt |
| sqlalchemy | 2.0.40 | MIT | ORM and database toolkit | adopt |
| alembic | 1.15.2 | MIT | Schema migrations | adopt |
| psycopg | 3.2.9 | LGPL-3.0-only | PostgreSQL driver, used unmodified through normal import | adopt |
| pgvector | 0.8.0 | PostgreSQL | Postgres extension for vector search (knowledge and embeddings) | adopt |
| valkey | 8.0.0 | BSD-3-Clause | Cache, lease, lock and event coordination store (loom-redis service) | adopt |
| redis | 5.2.1 | MIT | redis-py client, wire compatible with Valkey | adopt |
| opentelemetry-api | 1.29.0 | Apache-2.0 | Tracing and metrics API | adopt |
| opentelemetry-sdk | 1.29.0 | Apache-2.0 | Tracing and metrics SDK with OTLP export | adopt |
| opentelemetry-instrumentation-fastapi | 0.50b0 | Apache-2.0 | Automatic FastAPI instrumentation | adopt |
| opentelemetry-instrumentation-sqlalchemy | 0.50b0 | Apache-2.0 | Automatic SQLAlchemy instrumentation | adopt |
| opentelemetry-instrumentation-redis | 0.50b0 | Apache-2.0 | Automatic Redis and Valkey client instrumentation | adopt |
| docker | 7.1.0 | Apache-2.0 | docker-py SDK used by the container manager | adopt |
| cetusguard | v1 | MIT | Least-privilege default-deny Docker API proxy image ghcr.io/hectorm/cetusguard:v1 run as the loom-docker-proxy compose service so loom-api never mounts the Docker socket (ADR-012), never imported | adopt |
| tecnativa-docker-socket-proxy | n/a | Apache-2.0 | Avoided Docker socket proxy due to CVE-2026-78122 (/archive and /export exposure, superseded by ADR-012) | avoid |
| xterm | 5.5.0 | MIT | xterm.js terminal rendering in loom-console, isolated leaf dependency | adopt |
| openai | 1.58.1 | MIT | Official SDK, used only inside the openai adapter module | adopt |
| anthropic | 0.40.0 | MIT | Official SDK, used only inside the anthropic adapter module | adopt |
| google-genai | 0.3.0 | Apache-2.0 | Official SDK, used only inside the gemini adapter module | adopt |
| argon2-cffi | 23.1.0 | MIT | Argon2id password hashing | adopt |
| cryptography | 44.0.2 | Apache-2.0 | Fernet encryption of credentials and Git tokens at rest (dual licensed Apache-2.0 or BSD-3-Clause, Apache-2.0 chosen) | adopt |
| pyjwt | 2.10.1 | MIT | Session token signing | adopt |
| httpx | 0.28.1 | BSD-3-Clause | HTTP client for gateway adapters and service calls | adopt |
| mcp | 1.9.4 | MIT | Model Context Protocol server library for loom-mcp | adopt |
| pytest | 8.3.5 | MIT | Test runner | adopt |
| hypothesis | 6.131.15 | MPL-2.0 | Property-based testing library | adopt |
| pytest-cov | 6.1.1 | MIT | Coverage plugin for pytest, feeds the Sonar quality gate (BR-SONAR-001) | adopt |
| sonarsource-sonar-scanner-cli | latest | LGPL-3.0-only | Sonar scanner CLI run from its Docker image sonarsource/sonar-scanner-cli by scripts/verification/sonar_scan.py, never imported (BR-SONAR-001) | adopt |
| node | 22-alpine | MIT | Node.js runtime image node:22-alpine that runs the loom-console Vitest suite with V8 coverage in a throwaway container from scripts/verification/sonar_scan.py, never shipped (BR-SONAR-001) | adopt |
| sonarqube-community-build | 26.11.0 | LGPL-3.0-only | Static analysis quality gate in its own Compose profile with its own Postgres, run as a separate tool and never imported (BR-SONAR-001) | adopt |
| ollama | 0.40.16 | MIT | Local fallback model server, official ollama/ollama:0.40.16 image run as the ollama compose service with the external ollama_models volume, never imported | adopt |
| litellm | n/a | MIT | Avoided AI gateway proxy because of release pipeline supply-chain compromises (ADR-007) | avoid |
| temporal | n/a | MIT | Avoided workflow engine, custom Postgres checkpoints used instead (ADR-004) | avoid |
| hatchet | n/a | MIT | Avoided workflow engine, adds a second durable store | avoid |
| restate | n/a | source-available | Avoided workflow engine, server licensing terms unclear | avoid |
| redis-8 | n/a | AGPL-3.0-only | Avoided vendor Redis build, Valkey used instead (ADR-003) | avoid |
| react | 18.3.1 | MIT | Console UI framework for multi-workspace IDE and parallel agent control plane | adopt |
| react-dom | 18.3.1 | MIT | React DOM renderer for loom-console | adopt |
| lucide-react | 0.469.0 | ISC | Crisp SVG icon library for loom-console | adopt |
| vite | 6.0.3 | MIT | Build tool and dev proxy for loom-console | adopt |
| @vitejs/plugin-react | 4.3.4 | MIT | Vite React Fast Refresh and JSX transform | adopt |
| typescript | 5.7.2 | Apache-2.0 | Static type checking for loom-console | adopt |
| vitest | 2.1.8 | MIT | Unit and component test runner for loom-console | adopt |
| jsdom | 25.0.1 | MIT | DOM test environment for Vitest | adopt |
| @vitest/coverage-v8 | 2.1.9 | MIT | V8 coverage for the loom-console Vitest suite, writes the lcov report the Sonar gate reads (BR-SONAR-001) | adopt |
| @testing-library/react | 16.1.0 | MIT | React component testing utilities | adopt |
| @types/react | 18.3.17 | MIT | TypeScript definitions for React | adopt |
| @types/react-dom | 18.3.5 | MIT | TypeScript definitions for React DOM | adopt |
| openapi-fetch | 0.17.0 | MIT | Typed fetch client generated from OpenAPI schema for loom-console | adopt |
| openapi-typescript | 7.13.0 | MIT | OpenAPI 3.x to TypeScript type generator for loom-console | adopt |
| vue | n/a | MIT | Avoided console framework and bundler toolchain, vanilla ES modules used (ADR-005) | avoid |
| svelte | n/a | MIT | Avoided console framework and bundler toolchain, vanilla ES modules used (ADR-005) | avoid |
| @monaco-editor/react | 4.7.0 | MIT | React wrapper for Monaco Editor in loom-console IDE Workbench (ADR-013) | adopt |
| monaco-editor | 0.58.0 | MIT | VS Code core editor and diff engine for loom-console IDE Workbench (ADR-013) | adopt |
| @xterm/xterm | 6.0.0 | MIT | Cross-platform terminal emulator for loom-console and loom-desktop PTY (ADR-013) | adopt |
| @xterm/addon-fit | 0.11.0 | MIT | Responsive terminal fit addon for @xterm/xterm (ADR-013) | adopt |
| tauri | 2.0.0 | Apache-2.0 | Cross-platform desktop shell for loom-desktop (dual MIT/Apache-2.0, ADR-013) | adopt |
| tauri-build | 2.0.0 | Apache-2.0 | Tauri v2 build script crate for loom-desktop (dual MIT/Apache-2.0, ADR-013) | adopt |
| portable-pty | 0.8.0 | MIT | Cross-OS PTY session host in loom-desktop Rust core (ADR-013) | adopt |
| keyring | 3.0.0 | MIT | OS keychain credential storage in loom-desktop Rust core (ADR-013) | adopt |
| serde | 1.0 | MIT | Serialization framework for loom-desktop Tauri IPC payloads (dual MIT/Apache-2.0, ADR-013) | adopt |
| serde_json | 1.0 | MIT | JSON serialization for loom-desktop Tauri IPC payloads (dual MIT/Apache-2.0, ADR-013) | adopt |
| tokio | 1.0 | MIT | Async runtime and sync primitives for loom-desktop Tauri host (ADR-013) | adopt |
| @xyflow/react | 12.10.1 | MIT | Interactive node-graph canvas for live animated AIDE agent topology dashboard | adopt |
| ignore | 0.4.23 | MIT | Gitignore-aware parallel Rust workspace walker for Atlas fast explorer in loom-desktop | adopt |
| reqwest | 0.12.15 | MIT | Async HTTP/TLS client with rustls for loom-desktop API proxy and SSE streaming (dual MIT/Apache-2.0, ADR-013) | adopt |
