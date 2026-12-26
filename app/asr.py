"""Schritt 2: englische Sprache -> Text mit Zeiten (laeuft in env-app).

Aufruf: asr.py <audio> <segments.json>
"""
import json
import os
import sys

import numpy as np

from common import MODELS, WHISPER_MODEL, WINDOWS, write_json


def progress(p, msg, chars=0):
    print("@@" + json.dumps({"p": p, "msg": msg, "chars": chars}), flush=True)


# Ohne Vorbild laesst Whisper manchmal Satzzeichen und Grossbuchstaben weg
STYLE = "Hello, and welcome. Today, we'll talk about a few things. Ready? Let's begin!"

MAX_LEN = 12.0     # Sekunden je Abschnitt
MIN_LEN = 2.0      # kuerzere Abschnitte werden mit dem Nachbarn verbunden
MAX_GAP = 0.6


def words_of(seg):
    """Woerter mit Zeiten; Woerter ohne Zeit (z. B. Zahlen) erben die des Nachbarn."""
    out, last = [], seg["start"]
    for w in seg.get("words") or []:
        text = (w.get("word") or "").strip()
        if not text:
            continue
        start = float(w.get("start", last))
        end = float(w.get("end", start))
        out.append({"t": text, "s": start, "e": max(end, start)})
        last = out[-1]["e"]
    return out


def split_long(words):
    """Teilt zu lange Saetze an der besten Stelle (Satzzeichen, Pause, Mitte)."""
    if len(words) < 6 or words[-1]["e"] - words[0]["s"] <= MAX_LEN:
        return [words]
    total = words[-1]["e"] - words[0]["s"]
    best, best_score = None, -1e9
    for i in range(3, len(words) - 2):
        gap = words[i]["s"] - words[i - 1]["e"]
        pos = (words[i]["s"] - words[0]["s"]) / total
        score = min(gap, 1.0) * 2 - abs(pos - 0.5) * 2
        if words[i - 1]["t"][-1] in ".?!":
            score += 2
        elif words[i - 1]["t"][-1] in ",;:":
            score += 1
        if score > best_score:
            best, best_score = i, score
    return split_long(words[:best]) + split_long(words[best:])


def build_segments(raw):
    parts = []
    for seg in raw:
        words = words_of(seg)
        if words:
            for ws in split_long(words):
                parts.append({"start": ws[0]["s"], "end": ws[-1]["e"],
                              "en": " ".join(w["t"] for w in ws)})
        elif (seg.get("text") or "").strip():
            parts.append({"start": float(seg["start"]), "end": float(seg["end"]),
                          "en": seg["text"].strip()})
    parts.sort(key=lambda s: s["start"])

    merged = []
    for s in parts:
        if merged:
            p = merged[-1]
            short = min(p["end"] - p["start"], s["end"] - s["start"]) < MIN_LEN
            if short and s["start"] - p["end"] < MAX_GAP and s["end"] - p["start"] <= MAX_LEN:
                p["en"] += " " + s["en"]
                p["end"] = max(p["end"], s["end"])
                continue
        merged.append(dict(s))
    for i, s in enumerate(merged):
        s["id"] = i
        s["start"] = round(s["start"], 3)
        s["end"] = round(max(s["end"], s["start"] + 0.2), 3)
        s["tr"] = ""
    return merged


SR = 16000


def cut_points(x):
    """Teilt den Ton alle 20 bis 29 s an der leisesten Stelle. So beginnt kein Stueck
    mitten im Wort, und jedes bekommt das Vorbild fuer Satzzeichen."""
    win = SR // 50
    n = len(x) // win
    rms = np.sqrt(np.mean(x[:n * win].reshape(n, win) ** 2, axis=1)) if n else np.zeros(0)
    smooth = np.convolve(rms, np.ones(15) / 15, "same") if n >= 15 else rms     # 0,3 s
    cuts, pos = [0], 0
    while len(x) - pos > 29 * SR:
        lo, hi = (pos + 20 * SR) // win, (pos + 29 * SR) // win
        pos = (lo + int(np.argmin(smooth[lo:hi]))) * win
        cuts.append(pos)
    return cuts + [len(x)]


def main():
    audio_path, out_path = sys.argv[1], sys.argv[2]
    progress(0.02, "Spracherkennung wird geladen")
    import importlib

    import mlx.core as mx
    from mlx_whisper import transcribe
    from mlx_whisper.audio import load_audio

    x = np.array(load_audio(audio_path), dtype=np.float32)
    cuts = cut_points(x)
    # Modell schon hier laden, damit die Zeitschaetzung Laden und Arbeiten trennen kann
    importlib.import_module("mlx_whisper.transcribe").ModelHolder.get_model(WHISPER_MODEL, mx.float16)
    progress(0.15, "Sprache wird erkannt")
    raw, total = [], max(len(x), 1)
    for a, b in zip(cuts, cuts[1:]):
        part = x[a:b]
        # Stille auslassen, dort erfindet Whisper gern Text
        if len(part) < SR // 5 or np.sqrt(np.mean(part ** 2)) < 0.0005:
            continue
        got = transcribe(part, path_or_hf_repo=WHISPER_MODEL, language="en",
                         word_timestamps=True, initial_prompt=STYLE,
                         condition_on_previous_text=False, hallucination_silence_threshold=2.0,
                         verbose=None)
        off = a / SR
        for seg in got["segments"]:
            if seg.get("no_speech_prob", 0) > 0.8 and seg.get("avg_logprob", 0) < -0.7:
                continue
            seg["start"], seg["end"] = float(seg["start"]) + off, float(seg["end"]) + off
            for w in seg.get("words") or []:
                w["start"], w["end"] = float(w["start"]) + off, float(w["end"]) + off
            raw.append(seg)
        progress(0.15 + 0.83 * b / total, "Sprache wird erkannt",
                 sum(len(s.get("text") or "") for s in raw))
    write_json(out_path, build_segments(tighten(sentences(raw), x)))
    progress(1.0, "Text erkannt")


