from capstone import cache as cache_module
from capstone.cache import ReadCache


def test_hit():
    cache = ReadCache(10, 3)
    cache.put("a", 1)
    assert cache.get("a") == (True, 1)
    assert cache.get("b") == (False, None)


def test_none_is_an_answer():
    cache = ReadCache(10, 3)
    cache.put("a", None)
    assert cache.get("a") == (True, None)


def test_expired_entry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(cache_module.time, "monotonic", lambda: now[0])
    cache = ReadCache(10, 3)
    cache.put("a", 1)
    now[0] = 109.9
    assert cache.get("a") == (True, 1)
    now[0] = 110.0  # a hit did not extend the TTL
    assert cache.get("a") == (False, None)
    assert "a" not in cache.entries


def test_least_recently_used_is_dropped():
    cache = ReadCache(10, 2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("c", 3)
    assert cache.get("a") == (False, None)
    assert len(cache.entries) == 2


def test_hit_protects_from_eviction():
    cache = ReadCache(10, 2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.get("a")
    cache.put("c", 3)
    assert cache.get("a") == (True, 1)
    assert cache.get("b") == (False, None)


def test_drop():
    cache = ReadCache(10, 2)
    cache.put("a", 1)
    cache.drop("a")
    cache.drop("missing")
    assert cache.get("a") == (False, None)


def test_ttl_zero_stores_nothing():
    cache = ReadCache(0, 2)
    cache.put("a", 1)
    assert cache.entries == {}
    assert cache.get("a") == (False, None)
