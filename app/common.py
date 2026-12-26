"""Gemeinsame Pfade und Hilfsfunktionen."""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

WINDOWS = os.name == "nt"
EXE = ".exe" if WINDOWS else ""
BIN = "Scripts" if WINDOWS else "bin"        # Programme einer Python-Umgebung
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ROOT = Path(__file__).resolve().parent.parent
APP = Path(__file__).resolve().parent
PROJECTS = Path(os.environ.get("VIDEOTR_PROJEKTE") or ROOT / "projekte")
MODELS = ROOT / "models"
FFBIN = ROOT / "tools" / "ffmpeg"
FFMPEG = str(FFBIN / ("ffmpeg" + EXE))
FFPROBE = str(FFBIN / ("ffprobe" + EXE))
PY_APP = str(ROOT / "env-app" / BIN / ("python" + EXE))
PY_TTS = str(ROOT / "env-tts" / BIN / ("python" + EXE))

# Eigenes Ollama im App-Ordner, stoert ein schon installiertes nicht
OLLAMA_EXE = ROOT / "tools" / "ollama" / ("ollama" + EXE)


def _konto() -> int:
    """Laufende Nummer des Benutzerkontos auf diesem Rechner, das erste hat 0."""
    if not WINDOWS:
        return os.getuid() - 501
    try:
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "whoami.exe"
        sid = subprocess.run([str(exe), "/user", "/fo", "csv", "/nh"], capture_output=True,
                             timeout=10, creationflags=NO_WINDOW).stdout
        return int(re.search(rb"-(\d+)\"\s*$", sid)[1]) - 1001
    except (OSError, subprocess.SubprocessError, TypeError):
        return 0


# Jedes Benutzerkonto bekommt eigene Anschluesse, sonst landet man in der App des anderen
VERSATZ = int(os.environ.get("VIDEOTR_VERSATZ") or max(_konto(), 0) % 1000)
OLLAMA_HOST = f"127.0.0.1:{11436 + VERSATZ}"
OLLAMA = "http://" + OLLAMA_HOST
TRANSLATE_MODEL = "translategemma:12b"      # 27b passt nicht in 16 GB
if WINDOWS:     # bei genug Grafikspeicher traegt install.ps1 hier das groessere Modell ein
    try:
        TRANSLATE_MODEL = ((MODELS / "uebersetzung.txt").read_text(encoding="ascii").strip()
                           or TRANSLATE_MODEL)
    except (OSError, ValueError):
        pass
WHISPER_MODEL = "large-v3" if WINDOWS else "mlx-community/whisper-large-v3-mlx"


class StepError(Exception):
    """Fehler mit einer Meldung, die der Nutzer lesen soll."""


class Cancelled(Exception):
    pass


class Job:
    """Ein laufender Auftrag: seine Prozesse und ob der Nutzer abgebrochen hat."""

    def __init__(self, procs: set, cancelled):
        self.procs, self.cancelled = procs, cancelled

    def check(self):
        if self.cancelled():
            raise Cancelled()


def worker_env(offline: bool) -> dict:
    env = dict(os.environ)
    env["PATH"] = str(FFBIN) + os.pathsep + env.get("PATH", "")
    env["HF_HOME"] = str(MODELS / "hf")
    env["TORCH_HOME"] = str(MODELS / "torch")
    env["NLTK_DATA"] = str(MODELS / "nltk")
    env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    env["PYANNOTE_METRICS_ENABLED"] = "0"
    env["PYTHONUTF8"] = "1"
    env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"     # was Metal nicht kann, rechnet der Prozessor
    env["PYTHONUNBUFFERED"] = "1"
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
    return env


def write_json(path: Path, data) -> None:
    """Erst daneben schreiben, dann ersetzen: nie eine halbe Datei."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Virenscanner oder Leser haelt die Datei kurz fest
            if attempt == 9:
                raise
            time.sleep(0.05)


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_ff(args: list, job: Job = None, on_time=None) -> str:
    """Mit job laesst sich ffmpeg abbrechen; dann kommt Cancelled statt StepError.
    on_time bekommt laufend die Sekunden, die ffmpeg schon geschrieben hat."""
    if on_time:
        args = [args[0], "-progress", "pipe:1", "-stats_period", "0.5", *args[1:]]
    if job:
        job.check()
    proc = subprocess.Popen([str(a) for a in args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if job:
        job.procs.add(proc)
        if job.cancelled():     # Abbruch genau zwischen Start und Eintragen
            proc.kill()
    try:
        if on_time:
            errors = []
            reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
            reader.start()
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and value.isdigit():
                    on_time(int(value) / 1e6)
            proc.wait()
            reader.join()
            out, err = "", "".join(errors)
        else:
            out, err = proc.communicate()
    finally:
        if job:
            job.procs.discard(proc)
    if job:
        job.check()
    if proc.returncode != 0:
        tail = "\n".join(err.strip().splitlines()[-6:])
        raise StepError("ffmpeg-Fehler: " + tail)
    return out


def probe(path: Path) -> dict:
    try:
        out = run_ff([FFPROBE, "-v", "error", "-show_entries",
                      "format=duration:stream=codec_type,codec_name:stream_disposition=attached_pic",
                      "-of", "json", path])
    except StepError:
        raise StepError("Diese Datei kann nicht als Video gelesen werden.")
    d = json.loads(out)
    streams = d.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video"
             and not s.get("disposition", {}).get("attached_pic")]
    return {
        "duration": float(d.get("format", {}).get("duration") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "has_video": bool(video),
    }


# ---------- Untertitel ----------

def _ts(t: float) -> str:
    ms = int(round(max(t, 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _wrap(text: str, width: int) -> list:
    if len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]", text)) > len(text) / 3:
        # Chinesisch und Japanisch haben keine Leerzeichen, die Zeichen sind doppelt so breit
        n = width // 2
        # Satzzeichen duerfen nicht am Zeilenanfang stehen
        return re.findall(rf"\S.{{0,{n - 1}}}[。！？、，；：」』）]*", text)
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def make_srt(segments: list, key: str) -> str:
    """Hoechstens zwei Zeilen je Einblendung; lange Saetze werden zeitlich geteilt."""
    out, n = [], 1
    for s in segments:
        lines = _wrap(s.get(key) or "", 42)
        if not lines:
            continue
        blocks = [lines[i:i + 2] for i in range(0, len(lines), 2)]
        total = sum(len(l) for b in blocks for l in b)
        t, span = s["start"], s["end"] - s["start"]
        for b in blocks:
            d = span * sum(len(l) for l in b) / total
            out.append(f"{n}\n{_ts(t)} --> {_ts(t + d)}\n" + "\n".join(b) + "\n")
            n += 1
            t += d
    return "\n".join(out)
