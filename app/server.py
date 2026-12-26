"""Lokaler Server der App. Hoert nur auf 127.0.0.1."""
import ctypes
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.requests import ClientDisconnect

import mix
import sprachen
import sprecher
import strecken
import translate
import voice
import youtube
from common import (APP, FFMPEG, MODELS, NO_WINDOW, PROJECTS, PY_APP, PY_TTS, VERSATZ,
                    WINDOWS, Cancelled, Job, StepError, probe, read_json, run_ff, worker_env,
                    write_json)
from eta import CHARS_EN, CHARS_TR, Eta, speech

if WINDOWS:
    import monitor_win as monitor
else:
    import monitor

PORT = int(os.environ.get("VIDEOTR_PORT") or 8765 + VERSATZ)
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".ts", ".wmv", ".mpg", ".mpeg", ".flv"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac"}
BUSY = {"wartet", "laeuft"}
# Lautstaerken in Prozent. Original aus, damit sich die Stimmen nicht ueberlagern
DEFAULT_OPTIONS = {"voice": "original", "auto": False, "vol_orig": 0, "vol_tr": 100,
                   "slow": False, "lang": sprachen.STANDARD,
                   "speakers": 0}       # 0 = selbst herausfinden, 1 = alle dieselbe Stimme

lock = threading.RLock()
jobs: "queue.Queue[tuple[str, str]]" = queue.Queue()
cancel_flags: dict = {}
current_procs: dict = {}      # Projekt -> laufende Modellprozesse
etas: dict = {}


# ---------- Projekte ----------

