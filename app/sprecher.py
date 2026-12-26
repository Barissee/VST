"""Findet heraus, wer welchen Satz spricht (laeuft in env-tts).

Aufruf: sprecher.py <original.wav> <segmente.json> <merkmale.npz>
Benutzt den Stimmvergleich, der im Stimmmodell schon steckt (CAMPPlus). Hier wird jeder Satz
nur in Zahlen umgerechnet; die Gruppen bildet gruppen(), damit man sie schnell aendern kann.
"""
import json
import os
import sys
import wave

import numpy as np

SR = 16000
STUECK = 3.0        # Sekunden Ton je Vergleich
GRENZE = 0.5        # gemessen: dieselbe Person liegt meist unter 0.3, verschiedene ueber 0.6
MIN_DAUER = 4.0     # wer insgesamt weniger spricht, bekommt keine eigene Stimme
HOECHSTENS = 6


def gruppen(x, segments, count=0) -> list:
    """Nummer des Sprechers je Satz, ab 1 in der Reihenfolge, in der sie zum ersten Mal
    sprechen. count 0 = selbst herausfinden."""
    from scipy.cluster.hierarchy import fcluster, linkage

    if count == 1 or len(segments) < 2:
        return [1] * len(segments)
    dur = np.array([s["end"] - s["start"] for s in segments])
    known = np.linalg.norm(x, axis=1) > 0.5
    # Kurze Saetze sind ungenau: Die Gruppen entstehen nur aus den langen
    base = known & (dur >= 3)
    if dur[base].sum() < 2 * MIN_DAUER:
        base = known & (dur >= 1)
    if base.sum() < 2:
        return [1] * len(segments)
    v, d = x[base], dur[base]
    tree = linkage(v, "average", metric="cosine")

    def big(labels):
        """Gruppen mit genug Sprache, die groesste zuerst."""
        size = {g: d[labels == g].sum() for g in np.unique(labels)}
        return sorted((g for g in size if size[g] >= MIN_DAUER), key=lambda g: -size[g])

    if count:       # so lange feiner teilen, bis genug grosse Gruppen da sind
        for k in range(count, len(v) + 1):
            labels = fcluster(tree, k, "maxclust")
            if len(big(labels)) >= count:
                break
        else:
            labels = fcluster(tree, count, "maxclust")
    else:
        labels = fcluster(tree, GRENZE, "distance")
    groups = big(labels)[:count or HOECHSTENS]
    if len(groups) < 2:
        return [1] * len(segments)
    center = np.array([v[labels == g].mean(axis=0) for g in groups])
    center /= np.linalg.norm(center, axis=1, keepdims=True)
    score = x @ center.T
    out = []
    for i, s in enumerate(segments):
        row = score[i].copy()
        if i and dur[i] < 3 and s["start"] - segments[i - 1]["end"] < 0.5:
            row[out[-1]] += 0.1     # kurzer Satz ohne Pause: eher noch dieselbe Person
        out.append(int(row.argmax()))
    order = {g: n for n, g in enumerate(dict.fromkeys(out), 1)}
    return [order[g] for g in out]


def merkmale(wav, segments, on_progress=lambda p: None):
    import torch
    import torchaudio.functional as F
    from chatterbox.models.s3gen.xvector import CAMPPlus
    from huggingface_hub import hf_hub_download

    state = torch.load(hf_hub_download("ResembleAI/chatterbox", "s3gen.pt"), map_location="cpu",
                       weights_only=True, mmap=True)
    net = CAMPPlus(memory_efficient=False)      # wie in s3gen.py
    prefix = "speaker_encoder."
    net.load_state_dict({k[len(prefix):]: v for k, v in state.items() if k.startswith(prefix)})
    net.eval()
    out = []
    with wave.open(wav, "rb") as w, torch.inference_mode():
        rate, ch, total = w.getframerate(), w.getnchannels(), w.getnframes()
        for i, s in enumerate(segments):
            a = min(int(s["start"] * rate), total)
            n = min(max(int((s["end"] - s["start"]) * rate), int(0.5 * rate)), total - a)
            w.setpos(a)
            x = np.frombuffer(w.readframes(n), dtype="<i2").reshape(-1, ch).mean(axis=1) / 32768
            if len(x) < 0.3 * rate or np.abs(x).max() < 1e-3:
                out.append(np.zeros(192, np.float32))
                continue
            y = F.resample(torch.from_numpy(x.astype(np.float32)), rate, SR)
            size = int(STUECK * SR)
            k = max(1, round(len(y) / size))    # lange Saetze in Stuecken, dann der Mittelwert
            vec = [net.inference([p])[0] for p in torch.chunk(y, k)]
            v = torch.stack([v / v.norm() for v in vec]).mean(0)
            out.append((v / v.norm()).numpy())
            on_progress((i + 1) / len(segments))
    return np.array(out, np.float32)


def main():
    wav, segs, target = sys.argv[1:4]
    with open(segs, encoding="utf-8") as f:
        segments = json.load(f)

    def show(p):
        print("@@" + json.dumps({"p": p, "msg": "Sprecher werden unterschieden"}), flush=True)

    x = merkmale(wav, segments, show)
    with open(target + ".tmp", "wb") as f:
        np.savez(f, ids=[s["id"] for s in segments], x=x)
    os.replace(target + ".tmp", target)


if __name__ == "__main__":
    main()
