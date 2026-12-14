"""Declarative language profiles. No repository-provided shell is evaluated."""
from __future__ import annotations
from pathlib import Path

PROFILES = {
    "python": {"markers": ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"),
               "tests": ("scripts/test_*.py", "tests/test_*.py"),
               "command": ("python", "-m", "unittest", "discover", "-s", "scripts")},
    "rust": {"markers": ("Cargo.toml",), "tests": ("tests/",), "command": ("cargo", "test", "--workspace")},
    "go": {"markers": ("go.mod",), "tests": ("*_test.go",), "command": ("go", "test", "-json", "./...")},
    "typescript": {"markers": ("tsconfig.json", "package.json"), "tests": ("*.test.ts", "*.spec.ts"), "command": ("npx", "--no-install", "tsc", "--noEmit")},
    "java": {"markers": ("pom.xml", "build.gradle", "build.gradle.kts"), "tests": ("src/test/",), "command": None},
}

def detect_profiles(root, paths=()):
    candidates = set(paths)
    candidates.update(PROFILES_MARKERS(root))
    detected = [name for name, profile in PROFILES.items()
            if any(marker in candidates or (root / marker).exists() for marker in profile["markers"])]
    if any(Path(name).suffix == ".py" for name in candidates) and "python" not in detected:
        detected.append("python")
    return detected

def PROFILES_MARKERS(root):
    return [name for profile in PROFILES.values() for name in profile["markers"] if (root / name).exists()]
