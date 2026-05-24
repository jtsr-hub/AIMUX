"""Persistent cooldown state for models and providers."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from aimux.config import cooldown_config
from aimux.paths import COOLDOWNS_PATH
from aimux.types import CooldownRecord, FailureInfo, FailureType, ModelProfile


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_iso_datetime(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


class CooldownManager:
    def __init__(self, config: dict[str, Any], cache_path: Path = COOLDOWNS_PATH) -> None:
        self.config = cooldown_config(config)
        self.cache_path = cache_path
        self.records: list[CooldownRecord] = []
        if bool(self.config.get("persist", True)):
            self.load()

    def load(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self.records = [CooldownRecord(**item) for item in data if isinstance(item, dict)]
        self.prune_expired()

    def save(self) -> None:
        if not bool(self.config.get("persist", True)):
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        data = [record.__dict__ for record in self.list_active()]
        self.cache_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def list_active(self) -> list[CooldownRecord]:
        now = utc_now()
        return [record for record in self.records if parse_iso_datetime(record.until) > now]

    def prune_expired(self) -> None:
        self.records = self.list_active()

    def clear(self, key: str | None = None) -> int:
        before = len(self.records)
        if key is None:
            self.records = []
        else:
            self.records = [record for record in self.records if record.key != key and record.source_model != key]
        self.save()
        return before - len(self.records)

    def is_model_available(self, model_id: str) -> bool:
        return not any(record.scope == "model" and record.key == model_id for record in self.list_active())

    def is_provider_available(self, provider: str) -> bool:
        return not any(record.scope == "provider" and record.key == provider for record in self.list_active())

    def is_available(self, model: ModelProfile) -> bool:
        return self.is_model_available(model.id) and self.is_provider_available(model.provider)

    def duration_minutes(self, failure_type: FailureType, scope: str) -> int | None:
        if failure_type == FailureType.RATE_LIMIT:
            return 15 if scope == "model" else int(self.config.get("rate_limit_minutes", 30))
        if failure_type == FailureType.QUOTA_EXCEEDED:
            return int(self.config.get("quota_exceeded_minutes", 240))
        if failure_type == FailureType.USAGE_LIMIT:
            return int(self.config.get("usage_limit_minutes", 240))
        if failure_type == FailureType.AUTH_ERROR:
            return int(self.config.get("auth_error_minutes", 1440))
        if failure_type == FailureType.MODEL_UNAVAILABLE:
            return int(self.config.get("model_unavailable_minutes", 30))
        if failure_type == FailureType.INVALID_MODEL_NAME:
            return int(self.config.get("invalid_model_name_minutes", 1440))
        return None

    def apply_failure(self, model: ModelProfile, failure_info: FailureInfo) -> CooldownRecord | None:
        if failure_info.failure_type in {
            FailureType.USER_CANCELLED,
            FailureType.UNKNOWN,
            FailureType.CONTEXT_TOO_LARGE,
            FailureType.TOOL_NOT_FOUND,
            FailureType.PERMISSION_DENIED,
        }:
            return None
        scope = model.cooldown_scope
        if failure_info.failure_type in {FailureType.AUTH_ERROR, FailureType.QUOTA_EXCEEDED, FailureType.USAGE_LIMIT}:
            scope = "provider" if model.cooldown_scope == "provider" else "model"
        if failure_info.failure_type in {FailureType.MODEL_UNAVAILABLE, FailureType.INVALID_MODEL_NAME}:
            scope = "model"
        minutes = self.duration_minutes(failure_info.failure_type, scope)
        if minutes is None:
            return None
        now = utc_now()
        until_dt = now + dt.timedelta(minutes=minutes)
        if failure_info.reset_at is not None and failure_info.reset_at > now:
            until_dt = failure_info.reset_at
        key = model.provider if scope == "provider" else model.id
        record = CooldownRecord(
            scope=scope,
            key=key,
            reason=failure_info.failure_type.value,
            started_at=now.isoformat(),
            until=until_dt.isoformat(),
            source_model=model.id,
            message_excerpt=failure_info.message_excerpt[:500],
        )
        self.records = [existing for existing in self.records if not (existing.scope == scope and existing.key == key)]
        self.records.append(record)
        self.save()
        return record


__all__ = ["CooldownManager", "utc_now", "parse_iso_datetime"]
