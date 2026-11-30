# ADR-007: No LiteLLM, original provider adapters in loom-gateway

Status: Accepted

## Context

The gateway holds every provider API key, so a compromised release of any component inside it exposes all credentials. LiteLLM had two release-pipeline compromises: PyPI versions 1.82.7 and 1.82.8 in March 2026 shipped a credential-stealing payload, and release 1.107.0 in October 2026 was compromised on PyPI and the official Docker registry. The design cites public incident reports for both.

## Decision

Do not run LiteLLM in any container that touches live credentials. `loom-gateway` defines one internal `Provider` interface with `complete`, `stream`, `embed` and capability flags, and one adapter module per provider: openai, anthropic, gemini, openrouter, nvidia, openai-compatible and ollama. Adapters call the vendor HTTPS API or an official SDK pinned and recorded in the register. No provider-specific logic exists outside adapter modules. LiteLLM is prior art for API shape only and none of its code is used.

## Alternatives

- Run LiteLLM as a proxy. Rejected: concentrates credentials in a component with a recent compromise history.
- Vendor a pinned copy of LiteLLM. Rejected: still needs ongoing review of a large code base to trust it.
- Use a single vendor SDK for everything. Rejected: breaks provider choice and local-only operation with Ollama.

## License notes

LiteLLM is MIT licensed but recorded as avoid for security reasons, not license reasons. The official openai, anthropic and google-genai SDKs are MIT or Apache-2.0 and are leaf dependencies inside their own adapter modules.

## Revisit trigger

Reopen if the number of providers grows past what the team can maintain, and then only with a pinned, hash-verified, independently reviewed release and a full re-evaluation of the supply-chain history.
