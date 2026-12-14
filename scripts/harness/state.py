"""Atomic versioned task state and idempotent local events.

The command line layer can build on TaskStore without owning persistence. A task
document contains its projection and event ledger in one atomic replacement so
recovery never combines state from one generation with events from another.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import uuid
import time
from contextlib import contextmanager
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, NamedTuple

SCHEMA_VERSION = 1
_CAPABILITY_STATES = {"available", "unavailable", "unknown"}


class HarnessError(RuntimeError):
    """Invalid, stale, or conflicting harness state."""


class Capability(namedtuple("CapabilityFields", "name status evidence")):
    __slots__ = ()

    def __new__(cls, name: str, status: str, evidence: str | None = None):
        if not name or status not in _CAPABILITY_STATES:
            raise ValueError("capability requires a name and known status")
        return super().__new__(cls, name, status, evidence)

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "evidence": self.evidence}


class RecoveryResult(NamedTuple):
    recoverable: bool
    reason: str
    state: dict[str, Any] | None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def fingerprint(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@contextmanager
def _locked(path: Path, timeout: float = 5.0) -> Iterator[None]:
    """Advisory cross-process lock; lock file is stable and never deleted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b")
    try:
        try:
            import fcntl
        except ImportError:  # pragma: no cover - Windows portability path
            import msvcrt
            deadline = time.monotonic() + timeout
            while True:
                try:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise HarnessError("timed out waiting for task lock")
                    time.sleep(0.01)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise HarnessError("timed out waiting for task lock")
                    time.sleep(0.01)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    finally:
        stream.close()


