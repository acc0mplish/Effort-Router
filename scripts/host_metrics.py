"""Demand-driven, per-user host load cache shared by the five footer adapters."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

_PERIOD = 2
_TTL = 7
_IDLE = 15


def _system():
    if sys.platform == "linux" and "microsoft" in os.uname().release.lower():
        return "wsl"
    return sys.platform


def _sample(previous, current, now, source):
    # Cumulative counters cover all processors. Use deltas, never a boot average.
    idle, total, available, physical = current
    elapsed = total - previous[1]
    resting = idle - previous[0]
    if elapsed <= 0 or not 0 <= resting <= elapsed or physical <= 0 or not 0 <= available <= physical:
        raise ValueError("invalid or reset host counters")
    return dict(scope="host", source=source, sampled_at=now, expires_at=now + _TTL,
                cpu_percent=round(100 * (elapsed - resting) / elapsed, 2),
                mem_percent=round(100 * (physical - available) / physical, 2))


def _all_groups():
    # English PDH path also resolves on localized Windows installations.
    import ctypes as c
    pdh = c.WinDLL("pdh")
    query, counter = c.c_void_p(), c.c_void_p()
    if pdh.PdhOpenQueryW(None, 0, c.byref(query)):
        raise OSError("cannot open host CPU query")
    try:
        path = r"\Processor Information(_Total)\% Processor Time"
        # PDH_RAW_COUNTER (8-byte packing): DWORD status, FILETIME, padding,
        # two 64-bit counters, DWORD MultiCount and tail padding.
        raw, kind = (c.c_uint64 * 5)(), c.c_uint32()
        if (pdh.PdhAddEnglishCounterW(query, path, 0, c.byref(counter))
                or pdh.PdhCollectQueryData(query)
                or pdh.PdhGetRawCounterValue(counter, c.byref(kind), raw)
                or raw[0] & 0xffffffff > 1 or kind.value != 0x21510500):
            raise OSError("invalid whole-host CPU sample")
        return raw[2], raw[3]  # PERF_100NSEC_TIMER_INV
    finally:
        pdh.PdhCloseQuery(query)


def _windows():
    import ctypes as c
    api = c.WinDLL("kernel32", use_last_error=True)
    # FILETIME is two DWORDs. Kernel time includes the idle ticks.
    idle, kernel, user = c.c_uint64(), c.c_uint64(), c.c_uint64()
    if api.GetActiveProcessorGroupCount() > 1:
        ticks = _all_groups()
    else:
        if not api.GetSystemTimes(c.byref(idle), c.byref(kernel), c.byref(user)):
            raise c.WinError(c.get_last_error())
        ticks = idle.value, kernel.value + user.value
    # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORD64s.
    memory = (c.c_uint64 * 8)()
    memory[0] = c.sizeof(memory)
    if not api.GlobalMemoryStatusEx(c.byref(memory)):
        raise c.WinError(c.get_last_error())
    return (*ticks, memory[2], memory[1])


def _darwin():
    import ctypes as c
    lib = c.CDLL("/usr/lib/libSystem.B.dylib")
    host = lib.mach_host_self()
    try:
        return _darwin_counts(lib, host)
    finally:
        lib.mach_port_deallocate(c.c_uint32.in_dll(lib, "mach_task_self_").value, host)


def _darwin_counts(lib, host):
    import ctypes as c
    ticks = (c.c_uint32 * 4)()
    count = c.c_uint32(len(ticks))
    if lib.host_statistics(host, 3, ticks, c.byref(count)) or count.value < 4:
        raise OSError("host CPU statistics unavailable")
    vm = (c.c_uint32 * 64)()
    count = c.c_uint32(len(vm))
    if lib.host_statistics64(host, 4, vm, c.byref(count)) or count.value < 4:
        raise OSError("host VM statistics unavailable")
    physical = c.c_uint64()
    size = c.c_size_t(c.sizeof(physical))
    if lib.sysctlbyname(b"hw.memsize", c.byref(physical), c.byref(size), None, 0):
        raise OSError("physical memory unavailable")
    # Darwin's free_count already includes speculative pages.
    return ticks[2], sum(ticks), (vm[0] + vm[2]) * os.sysconf("SC_PAGE_SIZE"), physical.value


def _linux():
    with open("/proc/stat", encoding="ascii") as f:
        ticks = [int(v) for v in f.readline().split()[1:9]]
    with open("/proc/meminfo", encoding="ascii") as f:
        mem = {line.split(":")[0]: int(line.split()[1]) for line in f}
    return ticks[3] + ticks[4], sum(ticks), mem["MemAvailable"], mem["MemTotal"]


# WSL's /proc reports VM memory. Reuse a single Windows process for native
# counters without requiring Python, localized performance counter names or WMI.
_BRIDGE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class HostLoad {
    [DllImport("kernel32.dll")] static extern bool GetSystemTimes(out ulong idle, out ulong kernel, out ulong user);
    [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx([In, Out] ulong[] memory);
    [DllImport("kernel32.dll")] static extern ushort GetActiveProcessorGroupCount();
    [DllImport("pdh.dll")] static extern int PdhOpenQueryW(IntPtr source, UIntPtr data, out IntPtr query);
    [DllImport("pdh.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern int PdhAddEnglishCounterW(IntPtr query, string name, UIntPtr data, out IntPtr counter);
    [DllImport("pdh.dll")] static extern int PdhCollectQueryData(IntPtr query);
    [DllImport("pdh.dll")] static extern int PdhGetRawCounterValue(IntPtr counter, out uint kind, [Out] ulong[] raw);
    [DllImport("pdh.dll")] static extern int PdhCloseQuery(IntPtr query);
    static string AllGroups() {
        IntPtr query, counter;
        uint kind;
        ulong[] raw = new ulong[5];
        if (PdhOpenQueryW(IntPtr.Zero, UIntPtr.Zero, out query) != 0) throw new InvalidOperationException();
        try {
            if (PdhAddEnglishCounterW(query, @"\Processor Information(_Total)\% Processor Time", UIntPtr.Zero, out counter) != 0
                || PdhCollectQueryData(query) != 0 || PdhGetRawCounterValue(counter, out kind, raw) != 0
                || (uint)raw[0] > 1 || kind != 0x21510500) throw new InvalidOperationException();
            return raw[2] + " " + raw[3];
        } finally { PdhCloseQuery(query); }
    }
    public static string Read() {
        ulong idle, kernel, user;
        var mem = new ulong[8];
        mem[0] = 64;
        if (!GlobalMemoryStatusEx(mem)) throw new InvalidOperationException();
        string cpu;
        if (GetActiveProcessorGroupCount() > 1) cpu = AllGroups();
        else if (GetSystemTimes(out idle, out kernel, out user)) cpu = idle + " " + (kernel + user);
        else throw new InvalidOperationException();
        return cpu + " " + mem[2] + " " + mem[1];
    }
}
'@
while ([Console]::ReadLine() -eq 'read') {
    [Console]::WriteLine([HostLoad]::Read())
}
"""