def main_windows():
    """Unter Windows rechnet WhisperX auf der NVIDIA-Karte und bestimmt die Zeiten selbst."""
    audio_path, out_path = sys.argv[1], sys.argv[2]
    progress(0.02, "Spracherkennung wird geladen")
    from voice import best_card
    os.environ.update(best_card())
    import torch
    import whisperx

    cuda = torch.cuda.is_available()
    device = "cuda" if cuda else "cpu"
    model = whisperx.load_model(WHISPER_MODEL, device,
                                compute_type="float16" if cuda else "int8", language="en",
                                download_root=str(MODELS / "whisper"),
                                asr_options={"initial_prompt": STYLE})
    audio = whisperx.load_audio(audio_path)
    progress(0.15, "Sprache wird erkannt")
    raw = model.transcribe(
        audio, batch_size=16 if cuda else 4, language="en",
        progress_callback=lambda p: progress(0.15 + 0.6 * p / 100, "Sprache wird erkannt")
    )["segments"]
    del model
    if cuda:
        torch.cuda.empty_cache()
    if raw:
        progress(0.75, "Zeiten werden genau bestimmt")
        amodel, meta = whisperx.load_align_model(language_code="en", device=device)
        raw = whisperx.align(raw, amodel, meta, audio, device,
                             return_char_alignments=False)["segments"]
    write_json(out_path, build_segments(raw))
    progress(1.0, "Text erkannt")


def tighten(sents, x):
    """Whisper zaehlt die Pause vor einem Satz oft zum ersten Wort. Beginn und Ende
    werden deshalb bis dorthin geschoben, wo wirklich etwas zu hoeren ist."""
    win = SR // 50
    n = len(x) // win
    if not n:
        return sents
    rms = np.sqrt(np.mean(x[:n * win].reshape(n, win) ** 2, axis=1))
    loud = rms > 0.12 * np.percentile(rms, 95)
    for s in sents:
        a, b = int(s["start"] * 50), min(int(s["end"] * 50), n)
        hits = np.nonzero(loud[a:b])[0]
        if len(hits) < 3:
            continue
        # Kurzer Rest, der noch zum vorigen Satz gehoert, danach eine Pause
        gaps = np.nonzero(np.diff(hits) > 15)[0]
        if len(gaps) and a > 0 and loud[a - 1] and hits[gaps[0]] <= 15 and len(hits) - gaps[0] > 3:
            hits = hits[gaps[0] + 1:]
        start = max((a + hits[0]) / 50 - 0.04, s["start"])
        end = min((a + hits[-1] + 1) / 50 + 0.06, s["end"])
        for w in s["words"]:        # auch die Wortzeiten, damit spaeteres Teilen stimmt
            w["start"], w["end"] = min(max(w["start"], start), end), min(max(w["end"], start), end)
        s["start"], s["end"] = start, end
    return sents


def sentences(raw):
    """Whisper teilt nach Zeit, nicht nach Saetzen. Hier werden ganze Saetze daraus."""
    out, cur, words = [], [], []
    for s in raw:
        # Ohne Leerzeichen davor gehoert ein Teil zum vorigen Wort, z. B. "$262" ".49"
        parts = [dict(w) for w in s.get("words") or [] if (w.get("word") or "").strip()]
        glued = []
        for w in parts:
            if glued and not w["word"].startswith(" "):
                glued[-1]["word"] += w["word"]
                glued[-1]["end"] = w["end"]
            else:
                glued.append(w)
        words += words_of({**s, "words": glued})
    for w in words:
        if cur and w["s"] - cur[-1]["e"] > 1.5:
            out.append(cur)
            cur = []
        cur.append(w)
        if w["t"].rstrip("\"')”’")[-1:] in (".", "?", "!") and w["t"].lower() not in ABBR:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [{"start": c[0]["s"], "end": c[-1]["e"],
             "words": [{"word": w["t"], "start": w["s"], "end": w["e"]} for w in c]} for c in out]


ABBR = {"mr.", "mrs.", "ms.", "dr.", "st.", "vs.", "e.g.", "i.e.", "u.s.", "prof.", "etc."}


if __name__ == "__main__":
    main_windows() if WINDOWS else main()
    # Beim Aufraeumen stuerzen die Bibliotheken manchmal ab, darum sofort beenden
    sys.stdout.flush()
    os._exit(0)
