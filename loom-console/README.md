# loom-console

Purpose: the browser dashboard, built with React 18, TypeScript and Vite (ADR-010). A multi-stage Dockerfile builds it and nginx serves the static output.

## Layout

- `docker/` Dockerfile and `nginx.conf`.
- `src/` `main.tsx`, `app.tsx`, `routes.ts`, and `core/`, `shell/`, `ui/`, `views/` modules (kebab-case file names).
- `css/`, `bootstrap/`, `index.html` static assets and entry page.
- `tests/` Vitest suites (`*.test.ts`, `*.test.tsx`), excluded from the image by `.dockerignore`.

## Run

```
docker compose up -d --build loom-console
```

Open `http://127.0.0.1:${LOOM_CONSOLE_PORT}` (default 7062).

## Test

Node 22 is required (see `docs/environment.md`).

```
npm run build
npm test
```

`python scripts/verification/sonar_scan.py` runs the same suite with V8 coverage in a throwaway `node:22-alpine` container for the quality gate.
