---
name: 4-Gate Verification & Hygiene
slash: /verify
description: Run Critic, Challenger, Auditor, and Success Auditor checks with deterministic test proof.
mode: agent
---
Execute full 4-Gate quality verification:
- Critic: inspect modularity, complexity <=15, line caps, and zero inline CSS / zero em-dashes.
- Challenger: run edge-case, negative auth, and cross-project isolation tests.
- Auditor: capture live command exit codes from pytest, Vitest, Cargo, and `python -m hygiene.run_all`.
- Success Auditor: validate Proof Ledger freshness and update task status cleanly.