def pdir(pid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", pid):
        raise HTTPException(404, "Projekt nicht gefunden")
    d = PROJECTS / pid
    if not (d / "projekt.json").exists():
        raise HTTPException(404, "Projekt nicht gefunden")
    return d


def load(pid):
    with lock:
        p = read_json(PROJECTS / pid / "projekt.json")
    # Aeltere Projekte behalten ihre eine Stimme, bis man es umstellt
    p["options"] = {**DEFAULT_OPTIONS, "speakers": 1, **{k: v for k, v in p["options"].items()
                                          if k in DEFAULT_OPTIONS}}
    return p


def patch(pid, **kw):
    with lock:
        p = load(pid)
        p.update(kw)
        write_json(PROJECTS / pid / "projekt.json", p)
        return p


def segs_path(pid):
    return PROJECTS / pid / "segmente.json"


def load_segs(pid):
    with lock:
        return read_json(segs_path(pid)) if segs_path(pid).exists() else []


def source_of(pid) -> Path:
    return PROJECTS / pid / load(pid)["source"]


# ---------- Arbeitsschritte ----------

def check_cancel(pid):
    if cancel_flags.get(pid):
        raise Cancelled()


def procs_of(pid) -> set:
    return current_procs.setdefault(pid, set())


def job_of(pid) -> Job:
    return Job(procs_of(pid), lambda: bool(cancel_flags.get(pid)))


def run_worker(pid, py, script, args, name, on_progress):
    """Stuerzt der Modellprozess hart ab (Signal), wird er neu gestartet.
    Schon gesprochene Saetze bleiben dabei erhalten."""
    seen = []
    for attempt in range(5):
        code, error = run_worker_once(pid, py, script, args, name, on_progress)
        if code == 0:
            return
        print(f"{name}: Versuch {attempt + 1} fehlgeschlagen, {code & 0xFFFFFFFF:#x} {error}",
              flush=True)
        # Dreimal dieselbe Meldung ist ein echter Fehler, sonst war es Zufall
        seen.append(error)
        if error and seen.count(error) >= 3:
            raise StepError(f"{name} ist abgebrochen: {error}")
    raise StepError(f"{name} ist fünfmal abgestürzt. Bitte den Computer neu starten und "
                    "noch einmal versuchen.")


def run_worker_once(pid, py, script, args, name, on_progress):
    """Eigener Prozess: Endet er, ist der Grafikspeicher sicher wieder frei.
    Gibt (Code, Fehlermeldung) zurueck; bei einem harten Absturz ist die Meldung leer."""
    marker = MODELS / f"{name}.bereit"      # Modelle geladen -> ab jetzt ohne Internet
    log = PROJECTS / pid / f"{name}.log"
    with open(log, "w", encoding="utf-8") as lf:
        proc = subprocess.Popen([py, str(APP / script), *map(str, args)], cwd=str(APP),
                                env=worker_env(marker.exists()), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        procs_of(pid).add(proc)
        try:
            if cancel_flags.get(pid):
                proc.kill()
            for line in proc.stdout:
                if line.startswith("@@"):
                    m = json.loads(line[2:])
                    on_progress(m["p"], m["msg"], m.get("chars", 0))
                else:
                    lf.write(line)
                    lf.flush()
            code = proc.wait()
        finally:
            procs_of(pid).discard(proc)
    check_cancel(pid)
    if (code & 0xFFFFFFFF) >= 0xC0000000:
        return code, ""
    if code != 0:
        text = log.read_text(encoding="utf-8", errors="replace")
        if "out of memory" in text.lower():
            raise StepError("Der Speicher reicht nicht. Bitte andere große "
                            "Programme schließen und noch einmal versuchen.")
        lines = [l for l in text.strip().splitlines() if l.strip()]
        return code, lines[-1][:300] if lines else f"Code {code}"
    marker.touch()
    return 0, ""


def shower(pid):
    """Schreibt die Meldung ins Projekt, aber nicht oefter als noetig."""
    last = {"msg": None, "at": 0.0}

    def show(msg):
        if msg == last["msg"] or time.time() - last["at"] < 0.3 and re.sub(r"\d+", "", msg) == \
                re.sub(r"\d+", "", last["msg"] or ""):
            return
        last.update(msg=msg, at=time.time())
        s = etas[pid].state()
        patch(pid, progress=s["progress"], eta=s["eta"], msg=msg)
    return show


def live(p):
    """Fortschritt und Restzeit genau jetzt, nicht erst bei der naechsten Meldung."""
    eta = etas.get(p["id"])
    if eta and p["status"] == "laeuft":
        p.update(eta.state())
    return p


def fetch(pid):
    """Video von YouTube holen; danach ist es ein Projekt wie jedes andere."""
    d = PROJECTS / pid

    eta, say, first = etas[pid], shower(pid), {"tick": True}
    eta.begin("load", 1)
    patch(pid, loading=True)

    def show(p, msg):
        if p and first["tick"]:     # ein fortgesetzter Download beginnt nicht bei 0
            first["tick"] = False
            eta.tick(p)
            eta.loaded(force=True)
            try:
                set_length(eta, load(pid), float((d / "laden" / "dauer.txt").read_text().split()[0]))
            except (OSError, ValueError, IndexError):
                pass                # dann steht die Laenge erst nach dem Download fest
        eta.tick(p)
        say(msg)

    show(0, "Verbindung zu YouTube")
    file, title = youtube.download(load(pid)["youtube"], d / "laden", d / "Download.log",
                                   procs_of(pid), lambda: bool(cancel_flags.get(pid)), show)
    check_cancel(pid)
    info = probe(file)
    if not info["has_video"] or not info["has_audio"]:
        raise StepError("Dieses Video hat kein Bild oder keinen Ton.")
    target = d / ("original" + file.suffix.lower())
    file.replace(target)
    shutil.rmtree(d / "laden", ignore_errors=True)
    patch(pid, source=target.name, duration=info["duration"], loading=False,
          name=title[:150] or load(pid)["name"])


def step_text(pid):
    d = PROJECTS / pid
    if not source_of(pid).exists():
        if not load(pid).get("youtube"):
            raise StepError("Die Videodatei fehlt.")
        etas[pid] = plan_text(load(pid), download=True)
        fetch(pid)
        etas[pid].finish()
        set_length(etas[pid], load(pid), load(pid)["duration"])
    else:
        etas[pid] = plan_text(load(pid))
    src, work = source_of(pid), d / "arbeit"
    work.mkdir(exist_ok=True)
    wav = work / "original.wav"
    if not wav.exists():
        patch(pid, msg="Ton wird herausgeholt")
        tmp = work / "original_tmp.wav"
        run_ff([FFMPEG, "-y", "-v", "error", "-i", src, "-map", "0:a:0",
                "-af", "aresample=async=1:first_pts=0", "-ac", "2", "-ar", mix.SR,
                "-c:a", "pcm_s16le", "-rf64", "auto", tmp], job_of(pid))
        tmp.replace(wav)
    check_cancel(pid)
    eta, show = etas[pid], shower(pid)
    if not segs_path(pid).exists():
        duration = load(pid)["duration"]
        eta.begin("asr", duration)

        def asr_progress(p, msg, chars):
            if p >= 0.15:
                eta.loaded()
            heard = min(max(p - 0.15, 0) / 0.83, 1)
            eta.tick(duration * heard)
            if heard >= 0.1 and chars:        # wie viel gesprochen wird, zeigt sich schon unterwegs
                eta.expect("tr", chars / heard)
                eta.expect("tts", chars / heard * CHARS_TR / CHARS_EN)
            show(msg)

        run_worker(pid, PY_APP, "asr.py", [wav, segs_path(pid)], "Spracherkennung", asr_progress)
    segs = load_segs(pid)
    if not segs:
        raise StepError("In diesem Video wurde keine Sprache gefunden.")
    if needs_speakers(load(pid)["options"], segs):
        find_speakers(pid, segs)

    def save():
        with lock:
            write_json(segs_path(pid), segs)

    todo = [len(s["en"]) for s in segs if not s["tr"].strip()]
    eta.begin("tr", sum(todo))
    eta.expect("tts", sum(len(s["en"]) for s in segs) * CHARS_TR / CHARS_EN)

    def tr_progress(chars, msg):
        eta.loaded()        # die erste Meldung kommt, sobald das Modell geladen ist
        eta.tick(chars)
        show(msg)

    show("Übersetzung wird vorbereitet")
    translate.translate_segments(segs, load(pid)["options"]["lang"], tr_progress,
                                 lambda: cancel_flags.get(pid), save)
    eta.finish()
    save_texts(d, segs, load(pid)["options"]["lang"])


def needs_speakers(opts, segs) -> bool:
    return opts["voice"] == "original" and opts["speakers"] != 1 and not all(s.get("sp") for s in segs)


def find_speakers(pid, segs):
    """Wer spricht welchen Satz? Das Ergebnis steht danach als "sp" bei den Saetzen."""
    work = PROJECTS / pid / "arbeit"
    show = shower(pid)
    show("Sprecher werden unterschieden")
    run_worker(pid, PY_TTS, "sprecher.py", [work / "original.wav", segs_path(pid), work / "sprecher.npz"],
               "Sprecher", lambda p, msg, _chars: show(msg))
    set_speakers(pid, segs, load(pid)["options"]["speakers"])


def set_speakers(pid, segs, count) -> bool:
    """Teilt die Saetze neu auf. Geht sofort, wenn die Stimmen schon verglichen wurden."""
    file = PROJECTS / pid / "arbeit" / "sprecher.npz"
    if count == 1:
        for s in segs:
            s.pop("sp", None)
    elif file.exists():
        with np.load(file) as data:
            same = data["ids"].tolist() == [s["id"] for s in segs]
            groups = sprecher.gruppen(data["x"], segs, count) if same else []
        if not same:
            return False
        for s, g in zip(segs, groups):
            s["sp"] = g
    else:
        return False
    with lock:
        write_json(segs_path(pid), segs)
    return True


def best_part(segs, who=None):
    """Sucht 8-14 Sekunden moeglichst durchgehende Sprache. Gibt (Beginn, Dauer, Saetze) zurueck."""
    best, best_score = None, -1.0
    for i in range(len(segs)):
        if who is not None and segs[i].get("sp") != who:
            continue
        speech = 0.0
        for j in range(i, len(segs)):
            if j > i and segs[j]["start"] - segs[j - 1]["end"] > 0.6:
                break
            if who is not None and segs[j].get("sp") != who:
                break
            length = segs[j]["end"] - segs[i]["start"]
            if length > 14 and j > i:
                break
            speech += segs[j]["end"] - segs[j]["start"]
            score = min(length, 10) / 10 + speech / max(length, 0.1)
            if score > best_score:
                best, best_score = (segs[i]["start"], min(length, 14), segs[i:j + 1]), score
    return best


def cut_sample(pid, parts, ref) -> Path:
    """Schneidet die Stimmprobe aus einem oder mehreren Stuecken (Beginn, Dauer) zusammen."""
    if not ref.exists():
        pick = "+".join(f"between(t,{a:.3f},{a + n:.3f})" for a, n in parts)
        tmp = ref.with_name("neu_" + ref.name)
        run_ff([FFMPEG, "-y", "-v", "error", "-i", PROJECTS / pid / "arbeit" / "original.wav",
                "-af", f"aselect='{pick}',asetpts=N/SR/TB", "-ac", "1", "-ar", 24000, tmp], job_of(pid))
        tmp.replace(ref)
    return ref


def make_reference(pid, segs) -> Path:
    """Eine Stimmprobe fuer das ganze Video."""
    ref = PROJECTS / pid / "arbeit" / "stimmprobe.wav"
    if ref.exists():
        return ref
    best = best_part(segs)
    if best is None or best[1] < 3:
        raise StepError("Für das Nachmachen der Stimme gibt es zu wenig Sprache. "
                        "Bitte die Standardstimme wählen.")
    return cut_sample(pid, [best[:2]], ref)


def make_references(pid, segs) -> dict:
    """Sprecher -> Stimmprobe. Ohne erkannte Sprecher gibt es nur None fuer alle."""
    who = sorted({s["sp"] for s in segs if s.get("sp")})
    if len(who) < 2:
        return dict.fromkeys([None, *who], make_reference(pid, segs))
    whole, out, poor = best_part(segs), {}, []
    for w in who:
        if whole[1] >= 3 and all(s.get("sp") == w for s in whole[2]):
            out[w] = make_reference(pid, segs)      # schon gesprochene Saetze bleiben gueltig
            continue
        best = best_part(segs, w)
        parts = [best[:2]]
        if best[1] < 6:     # spricht nie lange am Stueck: die laengsten Saetze zusammennehmen
            mine = sorted((s for s in segs if s.get("sp") == w), key=lambda s: s["start"] - s["end"])
            parts, length = [], 0.0
            for s in mine:
                if length < 10:
                    parts.append((s["start"], min(s["end"] - s["start"], 14)))
                    length += parts[-1][1]
            parts.sort()
        if sum(n for _, n in parts) < 3:
            poor.append(w)
            continue
        key = hashlib.sha256(repr([(round(a, 3), round(n, 3)) for a, n in parts]).encode())
        out[w] = cut_sample(pid, parts, PROJECTS / pid / "arbeit" / f"stimmprobe-{key.hexdigest()[:10]}.wav")
    main = max(out, key=lambda w: sum(s["end"] - s["start"] for s in segs if s.get("sp") == w),
               default=None)
    fallback = out[main] if out else make_reference(pid, segs)
    return {**out, **dict.fromkeys([None, *poor], fallback)}


def save_texts(d, segs, lang):
    """Untertitel passend zum fertigen Video, auch wenn das Bild verlangsamt wurde."""
    mix.write_texts(d, [{**s, "start": s.get("at", s["start"]), "end": s.get("at_end", s["end"])}
                        for s in segs], lang)


def speak_all(pid, lang, todo):
    eta, show, guard = etas[pid], shower(pid), threading.Lock()
    total = speech((i["text"] for i in todo), lang)
    done = {"n": 0, "chars": 0}
    eta.begin("tts", total)
    show("Stimme wird geladen")

    def update():
        show(f"{done['n']} von {len(todo)} Sätzen gesprochen")

    def on_ready():
        with guard:
            eta.loaded()
            update()

    def on_item(item):
        with guard:
            done["n"] += 1
            done["chars"] += speech([item["text"]], lang)
            eta.tick(done["chars"])
            update()

    voice.Pool(todo, lang, PROJECTS / pid,
               lambda: bool(cancel_flags.get(pid)), procs_of(pid), on_ready, on_item).run()
    check_cancel(pid)
    eta.finish()


def set_length(eta, p, d):
    """Die Laenge des Videos ist bekannt: daraus folgt die Menge aller Schritte."""
    eta.expect("asr", d)
    eta.expect("tr", d * CHARS_EN)
    if p["options"]["auto"]:
        eta.expect("tts", d * CHARS_TR)
        eta.expect("bild", d if p["options"]["slow"] else 0)
        eta.expect("mix", d)


def plan_text(p, download=False) -> Eta:
    d = p["duration"]
    plan = {"asr": d, "tr": d * CHARS_EN}
    segs = load_segs(p["id"])
    if segs:
        plan = {"tr": sum(len(s["en"]) for s in segs if not s["tr"].strip())}
    if p["options"]["auto"]:
        plan.update(plan_dub(p))
    return Eta({"load": 1, **plan} if download else plan)


def plan_dub(p) -> dict:
    d = p["duration"]
    return {"tts": d * CHARS_TR, **({"bild": d} if p["options"]["slow"] else {}), "mix": d}


def step_dub(pid):
    d = PROJECTS / pid
    work = d / "arbeit"
    p = load(pid)
    opts, lang = p["options"], p["options"]["lang"]
    names = sprachen.files(lang)
    all_segs = load_segs(pid)
    if not any(s["tr"].strip() for s in all_segs):
        raise StepError("Es gibt keinen übersetzten Text zum Sprechen.")
    patch(pid, msg="Stimme wird vorbereitet")
    if needs_speakers(opts, all_segs):
        find_speakers(pid, all_segs)
    segs = [s for s in all_segs if s["tr"].strip()]
    refs = {None: None}
    if opts["voice"] == "original":
        refs = make_references(pid, all_segs)
    elif opts["voice"] == "eigene":
        refs = {None: work / "eigene.wav"}
        if not refs[None].exists():
            raise StepError("Es wurde keine eigene Stimmprobe hochgeladen.")
    voice_ids = {r: hashlib.sha256(r.read_bytes()).hexdigest()[:16] if r else "standard"
                 for r in refs.values()}

    # Schon gesprochene, unveraenderte Saetze werden wiederverwendet
    clip_dir = work / "saetze"
    clip_dir.mkdir(exist_ok=True)
    items, clips = [], []
    for s in segs:
        text = " ".join(s["tr"].split())
        ref = refs.get(s.get("sp"), refs[None])
        voice_id = voice_ids[ref]
        kind = voice_id if lang == sprachen.STANDARD else f"{lang}|{voice_id}"
        key = hashlib.sha256(f"v1|{kind}|{text}".encode()).hexdigest()[:24]
        clips.append(clip_dir / f"{key}.wav")
        items.append({"out": str(clips[-1]), "text": text, "ref": str(ref or "")})
    todo = list({i["out"]: i for i in items if not Path(i["out"]).exists()}.values())
    etas[pid].expect("tts", speech((i["text"] for i in todo), lang))
    if todo:
        speak_all(pid, lang, todo)
    check_cancel(pid)

    duration = probe(source_of(pid))["duration"]
    video, original, timed, tl = source_of(pid), work / "original.wav", segs, None
    if opts["slow"]:
        tl = strecken.make_timeline(segs, [mix.wav_len(c) for c in clips], duration)
        if tl.changed:
            if not strecken.is_ready(work, tl):
                etas[pid].begin("bild", duration)
                shower(pid)("Bild wird an schnellen Stellen verlangsamt")
            video, original = strecken.prepare(
                video, original, work, tl, job_of(pid),
                lambda t, d=duration, whole=tl.total: etas[pid].tick(d * t / whole))
            duration = tl.total
            timed = [{**s, "start": tl.at(s["start"]), "end": tl.at(s["end"])} for s in segs]
            check_cancel(pid)
        else:
            tl = None
    etas[pid].expect("bild", 0)
    etas[pid].begin("mix", duration)
    say = shower(pid)

    def prog(p, msg):
        etas[pid].tick(duration * p)
        say(msg)

    timing = mix.build(work, original, timed, clips, duration,
                       opts["vol_orig"] / 100, opts["vol_tr"] / 100, prog, job_of(pid))
    for s in all_segs:
        for k in ("speed", "lag", "at", "at_end"):
            s.pop(k, None)
        if tl:
            s["at"], s["at_end"] = round(tl.at(s["start"]), 3), round(tl.at(s["end"]), 3)
    for s, moved, t in zip(segs, timed, timing):
        s["speed"] = round(t["speed"], 2)
        s["lag"] = round(t["start"] - moved["start"], 2)
    srt, new_video = work / "neu.srt", d / "tmp_video.mp4"
    srt.write_text(mix.make_srt(timed, "tr"), encoding="utf-8")
    # Merken, zu welchem Zeitablauf der Originalton fuer den Player gehoert
    mark, key = work / (Path(names["ton_orig"][0]).stem + ".key"), tl.key if tl else "normal"
    known = mark.read_text() if mark.exists() else "normal"
    with ThreadPoolExecutor(1) as ex:
        tracks = ex.submit(mix.preview_tracks, d, original, work / "stimme.wav", lang,
                           known != key, job_of(pid))
        mix.mux(video, work / "tr.wav", srt, new_video, lang, prog, duration,
                original if tl else None, job_of(pid))
        ready = tracks.result()
    check_cancel(pid)
    # Erst jetzt alles zusammen tauschen: nach einem Abbruch bleibt das alte Video ganz
    for new, target in [(new_video, d / names["video"][0]), *ready]:
        new.replace(target)
    mark.write_text(key)
    with lock:
        write_json(segs_path(pid), all_segs)
    save_texts(d, all_segs, lang)
    srt.unlink(missing_ok=True)
    for name in ("tr.wav", "stimme.wav"):
        (work / name).unlink(missing_ok=True)
    shutil.rmtree(work / "fit", ignore_errors=True)
    etas[pid].finish()


def worker_loop():
    while True:
        pid, what = jobs.get()
        if not (PROJECTS / pid / "projekt.json").exists():
            continue
        wach = keep_awake()
        try:
            check_cancel(pid)
            patch(pid, status="laeuft", progress=0, error=None, msg="Es geht los", loading=False)
            if what == "text":
                patch(pid, step="text")
                step_text(pid)
                if load(pid)["options"]["auto"]:
                    patch(pid, step="dub")      # Zeit und Balken laufen einfach weiter
                    step_dub(pid)
                    patch(pid, status="fertig", progress=1, msg="Fertig", done=time.time())
                else:
                    patch(pid, status="pruefen", progress=1, msg="Text ist fertig")
            if what == "dub":
                p = patch(pid, step="dub", progress=0)
                etas[pid] = Eta(plan_dub(p))
                step_dub(pid)
                patch(pid, status="fertig", progress=1, msg="Fertig", done=time.time())
        except Cancelled:
            patch(pid, status="abgebrochen", msg="Abgebrochen")
        except StepError as e:
            patch(pid, status="fehler", error=str(e), msg="")
        except Exception as e:  # noqa: BLE001 - der Arbeiter darf nie sterben
            traceback.print_exc()
            patch(pid, status="fehler", error=f"Unerwarteter Fehler: {e}", msg="")
        finally:
            cancel_flags.pop(pid, None)
            current_procs.pop(pid, None)
            etas.pop(pid, None)
            if wach:
                wach.kill()
                wach.wait()


class WachWindows:
    """Gilt fuer den Thread, der es anlegt; gleiche Bedienung wie der Prozess auf dem Mac."""
    DAUERHAFT, SYSTEM = 0x80000000, 0x1

    def __init__(self):
        ctypes.windll.kernel32.SetThreadExecutionState(self.DAUERHAFT | self.SYSTEM)

    def kill(self):
        ctypes.windll.kernel32.SetThreadExecutionState(self.DAUERHAFT)

    def wait(self):
        pass


def keep_awake():
    """Der Computer soll waehrend der Arbeit nicht einschlafen."""
    if WINDOWS:
        return WachWindows()
    try:
        return subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
    except OSError:
        return None


def enqueue(pid, what):
    with lock:
        if load(pid)["status"] in BUSY:
            raise HTTPException(409, "Dieses Projekt läuft schon.")
        cancel_flags.pop(pid, None)
        patch(pid, status="wartet", step=what, progress=0, error=None, msg="Wartet",
              eta=None)
    jobs.put((pid, what))


# ---------- Webserver ----------

@asynccontextmanager
async def lifespan(_app):
    PROJECTS.mkdir(parents=True, exist_ok=True)
    for f in PROJECTS.glob("*/projekt.json"):
        try:
            if read_json(f)["status"] in BUSY | {"upload"}:
                patch(f.parent.name, status="abgebrochen", msg="Wurde unterbrochen")
        except (ValueError, KeyError):
            print("Projekt nicht lesbar:", f)
    threading.Thread(target=worker_loop, daemon=True).start()
    yield
    for procs in list(current_procs.values()):
        for proc in list(procs):
            proc.kill()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def only_local(request: Request, call_next):
    """Fremde Webseiten im Browser duerfen die App nicht steuern."""
    if request.headers.get("host") not in HOSTS:
        return JSONResponse({"detail": "Nicht erlaubt"}, 403)
    origin = request.headers.get("origin")
    if origin and origin.removeprefix("http://") not in HOSTS:
        return JSONResponse({"detail": "Nicht erlaubt"}, 403)
    if request.method != "GET" and request.headers.get("x-videotr") != "1":
        return JSONResponse({"detail": "Nicht erlaubt"}, 403)
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


@app.get("/")
def index():
    return FileResponse(APP / "index.html")


@app.get("/api/ping")
def ping():
    return {"app": "video-tr"}


@app.get("/api/projects")
def list_projects():
    out = []
    for f in PROJECTS.glob("*/projekt.json"):
        try:
            out.append(live(load(f.parent.name)))
        except (ValueError, OSError):
            pass
    return sorted(out, key=lambda p: -p["created"])


async def receive(request: Request, target: Path):
    size = 0
    with open(target, "wb") as f:
        async for chunk in request.stream():
            f.write(chunk)
            size += len(chunk)
    if not size:
        raise StepError("Die Datei ist leer.")


@app.post("/api/projects")
async def create(request: Request, name: str, voice: str = "original",
                 auto: bool = False, slow: bool = False, lang: str = None):
    ext = Path(name).suffix.lower()
    if ext not in VIDEO_EXT:
        raise HTTPException(400, "Dieses Dateiformat wird nicht unterstützt.")
    opts = clean_options({"voice": voice, "auto": auto, "slow": slow,
                          **({"lang": lang} if lang else {})}, settings())
    pid = uuid.uuid4().hex[:12]
    d = PROJECTS / pid
    d.mkdir(parents=True)
    src = d / ("original" + ext)
    try:
        await receive(request, src)
        info = probe(src)
        if not info["has_video"]:
            raise StepError("In dieser Datei ist kein Video.")
        if not info["has_audio"]:
            raise StepError("Dieses Video hat keinen Ton.")
    except (StepError, ClientDisconnect, OSError) as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(400, str(e) or "Hochladen abgebrochen")
    write_json(d / "projekt.json", {
        "id": pid, "name": Path(name).stem[:150], "source": src.name, "created": time.time(),
        "duration": info["duration"], "status": "neu", "step": "text", "progress": 0,
        "msg": "", "error": None, "options": opts})
    enqueue(pid, "text")
    return load(pid)


@app.post("/api/link")
async def create_from_link(request: Request):
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("url"), str):
        raise HTTPException(400, "Ungültige Daten")
    try:
        vid = youtube.video_id(body["url"][:2000])
    except StepError as e:
        raise HTTPException(400, str(e))
    opts = clean_options(body.get("options") or {}, settings())
    pid = uuid.uuid4().hex[:12]
    d = PROJECTS / pid
    d.mkdir(parents=True)
    write_json(d / "projekt.json", {
        "id": pid, "name": "YouTube-Video", "source": "original.mp4", "youtube": vid,
        "created": time.time(), "duration": 0, "status": "neu", "step": "text", "progress": 0,
        "msg": "", "error": None, "options": opts})
    enqueue(pid, "text")
    return load(pid)


def clean_options(new, old=None):
    """Nur bekannte Einstellungen; was fehlt, bleibt wie es war."""
    if not isinstance(new, dict):
        raise HTTPException(400, "Ungültige Daten")
    o = {**DEFAULT_OPTIONS, **(old or {})}
    o.update({k: v for k, v in new.items() if k in DEFAULT_OPTIONS})
    if o["voice"] not in ("original", "standard", "eigene"):
        raise HTTPException(400, "Unbekannte Stimme")
    if not isinstance(o["lang"], str) or o["lang"] not in sprachen.SPRACHEN:
        raise HTTPException(400, "Unbekannte Sprache")
    for k in ("vol_orig", "vol_tr"):
        if isinstance(o[k], bool) or not isinstance(o[k], (int, float)) or not 0 <= o[k] <= 100:
            raise HTTPException(400, "Ungültige Lautstärke")
        o[k] = round(o[k])
    if type(o["speakers"]) is not int or not 0 <= o["speakers"] <= sprecher.HOECHSTENS:
        raise HTTPException(400, "Ungültige Daten")
    o["auto"], o["slow"] = bool(o["auto"]), bool(o["slow"])
    return o


def settings() -> dict:
    """Zuletzt gewaehlte Einstellungen; sie gelten fuer neue Videos."""
    try:
        return clean_options({}, read_json(PROJECTS / "einstellungen.json"))
    except (OSError, ValueError, TypeError, HTTPException):
        return dict(DEFAULT_OPTIONS)


@app.get("/api/settings")
def get_settings():
    return settings()


@app.put("/api/settings")
async def put_settings(request: Request):
    new = clean_options(await request.json(), settings())
    if new["voice"] == "eigene":        # eine eigene Stimmprobe gehoert immer zu einem Projekt
        raise HTTPException(400, "Unbekannte Stimme")
    write_json(PROJECTS / "einstellungen.json", new)
    return new


def change_options(pid, new):
    with lock:
        old = load(pid)["options"]
        patch(pid, options=new)
        if new["speakers"] != old["speakers"]:
            segs = load_segs(pid)
            if segs and not set_speakers(pid, segs, new["speakers"]):
                for s in segs:      # noch nicht verglichen: beim naechsten Vertonen
                    s.pop("sp", None)
                write_json(segs_path(pid), segs)


@app.put("/api/projects/{pid}/speakers")
async def put_speakers(pid: str, request: Request):
    """Von Hand berichtigen, wer einen Satz spricht: {Satz: Sprecher}."""
    pdir(pid)
    body = await request.json()
    if not isinstance(body, dict) or not all(
            type(v) is int and 1 <= v <= sprecher.HOECHSTENS for v in body.values()):
        raise HTTPException(400, "Ungültige Daten")
    with lock:
        if load(pid)["status"] in BUSY:
            raise HTTPException(409, "Dieses Projekt läuft gerade.")
        segs = load_segs(pid)
        for s in segs:
            if s.get("sp") and str(s["id"]) in body:
                s["sp"] = body[str(s["id"])]
        write_json(segs_path(pid), segs)
    return {"ok": True}


@app.put("/api/projects/{pid}/options")
async def put_options(pid: str, request: Request):
    """Stimme und Tempo fuer das naechste Vertonen merken, ohne es zu starten."""
    pdir(pid)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "Ungültige Daten")
    with lock:
        p = load(pid)
        if p["status"] in BUSY:
            raise HTTPException(409, "Dieses Projekt läuft gerade.")
        new = {k: v for k, v in body.items() if k in ("voice", "slow", "speakers")}
        change_options(pid, clean_options(new, p["options"]))
    return {"ok": True}


