"""Laedt die KI-Modelle einmal herunter; danach arbeitet VST ohne Internet.

Aufruf durch install.ps1: modelle.py erkennung (env-app) oder modelle.py stimme (env-tts)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from common import MODELS, WHISPER_MODEL, worker_env  # noqa: E402

os.environ.update(worker_env(False))        # vor den Bibliotheken: legt die Ordner fest

if sys.argv[1] == "erkennung":
    import nltk
    import whisperx
    (MODELS / "whisper").mkdir(parents=True, exist_ok=True)
    whisperx.load_model(WHISPER_MODEL, "cpu", compute_type="int8", language="en",
                        download_root=str(MODELS / "whisper"))
    whisperx.load_align_model(language_code="en", device="cpu")
    if not nltk.download("punkt_tab", download_dir=str(MODELS / "nltk")):
        raise SystemExit("punkt_tab could not be downloaded")
    ready = "Spracherkennung.bereit"
else:
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    ready = "Stimme.bereit"
(MODELS / ready).touch()
sys.stdout.flush()
os._exit(0)     # beim Aufraeumen stuerzen die Bibliotheken manchmal ab
