from __future__ import annotations

from cc_session_keeper.core.models import Profile
from cc_session_keeper.core.profiles import ProfileStore


class MemorySettings:
    def __init__(self) -> None:
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value) -> None:
        self.data[key] = value

    def sync(self) -> None:
        return None


def test_profile_persistence_and_recent_list() -> None:
    settings = MemorySettings()
    store = ProfileStore(settings)
    first = store.save(Profile(name="本机", root="root-a"))
    second = store.save(Profile(name="服务器", root="root-b"))
    assert store.last_profile_id() == second.profile_id
    assert store.get(first.profile_id).name == "本机"
    assert store.recent_roots() == ["root-b", "root-a"]
    store.delete(second.profile_id)
    assert store.get(second.profile_id) is None
    assert store.last_profile_id() == first.profile_id
