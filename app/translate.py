"""Schritt 3: Englisch -> Zielsprache mit TranslateGemma ueber das lokale Ollama."""
import atexit
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

from common import (MODELS, NO_WINDOW, OLLAMA, OLLAMA_EXE, OLLAMA_HOST, TRANSLATE_MODEL, WINDOWS,
                    Cancelled, StepError)
from sprachen import SPRACHEN
from voice import best_card, free_memory

PROMPT = (
    "You are a professional English (en) to {name} ({code}) translator. Your goal is to "
    "accurately convey the meaning and nuances of the original English text while adhering "
    "to {name} grammar, vocabulary, and cultural sensitivities.\n"
    "Produce only the {name} translation, without any additional explanations or commentary. "
    "Please translate the following English text into {name}:\n\n\n"
)
BATCH = 8

# Kein System-Proxy: Anfragen gehen nur an den eigenen Rechner
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _call(path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with _opener.open(req, timeout=timeout) as r:
        return json.loads(r.read())


_server = None


def stop_ollama():
    """Beendet das eigene Ollama ganz, damit der Speicher fuer die Stimme frei ist."""
    global _server
    if _server and _server.poll() is None:
        if WINDOWS:     # dort blieben die Unterprozesse mit dem Modell sonst uebrig
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(_server.pid)],
                           capture_output=True, creationflags=NO_WINDOW)
        else:
            _server.terminate()
        try:
            _server.wait(10)
        except subprocess.TimeoutExpired:
            _server.kill()
    _server = None


atexit.register(stop_ollama)


def ensure_ollama():
    global _server
    try:
        tags = _call("/api/tags", timeout=5)
    except OSError:
        if not OLLAMA_EXE.exists():
            raise StepError("Ollama fehlt. Bitte die Installation noch einmal ausführen.")
        env = dict(os.environ, OLLAMA_HOST=OLLAMA_HOST, OLLAMA_MODELS=str(MODELS / "ollama"),
                   OLLAMA_NUM_PARALLEL="1", OLLAMA_FLASH_ATTENTION="1")
        if free_memory():       # ueber Vulkan naehme Ollama auch Karten, die es nicht nehmen soll
            env["OLLAMA_VULKAN"] = "0"
        # Passt das Modell auf eine Karte, dann nur dort: verteilt rechnet es langsamer
        env.update(best_card(9000 if TRANSLATE_MODEL.endswith(":12b") else 19000))
        _server = subprocess.Popen([str(OLLAMA_EXE), "serve"], env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=NO_WINDOW)
        for _ in range(80):
            time.sleep(0.5)
            try:
                tags = _call("/api/tags", timeout=5)
                break
            except OSError:
                pass
        else:
            raise StepError("Ollama startet nicht. Bitte den Computer neu starten und noch einmal versuchen.")
    if TRANSLATE_MODEL not in [m.get("name") for m in tags.get("models", [])]:
        raise StepError("Das Übersetzungsmodell fehlt. Bitte die Installation noch einmal ausführen.")


OPTIONS = {"temperature": 0, "num_ctx": 4096}


def warm_up():
    """Modell schon laden, damit die Zeitschaetzung Laden und Uebersetzen trennen kann."""
    try:
        _call("/api/generate", {"model": TRANSLATE_MODEL, "keep_alive": "5m", "options": OPTIONS})
    except OSError:
        pass        # _translate versucht es mehrmals und meldet den Fehler


def _translate(text, lang):
    s = SPRACHEN[lang]
    prompt = PROMPT.format(name=s.english, code=s.code or lang)
    body = {
        "model": TRANSLATE_MODEL,
        "messages": [{"role": "user", "content": prompt + text}],
        "stream": False,
        "keep_alive": "5m",
        "options": OPTIONS,
    }
    for attempt in range(3):    # stuerzt das Modell ab, laedt Ollama es beim naechsten Mal neu
        try:
            return _call("/api/chat", body)["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            err = StepError("Ollama-Fehler: " + e.read().decode("utf-8", "replace")[:300])
            if e.code < 500:
                raise err
        except OSError as e:
            err = StepError(f"Ollama antwortet nicht: {e}")
        print(f"{err} (Versuch {attempt + 1})", flush=True)
        time.sleep(2)
    raise err


def _lines(text):
    return [l.strip() for l in text.splitlines() if l.strip()]


def translate_batch(texts, lang):
    """Mehrere Saetze zusammen geben dem Modell Kontext. Passt die Zeilenzahl
    danach nicht, wird Satz fuer Satz uebersetzt."""
    texts = [" ".join(t.split()) for t in texts]
    if len(texts) > 1:
        got = _lines(_translate("\n".join(texts), lang))
        if len(got) == len(texts):
            return got
    return [" ".join(_lines(_translate(t, lang))) for t in texts]


def translate_segments(segments, lang, on_progress, cancelled, save):
    ensure_ollama()
    warm_up()
    todo = [s for s in segments if s["en"].strip() and not s.get("tr", "").strip()]
    try:
        for i in range(0, len(todo), BATCH):
            if cancelled():
                raise Cancelled()
            on_progress(sum(len(s["en"]) for s in todo[:i]), f"Übersetzung: Satz {i + 1} von {len(todo)}")
            part = todo[i:i + BATCH]
            for s, tr in zip(part, translate_batch([s["en"] for s in part], lang)):
                s["tr"] = tr
            save()
    finally:
        unload()


def unload():
    """Speicher fuer die Stimme freigeben."""
    try:
        _call("/api/generate", {"model": TRANSLATE_MODEL, "keep_alive": 0}, timeout=30)
    except (OSError, ValueError):
        pass
    stop_ollama()
