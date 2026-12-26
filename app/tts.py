"""Schritt 4: uebersetzten Text sprechen (laeuft in env-tts).

Aufruf: tts.py <stimmprobe.wav oder ""> <Sprache>
Danach je Zeile auf stdin ein Satz {"out": wav, "text": str, "ref": stimmprobe}; Antwort "@@fertig".
"""
import json
import os
import sys
import wave

import numpy as np
import torch

from sprachen import SPRACHEN, STANDARD, chunks


def say(word):
    print("@@" + word, flush=True)


def trim(x, sr):
    """Stille am Anfang und Ende abschneiden."""
    win = int(sr * 0.02)
    n = len(x) // win
    if n < 3:
        return x
    rms = np.sqrt(np.mean(x[:n * win].reshape(n, win) ** 2, axis=1))
    loud = np.nonzero(rms > max(0.006, rms.max() * 0.03))[0]
    if not loud.size:
        return x[:0]
    a = max(loud[0] * win - int(sr * 0.04), 0)
    b = min((loud[-1] + 1) * win + int(sr * 0.10), len(x))
    y = x[a:b].copy()
    f = min(int(sr * 0.01), len(y) // 2)
    y[:f] *= np.linspace(0, 1, f)
    y[-f:] *= np.linspace(1, 0, f)
    return y


def speak(model, text, sr, kw, lang):
    """Erkennt an der Laenge, wenn das Modell etwas verschluckt oder dazuerfindet."""
    expected = max(len(text) / SPRACHEN[lang].tempo, 0.5)
    best, best_err = None, None
    for attempt in range(4):
        torch.manual_seed(1000 + attempt)
        x = trim(model.generate(text, language_id=lang, **kw).squeeze(0).numpy()
                 .astype(np.float32), sr)
        ratio = max(len(x) / sr, 0.01) / expected
        err = abs(float(np.log(ratio)))
        if best is None or err < best_err:
            best, best_err = x, err
        if 0.6 <= ratio <= 1.7 or (expected < 0.8 and 0.4 <= ratio <= 2.6):
            break
    return best


def main():
    ref = sys.argv[1] if len(sys.argv) > 1 else ""
    lang = sys.argv[2] if len(sys.argv) > 2 else STANDARD
    device = os.environ.get("VIDEOTR_GERAET") or (
        "cuda" if torch.cuda.is_available() else
        "mps" if torch.backends.mps.is_available() else "cpu")
    if device == "cuda":
        torch.set_num_threads(2)        # mehrere Sprecher teilen sich den Prozessor
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    import tts_schnell

    tts_schnell.install()

    model = ChatterboxMultilingualTTS.from_pretrained(device=device)
    sr = model.sr
    voices = {}

    def use(sample):
        """Stimme fuer den naechsten Satz; jede Stimmprobe wird nur einmal berechnet."""
        if sample not in voices:
            model.prepare_conditionals(sample, exaggeration=kw["exaggeration"])
            voices[sample] = model.conds
        model.conds = voices[sample]

    # Stimmprobe ist in einer anderen Sprache: cfg_weight 0 verhindert, dass der Akzent mitkommt
    kw = {"cfg_weight": 0.0, "exaggeration": 0.5, "temperature": 0.7}
    voices[""] = model.conds       # Standardstimme
    try:
        use(ref)
        if device == "mps" and tts_schnell.beschleunigen(model):
            print("Sprachmodell: MLX", file=sys.stderr, flush=True)
        if device == "mps":     # Probesatz: klappt Metal hier wirklich?
            if not np.isfinite(speak(model, "Merhaba, nasılsınız?", sr, kw, "tr")).all():
                raise RuntimeError("Metal liefert ungueltige Werte")
    except (RuntimeError, TypeError, NotImplementedError) as e:
        if device != "mps" or "out of memory" in str(e).lower():
            raise
        print(f"Metal geht nicht, Prozessor wird benutzt: {e}", file=sys.stderr, flush=True)
        device = "cpu"
        del model
        tts_schnell.install()       # wieder der Weg ueber PyTorch
        torch.mps.empty_cache()
        model = ChatterboxMultilingualTTS.from_pretrained(device=device)
        voices = {"": model.conds}
    print("Geraet:", device, file=sys.stderr, flush=True)
    say("bereit")

    for line in sys.stdin:
        it = json.loads(line)
        use(it.get("ref", ref))
        x = np.concatenate([speak(model, t, sr, kw, lang) for t in chunks(it["text"], lang)])
        if not len(x):
            x = np.zeros(int(sr * 0.2), np.float32)
        tmp = it["out"] + ".tmp"
        with wave.open(tmp, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        os.replace(tmp, it["out"])
        if device == "mps":
            torch.mps.empty_cache()     # sonst waechst der Speicher mit jedem Satz
        say("fertig")


if __name__ == "__main__":
    main()
