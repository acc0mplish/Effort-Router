"""Inspect changed contract files and compare Python public signatures."""
from __future__ import annotations
import ast
import json
from pathlib import Path
import subprocess
import tomllib

def _python_api(source: str, filename: str) -> dict[str, str]:
    tree = ast.parse(source, filename=filename)
    api = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
            if isinstance(node, ast.ClassDef):
                members = {member.name: ast.dump(member.args, include_attributes=False) +
                           ":" + ast.dump(member.returns, include_attributes=False) if member.returns else ast.dump(member.args, include_attributes=False)
                           for member in node.body if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and not member.name.startswith("_")}
                api[node.name] = json.dumps({"bases": [ast.dump(base, include_attributes=False) for base in node.bases],
                                             "members": members}, sort_keys=True)
            else:
                api[node.name] = ast.dump(node.args, include_attributes=False) + ":" + (ast.dump(node.returns, include_attributes=False) if node.returns else "")
    return api

def check_contracts(impact: dict, root: Path | None = None, base: str | None = None) -> dict:
    paths = impact.get("contract_candidates", [])
    checked = []
    unresolved = []
    errors = []
    api_changes = []
    for name in paths:
        target = (root / name) if root is not None else None
        if target is None:
            unresolved.append(name); continue
        suffix = target.suffix.lower()
        if not target.exists() and suffix in {".py", ".pyi"} and base and root is not None:
            previous = subprocess.run(["git", "-C", str(root), "show", f"{base}:{name}"],
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
            if previous.returncode == 0:
                try:
                    old_api = _python_api(previous.stdout.decode("utf-8", "replace"), name)
                    api_changes.extend({"path": name, "symbol": symbol, "change": "removed"}
                                       for symbol in sorted(old_api))
                    checked.append({"path": name, "check": "python_public_api", "status": "PASSED",
                                    "symbols_checked": sorted(old_api)})
                except SyntaxError:
                    errors.append({"path": name, "error": "SyntaxError"})
            else:
                unresolved.append(name)
            continue
        if not target.exists():
            unresolved.append(name); continue
        try:
            if suffix == ".json":
                json.loads(target.read_text(encoding="utf-8"))
                checked.append({"path": name, "check": "json_parse", "status": "PASSED"})
            elif suffix == ".toml":
                tomllib.loads(target.read_text(encoding="utf-8"))
                checked.append({"path": name, "check": "toml_parse", "status": "PASSED"})
            elif suffix in {".py", ".pyi"}:
                current = target.read_text(encoding="utf-8")
                now = _python_api(current, name)
                previous = {}
                if base:
                    old = subprocess.run(["git", "-C", str(root), "show", f"{base}:{name}"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
                    if old.returncode == 0:
                        previous = _python_api(old.stdout.decode("utf-8", "replace"), name)
                changed = sorted(key for key in set(previous) | set(now) if previous.get(key) != now.get(key))
                api_changes.extend({"path": name, "symbol": key,
                                    "change": "added" if key not in previous else "removed" if key not in now else "signature_or_body_changed"}
                                   for key in changed)
                checked.append({"path": name, "check": "python_public_api", "status": "PASSED",
                                "symbols_checked": sorted(set(previous) | set(now))})
            else:
                unresolved.append(name)
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as exc:
            errors.append({"path": name, "error": type(exc).__name__})
    status = "FAILED" if errors else "INCOMPLETE" if unresolved or api_changes else "PASSED"
    required = bool(paths)
    return {"status": status if required else "not_required",
            "changed_contract_candidates": paths,
            "checked": checked, "unresolved": unresolved, "parse_errors": errors,
            "public_api_changes": api_changes,
            "reason": "interface_or_schema_candidate_changed" if required else "no_contract_candidate_changed"}