class TaskStore:
    """Single-writer task store with version checks and append-only events."""

    def __init__(self, root: Path | str, task_id: str):
        if not task_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", task_id):
            raise ValueError("task_id must be a single safe path component")
        self.root = Path(root)
        self.task_id = task_id
        self.path = self.root / task_id / "state.json"
        self.lock_path = self.root / task_id / ".state.json.lock"

    def _ensure_safe_paths(self) -> None:
        try:
            if self.path.parent.exists() and not stat.S_ISDIR(self.path.parent.lstat().st_mode):
                raise HarnessError("task directory is not a regular directory")
            if self.path.exists() or self.path.is_symlink():
                if not stat.S_ISREG(self.path.lstat().st_mode):
                    raise HarnessError("task state is not a regular file")
        except OSError as exc:
            raise HarnessError("task state path is unavailable") from exc

    def create(self, *, run_id: str, base_commit: str | None,
               initial_changes: list[str], policy_version: str,
               capabilities: Mapping[str, Capability | Mapping[str, Any]],
               allowed_paths: list[str], tier: str = "unknown",
               requirements: list[str] | None = None,
               initial_fields: dict | None = None, start_event: dict | None = None) -> dict[str, Any]:
        if not run_id or not policy_version:
            raise ValueError("run_id and policy_version are required")
        caps: dict[str, dict[str, Any]] = {}
        for name, item in capabilities.items():
            value = item.as_dict() if isinstance(item, Capability) else dict(item)
            status = value.get("status", "unknown")
            if status not in _CAPABILITY_STATES:
                raise ValueError(f"invalid capability status for {name}")
            caps[name] = {"status": status, "evidence": value.get("evidence")}
        state = {
            "schema_version": SCHEMA_VERSION, "task_id": self.task_id,
            "generation": 1, "run_id": run_id, "base_commit": base_commit,
            "initial_changes": sorted(set(initial_changes)),
            "policy_version": policy_version, "capabilities": caps,
            "allowed_paths": sorted(set(allowed_paths)), "tier": tier,
            "requirements": list(requirements or []), "status": "active",
            "created_at": _now(), "updated_at": _now(), "events": [],
            "last_event_id": None,
        }
        # One atomic start. A crash must never leave an active task without its scope.
        if initial_fields:
            if state.keys() & initial_fields.keys():
                raise ValueError("cannot replace reserved task fields")
            state.update(initial_fields)
        if start_event is not None:
            event_id = f"{run_id}:start"
            state["events"].append({"event_id": event_id, "kind": "start",
                                    "at": state["created_at"], "payload": start_event})
            state["last_event_id"] = event_id
        self._ensure_safe_paths()
        with _locked(self.lock_path):
            legacy = {}
            if self.path.exists():
                try:
                    legacy = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise HarnessError("existing task state is unreadable") from exc
                if not isinstance(legacy, dict):
                    raise HarnessError("existing task state must be an object")
                if "execution_harness" in legacy:
                    raise HarnessError("task harness state already exists")
            self._write(state)
        return state

    def load(self) -> dict[str, Any]:
        self._ensure_safe_paths()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise HarnessError("task start record is missing") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise HarnessError("task state is unreadable") from exc
        if not isinstance(raw, dict):
            raise HarnessError("task state root must be an object")
        state = raw.get("execution_harness", raw)
        self._validate(state)
        return state

    def append_event(self, event_id: str, kind: str, payload: Mapping[str, Any],
                     *, expected_generation: int | None = None) -> dict[str, Any]:
        if not event_id or not kind:
            raise ValueError("event_id and kind are required")
        with _locked(self.lock_path):
            state = self.load()
            if expected_generation is not None and state["generation"] != expected_generation:
                raise HarnessError("state generation conflict")
            for event in state["events"]:
                if event["event_id"] == event_id:
                    return state
            event = {"event_id": event_id, "kind": kind,
                     "at": _now(), "payload": dict(payload)}
            state["events"].append(event)
            state["last_event_id"] = event_id
            state["generation"] += 1
            state["updated_at"] = event["at"]
            if kind == "finish":
                # Completion is explicitly an observation, never inferred on resume.
                state["status"] = str(payload.get("status", "unverified"))
            elif kind in {"failure", "recovery_stale"}:
                state["status"] = "blocked"
            self._write(state)
            return state

    def update(self, changes: Mapping[str, Any], *, expected_generation: int) -> dict[str, Any]:
        """Update projection fields from the main harness entry point only."""
        protected = {"schema_version", "task_id", "generation", "events",
                     "created_at", "last_event_id"}
        if protected.intersection(changes):
            raise ValueError("immutable state fields cannot be updated")
        if changes.get("status") in {"verified", "passed"}:
            raise ValueError("completion status must be recorded by a finish event")
        with _locked(self.lock_path):
            state = self.load()
            if state["generation"] != expected_generation:
                raise HarnessError("state generation conflict")
            state.update(changes)
            state["generation"] += 1
            state["updated_at"] = _now()
            self._write(state)
            return state

    def _write(self, state: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_name = self.path.with_name(".harness-state-" + uuid.uuid4().hex)
        fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                raw = {}
                if self.path.exists():
                    try:
                        existing = json.loads(self.path.read_text(encoding="utf-8"))
                        if isinstance(existing, dict):
                            raw = existing
                    except (OSError, json.JSONDecodeError) as exc:
                        raise HarnessError("existing task state is unreadable") from exc
                raw["execution_harness"] = state
                json.dump(raw, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, self.path)
            try:
                dir_fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:  # Some filesystems do not support directory fsync.
                pass
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def _validate(self, state: Any) -> None:
        if not isinstance(state, dict) or state.get("schema_version") != SCHEMA_VERSION:
            raise HarnessError("unsupported or malformed task state")
        if (state.get("task_id") != self.task_id or not isinstance(state.get("events"), list)
                or not isinstance(state.get("run_id"), str) or not state.get("run_id")
                or not isinstance(state.get("requirements"), list)
                or not isinstance(state.get("allowed_paths"), list)
                or not isinstance(state.get("status"), str)):
            raise HarnessError("task state identity or event ledger is invalid")
        if not isinstance(state.get("generation"), int) or state["generation"] < 1:
            raise HarnessError("task state generation is invalid")
        seen: set[str] = set()
        for event in state["events"]:
            event_id = event.get("event_id") if isinstance(event, dict) else None
            if (not isinstance(event_id, str) or not event_id or event_id in seen
                    or not isinstance(event.get("kind"), str)
                    or not isinstance(event.get("payload"), dict)):
                raise HarnessError("duplicate or malformed event in task state")
            seen.add(event_id)


def recover_task(store: TaskStore, *, run_id: str, current_fingerprint: str,
                 policy_version: str, required_requirements: list[str]) -> RecoveryResult:
    """Validate an interrupted run; never infer success from disconnected evidence."""
    try:
        state = store.load()
    except HarnessError as exc:
        return RecoveryResult(False, str(exc), None)
    if state["run_id"] != run_id:
        return RecoveryResult(False, "run_id_mismatch", state)
    if state["policy_version"] != policy_version:
        return RecoveryResult(False, "policy_version_changed", state)
    known = {event["event_id"] for event in state["events"]}
    if state.get("evidence_event_id") and state["evidence_event_id"] not in known:
        return RecoveryResult(False, "unlinked_evidence", state)
    if state.get("change_fingerprint") != current_fingerprint:
        return RecoveryResult(False, "change_fingerprint_changed", state)
    missing = set(required_requirements) - set(state.get("requirements", []))
    if missing:
        return RecoveryResult(False, "required_items_changed", state)
    if state.get("status") in {"verified", "passed"} and not any(
            event.get("kind") == "finish" for event in state["events"]):
        return RecoveryResult(False, "completion_without_finish_event", state)
    return RecoveryResult(True, "resume_allowed", state)