@app.get("/api/languages")
def get_languages():
    return list(sprachen.SPRACHEN)


@app.get("/api/system")
def get_system():
    return monitor.read()


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    d = pdir(pid)
    p = live(load(pid))
    p["segments"] = load_segs(pid)
    p["has_source"] = (d / p["source"]).exists()
    names = sprachen.files(p["options"]["lang"])
    p["has_video"] = (d / names["video"][0]).exists()
    p["has_tracks"] = all((d / names[k][0]).exists() for k in ("ton_tr", "ton_orig"))
    p["has_own_voice"] = (d / "arbeit" / "eigene.wav").exists()
    return p


@app.put("/api/projects/{pid}/segments")
async def save_segments(pid: str, request: Request):
    d = pdir(pid)
    changes = await request.json()
    if not isinstance(changes, dict) or not all(isinstance(v, str) for v in changes.values()):
        raise HTTPException(400, "Ungültige Daten")
    with lock:
        if load(pid)["status"] in BUSY:
            raise HTTPException(409, "Während der Arbeit kann der Text nicht geändert werden.")
        segs = load_segs(pid)
        for s in segs:
            if str(s["id"]) in changes:
                s["tr"] = " ".join(changes[str(s["id"])].split())
        write_json(segs_path(pid), segs)
        save_texts(d, segs, load(pid)["options"]["lang"])
    return {"ok": True}


