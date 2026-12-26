"""Wie monitor.py, aber fuer Windows und NVIDIA-Karten."""
import ctypes
import shutil
import struct
import subprocess
import threading
import time
import winreg

import psutil

from common import NO_WINDOW, PROJECTS

_lock = threading.Lock()
_last = {"at": 0.0, "data": None}
_chip = {}


def _groups(count: int) -> list:
    """Kerngruppen [{kind, first, count}]: gleiche Kerne nebeneinander gehoeren zusammen."""
    plain = [{"kind": "", "first": 0, "count": count}]
    fn = ctypes.windll.kernel32.GetLogicalProcessorInformationEx
    size = ctypes.c_uint32()
    fn(0, None, ctypes.byref(size))                     # RelationProcessorCore
    buf = ctypes.create_string_buffer(size.value)
    if not size.value or not fn(0, buf, ctypes.byref(size)):
        return plain
    level, pos = {}, 0
    while pos < size.value:
        # Groesse, dann Leistungsklasse, Zahl der Prozessorgruppen und Maske der Kerne
        length, = struct.unpack_from("<I", buf, pos + 4)
        grade, n, mask, group = buf.raw[pos + 9], *struct.unpack_from("<HQH", buf, pos + 30)
        if n != 1 or group:
            return plain                                # mehr als 64 Kerne
        level.update({i: grade for i in range(64) if mask >> i & 1})
        pos += length
    if sorted(level) != list(range(count)) or len(set(level.values())) < 2:
        return plain
    best, out = max(level.values()), []
    for i in range(count):
        kind = "Performance" if level[i] == best else "Efficiency"
        if out and out[-1]["kind"] == kind:
            out[-1]["count"] += 1
        else:
            out.append({"kind": kind, "first": i, "count": 1})
    return out


def _find_chip() -> dict:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            name = " ".join(winreg.QueryValueEx(k, "ProcessorNameString")[0].split())
    except OSError:
        name = ""
    return {"name": name, "mac": "", "groups": _groups(psutil.cpu_count()), "gpu_cores": 0}


def _cards() -> list:
    """[(Name, Auslastung, MB belegt, MB gesamt)] je NVIDIA-Karte."""
    try:
        text = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
            creationflags=NO_WINDOW).stdout
        rows = [[x.strip() for x in line.rsplit(",", 3)] for line in text.strip().splitlines()]
        return [(r[0], min(int(r[1]), 100), int(r[2]), int(r[3])) for r in rows]
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return []


def read() -> dict:
    """Hoechstens einmal je Sekunde neu messen. None = nicht messbar."""
    with _lock:
        if not _last["data"] or time.time() - _last["at"] >= 1:
            if not _chip:
                _chip.update(_find_chip())
                psutil.cpu_percent(percpu=True)         # ab hier wird gemessen
                time.sleep(0.2)
            cores = [round(c) for c in psutil.cpu_percent(percpu=True)]
            cards, ram, disk = _cards(), psutil.virtual_memory(), shutil.disk_usage(PROJECTS)
            _last["data"] = {
                "cpu": round(sum(cores) / len(cores)), "cores": cores,
                "gpu": round(sum(c[1] for c in cards) / len(cards)) if cards else None,
                "gpus": [c[1] for c in cards], "chip": {**_chip, "gpus": [c[0] for c in cards]},
                "vram_used": sum(c[2] for c in cards) * 2 ** 20,
                "vram_total": sum(c[3] for c in cards) * 2 ** 20,
                "ram_used": ram.total - ram.available, "ram_total": ram.total,
                "ram_tight": ram.available < 2 ** 30,
                "disk_free": disk.free, "disk_total": disk.total}
            _last["at"] = time.time()
        return _last["data"]
