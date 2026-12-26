"""Laesst die Saetze von eigenen Prozessen sprechen und startet sie bei Absturz neu.

Der Mac nimmt einen Prozess. Unter Windows lastet einer die Grafikkarte kaum aus, deshalb
arbeiten dort mehrere gleichzeitig, auch auf mehreren Karten.
"""
import json
import math
import subprocess
import threading

from common import APP, MODELS, NO_WINDOW, PY_TTS, WINDOWS, StepError, worker_env

MB_PER_WORKER = 4900    # gemessener Grafikspeicher je Prozess
MB_RESERVE = 700        # bleibt fuer Windows und andere Programme frei
MAX_PER_GPU = 3
MAX_WORKERS = 5


def plan_slots(free: list, n_items: int) -> list:
    """free: [(Kartennummer, freie MB)] -> Kartennummer je Prozess, abwechselnd verteilt."""
    room = {g: min((mb - MB_RESERVE) // MB_PER_WORKER, MAX_PER_GPU) for g, mb in free}
    slots = []
    while any(r > 0 for r in room.values()):
        for g, _ in sorted(free, key=lambda x: -x[1]):
            if room[g] > 0:
                slots.append(g)
                room[g] -= 1
    if not slots:       # wenig Platz: trotzdem einmal auf der freiesten Karte versuchen
        slots = [max(free, key=lambda x: x[1])[0]] if free else [0]
    return slots[:max(1, min(MAX_WORKERS, math.ceil(n_items / 3)))]


def free_memory() -> list:
    if not WINDOWS:
        return []       # der Mac hat nur eine Grafikeinheit: ein Sprecher-Prozess
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.free",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             timeout=15, creationflags=NO_WINDOW, check=True).stdout
        return [tuple(int(x) for x in line.split(",")) for line in out.strip().splitlines()]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def best_card(need: int = 0) -> dict:
    """Umgebung, die nur die Karte mit dem meisten freien Speicher zeigt. Auf der anderen laeuft
    vielleicht gerade ein Spiel. Reichen dort need MB nicht, bleiben alle Karten sichtbar."""
    free = max(free_memory(), key=lambda x: x[1], default=None)
    if not free or free[1] < need:
        return {}
    return {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": str(free[0])}


class Pool:
    def __init__(self, items, ref, lang, log_dir, cancelled, procs: set, on_ready, on_item):
        # Lange Saetze zuerst, dann werden am Ende alle etwa gleichzeitig fertig
        self.queue = sorted(items, key=lambda i: -len(i["text"]))
        self.ref, self.lang, self.log_dir = ref, lang, log_dir
        self.cancelled, self.procs = cancelled, procs
        self.on_ready, self.on_item = on_ready, on_item
        self.cond = threading.Condition()
        self.active = 0             # Saetze, die gerade gesprochen werden
        self.fails: dict = {}
        self.error = None           # letzter Fehler, falls am Ende etwas uebrig bleibt
        self.fatal = False

    def run(self):
        marker = MODELS / "Stimme.bereit"
        # Beim allerersten Mal laedt nur ein Prozess das Modell herunter
        slots = plan_slots(free_memory(), len(self.queue)) if marker.exists() else [0]
        threads = [threading.Thread(target=self._slot, args=(n, gpu, marker.exists()), daemon=True)
                   for n, gpu in enumerate(slots)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if self.cancelled():
            return
        if self.queue or self.fatal:
            raise StepError(self.error or "Die Stimme konnte nicht erzeugt werden.")
        marker.touch()

    def _next(self):
        """Naechster Satz; wartet, solange ein anderer Prozess noch einen zurueckgeben kann."""
        with self.cond:
            while not self.fatal and not self.cancelled():
                if self.queue:
                    self.active += 1
                    return self.queue.pop(0)
                if not self.active:
                    return None
                self.cond.wait(0.5)
            return None

    def _finish(self, item, ok):
        with self.cond:
            self.active -= 1
            if not ok:
                self.queue.insert(0, item)
                n = self.fails[item["out"]] = self.fails.get(item["out"], 0) + 1
                if n >= 3:
                    self.fatal = True
            self.cond.notify_all()
        if ok:
            self.on_item(item)

    def _slot(self, n, gpu, offline):
        for _attempt in range(5):
            log = self.log_dir / f"Stimme-{n + 1}.log"
            code = self._serve(gpu, offline, log)
            if code == 0 or self.cancelled() or self.fatal:
                return
            text = log.read_text(encoding="utf-8", errors="replace")
            lines = [l for l in text.splitlines() if l.strip()]
            hard = (code & 0xFFFFFFFF) >= 0xC0000000
            print(f"Stimme {n + 1}: Code {code & 0xFFFFFFFF:#x}", flush=True)
            with self.cond:
                full = "out of memory" in text.lower()
                if full:
                    self.error = ("Der Speicher reicht nicht. Bitte andere große "
                                  "Programme schließen und noch einmal versuchen.")
                elif hard:
                    self.error = ("Die Stimme ist mehrmals abgestürzt. Bitte den Computer neu starten "
                                  "und noch einmal versuchen.")
                else:
                    self.error = "Stimme ist abgebrochen: " + (lines[-1][:300] if lines else str(code))
            if full:
                return      # die anderen Prozesse uebernehmen den Rest

    def _serve(self, gpu, offline, log) -> int:
        env = worker_env(offline)
        env.update(TQDM_DISABLE="1")
        if WINDOWS:
            env.update(CUDA_DEVICE_ORDER="PCI_BUS_ID", CUDA_VISIBLE_DEVICES=str(gpu),
                       OMP_NUM_THREADS="2", MKL_NUM_THREADS="2")
        item = None
        with open(log, "w", encoding="utf-8") as lf:
            proc = subprocess.Popen([PY_TTS, str(APP / "tts.py"), self.ref or "", self.lang],
                                    cwd=str(APP),
                                    env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=lf, text=True, encoding="utf-8", errors="replace",
                                    creationflags=NO_WINDOW)
            self.procs.add(proc)
            try:
                if self.cancelled():
                    proc.kill()
                for line in proc.stdout:
                    if line.startswith("@@bereit"):
                        self.on_ready()
                    elif line.startswith("@@fertig"):
                        done, item = item, None
                        self._finish(done, True)
                    else:
                        continue
                    item = self._next()
                    if item is None:
                        proc.stdin.close()      # Prozess beendet sich selbst
                        break
                    proc.stdin.write(json.dumps(item) + "\n")
                    proc.stdin.flush()
            except OSError:
                pass                            # Prozess ist weg, der Code sagt warum
            finally:
                try:
                    code = proc.wait(30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    code = proc.wait()
                self.procs.discard(proc)
                if item is not None:
                    self._finish(item, False)
        if item is None and code and not self.queue:
            return 0                            # nur beim Aufraeumen gestolpert
        return code or (1 if item is not None else 0)
