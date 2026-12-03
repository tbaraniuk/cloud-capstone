from collections import Counter

from capstone.ring import Ring, ring_hash

SHARDS = [f"http://127.0.0.1:{port}" for port in range(8001, 8005)]
KEYS = [str(i) for i in range(10_000)]


def owners(ring):
    return {key: ring.lookup("users", key) for key in KEYS}


def test_empty_ring_has_no_owner():
    assert Ring([]).lookup("users", "42") is None


def test_ownership_does_not_depend_on_registration_order():
    assert owners(Ring(SHARDS)) == owners(Ring(SHARDS[::-1]))


def test_key_past_the_last_point_wraps_to_the_first():
    ring = Ring(SHARDS)
    last_hash = ring._points[-1][0]
    key = next(
        str(i) for i in range(1_000_000) if ring_hash(f"users\0{i}") > last_hash
    )
    assert ring.lookup("users", key) == ring._points[0][1]


def test_key_on_a_point_belongs_to_that_point():
    ring = Ring(SHARDS)
    # no key can be built to hit a vnode, so move the vnodes onto the key
    key_hash = ring_hash("users\0" + "42")
    ring._points = [(key_hash, "exact"), (key_hash + 1, "next")]
    ring._hashes = [key_hash, key_hash + 1]
    assert ring.lookup("users", "42") == "exact"


def test_join_moves_keys_only_to_the_new_shard():
    before, after = owners(Ring(SHARDS[:3])), owners(Ring(SHARDS))
    moved = [key for key in KEYS if before[key] != after[key]]
    assert moved
    assert {after[key] for key in moved} == {SHARDS[3]}


def test_share_per_shard_is_roughly_even():
    counts = Counter(owners(Ring(SHARDS)).values())
    assert set(counts) == set(SHARDS)
    for count in counts.values():
        assert 0.15 <= count / len(KEYS) <= 0.35
