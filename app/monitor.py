"""Auslastung des Mac fuer die Anzeige waehrend der Arbeit. Braucht kein Admin-Passwort."""
import ctypes
import os
import re
import shutil
import subprocess
import threading
import time

from common import PROJECTS

_lib = ctypes.CDLL(None)
_lib.mach_host_self.restype = ctypes.c_uint32
_host = _lib.mach_host_self()
_lock = threading.Lock()
_last = {"at": 0.0, "ticks": None, "cores": None, "data": None}
_chip = {}


def _run(*cmd) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _ticks():
    """Zaehler seit dem Start: user, system, idle, nice."""
    buf, count = (ctypes.c_uint32 * 4)(), ctypes.c_uint32(4)
    ok = _lib.host_statistics(_host, 3, buf, ctypes.byref(count)) == 0     # HOST_CPU_LOAD_INFO
    return list(buf) if ok else None


def _cpu():
    old, new = _last["ticks"], _ticks()
    if new and not old:
        time.sleep(0.2)
        old, new = new, _ticks()
    _last["ticks"] = new
    if not old or not new:
        return None
    d = [(b - a) % 2 ** 32 for a, b in zip(old, new)]
    return round(100 * (1 - d[2] / sum(d))) if sum(d) else None


def _core_ticks():
    """Dieselben Zaehler fuer jeden Kern einzeln."""
    n, size, ptr = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.POINTER(ctypes.c_uint32)()
    if _lib.host_processor_info(_host, 2, ctypes.byref(n), ctypes.byref(ptr), ctypes.byref(size)):
        return None                                                        # PROCESSOR_CPU_LOAD_INFO
    out = [ptr[i * 4:i * 4 + 4] for i in range(n.value)]
    _lib.vm_deallocate(ctypes.c_uint32.in_dll(_lib, "mach_task_self_"),
                       ctypes.c_size_t(ctypes.addressof(ptr.contents)), ctypes.c_size_t(size.value * 4))
    return out


def _cores():
    old, new = _last["cores"], _core_ticks()
    _last["cores"] = new
    if not old or not new or len(old) != len(new):
        return None
    out = []
    for a, b in zip(old, new):
        d = [(y - x) % 2 ** 32 for x, y in zip(a, b)]
        out.append(round(100 * (1 - d[2] / sum(d))) if sum(d) else 0)
    return out


def _find_chip():
    """Name des Chips und seine Kerngruppen; aendert sich nie, also nur einmal lesen."""
    def ctl(key):
        return _run("/usr/sbin/sysctl", "-n", key).strip()
    levels = [(ctl(f"hw.perflevel{i}.name"), int(ctl(f"hw.perflevel{i}.logicalcpu") or 0))
              for i in range(int(ctl("hw.nperflevels") or 0))]
    groups, first = [], 0
    for name, count in reversed(levels):        # macOS zaehlt die sparsamen Kerne zuerst
        groups.insert(0, {"kind": name, "first": first, "count": count})
        first += count
    if first != os.cpu_count():
        groups = [{"kind": "", "first": 0, "count": os.cpu_count()}]
    gpu = re.search(r'"gpu-core-count" = (\d+)', _run("/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"))
    mac = re.search(r'"product-name" = <"([^"]+)">', _run("/usr/sbin/ioreg", "-r", "-w", "0", "-n", "product"))
    return {"name": ctl("machdep.cpu.brand_string"), "mac": mac[1] if mac else "", "groups": groups,
            "gpu_cores": int(gpu[1]) if gpu else 0}


def _gpu():
    found = re.findall(r'"Device Utilization %"=(\d+)', _run("/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0",
                                                             "-c", "IOAccelerator"))
    return min(max(map(int, found)), 100) if found else None


def _memory():
    """Belegt wie in der Aktivitaetsanzeige: Programme, fest reserviert und komprimiert."""
    text = _run("/usr/bin/vm_stat")
    size = re.search(r"page size of (\d+)", text)
    pages = {k.strip('"'): int(v) for k, v in re.findall(r"^(.+?):\s+(\d+)\.$", text, re.M)}
    try:
        used = (pages["Anonymous pages"] - pages["Pages purgeable"] + pages["Pages wired down"]
                + pages["Pages occupied by compressor"]) * int(size[1])
    except (KeyError, TypeError):
        return None, False
    level = _run("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level").strip()
    return used, level == "4"       # 2 (angespannt) ist beim Uebersetzen mit 16 GB normal


def read() -> dict:
    """Hoechstens einmal je Sekunde neu messen. None = nicht messbar."""
    with _lock:
        if not _last["data"] or time.time() - _last["at"] >= 1:
            if not _chip:
                _chip.update(_find_chip())
            used, tight = _memory()
            disk = shutil.disk_usage(PROJECTS)
            _last["data"] = {
                "cpu": _cpu(), "gpu": _gpu(), "cores": _cores(), "chip": _chip, "ram_used": used, "ram_tight": tight,
                "ram_total": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
                "disk_free": disk.free, "disk_total": disk.total}
            _last["at"] = time.time()
        return _last["data"]
