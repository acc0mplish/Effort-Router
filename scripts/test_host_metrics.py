"""Deterministic OS counters, cache lifecycle and live Worker formatting."""
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import host_metrics as hm
import statusline as sl

BATCH = dict(active_workers=2, total=12, failed=1, working=3, reviewing=2, waiting=1, completed=5)
LOAD = dict(scope="host", sampled_at=50, expires_at=57, cpu_percent=76, mem_percent=68)


class LoadTests(unittest.TestCase):
    def test_delta_and_resets(self):
        a = (300, 800, 10, 100)
        values = hm._sample(a, (324, 900, 32, 100), 50, "test")
        self.assertEqual(values, dict(LOAD, source="test"))
        for b in (a, (299, 810, 10, 100), (400, 810, 10, 100), (301, 810, 101, 100)):
            with self.assertRaises(ValueError):
                hm._sample(a, b, 50, "test")

    def test_darwin_vm_pages_and_cpu_order(self):
        class Mach:
            def host_statistics(self, host, flavor, ticks, count):
                assert flavor == 3 and count._obj.value == 4
                ticks[:] = [120, 65, 310, 5]
                return 0

            def host_statistics64(self, host, flavor, vm, count):
                assert flavor == 4 and count._obj.value >= 4
                vm[:4] = [10, 20, 30, 40]
                return 0

            def sysctlbyname(self, key, out, size, *unused):
                assert key == b"hw.memsize" and size._obj.value == ctypes.sizeof(ctypes.c_uint64)
                out._obj.value = 100 * 16384
                return 0

        with patch.object(os, "sysconf", return_value=16384, create=True):
            self.assertEqual(hm._darwin_counts(Mach(), 7), (310, 500, 40 * 16384, 100 * 16384))
        with patch.object(Mach, "host_statistics64", return_value=1):
            with self.assertRaises(OSError):
                hm._darwin_counts(Mach(), 7)

    def test_wsl_uses_host_not_proc(self):
        with patch.object(sys, "platform", "linux"), patch.object(os, "uname", create=True) as uname:
            uname.return_value.release = "6.6.87-microsoft-standard-WSL2"
            self.assertEqual(hm._system(), "wsl")
            uname.return_value.release = "6.6.87"
            self.assertEqual(hm._system(), "linux")

    @unittest.skipIf(os.name == "nt", "WSL bridge uses POSIX pipes")
    def test_timeout_covers_partial_line(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as pipe, os.fdopen(writer, "wb", buffering=0) as output:
            output.write(b"100 200")
            with self.assertRaises(TimeoutError):
                hm._line(pipe, timeout=0.03)
            output.write(b"1 2 3 4\r\n")
            self.assertEqual(hm._line(pipe), b"1 2 3 4\r\n")

    def test_windows_reader_does_not_stop_collector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = root / "requested"
            req.touch()
            os.utime(req, (50, 50))
            blocked = PermissionError()
            blocked.winerror = 32
            original = os.replace
            def replace(source, target):
                if not getattr(replace, "blocked", False):
                    replace.blocked = True
                    raise blocked
                original(source, target)
            with patch.object(hm.time, "sleep"), patch.object(hm.time, "time", side_effect=[50, 50, 52, 52, 80]), \
                    patch.object(hm, "_windows", side_effect=[(0, 0, 2, 5), (1, 2, 2, 5), (2, 6, 2, 5)]), \
                    patch.object(hm.os, "replace", side_effect=replace):
                hm._collect(root, "win32")
            self.assertEqual(json.loads((root / "load.json").read_bytes())["cpu_percent"], 75)

    def test_cache_is_lazy_shared_and_expires(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(hm, "_folder", return_value=Path(tmp)), \
                patch.object(hm, "_start") as launch:
            self.assertIsNone(hm._latest())
            self.assertIsNone(hm._latest())
            launch.assert_called_once()
            target = Path(tmp) / "load.json"
            target.write_text(json.dumps(LOAD))
            os.utime(Path(tmp) / "launch", (50, 50))
            with patch.object(hm.time, "time", return_value=52):
                self.assertEqual(hm._latest(), LOAD)
                launch.assert_called_once()
            with patch.object(hm.time, "time", return_value=56):
                self.assertEqual(hm._latest(), LOAD)
                self.assertEqual(launch.call_count, 2)
            with patch.object(hm.time, "time", return_value=57):
                self.assertIsNone(hm._latest())
            target.write_text("{")
            self.assertIsNone(hm._latest())

    def test_collector_publishes_then_exits_after_idle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = root / "requested"
            req.touch()
            os.utime(req, (50, 50))
            with patch.object(hm.time, "sleep"), patch.object(hm.time, "time", side_effect=[50, 50, 80]), \
                    patch.object(hm, "_linux", side_effect=[(0, 5, 9, 10), (24, 105, 32, 100)]):
                hm._collect(root, "linux")
            self.assertEqual(json.loads((root / "load.json").read_bytes()), dict(LOAD, source="linux"))

    def test_missing_slot_info_does_not_hide_load(self):
        line = sl._format(BATCH, 100, 51, LOAD)
        self.assertIn("CPU 76%  MEM 68%", line)
        self.assertNotIn("병렬", line)
        self.assertIn("Worker 2 과업12 실1", sl._format(BATCH, 37, 51, LOAD))
        for data in (dict.fromkeys((*sl.KEYS, "total"), 0), {"freshness": "unknown"},
                     {"freshness": "stale", "as_of": 41}):
            self.assertIn("CPU 76%", sl._format(data, 100, 51, LOAD))
        self.assertNotIn("76%", sl._format(BATCH, 100, 57, LOAD))

    def test_live_renderer_falls_back_after_expiry_and_recovers(self):
        data = dict(BATCH, metrics=dict(LOAD, running_agents=2, effective_limit=4))
        fresh = dict(LOAD, sampled_at=56, expires_at=63, cpu_percent=40)
        with patch.dict(os.environ, BO_HOST_METRICS="1"), patch.object(sl, "_snapshot", return_value=data), \
                patch.object(hm, "_latest", side_effect=[fresh, fresh, None, fresh]), \
                patch.object(sl.time, "time", side_effect=[56, 58, 59, 60]):
            self.assertIn("병렬 2/4  CPU 76%", sl._render(".", 110))
            self.assertIn("CPU 40%", sl._render(".", 110))
            self.assertIn("CPU --  MEM --", sl._render(".", 110))
            self.assertIn("CPU 40%", sl._render(".", 110))


if __name__ == "__main__":
    unittest.main()
