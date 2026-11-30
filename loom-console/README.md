# loom-console

Purpose: the browser dashboard, built as vanilla ES modules with no build step and no dependency manifest (ADR-005). nginx serves it.

## Layout

- `docker/` Dockerfile and `nginx.conf`.
- `src/` `main.js`, `routes.js`, and `core/`, `shell/`, `ui/`, `views/` modules (kebab-case file names).
- `css/`, `bootstrap/`, `index.html` static assets and entry page.
- `tests/` `node --test` suites, excluded from the image by `.dockerignore`.

## Run

```
docker compose up -d --build loom-console
```

Open `http://127.0.0.1:${LOOM_CONSOLE_PORT}` (default 7062).

## Test

`tests/` holds `node --test` suites (`*.test.mjs`). `tests/support/fake-dom.mjs` installs the browser globals they need (a small DOM, window, location, localStorage and a scripted fetch), so no npm packages are required. The nginx image has no Node runtime, so run them in a throwaway container:

```
docker run --rm -v "$PWD/loom-console:/usr/src:ro" -w /usr/src node:22-alpine node --test --test-force-exit "tests/**/*.test.mjs"
```

`python scripts/verification/sonar_scan.py` runs the same suites with coverage for the quality gate.
