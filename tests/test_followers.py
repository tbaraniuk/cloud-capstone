from capstone.replication.followers import Followers


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make(timeout=10):
    clock = Clock()
    return Followers(timeout, clock), clock


def test_request_records_offset():
    followers, _ = make()
    assert followers.request("f1", 5)
    assert followers.request("f2", 3)
    assert followers.request("f1", 6)
    assert followers.offsets() == {"f1": 6, "f2": 3}


def test_offset_can_go_back():
    followers, _ = make()
    followers.request("f1", 5)
    followers.request("f1", 0)
    assert followers.offsets() == {"f1": 0}


def test_third_follower_rejected():
    followers, _ = make()
    followers.request("f1", 1)
    followers.request("f2", 1)
    assert not followers.request("f3", 1)
    assert followers.request("f2", 2)
    assert followers.offsets() == {"f1": 1, "f2": 2}


def test_silent_follower_expires():
    followers, clock = make(timeout=10)
    followers.request("f1", 1)
    followers.request("f2", 1)
    clock.now = 10
    assert followers.expire() == []  # not longer than the timeout
    clock.now = 11
    followers.request("f2", 2)  # f2 is alive
    assert followers.expire() == ["f1"]
    assert followers.offsets() == {"f2": 2}


def test_new_address_joins_after_expiry():
    followers, clock = make(timeout=10)
    followers.request("old", 1)
    followers.request("f2", 1)
    assert not followers.request("new", 1)  # the old address is still in the list
    clock.now = 11
    followers.request("f2", 1)
    followers.expire()
    assert followers.request("new", 1)
    assert followers.offsets() == {"f2": 1, "new": 1}


def test_list_starts_empty():
    followers, _ = make()
    assert followers.offsets() == {}
    followers.request("f1", 7)
    assert followers.offsets() == {"f1": 7}
