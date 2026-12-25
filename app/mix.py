"""Schritt 5: uebersetzte Saetze an die richtige Stelle setzen und ins Video mischen."""
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from common import FFMPEG, StepError, make_srt, run_ff
from sprachen import SPRACHEN, files

SR = 48000
MAX_SPEED = 1.35        # darueber klingt es gehetzt
MAX_SPEED_LATE = 1.6    # nur, wenn die Stimme schon deutlich hinterherhaengt
GAP = 0.06


def wav_len(path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def plan(segments, durations, total):
    """Startzeit und Tempo je Satz. Ein Satz darf bis zum Beginn des naechsten dauern."""
    out, cursor = [], 0.0
    for i, (s, d) in enumerate(zip(segments, durations)):
        start = max(s["start"], cursor)
        limit = segments[i + 1]["start"] - GAP if i + 1 < len(segments) else max(total, s["end"])
        cap = MAX_SPEED_LATE if start - s["start"] > 1.5 else MAX_SPEED
        avail = limit - start
        speed = cap if avail <= 0.2 else min(max(d / avail, 1.0), cap)
        out.append({"start": start, "speed": speed, "len": d / speed})
        cursor = start + d / speed + GAP
    return out


def _load_clip(path):
    with wave.open(str(path), "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
    loud = x[np.abs(x) > 0.01]
    if loud.size:   # alle Saetze gleich laut
        gain = 0.12 / float(np.sqrt(np.mean(loud ** 2)))
        x = x * min(gain, 0.95 / float(np.abs(x).max()))
    return x


def _soft(x):
    """Zu laute Stellen weich begrenzen statt hart abschneiden."""
    y = np.abs(x)
    return np.where(y <= 0.8, x, np.sign(x) * (0.8 + 0.2 * np.tanh((y - 0.8) / 0.2)))


def build(work: Path, original_wav: Path, segments, clips, total, vol_orig: float,
          vol_tr: float, on_progress, job=None):
    """Schreibt work/tr.wav (Mischung) und work/stimme.wav (nur die neue Stimme).
    Lautstaerken von 0 bis 1. Gibt den Zeitplan zurueck."""
    durations = [wav_len(c) for c in clips]
    timing = plan(segments, durations, total)
    fit = work / "fit"
    fit.mkdir(exist_ok=True)

    def one(i):
        dst = fit / f"{i}.wav"
        flt = [] if timing[i]["speed"] < 1.01 else ["-af", f"atempo={timing[i]['speed']:.4f}"]
        run_ff([FFMPEG, "-y", "-v", "error", "-i", clips[i], *flt,
                "-ac", "1", "-ar", SR, "-c:a", "pcm_s16le", dst], job)
        return dst

    with ThreadPoolExecutor(8) as ex:
        files = []
        for f in ex.map(one, range(len(clips))):
            files.append(f)
            on_progress(0.1 * len(files) / len(clips), "Sätze werden an das Video angepasst")

    end = max([total] + [t["start"] + t["len"] for t in timing])
    n_total = int(end * SR)
    block = 30 * SR
    with wave.open(str(original_wav), "rb") as src, wave.open(str(work / "tr.wav"), "wb") as dst, \
            wave.open(str(work / "stimme.wav"), "wb") as solo:
        for w, channels in ((dst, 2), (solo, 1)):
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(SR)
        first, cache = 0, {}
        for a in range(0, n_total, block):
            on_progress(0.1 + 0.2 * a / n_total, "Ton wird gemischt")
            n = min(block, n_total - a)
            buf = np.zeros((n, 2), np.float32)
            speech = np.zeros(n, np.float32)
            data = np.frombuffer(src.readframes(n), dtype="<i2").reshape(-1, 2)
            if vol_orig > 0 and len(data):
                buf[:len(data)] = data.astype(np.float32) / 32768 * vol_orig
            for i in range(first, len(files)):
                pos = int(timing[i]["start"] * SR)
                if pos >= a + n:
                    break
                if i not in cache:
                    cache[i] = _load_clip(files[i])
                x = cache[i]
                lo, hi = max(pos, a), min(pos + len(x), a + n)
                if hi > lo:
                    speech[lo - a:hi - a] += x[lo - pos:hi - pos]
                if pos + len(x) <= a + n:
                    cache.pop(i)
                    first = i + 1
            buf += speech[:, None] * vol_tr
            dst.writeframes((_soft(buf) * 32767).astype("<i2").tobytes())
            solo.writeframes((_soft(speech) * 32767).astype("<i2").tobytes())
    return timing


def mux(source: Path, tr_wav: Path, srt: Path, out: Path, lang, on_progress, total, original=None,
        job=None):
    """Bild unveraendert uebernehmen; nur wenn das nicht geht, neu kodieren."""
    def show(msg):
        on_progress(0.3, msg)
        return lambda t: on_progress(0.3 + 0.7 * min(t / max(total, 0.1), 1), msg)

    base = [FFMPEG, "-y", "-v", "error", "-i", source, "-i", tr_wav, "-i", srt,
            *(["-i", original] if original else []),
            "-map", "0:V:0", "-map", "1:a:0", "-map", "3:a:0" if original else "0:a:0",
            "-map", "2:s:0"]
    tail = ["-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
            "-metadata:s:a:0", f"language={SPRACHEN[lang].iso3}", "-metadata:s:a:1", "language=eng",
            "-metadata:s:s:0", f"language={SPRACHEN[lang].iso3}",
            "-disposition:a:0", "default", "-disposition:a:1", "0", "-disposition:s:0", "0",
            "-movflags", "+faststart", out]
    try:
        run_ff(base + ["-c:v", "copy"] + tail, job, show("Video wird geschrieben"))
    except StepError:
        run_ff(base + ["-c:v", "libx264", "-crf", "19", "-preset", "fast",
                       "-pix_fmt", "yuv420p"] + tail, job, show("Video wird umgewandelt"))


def preview_tracks(folder: Path, original_wav: Path, voice_wav: Path, lang,
                   new_original: bool, job=None):
    """Getrennte Tonspuren, damit die Regler im Player sofort wirken.
    Gibt (neue Datei, Ziel) zurueck; getauscht wird erst, wenn alles fertig ist."""
    names = files(lang)
    voice, old = folder / names["ton_tr"][0], folder / names["ton_orig"][0]
    todo = [(voice_wav, voice)]
    if new_original or not old.exists():
        todo.append((original_wav, old))

    def one(item):
        src, out = item
        tmp = out.with_name("tmp_" + out.name)
        run_ff([FFMPEG, "-y", "-v", "error", "-i", src, "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart", tmp], job)
        return tmp, out

    with ThreadPoolExecutor(2) as ex:
        return list(ex.map(one, todo))


def write_texts(folder: Path, segments, lang):
    for key, name in (("en", "englisch"), ("tr", SPRACHEN[lang].slug)):
        if any((s.get(key) or "").strip() for s in segments):
            (folder / f"{name}.srt").write_text(make_srt(segments, key), encoding="utf-8")
            (folder / f"{name}.txt").write_text(
                "\n".join(s[key] for s in segments if (s.get(key) or "").strip()) + "\n",
                encoding="utf-8")