@app.post("/api/projects/{pid}/start")
async def start(pid: str, request: Request):
    pdir(pid)
    body = await request.json()
    what = body.get("what")
    if what not in ("text", "dub"):
        raise HTTPException(400, "Unbekannter Schritt")
    if what == "dub" and not load_segs(pid):
        raise HTTPException(400, "Es gibt noch keinen Text.")
    if load(pid)["status"] in BUSY:
        raise HTTPException(409, "Dieses Projekt läuft schon.")
    if "options" in body:
        old = load(pid)["options"]       # die Sprache wechselt nur ueber /language
        change_options(pid, {**clean_options(body["options"], old), "lang": old["lang"]})
    enqueue(pid, what)
    return load(pid)


@app.post("/api/projects/{pid}/language")
async def change_language(pid: str, request: Request):
    """Dasselbe Video in einer anderen Sprache. Texte und Videos der alten bleiben erhalten."""
    d = pdir(pid)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "Ungültige Daten")
    with lock:
        p = load(pid)
        if p["status"] in BUSY:
            raise HTTPException(409, "Dieses Projekt läuft gerade.")
        segs = load_segs(pid)
        if not segs:
            raise HTTPException(400, "Es gibt noch keinen Text.")
        opts = clean_options({"lang": body.get("lang")}, p["options"])
        sprachen.switch(segs, p["options"]["lang"], opts["lang"])
        write_json(segs_path(pid), segs)
        patch(pid, options=opts)
        if all(s["tr"].strip() for s in segs if s["en"].strip()):      # war schon einmal uebersetzt
            made = (d / sprachen.files(opts["lang"])["video"][0]).exists()
            save_texts(d, segs, opts["lang"])       # Untertitel passend zu diesem Video
            patch(pid, status="fertig" if made else "pruefen", step="dub" if made else "text",
                  progress=1, msg="Fertig" if made else "Text ist fertig", error=None)
        else:
            enqueue(pid, "text")
    return load(pid)


