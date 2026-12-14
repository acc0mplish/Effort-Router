"""Git-backed path ownership and change snapshots."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .state import fingerprint


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise RuntimeError(f"git {' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result.stdout


def working_tree(root: Path) -> tuple[str, list[str]]:
    """Read the baseline commit and dirty set from the same Git observation."""
    status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain=v2", "--branch", "-z",
         "--no-renames", "--untracked-files=all"], capture_output=True)
    if status.returncode:
        raise RuntimeError(status.stderr.decode("utf-8", "replace").strip())
    paths = set()
    head = None
    for row in status.stdout.split(b"\0"):
        if row.startswith(b"# branch.oid "):
            head = row[13:].decode("ascii")
        elif row and not row.startswith(b"# "):
            fields = {b"1": 8, b"u": 10, b"?": 1}.get(row[:1])
            if not fields:
                raise RuntimeError("unrecognized Git status record")
            paths.add(row.split(b" ", fields)[-1].decode("utf-8", "surrogateescape"))
    if not head or head == "(initial)":
        raise RuntimeError("a committed baseline is required")
    return head, sorted(paths)


def changed_paths(root: Path, base: str = "HEAD") -> list[str]:
    if base == "HEAD":
        return working_tree(root)[1]

    def names(*args: str) -> set[str]:
        result = subprocess.run(["git", "-C", str(root), *args], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False)
        if result.returncode:
            raise RuntimeError(f"git {' '.join(args[:2])} failed: " +
                               result.stderr.decode("utf-8", "replace").strip())
        fields = [part.decode("utf-8", "surrogateescape") for part in result.stdout.split(b"\0") if part]
        if args[0] == "ls-files":
            return set(fields)
        # --name-status -z uses status, old path, new path for rename/copy records.
        paths: set[str] = set()
        index = 0
        while index < len(fields):
            item = fields[index]
            if item.startswith(("R", "C")) and item[1:].isdigit() and index + 2 < len(fields):
                paths.update(fields[index + 1:index + 3]); index += 3
            elif item[:1] in {"A", "D", "M", "T", "U", "X", "B"} and index + 1 < len(fields):
                paths.add(fields[index + 1]); index += 2
            else:
                paths.add(item); index += 1
        return paths
    return sorted(names("diff", "--name-status", "-z", "--find-renames", base, "--") |
                  names("diff", "--cached", "--name-status", "-z", "--find-renames", base, "--") |
                  names("ls-files", "--others", "--exclude-standard", "-z"))


def snapshot(root: Path, paths: list[str]) -> dict:
    items = []
    root = root.resolve()
    for name in sorted(set(paths)):
        path = (root / name).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            items.append({"path": name, "state": "outside_root"})
            continue
        if path.is_file():
            import hashlib
            items.append({"path": name, "state": "file", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        elif path.exists():
            items.append({"path": name, "state": "other"})
        else:
            items.append({"path": name, "state": "deleted"})
    return {"paths": sorted(set(paths)), "fingerprint": fingerprint(items), "items": items}


def task_changes(root: Path, base: str, initial: dict) -> list[str]:
    """Return files that differ from the start snapshot, excluding untouched prior edits."""
    candidates = sorted(set(changed_paths(root, base)) | set(initial.get("paths", [])))
    before = {item["path"]: item for item in initial.get("items", [])}
    current = snapshot(root, candidates)
    now = {item["path"]: item for item in current["items"]}
    return sorted(path for path in candidates if before.get(path) != now.get(path))


def check_scope(allowed: list[str], actual: list[str], root: Path | None = None) -> dict:
    # Exact files and explicit directory prefixes are allowed; empty allowlist is not unrestricted.
    outside = []
    for path in actual:
        safe = path.replace("\\", "/")
        components = safe.split("/")
        if safe.startswith("/") or ".." in components:
            outside.append(path)
        elif root is not None:
            try:
                (root / safe).resolve().relative_to(root.resolve())
            except ValueError:
                outside.append(path)
                continue
            except OSError:
                outside.append(path)
                continue
            if not any(safe == item.rstrip("/") or item.endswith("/") and safe.startswith(item)
                       for item in allowed):
                outside.append(path)
        elif not any(safe == item.rstrip("/") or item.endswith("/") and safe.startswith(item)
                     for item in allowed):
            outside.append(path)
    return {"status": "allowed" if not outside else "scope_violation",
            "allowed_paths": list(allowed), "actual_paths": list(actual), "outside": outside}
