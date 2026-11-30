"""Lease, lock and sliding-window behaviour against the real Valkey (compose `loom-redis`)."""
import time
import uuid

import pytest
import redis

from config import settings
from lib.leases import Lease, LeaseStore, decide_cas

TTL = 400


@pytest.fixture()
def store():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield LeaseStore(client)
    client.close()


@pytest.fixture()
def name():
    return "test-" + uuid.uuid4().hex


def test_decide_cas_requires_matching_present_tokens():
    assert decide_cas("a", "a")
    assert not decide_cas("a", "b")
    assert not decide_cas(None, "a")
    assert not decide_cas("a", None)
    assert not decide_cas("", "")


def test_second_acquire_fails_while_held(store, name):
    first = store.acquire(name, 5000)
    assert first is not None
    assert store.acquire(name, 5000) is None
    assert store.release(first)


def test_release_with_wrong_token_keeps_lock(store, name):
    lease = store.acquire(name, 5000)
    stranger = Lease(name, "not-the-holder", 0, 5000)
    assert not store.release(stranger)
    assert store.holder(name) == lease.token
    assert not store.renew(stranger)
    assert store.release(lease)
    assert store.holder(name) is None


def test_ttl_reports_remaining_lifetime(store, name):
    assert store.ttl_ms(name) < 0
    lease = store.acquire(name, 5000)
    assert 0 < store.ttl_ms(name) <= 5000
    store.release(lease)


def test_fencing_token_increases_across_acquisitions(store, name):
    first = store.acquire(name, 5000)
    store.release(first)
    second = store.acquire(name, 5000)
    assert second.fence > first.fence
    store.release(second)


def test_lease_expires_without_heartbeat_and_renew_extends(store, name):
    lease = store.acquire(name, TTL)
    time.sleep(TTL / 2000)
    assert store.heartbeat(lease)
    time.sleep(TTL / 2000 + 0.1)
    assert store.holder(name) == lease.token
    time.sleep(TTL / 1000 + 0.2)
    assert store.holder(name) is None
    assert not store.renew(lease)
    taken = store.acquire(name, 5000)
    assert taken is not None and taken.fence > lease.fence
    assert not store.release(lease)
    store.release(taken)


def test_sliding_window_limits_then_recovers(store, name):
    results = [store.hit(name, 500, 3) for _ in range(4)]
    assert [allowed for allowed, _ in results] == [True, True, True, False]
    assert results[-1][1] == 3
    time.sleep(0.7)
    assert store.hit(name, 500, 3) == (True, 1)
