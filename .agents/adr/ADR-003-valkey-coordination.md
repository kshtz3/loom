# ADR-003: Valkey for leases, locks, counters and the event bus

Status: Accepted

## Context

Loom needs an in-memory store for owner-checked locks, task leases, sliding-window credential counters and pub/sub event fan-out between API instances. Redis licensing changed: versions 7.4 to 7.8 are source-available only, and Redis 8 adds an AGPLv3 option that carries network copyleft terms. Loom may ship container images to customers, so a plain permissive license avoids a legal question later.

## Decision

Run Valkey, the BSD-3-Clause fork of the last BSD Redis release, and use the `redis-py` client. The Compose service keeps the name `loom-redis` so the glossary and defect table still read correctly. Valkey state that matters is rebuilt from Postgres after a restart.

## Alternatives

- Redis 8 under AGPLv3. Rejected: usable unmodified, but adds a copyleft question with no functional benefit.
- Memcached. Rejected: no pub/sub and no persistence option for lease, lock and event needs.
- Postgres LISTEN/NOTIFY only. Rejected: weaker fit for atomic scripts and sliding-window counters at the required rates.

## License notes

Valkey is BSD-3-Clause. `redis-py` is MIT. Both are recorded in the dependency register. Redis 8 is recorded as avoid.

## Revisit trigger

Reopen if Valkey changes its license away from a permissive one, or if lease and event latency targets are missed at the reference deployment size.
