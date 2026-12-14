"""Conservative local impact and interface contract checks."""
from __future__ import annotations

from pathlib import Path
import ast
from .profiles import detect_profiles

CONTRACT_SUFFIXES = {".pyi", ".proto", ".sql", ".toml", ".yaml", ".yml", ".json", ".ts", ".tsx", ".java", ".go", ".rs"}
CODE_SUFFIXES = {".py", ".pyi", ".rs", ".go", ".ts", ".tsx", ".js", ".java", ".sql"}
SOURCE_SUFFIXES = CODE_SUFFIXES | {".c", ".h", ".cc", ".cpp", ".hpp", ".rb", ".php",
                                  ".swift", ".kt", ".scala", ".cs"}

def analyze(root: Path, paths: list[str], tier: str) -> dict:
    profiles = detect_profiles(root, paths)
    code = [p for p in paths if Path(p).suffix.lower() in CODE_SUFFIXES and
            not ("/test" in p.lower() or Path(p).name.startswith("test_"))]
    contracts = [p for p in paths if Path(p).suffix.lower() in CONTRACT_SUFFIXES or
                 Path(p).name in {"pyproject.toml", "Cargo.toml", "go.mod", "package.json"} or
                 (Path(p).suffix.lower() == ".py" and not
                  ("/test" in p.lower() or Path(p).name.startswith("test_")))]
    docs = [p for p in paths if Path(p).suffix.lower() in {".md", ".rst", ".txt"}]
    tests = [p for p in paths if "/test" in p.lower() or Path(p).name.startswith("test_")]
    unsupported_source = [p for p in paths if Path(p).suffix.lower() in SOURCE_SUFFIXES - CODE_SUFFIXES]
    unknown = bool((code and not profiles) or unsupported_source)
    modules = sorted({str(Path(path).parent) for path in code})
    related_tests: set[str] = set(tests)
    limitations = ["unsupported_language_or_profile"] if unknown else []
    if "python" in profiles:
        for path in code:
            source = root / path
            parent = source.parent
            if not source.is_file():
                continue
            try:
                tree = ast.parse(source.read_text(encoding="utf-8"), filename=path)
            except (OSError, UnicodeDecodeError, SyntaxError):
                limitations.append(f"python_parse_unavailable:{path}")
                continue
            stems = {source.stem, source.stem.removeprefix("__")}
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    stems.update(alias.name.rsplit(".", 1)[-1] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    stems.add(node.module.rsplit(".", 1)[-1])
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"__import__", "exec", "eval"}:
                    limitations.append(f"dynamic_python_dependency:{path}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
                    limitations.append(f"dynamic_python_dependency:{path}")
            # Local peers only: do not build a repository-wide graph for S/M.
            try:
                peers = list(parent.glob("*.py"))
            except OSError:
                peers = []
            if len(peers) > 200:
                peers = peers[:200]
                limitations.append(f"local_module_scan_capped:{parent}")
            for peer in peers:
                if peer == source or peer.stem not in stems:
                    continue
                modules.append(str(peer.parent))
            # L/XL may inspect reverse local imports when multiple edited modules
            # cross a package boundary. S/M stay strictly local.
            if tier in {"L", "XL"} and len(modules) > 1:
                for peer in peers:
                    if peer == source:
                        continue
                    try:
                        peer_tree = ast.parse(peer.read_text(encoding="utf-8"), filename=str(peer))
                    except (OSError, UnicodeDecodeError, SyntaxError):
                        limitations.append(f"python_dependency_parse_unavailable:{peer}")
                        continue
                    imports = {alias.name.rsplit(".", 1)[-1] for node in ast.walk(peer_tree)
                               if isinstance(node, ast.Import) for alias in node.names}
                    imports.update(node.module.rsplit(".", 1)[-1] for node in ast.walk(peer_tree)
                                   if isinstance(node, ast.ImportFrom) and node.module)
                    if source.stem in imports:
                        modules.append(str(peer.parent))
                        if "test" in peer.name:
                            related_tests.add(str(peer.relative_to(root)))
            stem = source.stem
            related_tests.update(str(candidate.relative_to(root)) for pattern in
                                 (f"scripts/test_*{stem}*.py", f"tests/test_*{stem}*.py")
                                 for candidate in root.glob(pattern))
            if path.startswith("scripts/harness/") or path.startswith("scripts/router/") or path == "scripts/run_harness.py":
                related_tests.add("scripts/test_harness_runtime.py")
                related_tests.add("scripts/test_harness_state.py")
    modules = sorted(set(modules))
    unknown = bool(unknown or limitations)
    relation = "repository" if unknown else "local"
    graph = ("not_requested" if tier in {"S", "M"} else
             "widened_repository_required" if unknown else "local_reverse_dependency_scan")
    return {"profiles": profiles, "code": code, "contract_candidates": contracts,
            "documentation": docs, "test_changes": tests, "affected_modules": modules,
            "related_tests": sorted(related_tests), "impact": relation,
            "risk": "UNKNOWN" if unknown else "LOW", "analysis_limitations": limitations,
            "full_graph": graph}
