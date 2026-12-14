"""Select known, deterministic repository test commands and safe fallbacks."""
from __future__ import annotations
from pathlib import Path
from .profiles import PROFILES, detect_profiles

def select_tests(root: Path, impact: dict, tier: str) -> dict:
    profiles = impact.get("profiles") or detect_profiles(root, impact.get("code", []))
    selected = []
    for name in profiles:
        profile = PROFILES[name]
        command = profile["command"]
        if command and name == "python":
            related = ([] if impact.get("risk") == "UNKNOWN" else
                       [path for path in impact.get("related_tests", []) if (root / path).is_file()])
            if related:
                modules = [path[:-3].replace("/", ".") for path in related if path.endswith(".py")]
                selected.append({"profile": name, "command": ["python3", "-m", "unittest", *modules],
                                 "reason": "local_related_tests", "tests": related})
                selected_fallback = ["python3", "-m", "unittest", "discover", "-s", "scripts"]
            elif (root / "scripts").is_dir():
                # Unknown local coverage widens to the repository's unittest suite.
                selected.append({"profile": name, "command": ["python3", "-m", "unittest", "discover", "-s", "scripts"],
                                 "reason": "repository_wide_fallback"})
        elif command:
            selected.append({"profile": name, "command": list(command), "reason": "profile_standard_command"})
    if not selected:
        return {"status": "unavailable", "commands": [], "reason": "no_safe_profile_command",
                "fallback": "manual targeted verification required"}
    result = {"status": "selected", "commands": selected,
            "reason": "affected_profile_standard_tests", "tier": tier}
    if 'selected_fallback' in locals():
        result["fallback_command"] = selected_fallback
    return result