@app.post("/api/projects/{pid}/voice")
async def own_voice(pid: str, request: Request, name: str):
    d = pdir(pid)
    ext = Path(name).suffix.lower()
    if ext not in AUDIO_EXT | VIDEO_EXT:
        raise HTTPException(400, "Dieses Dateiformat wird nicht unterstützt.")
    if load(pid)["status"] in BUSY:
        raise HTTPException(409, "Dieses Projekt läuft gerade.")
    work = d / "arbeit"
    work.mkdir(exist_ok=True)
    raw, new = work / ("eigene_roh" + ext), work / "eigene_neu.wav"
    try:
        await receive(request, raw)
        run_ff([FFMPEG, "-y", "-v", "error", "-i", raw, "-map", "0:a:0", "-t", 15,
                "-ac", "1", "-ar", 24000, new])
        if mix.wav_len(new) < 3:
            raise StepError("Die Stimmprobe ist zu kurz. Am besten sind etwa 10 Sekunden.")
        new.replace(work / "eigene.wav")
    except (StepError, ClientDisconnect, OSError) as e:
        raise HTTPException(400, str(e) or "Hochladen abgebrochen")
    finally:
        raw.unlink(missing_ok=True)
        new.unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/projects/{pid}/cancel")
def cancel(pid: str):
    pdir(pid)
    with lock:
        if load(pid)["status"] in BUSY:
            cancel_flags[pid] = True
            patch(pid, msg="Wird abgebrochen")
    for proc in list(current_procs.get(pid, ())):
        proc.kill()
    return {"ok": True}


