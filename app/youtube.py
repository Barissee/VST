"""Laedt ein einzelnes YouTube-Video. Nur dieser Schritt braucht Internet."""
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from common import BIN, EXE, FFBIN, NO_WINDOW, PY_APP, ROOT, StepError, worker_env

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
         "youtube-nocookie.com", "www.youtube-nocookie.com"}
# H.264 bis 1080p: laeuft in jedem Player und muss spaeter nicht umgewandelt werden
FORMAT = ("bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4][height<=1080]/"
          "bv*[height<=1080]+ba/b")
# Bei diesen Meldungen hilft kein zweiter Versuch
FINAL = [
    ("private video", "Dieses Video ist privat."),
    ("members-only", "Dieses Video ist nur für Kanalmitglieder."),
    ("join this channel", "Dieses Video ist nur für Kanalmitglieder."),
    ("confirm your age", "Dieses Video hat eine Altersbeschränkung und kann nicht geladen werden."),
    ("not available in your country", "Dieses Video ist in deinem Land gesperrt."),
    ("does not pass filter", "Livestreams gehen erst, wenn sie zu Ende sind."),
    ("premieres in", "Dieses Video ist noch nicht veröffentlicht."),
    ("live event will begin", "Dieses Video ist noch nicht veröffentlicht."),
    ("video is unavailable", "Dieses Video gibt es nicht oder nicht mehr."),
    ("video unavailable", "Dieses Video gibt es nicht oder nicht mehr."),
    ("no space left", "Die Festplatte ist voll."),
]
RETRY = [
    ("not a bot", "YouTube blockt gerade automatische Downloads. Bitte später noch einmal versuchen."),
    ("getaddrinfo", "Keine Internetverbindung."),
    ("failed to resolve", "Keine Internetverbindung."),
    ("timed out", "Die Internetverbindung ist zu langsam oder unterbrochen."),
]


def video_id(link: str) -> str:
    """Gibt nur die Video-Nummer zurueck; alles andere im Link wird verworfen."""
    link = link.strip()
    if "://" not in link:
        link = "https://" + link
    try:
        u = urlsplit(link)
        host = (u.hostname or "").lower()
    except ValueError:
        raise StepError("Das ist kein gültiger Link.")
    parts = [p for p in u.path.split("/") if p]
    vid = ""
    if host == "youtu.be" and parts:
        vid = parts[0]
    elif host in HOSTS:
        if parts[:1] == ["watch"]:
            vid = parse_qs(u.query).get("v", [""])[0]
        elif len(parts) > 1 and parts[0] in ("shorts", "live", "embed", "v"):
            vid = parts[1]
        elif parts[:1] == ["playlist"]:
            raise StepError("Das ist eine Playlist. Bitte den Link von einem einzelnen Video nehmen.")
    else:
        raise StepError("Im Moment gehen nur YouTube-Links.")
    if u.scheme not in ("http", "https") or not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        raise StepError("In diesem Link ist kein YouTube-Video.")
    return vid


def _run(cmd, log, procs, on_line=None) -> int:
    env = worker_env(False)
    env["PATH"] = str(ROOT / "env-app" / BIN) + os.pathsep + env["PATH"]     # deno
    with open(log, "a", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", creationflags=NO_WINDOW)
        procs.add(proc)
        try:
            for line in proc.stdout:
                if line.startswith("@@"):
                    if on_line:
                        on_line(line[2:].strip())
                else:
                    lf.write(line)
                    lf.flush()
            return proc.wait()
        finally:
            procs.discard(proc)


def _update(log, procs):
    """YouTube aendert oft etwas; meist hilft dann die neueste yt-dlp-Version."""
    uv = ROOT / "tools" / ("uv" + EXE)
    if uv.exists():
        _run([uv, "pip", "install", "--python", PY_APP, "--upgrade",
              "yt-dlp[default]", "deno"], log, procs)


def download(vid: str, folder: Path, log: Path, procs: set, cancelled, on_progress):
    """Gibt (Videodatei, Titel) zurueck. Angefangene Downloads werden fortgesetzt."""
    folder.mkdir(parents=True, exist_ok=True)
    title_file, length_file = folder / "titel.txt", folder / "dauer.txt"
    log.unlink(missing_ok=True)

    def on_line(text):
        kind, done, total, guess = (text.split("|") + ["", "", ""])[:4]
        try:
            whole = float(total) if total not in ("NA", "") else float(guess)
            part = min(float(done) / whole, 1.0)
        except (ValueError, ZeroDivisionError):
            return
        if kind == "none":      # Tonspur kommt nach dem Bild
            on_progress(0.9 + 0.1 * part, "Ton wird geladen")
        else:
            on_progress(0.9 * part, "Video wird geladen")

    cmd = [PY_APP, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--newline", "--progress",
           "--no-mtime", "--ffmpeg-location", str(FFBIN), "--merge-output-format", "mp4",
           "--match-filters", "!is_live", "-f", FORMAT, "--retries", "5",
           "--progress-template", "download:@@%(info.vcodec)s|%(progress.downloaded_bytes)s|"
           "%(progress.total_bytes)s|%(progress.total_bytes_estimate)s",
           "--print-to-file", "%(title)s", str(title_file).replace("%", "%%"),
           "--print-to-file", "%(duration)s", str(length_file).replace("%", "%%"),
           "-o", str(folder / "video.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"]
    for attempt in range(2):
        title_file.unlink(missing_ok=True)
        length_file.unlink(missing_ok=True)
        code = _run(cmd, log, procs, on_line)
        if cancelled():
            return None, None
        files = [f for f in folder.glob("video.*")
                 if f.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")
                 and not re.search(r"\.(f[\w-]+|temp)$", f.stem)]
        if code == 0 and files:
            title = title_file.read_text(encoding="utf-8").strip() if title_file.exists() else ""
            return files[0], title.splitlines()[0] if title else ""
        text = log.read_text(encoding="utf-8", errors="replace").lower()
        for needle, message in FINAL:
            if needle in text:
                raise StepError(message)
        if attempt == 0:
            on_progress(0, "Download wird repariert")
            _update(log, procs)
            if cancelled():
                return None, None
    for needle, message in RETRY:
        if needle in text:
            raise StepError(message)
    errors = [l for l in text.splitlines() if l.startswith("error")]
    raise StepError("Das Video konnte nicht geladen werden." +
                    (f" ({errors[-1][:200]})" if errors else ""))
