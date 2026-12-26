"""Schickt ein kurzes Testvideo durch alle Schritte und schreibt testbericht.txt."""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from common import NO_WINDOW, ROOT, VERSATZ, WINDOWS, probe
from sprachen import STANDARD, files

PORT = str(8799 + VERSATZ)
URL = f"http://127.0.0.1:{PORT}/api/"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
LANG = os.environ.get("VIDEOTR_SPRACHE") or STANDARD
lines = []


def note(text=""):
    text = str(text).replace(str(Path.home()), "~")
    print(text, flush=True)
    lines.append(text)


def req(method, path, body=None):
    r = urllib.request.Request(URL + path, data=body, method=method, headers={"X-VideoTR": "1"})
    with opener.open(r, timeout=60) as a:
        return json.loads(a.read())


def value(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "?"


def run(folder):
    video = (ROOT / "test.mp4").read_bytes()
    p = req("POST", "projects?name=Selbsttest.mp4&voice=original&auto=true&slow=true"
            f"&lang={LANG}", video)
    pid, t0, last, marks = p["id"], time.time(), None, []
    while p["status"] in ("neu", "wartet", "laeuft") and time.time() - t0 < 2400:
        key = re.sub(r"\d+", "", p["msg"])
        if key != last:
            last = key
            marks.append((time.time(), p["msg"]))
            note(f"  {time.time() - t0:6.1f} s  {p['msg']}")
        time.sleep(0.3)
        p = req("GET", "projects/" + pid)
    total = time.time() - t0
    note(f"Ergebnis: {p['status']} {p['error'] or ''} nach {total:.0f} s")
    for s in p["segments"]:
        note(f"  {s['start']:5.1f}  {s['en']}  ->  {s['tr']}")
    d = folder / pid
    good = p["status"] == "fertig"
    if good:
        made = d / files(LANG)["video"][0]
        out = probe(made)
        note(f"Video: {p['duration']:.1f} s -> {out['duration']:.1f} s, Bild {out['has_video']}, "
             f"Ton {out['has_audio']}")
        shutil.copy(made, ROOT / ("test" + made.name))
    for log in sorted(d.glob("Stimme-*.log")):
        for l in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if l.startswith(("Geraet:", "Metal geht nicht")):
                note(l)
    if not good:
        for log in sorted(d.glob("*.log")):
            note(f"--- {log.name}")
            for l in log.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]:
                note("  " + l[:300])
    return good


def main():
    if WINDOWS:
        note(f"Windows {platform.version()}, Grafik: " + ", ".join(value(
            "nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
            "--format=csv,noheader").splitlines()))
    else:
        note(f"Chip: {value('sysctl', '-n', 'machdep.cpu.brand_string')}, "
             f"macOS {platform.mac_ver()[0]}, "
             f"RAM {int(value('sysctl', '-n', 'hw.memsize') or 0) // 2**30 if sys.platform == 'darwin' else '?'} GB")
    folder = Path(tempfile.mkdtemp(prefix="video-tr-test-"))
    env = dict(os.environ, VIDEOTR_PORT=PORT, VIDEOTR_PROJEKTE=str(folder), PYTHONUTF8="1")
    server_log = folder / "server.log"
    good = False
    with open(server_log, "w", encoding="utf-8") as lf:
        start = os.environ.get("VIDEOTR_SERVER", "server.py")
        srv = subprocess.Popen([sys.executable, start], cwd=str(ROOT / "app"), env=env,
                               stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, creationflags=NO_WINDOW)
        try:
            for _ in range(240):
                try:
                    req("GET", "ping")
                    break
                except (OSError, ValueError):
                    if srv.poll() is not None:
                        break
                    time.sleep(0.25)
            good = run(folder)
        except (OSError, ValueError, KeyError) as e:
            note(f"Fehler im Selbsttest: {e!r}")
        finally:
            try:
                req("POST", "quit", b"")
            except (OSError, ValueError):
                pass
            try:
                srv.wait(20)
            except subprocess.TimeoutExpired:
                srv.kill()
    if not good:
        note("--- Server")
        for l in server_log.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]:
            note("  " + l[:300])
    note("SELBSTTEST " + ("BESTANDEN" if good else "NICHT BESTANDEN"))
    (ROOT / "testbericht.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.rmtree(folder, ignore_errors=True)
    sys.exit(0 if good else 1)


main()
