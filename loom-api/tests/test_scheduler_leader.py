"""Scheduler leader election and heartbeat against the real Valkey (compose `loom-redis`).

**Validates: Requirements 11.1, 11.2, 11.3, 11.6**
"""
import asyncio

import pytest
import redis

from config import settings
from lib import leader
from lib.leases import LeaseStore
from scheduler import engine


@pytest.fixture()
def store(monkeypatch):
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    client.delete("loom:lock:" + leader.LOCK_NAME, leader.HEARTBEAT_KEY)
    monkeypatch.setattr(leader, "_lease", None)
    yield LeaseStore(client)
    client.delete("loom:lock:" + leader.LOCK_NAME, leader.HEARTBEAT_KEY)
    client.close()


def test_only_one_replica_leads_and_standby_takes_over_after_resign(store):
    assert leader.campaign(store) and leader.is_leader()
    first = leader.owner_id()
    assert store.holder(leader.LOCK_NAME) == first
    other = store.acquire(leader.LOCK_NAME, 1000)
    assert other is None
    assert leader.campaign(store) and leader.owner_id() == first
    leader.resign(store)
    assert not leader.is_leader() and store.holder(leader.LOCK_NAME) is None
    assert store.acquire(leader.LOCK_NAME, 1000) is not None


def test_replica_loses_leadership_when_the_lease_is_taken(store):
    assert leader.campaign(store)
    store.client.delete("loom:lock:" + leader.LOCK_NAME)
    rival = store.acquire(leader.LOCK_NAME, 5000)
    assert not leader.campaign(store) and not leader.is_leader()
    assert store.holder(leader.LOCK_NAME) == rival.token


def test_unreachable_valkey_means_not_leader():
    class Down:
        def renew(self, lease):
            raise redis.ConnectionError("down")

        def acquire(self, name, ttl_ms):
            raise redis.ConnectionError("down")

    assert leader.campaign(Down()) is False and not leader.is_leader()


def test_heartbeat_age_is_published_by_the_leader_only(store):
    assert leader.heartbeat_age(store) is None
    leader.publish_heartbeat(store, now=1000.0)
    assert leader.heartbeat_age(store) is None
    assert leader.campaign(store)
    leader.publish_heartbeat(store, now=1000.0)
    assert leader.heartbeat_age(store, now=1004.5) == 4.5


def test_tick_runs_without_any_model_provider(store, monkeypatch):
    monkeypatch.setattr(leader, "default_store", lambda: store)
    monkeypatch.setattr(engine, "claim_due", lambda: [])
    assert asyncio.run(engine.tick()) is True
    assert leader.heartbeat_age(store) is not None
