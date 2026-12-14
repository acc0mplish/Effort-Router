"""Live footer contracts. All settings and supervision records are disposable."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import statusline as sl
import install_statusline as installer
from harness.observability import _publish

SAMPLE = dict(active_workers=2, total=12, failed=1, working=3, reviewing=2, waiting=1, completed=5)
BASE = "Worker 2  |  과업 12  실패 1  작업 3  검수 2  대기 1  완료 5"
SHORT = "Worker 2 과업12 실1 작3 검2 대1 완5"
EXTRA = "  |  병렬 2/4  CPU 76%  MEM 68%"


class StatusLineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        env = patch.dict(os.environ, BO_HOST_METRICS="0", HOME=str(self.home), USERPROFILE=str(self.home), BO_STATUS_FILE="", BO_WIDTH="",
                         CODEX_HOME="", BO_BATCH="", BO_SESSION="", ER_AGY_LIVE="")
        env.start()
        self.addCleanup(env.stop)
        self.file = self.root / ".brain-off/status.json"
        self.file.parent.mkdir()
        self.file.write_text(json.dumps(SAMPLE))

    def test_widths_and_expired_metrics(self):
        metrics = dict(scope="host", sampled_at=10, expires_at=20, running_agents=2,
                       effective_limit=4, cpu_percent=76, mem_percent=68)
        data = dict(SAMPLE, metrics=metrics)
        self.assertEqual(sl._format(data, 100, 11), BASE + EXTRA)
        self.assertEqual(sl._format(data, sl._cells(BASE), 11), BASE)
        self.assertEqual(sl._format(data, 100, 20), BASE)
        self.assertEqual(sl._format(data, 100, 8), BASE)
        metrics["scope"] = "container"
        self.assertEqual(sl._format(data, 100, 11), BASE)
        self.assertEqual(sl._format(data, sl._cells(SHORT), 11), SHORT)
        self.assertEqual(sl._cells("\033[31m한글\033[0m"), 4)
        for width in range(101):
            self.assertLessEqual(sl._cells(sl._format(dict(data, failed=101, total=112), width, 11)), width)
        self.assertIn("실101", sl._format(dict(data, failed=101, total=112), 23, 11))

    def test_live_refresh_across_five_hosts(self):
        for host in sl.HOSTS:
            for data, expected in [(SAMPLE, BASE), (dict(SAMPLE, working=0, completed=8), "완료 8")]:
                self.file.write_text(json.dumps(data))
                value = subprocess.check_output([sys.executable, sl.__file__, host, "--stdin", "--width", "70"],
                                                text=True, input=json.dumps({"cwd": str(self.root)}))
                self.assertIn(expected, value)
                self.assertNotIn(self.root.name, value)

    def test_codex_keeps_one_provider_and_switches_threads(self):
        sessions = self.file.parent / "sessions"
        sessions.mkdir()
        (sessions / "a.json").write_text(json.dumps(SAMPLE))
        def read(key):
            thread = {"id": key, "workspace": {"cwd": str(self.root)}}
            data = {"_meta": {"com.openai/codex-statusline-state": {"thread": thread}}, "uri": sl.URI}
            result = sl._reply("resources/read", data)
            return json.loads(result["contents"][0]["text"])["children"][0]["children"][0]["children"][0]
        with patch.dict(os.environ, BO_WIDTH="80"):
            self.assertEqual(read("a"), BASE)
            self.assertEqual(read("b"), sl.UNKNOWN)
            (sessions / "a.json").write_text(json.dumps(dict(SAMPLE, waiting=0, completed=6)))
            self.assertIn("완료 6", read("a"))

    def test_codex_selected_items_in_order(self):
        subprocess.run(["git", "init", "-q", "-b", "demo", str(self.root)], check=True)
        items = ["model-with-reasoning", "current-dir", "git-branch", "permissions",
                 "five-hour-limit", "weekly-limit", "fast-mode"]
        state = {"config": {"statusline_items": items},
                 "thread": {"workspace": {"cwd": str(self.root)},
                            "model": {"display_name": "Luna", "reasoning_level": "max",
                                      "service_tier_display_name": "Fast"},
                            "permissions": {"display_name": "Full access"},
                            "usage": {"context": {"used_percentage": 25}}},
                 "account": {"rate_limits": [{"limit_id": "codex",
                              "primary_limit": {"window_minutes": 10080, "used_percent": 10},
                              "secondary_limit": {"window_minutes": 300, "used_percent": 35}}]}}
        def row():
            params = {"uri": sl.URI, "_meta": {"com.openai/codex-statusline-state": state}}
            result = sl._reply("resources/read", params)
            return json.loads(result["contents"][0]["text"])["children"]
        self.assertEqual([node["children"][0] for node in row()[1]["children"]],
                         ["Luna max", str(self.root), "demo", "Full access",
                          "5h 65% left", "weekly 90% left", "Fast"])
        items[:] = ["context-used", "git-branch"]
        self.assertEqual(sl._codex_status_items(state),
                         [("context-used", "Context 25% used"), ("git-branch", "demo")])
        items.clear()
        self.assertEqual(len(row()), 1)

    def test_missing_corrupt_cancelled_and_stale(self):
        for data in ("{", "null", json.dumps(dict(SAMPLE, total=9)), json.dumps(dict(SAMPLE, failed=True))):
            self.file.write_text(data)
            self.assertEqual(sl._render(self.root, 80), sl.UNKNOWN)
        self.assertIn("취소 1", sl._format(dict(SAMPLE, working=2, cancelled=1), 80, 0))
        self.assertEqual(sl._format(dict(freshness="stale", as_of=3), 80, 5), "Worker -- 지연 2초")

    def test_batch_transitions_and_scope(self):
        self.file.unlink()
        self.file.parent.rmdir()
        task = self.root / "docs/task-id/demo"
        task.mkdir(parents=True)
        with patch.dict(os.environ, BO_BATCH="one", BO_SESSION="first"):
            _publish(task, "waiting", start=True)
            for state, label in zip(("reviewing", "failed", "working", "reviewing", "completed"),
                                    ("검수", "실패", "작업", "검수", "완료")):
                _publish(task, state)
                line = sl._render(self.root, 80)
                self.assertIn("과업 1", line)
                self.assertIn(label + " 1", line)
            _publish(task.parent / "two", "working", deadline=time.time() - 10)
            self.assertIn("지연", sl._render(self.root, 80))
            _publish(task.parent / "two", "working", deadline=time.time() + 10)
            self.assertIn("과업 2", sl._render(self.root, 80))
            with patch.dict(os.environ, BO_SESSION="other"):
                self.assertEqual(sl._render(self.root, 80), sl.UNKNOWN)

    def test_workers_are_not_task_totals(self):
        import worker_supervision as supervision
        self.file.unlink()
        self.file.parent.rmdir()
        task = self.root / "docs/task-id/example"
        task.mkdir(parents=True)
        run = {"run_id": "a", "reports": [{"kind": "start", "timestamp_utc": "2099-01-01T00:00:00Z"}]}
        status = {"workers": [run, dict(run, run_id="b"), {"reports": [{"kind": "final"}]}],
                  "pending_alerts": []}
        with patch.dict(os.environ, BO_BATCH="workers"), patch.object(supervision, "check_task", return_value=status), \
                patch.object(supervision.worker_registry, "roster", return_value=({}, [])):
            _publish(task, "waiting", start=True)
            supervision._publish_workers(task, {"kind": "supervisor_started"})
            self.assertIn("Worker 2  |  과업 1", sl._render(self.root, 80))
            _publish(task.parent / "other", "working", start=True, active_workers=1)
            self.assertEqual(sl._render(self.root, 8), "Worker 3")
            status["workers"].clear()
            supervision._publish_workers(task, {"kind": "supervisor_stopped"})
            self.assertIn("Worker 1  |  과업 2", sl._render(self.root, 80))
        self.assertEqual(sl._format(dict(SAMPLE, active_workers=None), 9, 0), "Worker --")

    def test_install_preserves_settings_and_existing_columns(self):
        path = self.home / ".claude/settings.json"
        path.parent.mkdir()
        prior = "printf '기존 상태줄'"
        if os.name == "nt":
            prior = subprocess.list2cmdline([sys.executable, "-X", "utf8", "-c", "print('기존 상태줄')"])
        path.write_text(json.dumps({"other": 17, "statusLine": {"command": prior}}))
        with redirect_stdout(io.StringIO()):
            installer._install(self.home, sl.HOSTS, True)
        self.assertFalse(installer._changes(self.home, sl.HOSTS))
        config = tomllib.loads((self.home / ".codex/config.toml").read_text())
        self.assertTrue(config["features"]["tui_extensions_statusline"])
        settings = json.loads(path.read_text())
        self.assertEqual(settings["other"], 17)
        self.assertEqual(settings["statusLine"]["refreshInterval"], 1)
        command = settings["statusLine"]["command"] + " --width 51"
        cmd = command if os.name == "nt" else shlex.split(command)
        output = subprocess.check_output(cmd, encoding="utf-8", input=json.dumps({"cwd": str(self.root)}))
        self.assertEqual(output.strip(), "기존 상태줄  " + SHORT)
        if os.name != "nt":
            self.assertTrue(os.access(self.home / ".local/bin/er-agy", os.X_OK))
        for host in ("pi", "omp"):
            text = (self.home / ("." + host) / "agent/extensions/effort-router.ts").read_text()
            self.assertIn("setInterval(tick, 1000)", text)
            self.assertIn("session_shutdown", text)

    def test_live_task_events_without_host_input(self):
        self.file.unlink()
        self.file.parent.rmdir()
        cli = str(Path(sl.__file__).with_name("run_harness.py"))
        supervisor = str(Path(sl.__file__).with_name("worker_supervision.py"))
        def run(*args):
            return subprocess.run(args, cwd=self.root, check=True, capture_output=True, timeout=30)
        run("git", "init", "-q")
        (self.root / "README.md").write_text("before")
        (self.root / ".gitignore").write_text("docs/\nhome/\n")
        run("git", "add", ".")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
        with patch.dict(os.environ, BO_SESSION="session", BO_BATCH="work"):
            run(sys.executable, cli, "start", "first", "README typo", "--allow", "README.md", "--workers", "1")
            self.assertTrue(sl._render(self.root, 80).startswith("Worker 0  |  과업 1"))
            self.assertIn("대기 1", sl._render(self.root, 80))
            proc = subprocess.Popen([sys.executable, supervisor, "run", "--task-dir", str(self.root / "docs/task-id/first"),
                                     "--role", "probe", "--workdir", str(self.root), "--", sys.executable,
                                     "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.root)
            try:
                for _ in range(100):
                    if "작업 1" in sl._render(self.root, 80):
                        break
                    time.sleep(0.05)
                self.assertIn("Worker 1  |  과업 1", sl._render(self.root, 80))
            finally:
                proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(sl._render(self.root, 80).startswith("Worker 0  |  과업 1"))
            self.assertIn("대기 1", sl._render(self.root, 80))
            (self.root / "README.md").write_text("after")
            run(sys.executable, cli, "finish", "first", "--wording-compared")
            run(sys.executable, cli, "start", "second", "README spelling", "--allow", "README.md")
            self.assertEqual(sl._render(self.root, 80), "Worker 0  |  과업 2  실패 0  작업 1  검수 0  대기 0  완료 1")

    def test_existing_provider_not_replaced(self):
        with self.assertRaises(ValueError):
            installer._codex('[tui]\nstatus_line_provider = "default"\n')


if __name__ == "__main__":
    unittest.main()
