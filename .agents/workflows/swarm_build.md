---
name: Swarm Parallel Build
slash: /swarm
description: Decompose work into 2-5 bounded disjoint specialist shards and orchestrate parallel execution.
mode: swarm
---
Coordinate a bounded multi-agent swarm across registered specialists:
- Assign strictly disjoint file scopes to backend, frontend, desktop, DB, and verifier agents.
- Track typed agent messages and group threads in Loom Control Room.
- Verify merged changes via 4-Gate Verification and MergeQueue before closing tasks.
