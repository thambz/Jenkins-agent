"""
tools/state_manager.py — Redis-backed state store
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import redis

from config.settings import settings
from utils.logger import logger


class StateManager:

    def __init__(self):
        self._r = redis.from_url(settings.redis_url, decode_responses=True)

    def save_job(self, channel: str, job_name: str, build_number: int, triggered_by: str):
        key = f"job:{channel}:{job_name}"
        self._r.setex(key, settings.redis_ttl_seconds, json.dumps({
            "job_name": job_name,
            "build_number": build_number,
            "triggered_by": triggered_by,
            "channel": channel,
        }))

    def get_job(self, channel: str, job_name: str) -> Optional[Dict[str, Any]]:
        raw = self._r.get(f"job:{channel}:{job_name}")
        return json.loads(raw) if raw else None

    def delete_job(self, channel: str, job_name: str):
        self._r.delete(f"job:{channel}:{job_name}")

    def append_message(self, channel: str, role: str, content: str):
        key = f"history:{channel}"
        history = self.get_history(channel)
        history.append({"role": role, "content": content})
        history = history[-20:]
        self._r.setex(key, settings.redis_ttl_seconds, json.dumps(history))

    def get_history(self, channel: str) -> List[Dict[str, str]]:
        raw = self._r.get(f"history:{channel}")
        return json.loads(raw) if raw else []

    def clear_history(self, channel: str):
        self._r.delete(f"history:{channel}")

    # ── Active thread tracking ──────────────────────────────────
    def activate_thread(self, thread_name: str, space_name: str, ttl: int = 300):
        """Mark a thread as active for bot auto-reply (default 5 min TTL)."""
        key = f"active_thread:{thread_name}"
        self._r.setex(key, ttl, space_name)

    def is_thread_active(self, thread_name: str) -> bool:
        """Check if bot should auto-reply in this thread."""
        return self._r.exists(f"active_thread:{thread_name}") > 0

    def deactivate_thread(self, thread_name: str):
        self._r.delete(f"active_thread:{thread_name}")

    def ping(self) -> bool:
        try:
            return self._r.ping()
        except Exception:
            return False


state_manager = StateManager()
