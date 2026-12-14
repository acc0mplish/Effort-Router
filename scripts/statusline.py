"""Live supervision footer. No network, model calls or dashboard server."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import subprocess
import time
import unicodedata

HOSTS = ("pi", "omp", "claude", "codex", "agy")
URI = "ui://effort-router/supervision"
TOOL = "supervision"
KEYS = ("failed", "working", "reviewing", "waiting", "completed", "cancelled")
LABELS = ("실패", "작업", "검수", "대기", "완료", "취소")
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
UNKNOWN = "Worker --"


def _cells(text):
    return sum(2 if c == "…" or unicodedata.east_asian_width(c) in ("W", "F") else 1
               for c in unicodedata.normalize("NFC", ANSI.sub("", text))
               if not unicodedata.combining(c) and not unicodedata.category(c).startswith("C"))


def _columns():
    if os.getenv("BO_WIDTH", "").isdigit():
        return int(os.environ["BO_WIDTH"])
    try:
        with open("CONOUT$" if os.name == "nt" else "/dev/tty", "wb", buffering=0) as tty:
            return os.get_terminal_size(tty.fileno()).columns
    except OSError:
        return int(os.environ["COLUMNS"]) if os.getenv("COLUMNS", "").isdigit() else 80


def _fit(width, *choices):
    return next((x for x in (*choices, "Worker …", "…", "") if _cells(x) <= width), "")


def _metrics(sample, now, *, parallel=True):
    if not isinstance(sample, dict) or sample.get("scope") != "host":
        return ""
    start, end = sample.get("sampled_at"), sample.get("expires_at")
    if not all(type(t) in (int, float) for t in (start, end)) or not start <= now < end:
        return ""
    busy, limit = sample.get("running_agents"), sample.get("effective_limit")
    cpu, mem = sample.get("cpu_percent"), sample.get("mem_percent")
    if not all(type(n) in (int, float) and 0 <= n <= 100 for n in (cpu, mem)):
        return ""
    prefix = ""
    if parallel and type(busy) is int and busy >= 0 and type(limit) is int and limit > 0:
        prefix = f"병렬 {busy}/{limit}  "
    return f"  |  {prefix}CPU {cpu:.0f}%  MEM {mem:.0f}%"


def _format(data, width, now, local=None):
    # Keep host values independent of task health, totals and slot accounting.
    reported = data.get("metrics")
    extra = _metrics(reported, now) or _metrics(local, now)
    cpu = _metrics(reported, now, parallel=False) or _metrics(local, now, parallel=False)
    if local is not None and not cpu:
        extra = cpu = "  |  CPU --  MEM --"
    unknown = _fit(width, UNKNOWN + cpu, UNKNOWN)
    if data.get("freshness") == "stale" or (data.get("valid_until") is not None and now > data["valid_until"]):
        age = max(0, int(now - data["as_of"]))
        return _fit(width, f"Worker -- 지연 {age}초" + cpu, f"Worker -- 지연 {age}초", "Worker -- 지연", UNKNOWN)
    if data.get("freshness", "fresh") != "fresh":
        return unknown
    counts = [data[k] for k in KEYS[:-1]] + [data.get("cancelled", 0)]
    total = data["total"]
    if (not all(type(n) is int and n >= 0 for n in [total, *counts]) or total != sum(counts)):
        return unknown
    active = data.get("active_workers")
    worker = f"Worker {active}" if type(active) is int and active >= 0 else UNKNOWN
    if total == 0:
        return _fit(width, worker + extra, worker + cpu, worker)
    labels = list(zip(LABELS, counts))
    if not counts[-1]:
        labels.pop()
    full = f"{worker}  |  과업 {total}  " + "  ".join(f"{label} {n}" for label, n in labels)
    compact = f"{worker} 과업{total} " + " ".join(f"{label[0]}{n}" for label, n in labels)
    return _fit(width, full + extra, full + cpu, compact + cpu if local is not None else full,
                full, compact, f"{worker} 과업{total} 실{counts[0]} …",
                f"{worker} 실{counts[0]} …", worker, str(active) if worker != UNKNOWN else "--")


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    return json.loads(raw)


def _snapshot(cwd, session=None):
    explicit = os.getenv("BO_STATUS_FILE")
    if explicit:
        return _read(Path(explicit))
    path = Path(cwd).resolve()
    base = path
    for candidate in (path, *path.parents):
        base = candidate
        folder = base / ".brain-off"
        if folder.is_symlink():
            raise ValueError
        if folder.is_dir():
            sessions = folder / "sessions"
            if sessions.exists():
                if not session or sessions.is_symlink() or not re.fullmatch(r"[\w.-]{1,128}", session):
                    raise ValueError
                return _read(sessions / (session + ".json"))
            return _read(folder / "status.json")
        if (base / ".git").exists() or (base / "docs/task-id").is_dir():
            break
    else:
        base = path
    from harness.observability import _current_batch, _session
    return _current_batch(base, os.getenv("BO_SESSION") or session or _session())


def _render(cwd, width, session=None):
    errors = (OSError, ImportError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RuntimeError)
    try:
        data = _snapshot(cwd, os.getenv("BO_SESSION") or session)
        if not isinstance(data, dict):
            raise ValueError("invalid snapshot")
    except errors:
        data = {"freshness": "unknown"}
    local = None
    if os.getenv("BO_HOST_METRICS") != "0":
        try:
            from host_metrics import _latest
            local = _latest() or {}
        except errors:
            local = {}
    now = time.time()
    try:
        return _format(data, width, now, local)
    except errors:
        return _format({"freshness": "unknown"}, width, now, local)


def _cwd(data):
    ws = data.get("workspace") or {}
    return ws.get("current_dir") or ws.get("cwd") or data.get("cwd") or ws.get("project_dir") or os.getcwd()


def _compact_tokens(value):
    if type(value) is not int or value < 0:
        return None
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M".replace(".0M", "M")
    if value >= 10_000:
        return f"{value / 1_000:.0f}k"
    if value >= 1_000:
        return f"{value / 1_000:.1f}k".replace(".0k", "k")
    return str(value)


def _branch(cwd):
    if not cwd:
        return None
    try:
        result = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
                                cwd=cwd, capture_output=True, text=True, errors="replace",
                                timeout=0.5)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _limit(account, item):
    minutes, label = (300, "5h") if item == "five-hour-limit" else (10080, "weekly")
    limits = account.get("rate_limits") or []
    snapshot = next((entry for entry in limits if entry.get("limit_id") == "codex"), None)
    if snapshot is None and len(limits) == 1:
        snapshot = limits[0]
    for key in ("primary_limit", "secondary_limit"):
        window = (snapshot or {}).get(key) or {}
        used = window.get("used_percent")
        if window.get("window_minutes") == minutes and type(used) in (int, float):
            return f"{label} {max(0, min(100, round(100 - used)))}% left"
    return None


def _codex_colors():
    # The MCP snapshot includes item IDs but omits the TUI color preference.
    try:
        import tomllib
        home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
        with (home / "config.toml").open("rb") as file:
            return tomllib.load(file).get("tui", {}).get("status_line_use_colors", False)
    except (ImportError, OSError, ValueError):
        return False


STATUS_COLORS = {
    "model": "model", "model-with-reasoning": "model", "reasoning": "model",
    "current-dir": "path", "project-name": "path", "git-branch": "branch",
    "permissions": "mode", "fast-mode": "mode", "five-hour-limit": "limit",
    "weekly-limit": "limit", "context-used": "usage", "context-remaining": "usage",
}


def _codex_item(state, item):
    thread = state.get("thread") or {}
    model = thread.get("model") or {}
    usage = thread.get("usage") or {}
    context = usage.get("context") or {}
    totals = usage.get("total") or {}
    app = state.get("app") or {}
    config = state.get("config") or {}
    account = state.get("account") or {}
    workspace = thread.get("workspace") or {}
    model_name = model.get("display_name")
    reasoning = model.get("reasoning_level")
    used_percent = context.get("used_percentage")
    if type(used_percent) not in (int, float):
        used, window = context.get("used_tokens"), context.get("context_window_size")
        if type(used) is int and type(window) is int and window > 0:
            used_percent = used * 100 / window
    if type(used_percent) in (int, float):
        used_percent = max(0, min(100, round(used_percent)))
    else:
        used_percent = None

    if item == "model":
        return model_name
    if item == "model-with-reasoning":
        return " ".join(str(value) for value in (model_name, reasoning) if value)
    if item == "reasoning":
        return reasoning
    if item == "current-dir":
        return workspace.get("cwd")
    if item == "git-branch":
        return _branch(workspace.get("cwd"))
    if item in ("five-hour-limit", "weekly-limit"):
        return _limit(account, item)
    if item == "project-name":
        path = workspace.get("cwd")
        return Path(path).name if isinstance(path, str) and path else None
    if item == "hostname":
        import socket
        return socket.gethostname()
    if item == "run-state":
        return (thread.get("agent") or {}).get("state")
    if item in ("permissions", "approval-mode"):
        key = "display_name" if item == "permissions" else "policy"
        section = thread.get("permissions" if item == "permissions" else "approval") or {}
        return section.get(key)
    if item == "context-used" and used_percent is not None:
        return f"Context {used_percent}% used"
    if item == "context-remaining" and used_percent is not None:
        return f"Context {100 - used_percent}% left"
    if item == "context-window-size":
        value = _compact_tokens(context.get("context_window_size"))
        return f"{value} window" if value else None
    if item in ("used-tokens", "total-input-tokens", "total-output-tokens"):
        if item == "total-input-tokens":
            value, suffix = totals.get("total_input_tokens"), "in"
        elif item == "total-output-tokens":
            value, suffix = totals.get("output_tokens"), "out"
        else:
            input_tokens, output_tokens = totals.get("total_input_tokens"), totals.get("output_tokens")
            value = input_tokens + output_tokens if type(input_tokens) is int and type(output_tokens) is int else None
            suffix = "used"
        value = _compact_tokens(value)
        return f"{value} {suffix}" if value else None
    if item == "thread-id":
        return thread.get("id")
    if item in ("thread-name", "thread-title"):
        return thread.get("name")
    if item == "codex-version":
        return app.get("cli_version")
    if item == "provider":
        return model.get("provider")
    if item == "profile":
        value = config.get("profile")
        return f"profile: {value}" if value else None
    if item == "fast-mode":
        return model.get("service_tier_display_name") or model.get("service_tier")
    if item == "daybreak":
        access = model.get("access_program")
        return f"Daybreak {'on' if access in ('daybreak_blue', 'daybreak_red') else 'off'}" if access else None
    if item == "raw-output" and app.get("display_mode") == "raw":
        return "raw output"
    if item == "workspace-headline":
        return (account.get("workspace") or {}).get("headline")
    if item in ("thread-credits", "estimated-thread-cost"):
        cost = usage.get("cost") or {}
        if item == "thread-credits":
            credits = cost.get("total_credits")
            return f"{credits:g} credits" if type(credits) in (int, float) else None
        dollars = cost.get("total_cost_usd")
        return f"${dollars:.4f}" if type(dollars) in (int, float) else None
    return None


def _codex_status_items(state):
    config = state.get("config") or {}
    items = config.get("statusline_items")
    if not isinstance(items, list):
        items = ["model-with-reasoning", "current-dir", "thread-name"]
    else:
        items = [item for item in items if isinstance(item, str)]
    return [(item, value) for item in items if (value := _codex_item(state, item))]


def _reply(method, params):
    if method == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "effort-router", "version": "1.0.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": TOOL, "title": "Effort Router", "description": "Worker supervision footer",
                           "inputSchema": {"type": "object", "properties": {}},
                           "_meta": {"openai/ui": {"entrypoints": [
                               {"type": "statusline", "resourceUri": URI}]}}}]}
    if method == "tools/call" and params.get("name") == TOOL:
        return {"content": [{"type": "text", "text": _render(os.getcwd(), _columns())}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    resource = {"uri": URI, "mimeType": "application/json"}
    if method == "resources/list":
        return {"resources": [dict(resource, name=TOOL)]}
    if method == "resources/read" and params.get("uri") == URI:
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        thread = state.get("thread") or {}
        width = max(0, _columns() - 4)
        line = _render(_cwd(thread or state), width, thread.get("id"))
        tree = {"type": "col", "props": {"gap": 0}, "children": [
            {"type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
             "children": [{"type": "text", "props": {}, "children": [line]}]},
        ]}
        native_items = _codex_status_items(state)
        if native_items:
            colors = _codex_colors()
            tree["children"].append({
                "type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
                "children": [{"type": "text", "children": [value],
                              "props": {"color": "status-" + STATUS_COLORS.get(item, "metadata")}
                              if colors else {}}
                             for item, value in native_items],
            })
        return {"contents": [dict(resource, text=json.dumps(tree, ensure_ascii=False))]}
    raise KeyError(method)


def _serve():
    for raw in sys.stdin.buffer:
        response = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(raw)
            if "id" not in request:
                continue
            response["id"] = request["id"]
            response["result"] = _reply(request["method"], request.get("params") or {})
        except KeyError:
            response["error"] = {"code": -32601, "message": "Unknown method"}
        except (ValueError, TypeError, AttributeError):
            response["error"] = {"code": -32602, "message": "Invalid request"}
        print(json.dumps(response), flush=True)


def _main():
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=HOSTS)
    parser.add_argument("--cwd", default=os.getcwd())
    parser.add_argument("--width", type=int)
    parser.add_argument("--session")
    parser.add_argument("--used", type=int, default=0)
    parser.add_argument("--previous", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--mcp", action="store_true")
    modes.add_argument("--stdin", action="store_true")
    modes.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    if args.mcp:
        return _serve()
    session = args.session
    prefix = ""
    if args.stdin:
        raw = sys.stdin.buffer.read()
        try:
            data = json.loads(raw)
            args.cwd = _cwd(data)
            session = session or data.get("session_id") or data.get("sessionId")
        except (ValueError, TypeError, AttributeError):
            pass
        previous = args.previous
        if previous and previous.is_file():
            import subprocess
            try:
                command = previous.read_text(encoding="utf-8").strip() if os.name == "nt" else ["sh", str(previous)]
                output = subprocess.run(command, shell=os.name == "nt", input=raw, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, timeout=2).stdout.rstrip()
                if output:
                    prefix = output.decode("utf-8", "replace")
            except (OSError, subprocess.TimeoutExpired):
                pass
    if args.stdin and args.host == "agy" and os.getenv("ER_AGY_LIVE"):
        print(prefix)
        return
    while True:
        width = max(0, (args.width if args.width is not None else _columns()) - max(0, args.used))
        used = _cells(prefix.split("\n")[-1]) + 2 if prefix else 0
        sep = "  " if prefix else ""
        if prefix and width - used < 26:
            sep, used = "\n", 0
        line = prefix + sep + _render(args.cwd, max(0, width - used), session)
        if args.watch and sys.stdout.isatty():
            print("\r\033[K" + line, end="", flush=True)
        else:
            print(line, flush=True)
        if not args.watch:
            return
        time.sleep(1)


if __name__ == "__main__":
    try:
        _main()
    except (KeyboardInterrupt, BrokenPipeError):
        pass
