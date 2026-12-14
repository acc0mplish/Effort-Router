"""Install native supervision footers in the current user's CLI profiles."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib

from statusline import HOSTS, TOOL

HERE = Path(__file__).resolve().parent
SCRIPT = str(HERE / "statusline.py")
SERVER = "effort_router_status"

EXTENSION = """// Installed as a Pi or OMP extension with absolute executable paths.
import { execFile } from 'node:child_process';

export default function supervision(api) {
  const host = '__HOST__';
  let timer, child, owned, generation = 0;
  function stop() {
    generation++;
    if (owned && process.env.BO_SESSION === owned) delete process.env.BO_SESSION;
    owned = undefined;
    clearInterval(timer);
    child?.kill();
    child = undefined;
  }
  api.on('session_shutdown', stop);
  api.on('session_start', (_event, ctx) => {
    stop();
    if (!ctx.hasUI) return;
    const session = ctx.sessionManager?.getSessionId?.();
    if (session && !process.env.BO_SESSION) process.env.BO_SESSION = owned = session;
    const current = generation;
    let previous;
    const tick = () => {
      if (child) return;
      child = execFile('__PYTHON__', ['__SCRIPT__', host, '--cwd', ctx.cwd || process.cwd(),
        '--used', '2'],
        {timeout: 2500, killSignal: 'SIGKILL'}, (error, output) => {
          if (current !== generation) return;
          child = undefined;
          const next = error ? 'Worker --' : output.trim();
          if (previous === next) return;
          ctx.ui.setStatus('effort-router', next);
          previous = next;
        });
    };
    tick();
    timer = setInterval(tick, 1000);
    timer.unref?.();
  });
}
"""


def _codex(text):
    config = tomllib.loads(text)
    for section, key, value, literal in (
        ("features", "tui_extensions_statusline", True, "true"),
        ("tui", "status_line_provider", {"server": SERVER, "tool": TOOL},
         f'{{ server = "{SERVER}", tool = "{TOOL}" }}'),
    ):
        existing = config.get(section, {})
        if key in existing:
            if existing[key] != value:
                raise ValueError(f"Conflicting {section}.{key}, leaving your settings intact")
            continue
        header = re.search(rf"(?m)^[ \t]*\[\s*(?:{section}|\"{section}\"|'{section}')\s*\][ \t]*(?:#.*)?$", text)
        if header:
            text = text[:header.end()] + f"\n{key} = {literal}" + text[header.end():]
        else:
            text += f"\n[{section}]\n{key} = {literal}\n"
        config.setdefault(section, {})[key] = value
    server = {"command": sys.executable, "args": [SCRIPT, "codex", "--mcp"]}
    servers = config.setdefault("mcp_servers", {})
    if SERVER not in servers:
        text += f"\n[mcp_servers.{SERVER}]\n"
        text += "".join(f"{k} = {json.dumps(v)}\n" for k, v in server.items())
        servers[SERVER] = server
    if servers[SERVER] != server or tomllib.loads(text) != config:
        raise ValueError("Codex provider conflict")
    return text


def _changes(home, hosts):
    updates = {}
    for host in hosts:
        if host == "codex":
            path = Path(os.getenv("CODEX_HOME") or home / ".codex") / "config.toml"
            updates[path] = _codex(path.read_text(encoding="utf-8") if path.exists() else "")
        elif host in ("pi", "omp"):
            path = home / ("." + host) / "agent/extensions/effort-router.ts"
            source = EXTENSION
            if path.exists() and not path.read_text(encoding="utf-8").startswith("// Installed as a Pi or OMP"):
                raise ValueError(f"Extension already exists: {path}")
            for key, val in (("HOST", host), ("PYTHON", sys.executable), ("SCRIPT", SCRIPT)):
                source = source.replace("'__" + key + "__'", json.dumps(val))
            updates[path] = source
        else:
            folder = home / (".claude" if host == "claude" else ".gemini/antigravity-cli")
            path = folder / "settings.json"
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            line = data.setdefault("statusLine", {})
            if not isinstance(line, dict) or line.get("enabled") is False or line.get("type", "command") != "command":
                raise ValueError(f"Disabled or unsupported statusLine in {path}")
            quote = subprocess.list2cmdline if os.name == "nt" else shlex.join
            command = quote([sys.executable, SCRIPT, host, "--stdin"])
            previous = folder / "effort-router-previous.sh"
            chained = command + " --previous " + quote([str(previous)])
            old = line.get("command")
            if old == chained:
                if not previous.is_file():
                    raise ValueError(f"Missing original status line: {previous}")
                command = chained
            elif old and old != command:
                if previous.exists() or "statusline.py " + host + " --stdin" in old:
                    raise ValueError(f"Existing footer chain in {folder}")
                updates[previous] = old + "\n"
                command = chained
            line.update(type="command", command=command)
            if host == "claude":
                line.setdefault("refreshInterval", 1)
            else:
                line.setdefault("stack_with_default", True)
            updates[path] = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if "agy" in hosts and os.name != "nt":
        launcher = home / ".local/bin/er-agy"
        marker = "#!/bin/sh\n# Effort Router live Antigravity footer\n"
        if launcher.exists() and not launcher.read_text(encoding="utf-8").startswith(marker):
            raise ValueError(f"Launcher already exists: {launcher}")
        command = shlex.join([sys.executable, SCRIPT, "agy"])
        # Each invocation has a private tmux server. Never change existing sessions.
        fmt = shlex.quote("#(" + command.replace("#", "##") + " --cwd #{q:pane_current_path} --width #{pane_width} || echo Worker --)")
        updates[launcher] = marker + rf"""set -eu
command -v agy >/dev/null || {{ echo 'agy is missing from PATH' >&2; exit 127; }}
command -v tmux >/dev/null || {{ echo 'tmux is required for idle refresh' >&2; exit 127; }}
export ER_AGY_LIVE=1
export BO_SESSION="${{BO_SESSION:-agy-$$}}"
unset TMUX
exec tmux -L "er-agy-$$" -f /dev/null new-session -s agy -- agy "$@" \; set-option status-interval 1 \; set-option status-format[0] {fmt}
"""
    for path in updates:
        if path.is_symlink():
            raise ValueError(f"Refusing symlink: {path}")
    return {p: v for p, v in updates.items() if not p.exists() or p.read_text(encoding="utf-8") != v}


def _install(home, hosts, apply):
    updates = _changes(home, hosts)
    for path in updates:
        print(path)
    if not updates or not apply:
        return
    base = home / ".effort-router-backups"
    base.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="statusline-", dir=base))
    print("Backup", backup)
    manifest = {}
    for i, path in enumerate(updates):
        manifest[str(path)] = str(i) if path.exists() else None
        if path.exists():
            shutil.copy2(path, backup / str(i))
    (backup / "manifest.json").write_text(json.dumps(manifest, indent=2))
    written = []
    try:
        for path, value in updates.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
                f.write(value)
            try:
                if path.name == "er-agy":
                    os.chmod(f.name, 0o755)
                elif path.exists():
                    shutil.copymode(path, f.name)
                os.replace(f.name, path)
                written.append(path)
            finally:
                Path(f.name).unlink(missing_ok=True)
    except BaseException:
        for path in reversed(written):
            prior = manifest[str(path)]
            if prior is None:
                path.unlink(missing_ok=True)
            else:
                shutil.copy2(backup / prior, path)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write after backing up affected files")
    parser.add_argument("--host", action="append", choices=HOSTS)
    opts = parser.parse_args()
    _install(Path.home(), opts.host or HOSTS, opts.apply)
