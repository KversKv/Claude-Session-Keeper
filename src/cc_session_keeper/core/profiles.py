from __future__ import annotations

import json
from typing import Any

from .models import Profile


class ProfileStore:
    """Persist profiles through a QSettings-compatible adapter."""

    PROFILES_KEY = "profiles/items"
    LAST_KEY = "profiles/last"
    RECENT_KEY = "profiles/recent_roots"

    def __init__(self, settings: Any) -> None:
        self.settings = settings

    def list_profiles(self) -> list[Profile]:
        raw = self.settings.value(self.PROFILES_KEY, "[]")
        try:
            data = json.loads(str(raw))
            profiles = [Profile.from_dict(item) for item in data]
            return sorted(profiles, key=lambda item: item.name.casefold())
        except (TypeError, ValueError, json.JSONDecodeError):
            return []

    def get(self, profile_id: str) -> Profile | None:
        return next(
            (item for item in self.list_profiles() if item.profile_id == profile_id),
            None,
        )

    def find_by_root(self, root: str) -> Profile | None:
        from .paths import normalized_compare_key

        key = normalized_compare_key(root)
        return next(
            (
                item
                for item in self.list_profiles()
                if normalized_compare_key(item.root) == key
            ),
            None,
        )

    def save(self, profile: Profile) -> Profile:
        profiles = [
            item
            for item in self.list_profiles()
            if item.profile_id != profile.profile_id
        ]
        profiles.append(profile)
        self.settings.setValue(
            self.PROFILES_KEY,
            json.dumps([item.to_dict() for item in profiles], ensure_ascii=False),
        )
        self.settings.sync()
        self.add_recent(profile.root)
        self.set_last(profile.profile_id)
        return profile

    def delete(self, profile_id: str) -> None:
        profiles = [
            item for item in self.list_profiles() if item.profile_id != profile_id
        ]
        self.settings.setValue(
            self.PROFILES_KEY,
            json.dumps([item.to_dict() for item in profiles], ensure_ascii=False),
        )
        if self.last_profile_id() == profile_id:
            self.settings.setValue(
                self.LAST_KEY, profiles[0].profile_id if profiles else ""
            )
        self.settings.sync()

    def last_profile_id(self) -> str:
        return str(self.settings.value(self.LAST_KEY, "") or "")

    def set_last(self, profile_id: str) -> None:
        self.settings.setValue(self.LAST_KEY, profile_id)
        self.settings.sync()

    def recent_roots(self) -> list[str]:
        raw = self.settings.value(self.RECENT_KEY, "[]")
        try:
            values = json.loads(str(raw))
            return [str(item) for item in values if isinstance(item, str)]
        except (TypeError, ValueError, json.JSONDecodeError):
            return []

    def add_recent(self, root: str) -> None:
        from .paths import normalized_compare_key

        roots = [root]
        key = normalized_compare_key(root)
        roots.extend(
            item for item in self.recent_roots() if normalized_compare_key(item) != key
        )
        self.settings.setValue(
            self.RECENT_KEY, json.dumps(roots[:10], ensure_ascii=False)
        )
        self.settings.sync()