def _line(pipe, timeout=5):
    import select
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) < 160:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([pipe], [], [], remaining)[0]:
            raise TimeoutError("Windows load sample timed out")
        chunk = os.read(pipe.fileno(), 160 - len(data))
        if not chunk:
            raise EOFError("Windows bridge closed")
        data.extend(chunk)
        if data.endswith(b"\n"):
            return data
    raise ValueError("oversized Windows sample")


def _wsl():
    import shutil
    import subprocess
    exe = shutil.which("powershell.exe") or "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    with subprocess.Popen([exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _BRIDGE],
                          cwd=Path(exe).parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=0) as proc:
        try:
            while True:
                proc.stdin.write(b"read\n")
                values = tuple(map(int, _line(proc.stdout).split()))
                if len(values) != 4:
                    raise ValueError("incomplete Windows counters")
                yield values
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()


def _folder():
    return Path.home() / ".cache/effort-router/load" / _system()


def _start():
    import subprocess
    opts = (dict(creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
            if os.name == "nt" else dict(start_new_session=True))
    script = Path(__file__).resolve()
    subprocess.Popen([sys.executable, "-I", "-S", str(script), "--collect"], cwd=script.parent,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **opts)


def _try_lock(owner):
    try:
        if os.name == "nt":
            import msvcrt
            owner.seek(0)
            msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _request_launch(folder, now):
    # Serialize only the short check-and-spawn window, never queue renderers.
    launch = folder / "launch"
    with (folder / "launch.lock").open("a+b") as lock:
        if not _try_lock(lock):
            return
        if not launch.exists() or not -1 <= now - launch.stat().st_mtime < 2 * _PERIOD:
            launch.touch()
            _start()


def _latest():
    """Never wait for the sample or a writer lock on the render path."""
    try:
        folder = _folder()
        if not folder.is_dir():
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        now = time.time()
        request = folder / "requested"
        if not request.exists() or not 0 <= now - request.stat().st_mtime < 2:
            request.touch()
        latest = None
        snapshot = folder / "load.json"
        if snapshot.is_file() and snapshot.stat().st_size < 1024:
            try:
                data = json.loads(snapshot.read_bytes())
                if data["sampled_at"] <= now < data["expires_at"] <= data["sampled_at"] + _TTL:
                    latest = data
                    # Recover while the last sample is still safe to display.
                    if now - data["sampled_at"] < 2 * _PERIOD:
                        return latest
            except (ValueError, TypeError, KeyError):
                pass
        _request_launch(folder, now)
        return latest
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _collect(folder, system):
    import tempfile
    from contextlib import closing, nullcontext
    # Only this holder samples. The OS releases the lock even after a crash.
    with (folder / "owner").open("a+b") as owner:
        if not _try_lock(owner):
            return
        native = {"win32": _windows, "darwin": _darwin, "linux": _linux}
        with (closing(_wsl()) if system == "wsl" else nullcontext()) as bridge:
            read = bridge.__next__ if bridge else native[system]
            previous = read()
            time.sleep(0.25)
            while 0 <= time.time() - (folder / "requested").stat().st_mtime < _IDLE:
                current = read()
                try:
                    data = _sample(previous, current, time.time(), system)
                except ValueError:
                    previous = current
                    time.sleep(_PERIOD)
                    continue
                previous = current
                with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as out:
                    json.dump(data, out)
                try:
                    os.replace(out.name, folder / "load.json")
                except PermissionError as exc:
                    # A Windows reader can briefly hold the previous generation.
                    if getattr(exc, "winerror", None) not in (5, 32):
                        raise
                finally:
                    Path(out.name).unlink(missing_ok=True)
                time.sleep(_PERIOD)


if __name__ == "__main__" and sys.argv[1:] == ["--collect"]:
    _collect(_folder(), _system())
