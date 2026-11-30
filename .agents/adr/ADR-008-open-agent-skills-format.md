# ADR-008: Adopt the Open Agent Skills format for Loom Skills

Status: Accepted

## Context

Loom needs a reusable way for agents to carry procedural knowledge (code review checklists, TDD loops, migration safety rules) that can be versioned, routed by relevance, and audited. The GitHub topic `ai-skills` (https://github.com/topics/ai-skills, about 2,700 repositories) shows a converging pattern: a skill is a directory with a `SKILL.md` file carrying YAML frontmatter and a Markdown body, with optional `scripts/`, `references/` and `assets/` subfolders, loaded progressively (metadata first, body on activation, resources on demand). The Open Agent Skills specification (https://agentskills.io/specification) documents this pattern formally: `name` (1-64 chars, lowercase a-z, 0-9, single hyphens, no leading or trailing hyphen, equal to the directory name), `description` (1-1024 chars stating what the skill does and when to use it), and optional `license`, `compatibility` (up to 500 chars), `metadata` (string map) and experimental `allowed-tools`. Skill routing (deciding which skills to load before planning) is a recognized open problem, referenced in arXiv 2603.22455, and the topic's repositories include skill routers and self-improving meta-skills that propose edits gated on human approval.

## Decision

Adopt the Open Agent Skills directory and frontmatter format for Loom Skills. Loom writes its own `SKILL.md` parser, frontmatter validator and progressive-disclosure loader in the `skills` module and in `loom-agent`/`loom-mcp`, based only on the public specification text. No third-party skill-loading library, skill router implementation or skill content is copied; any imported third-party Skill is data, not code, and is license-gated (BR-SKILL-001.4) and treated as untrusted content (BR-SKILL-001.5) like any other repository or web text. A small set of original in-house starter Skills (for example code-review, tdd-loop, git-safety, migration-safety, security-review) ships written directly in this format.

## Alternatives

- Define a Loom-specific skill format. Rejected: forfeits compatibility with the growing ecosystem of skills already written to the open specification, and gives no benefit since the open format already satisfies Loom's progressive-disclosure and licensing needs.
- Embed a third-party skill-loader or skill-router package. Rejected: the loading and routing logic is small, security-sensitive (it decides what untrusted content enters model context and what server-side tool permissions apply) and worth owning directly, consistent with ADR-007's stance on gateway-adjacent trust boundaries.
- Skip skills entirely and rely only on per-role system prompts. Rejected: does not give versioned, auditable, swappable procedural knowledge or a path to effectiveness learning per BR-LEARN-001.

## License notes

The specification itself is a public document, not code; Loom's parser and loader are original implementations against its text. Imported third-party Skill content commonly carries licenses such as CC BY 4.0 or no declared license; such Skills are stored but enabled for activation only when their license appears in `.agents/approved_licenses.txt` or they are marked in-house (BR-SKILL-001.4). No dependency register entry is needed for the format itself since no third-party code is adopted; individual imported Skills are tracked in the `skills` table, not the dependency register.

## Revisit trigger

Reopen if the Open Agent Skills specification changes incompatibly, or if skill routing cost or complexity grows enough to justify a dedicated vector-search or ranking dependency beyond the existing pgvector column.
