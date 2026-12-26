"""Verlangsamt Bild und Originalton dort, wo die tuerkische Stimme mehr Zeit braucht."""
import hashlib
import json
import wave
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from common import FFMPEG, FFPROBE, WINDOWS, StepError, run_ff

SR = 48000
VOICE_SPEED = 1.15      # schneller soll die Stimme moeglichst nicht sprechen
MAX_SLOW = 1.6          # staerker verlangsamt sieht das Bild unnatuerlich aus
GAP = 0.06


class Timeline:
    """Stuecke (Beginn, Ende, Faktor) und die Umrechnung alte Zeit -> neue Zeit."""

    def __init__(self, pieces):
        self.pieces = pieces
        self.new = [0.0]
        for a, b, f in pieces:
            self.new.append(self.new[-1] + (b - a) * f)
        self.total = self.new[-1]
        self.changed = any(f > 1 for _, _, f in pieces)
        self.key = hashlib.sha256(json.dumps(
            [[round(x, 3) for x in p] for p in pieces]).encode()).hexdigest()[:12]

    def at(self, t):
        i = max(min(bisect_right([p[0] for p in self.pieces], t) - 1, len(self.pieces) - 1), 0)
        a, _, f = self.pieces[i]
        return self.new[i] + (t - a) * f


def make_timeline(segments, durations, total) -> Timeline:
    total = max(total, segments[-1]["end"])
    pieces, pos = [], 0.0
    for i, (s, d) in enumerate(zip(segments, durations)):
        start = min(max(s["start"], pos), total)
        end = segments[i + 1]["start"] if i + 1 < len(segments) else total
        end = min(max(end, start), total)
        if start - pos > 1e-6:
            pieces.append((pos, start, 1.0))
        if end - start > 1e-6:
            f = min(max((d / VOICE_SPEED + GAP) / (end - start), 1.0), MAX_SLOW)
            pieces.append((start, end, f if f >= 1.03 else 1.0))
        pos = max(pos, end)
    if total - pos > 1e-6:
        pieces.append((pos, total, 1.0))
    # Gleich schnelle Nachbarn zusammenfassen
    out = []
    for p in pieces:
        if out and out[-1][2] == p[2]:
            out[-1] = (out[-1][0], p[1], p[2])
        else:
            out.append(p)
    return Timeline(out)


def stretch_audio(src, dst, tl, tmp, job=None):
    """Tonhoehe bleibt gleich. Jedes Stueck wird auf die genaue Laenge gebracht."""
    tmp.mkdir(exist_ok=True)

    def one(i):
        a, b, f = tl.pieces[i]
        if f == 1:
            return None
        out = tmp / f"o{i}.wav"
        run_ff([FFMPEG, "-y", "-v", "error", "-ss", f"{a:.4f}", "-t", f"{b - a:.4f}", "-i", src,
                "-af", f"atempo={1 / f:.5f}", "-ac", "2", "-ar", SR, "-c:a", "pcm_s16le", out], job)
        return out

    with ThreadPoolExecutor(8) as ex:
        files = list(ex.map(one, range(len(tl.pieces))))
    part = dst.with_name("tmp_" + dst.name)
    fade = np.linspace(0, 1, 240, dtype=np.float32)[:, None]    # 5 ms, sonst knackt es
    with wave.open(str(src), "rb") as w, wave.open(str(part), "wb") as o:
        o.setnchannels(2)
        o.setsampwidth(2)
        o.setframerate(SR)
        for i, (a, b, f) in enumerate(tl.pieces):
            want = round(tl.new[i + 1] * SR) - round(tl.new[i] * SR)
            if files[i]:
                with wave.open(str(files[i]), "rb") as c:
                    raw = c.readframes(want)
                files[i].unlink()
            else:
                w.setpos(min(round(a * SR), w.getnframes()))
                raw = w.readframes(want)
            x = np.frombuffer(raw, dtype="<i2").reshape(-1, 2).astype(np.float32)
            if len(x) < want:
                x = np.concatenate([x, np.zeros((want - len(x), 2), np.float32)])
            else:
                x = x.copy()
            if len(x) > 480:
                x[:240] *= fade
                x[-240:] *= fade[::-1]
            o.writeframes(x.astype("<i2").tobytes())
    part.replace(dst)


def _expr(tl):
    """T plus die Verzoegerung aller schon vergangenen Stuecke, ausgewogen geklammert."""
    terms = [f"{f - 1:.6f}*clip(T-{a:.4f},0,{b - a:.4f})" for a, b, f in tl.pieces if f > 1]
    while len(terms) > 1:
        terms = ["(" + "+".join(terms[i:i + 8]) + ")" for i in range(0, len(terms), 8)]
    return f"(T+{terms[0]})/TB"


def stretch_video(src, dst, tl, tmp, job=None, on_time=None):
    rate = run_ff([FFPROBE, "-v", "error", "-select_streams", "V:0", "-show_entries",
                   "stream=avg_frame_rate", "-of", "csv=p=0", src]).strip().strip(",")
    try:
        n, d = (rate.split("/") + ["1"])[:2]
        if not 5 <= float(n) / float(d) <= 121:
            rate = "30"
    except (ValueError, ZeroDivisionError):
        rate = "30"
    script = tmp / "bild_filter.txt"
    script.write_text(f"setpts='{_expr(tl)}',fps={rate},format=yuv420p", encoding="ascii")
    part = dst.with_name("tmp_" + dst.name)
    base = [FFMPEG, "-y", "-v", "error", "-i", src, "-map", "0:V:0", "-an", "-sn",
            "-/filter:v", script]
    fast = (["h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "22", "-b:v", "0"] if WINDOWS
            else ["h264_videotoolbox", "-q:v", "65"])
    try:
        run_ff(base + ["-c:v", *fast, part], job, on_time)
    except StepError:       # Hardware-Kodierer nicht verfuegbar
        run_ff(base + ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", part], job, on_time)
    part.replace(dst)


def is_ready(work, tl) -> bool:
    return (work / f"bild-{tl.key}.mp4").exists() and (work / f"original-{tl.key}.wav").exists()


def prepare(source, original_wav, work, tl, job=None, on_time=None):
    """Gibt (Bild ohne Ton, Originalton) zurueck; schon Berechnetes wird wiederverwendet."""
    video, audio = work / f"bild-{tl.key}.mp4", work / f"original-{tl.key}.wav"
    tmp = work / "strecken"
    tmp.mkdir(exist_ok=True)
    with ThreadPoolExecutor(2) as ex:
        tasks = []
        if not audio.exists():
            tasks.append(ex.submit(stretch_audio, original_wav, audio, tl, tmp, job))
        if not video.exists():
            tasks.append(ex.submit(stretch_video, source, video, tl, tmp, job, on_time))
        for t in tasks:
            t.result()
    for old in [*work.glob("bild-*.mp4"), *work.glob("original-*.wav")]:
        if old not in (video, audio):
            old.unlink(missing_ok=True)
    return video, audio