@app.delete("/api/projects/{pid}")
def delete(pid: str):
    d = pdir(pid)
    with lock:
        if load(pid)["status"] in BUSY:
            raise HTTPException(409, "Bitte erst abbrechen.")
        try:
            shutil.rmtree(d)
        except OSError:
            raise HTTPException(409, "Eine Datei ist noch geöffnet. Bitte das Video schließen "
                                     "und noch einmal versuchen.")
    return {"ok": True}


@app.post("/api/projects/{pid}/folder")
def open_folder(pid: str):
    if WINDOWS:
        os.startfile(pdir(pid))
    else:
        subprocess.Popen(["open", str(pdir(pid))])
    return {"ok": True}


@app.get("/api/projects/{pid}/file/{kind}")
def get_file(pid: str, kind: str, download: bool = False):
    d = pdir(pid)
    if kind == "original" and source_of(pid).exists():
        return FileResponse(source_of(pid))
    p = load(pid)
    names = sprachen.files(p["options"]["lang"])
    if kind not in names or not (d / names[kind][0]).exists():
        raise HTTPException(404, "Datei gibt es noch nicht")
    name = f"{p['name']} - {names[kind][1]}" if download else None
    return FileResponse(d / names[kind][0], filename=name)


@app.post("/api/quit")
def quit_app():
    server.should_exit = True
    return {"ok": True}


server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning",
                                       timeout_graceful_shutdown=2))

if __name__ == "__main__":
    server.run()
