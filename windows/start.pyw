"""VST-Fenster fuer Windows: startet den Server und zeigt ihn in einem eigenen Fenster."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
from common import NO_WINDOW, PY_APP, VERSATZ  # noqa: E402

PORT = int(os.environ.get("VIDEOTR_PORT") or 8765 + VERSATZ)
URL = f"http://127.0.0.1:{PORT}/"
LOG = ROOT / "app.log"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
user32, kernel32 = ctypes.windll.user32, ctypes.WinDLL("kernel32", use_last_error=True)
user32.FindWindowW.restype = ctypes.c_void_p

# [Deutsch, Tuerkisch, Englisch]
SPRACHEN = ["de", "tr", "en"]
TEXTE = {
    "startet": ["Die App wird gestartet …", "Uygulama başlatılıyor …", "The app is starting …"],
    "fehler": ["Die App konnte nicht starten.\n\nMehr dazu steht in ",
               "Uygulama başlatılamadı.\n\nAyrıntılar burada: ",
               "The app could not start.\n\nFind out more in "],
    "arbeit": ["Es wird gerade ein Video bearbeitet.\n\nSoll die Arbeit im Hintergrund weiterlaufen? "
               "Beim nächsten Öffnen siehst du den Stand.\n\nJa: im Hintergrund weiterarbeiten\n"
               "Nein: Arbeit abbrechen und beenden",
               "Şu anda bir video işleniyor.\n\nİşlem arka planda devam etsin mi? Bir sonraki "
               "açılışta durumu görürsün.\n\nEvet: arka planda devam et\n"
               "Hayır: işlemi iptal et ve kapat",
               "A video is being processed right now.\n\nShould the work continue in the background? "
               "You'll see the progress the next time you open the app.\n\n"
               "Yes: keep working in the background\nNo: cancel the work and quit"],
}
sprache = {0x07: "de", 0x1F: "tr"}.get(kernel32.GetUserDefaultUILanguage() & 0x3FF, "en")


def t(key):
    return TEXTE[key][SPRACHEN.index(sprache)]


def ask(path, method="GET"):
    r = urllib.request.Request(URL + "api/" + path, method=method, headers={"X-VideoTR": "1"})
    with opener.open(r, timeout=5) as a:
        return json.loads(a.read())


def alive():
    try:
        return ask("ping").get("app") == "video-tr"
    except (OSError, ValueError, AttributeError):
        return False


def start_server() -> bool:
    if alive():
        return True
    with open(LOG, "w", encoding="utf-8") as log:
        proc = subprocess.Popen([PY_APP, "server.py"], cwd=str(ROOT / "app"),
                                env=dict(os.environ, PYTHONUTF8="1"), stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, creationflags=NO_WINDOW)
    for _ in range(240):
        time.sleep(0.25)
        if alive():
            return True
        if proc.poll() is not None:
            break
    return False


def box(text, style):
    return user32.MessageBoxW(user32.FindWindowW(None, "VST"), text, "VST", style)


def may_close() -> bool:
    """False = Fenster bleibt offen. Sonst wird der Server beendet, ausser er soll weiterarbeiten."""
    try:
        busy = any(p["status"] in ("wartet", "laeuft", "upload") for p in ask("projects"))
    except (OSError, ValueError):
        return True
    answer = box(t("arbeit"), 0x23) if busy else 7      # Ja, Nein, Abbrechen mit Fragezeichen
    if answer == 7:                                     # Nein
        global quit_server
        quit_server = True
    return answer in (6, 7)


quit_server = False


def show_window():
    import webview

    class Bruecke:
        def sprache(self, value):
            global sprache
            if value in SPRACHEN:
                sprache = value

    webview.settings["ALLOW_DOWNLOADS"] = True
    html = ("<meta charset=utf-8><meta name=color-scheme content='light dark'>"
            "<body style='font:17px Segoe UI;display:grid;place-items:center;height:95vh'>")
    win = webview.create_window("VST", html=html + t("startet"), js_api=Bruecke(), width=1280,
                                height=900, min_size=(640, 480), text_select=True)
    ready = threading.Event()

    def on_loaded():
        if not (win.get_current_url() or "").startswith(URL):
            return
        win.evaluate_js("""(() => {
            const s = () => window.pywebview.api.sprache(document.documentElement.lang);
            new MutationObserver(s).observe(document.documentElement,
                {attributes: true, attributeFilter: ['lang']}); s(); })()""")
        if not ready.is_set():
            ready.set()
            extras(win)

    def on_closing():
        return may_close()

    def work():
        if start_server():
            win.load_url(URL)
        else:
            box(t("fehler") + str(LOG), 0x10)
            win.events.closing -= on_closing
            win.destroy()

    win.events.loaded += on_loaded
    win.events.closing += on_closing
    # Eigener Ordner, damit gewaehlte Sprache und Lautstaerke erhalten bleiben
    webview.start(work, private_mode=False, storage_path=str(ROOT / "fenster"),
                  icon=str(ROOT / "windows" / "App.ico"))


def extras(win):
    """Vollbild fuer Videos und das Rechtsklick-Menue, beides fehlt in pywebview."""
    from System import Action
    form = win.native

    def full(sender, _args):
        if bool(sender.ContainsFullScreenElement) != bool(form.is_fullscreen):
            form.toggle_fullscreen()

    def hook():
        core = form.browser.webview.CoreWebView2
        core.ContainsFullScreenElementChanged += full
        core.Settings.AreDefaultContextMenusEnabled = True

    # Der Browser-Teil darf nur im Thread des Fensters angefasst werden, sonst haengt alles
    form.BeginInvoke(Action(hook))


def main():
    # Nur ein Fenster je Benutzer: das vorhandene nach vorne holen
    kernel32.CreateMutexW(None, False, f"Local\\VST-{PORT}")
    if ctypes.get_last_error() == 183:
        hwnd = user32.FindWindowW(None, "VST")
        if hwnd:
            user32.ShowWindow(ctypes.c_void_p(hwnd), 9)
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VST.VideoSpeechTranslator")
    try:
        show_window()
    except Exception as e:  # noqa: BLE001 - ohne WebView2 geht es im Browser weiter
        with open(ROOT / "fenster.log", "w", encoding="utf-8") as f:
            print(repr(e), file=f)
        if start_server():
            webbrowser.open(URL)
        else:
            box(t("fehler") + str(LOG), 0x10)
        return
    if quit_server:
        time.sleep(0.5)         # letzte Textaenderungen der Seite noch ankommen lassen
        try:
            ask("quit", "POST")
        except (OSError, ValueError):
            pass


main()
