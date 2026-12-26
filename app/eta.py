"""Schaetzt, wann ein Projekt fertig ist, und lernt aus jedem Lauf dazu."""
import threading
import time

from common import MODELS, WINDOWS, read_json, write_json
from sprachen import SPRACHEN

FILE = MODELS / "tempo.json"
# Sekunden je Einheit: asr, bild und mix je Videosekunde, tr je Zeichen,
# tts je Zeichen plus SENTENCE je Satz, denn jeder Satz kostet auch fest etwas Zeit
DEFAULTS = {"asr": 0.25, "tr": 0.025, "tts": 0.08, "mix": 0.03, "bild": 0.12}
# Ladezeit, bevor die eigentliche Arbeit beginnt; wird ebenfalls gelernt
LOAD = {"asr": 15.0, "tr": 20.0, "tts": 40.0}
if WINDOWS:     # Startwerte fuer eine NVIDIA-Karte der RTX-Klasse
    DEFAULTS = {"asr": 0.04, "tr": 0.015, "tts": 0.02, "mix": 0.02, "bild": 0.11}
    LOAD = {"asr": 14.0, "tr": 12.0, "tts": 16.0}
DOWNLOAD = 60.0     # erste Schaetzung; danach zaehlt nur das gemessene Tempo
# Damit wird geschaetzt, solange der Text noch nicht bekannt ist
CHARS_EN, CHARS_TR = 14.5, 21.0     # Zeichen je Videosekunde, tr mit dem Zuschlag je Satz
SENTENCE = 35


def speech(texts, lang) -> float:
    """Menge fuer den Schritt tts. Umgerechnet, denn ein chinesisches Zeichen dauert laenger."""
    per_char = 15 / SPRACHEN[lang].tempo
    return float(sum(len(t) * per_char + SENTENCE for t in texts))


def known_rates():
    """Gibt (Tempo, Ladezeiten) zurueck."""
    try:
        saved = read_json(FILE)
        return ({k: float(saved.get(k, v)) for k, v in DEFAULTS.items()},
                {k: float(saved.get("load_" + k, v)) for k, v in LOAD.items()})
    except (OSError, ValueError, TypeError, AttributeError):
        return dict(DEFAULTS), dict(LOAD)


class Eta:
    def __init__(self, plan: dict):
        """plan: Schritt -> Menge, in der Reihenfolge der Arbeit. 0 = noch unbekannt."""
        self.plan = {k: max(float(v), 0.0) for k, v in plan.items()}
        self.steps = list(self.plan)
        self.ready = set()                  # fertige Schritte
        self.rates, self.loads = known_rates()
        self.rates["load"] = DOWNLOAD
        self.lock = threading.RLock()
        self.start, self.high = time.time(), 0.0
        self.name = None

    def begin(self, name, units):
        with self.lock:
            self.finish()
            if name not in self.steps:
                self.steps.append(name)
            self.plan[name] = max(float(units), 0.0)
            self.name, self.t0 = name, time.time()
            # Schritte ohne Ladezeit arbeiten sofort los
            self.load = None if name in self.loads else 0.0
            self.done = self.base = 0.0     # base: schon da, als die Messung begann
            self.last, self.gap = self.t0, 0.0

    def expect(self, name, units):
        """Menge eines spaeteren Schritts berichtigen, sobald sie bekannt ist. 0 = entfaellt."""
        with self.lock:
            if name not in self.plan or name == self.name:
                return
            if units:
                self.plan[name] = float(units)
            else:
                del self.plan[name]
                self.steps.remove(name)

    def loaded(self, force=False):
        """Ab jetzt zaehlt die Messung; schon Erledigtes gehoert noch zur Ladezeit."""
        with self.lock:
            if self.name and (self.load is None or force):
                self.last = time.time()
                self.load, self.base, self.gap = self.last - self.t0, self.done, 0.0

    def tick(self, done):
        with self.lock:
            if not self.name:
                return
            done = min(float(done), self.plan[self.name])
            if done > self.done:
                self.gap, self.done, self.last = done - self.done, done, time.time()

    def finish(self):
        """Schritt ist komplett: gemessenes Tempo merken."""
        with self.lock:
            name, self.name = self.name, None
            if not name:
                return
            units = self.plan.pop(name, 0.0) - self.base
            self.ready.add(name)
            spent = time.time() - self.t0 - (self.load or 0.0)
            if name == "load" or units <= 0 or spent < 20:  # sehr kurze Laeufe sagen wenig aus
                return
            w = min(max(spent / 600, 0.5), 0.9)     # ein langer Lauf sagt mehr aus als ein kurzer
            self.rates[name] = (1 - w) * self.rates[name] + w * spent / units
            if name in self.loads and self.load is not None:
                # Beim allerersten Mal wird das Modell geladen, das ist kein Massstab
                self.loads[name] = 0.5 * self.loads[name] + 0.5 * min(self.load, 3 * LOAD[name])
            try:
                write_json(FILE, {**{k: self.rates[k] for k in DEFAULTS},
                                  **{"load_" + k: v for k, v in self.loads.items()}})
            except OSError:
                pass

    def _left(self, name, now) -> float:
        """Restliche Sekunden eines Schritts."""
        units, rate = self.plan[name], self.rates[name]
        if name != self.name:
            return self.loads.get(name, 0.0) + units * rate
        if self.load is None:
            return max(self.loads[name] - (now - self.t0), 1.0) + units * rate
        n = self.done - self.base
        if n > 0:       # Messung zaehlt mehr, je weiter wir sind
            w = min(n / (0.15 * units), 1.0)
            rate = (1 - w) * rate + w * (self.last - self.t0 - self.load) / n
        rest = (units - self.done) * rate
        # Zwischen zwei Meldungen weiterzaehlen, hoechstens bis zur naechsten erwarteten
        ahead = self.gap * rate if self.gap else 0.9 * rest
        return max(rest - min(now - self.last, ahead), 0.0)

    def state(self) -> dict:
        """Fuer die Anzeige: progress nach Zeit (0 bis 1), eta als Uhrzeit (Sekunden seit
        1970, None = noch unbekannt) und phases mit dem Stand jedes Schritts."""
        with self.lock:
            now, total, known, phases = time.time(), 0.0, True, []
            for name in self.steps:
                if name in self.ready:
                    phases.append({"key": name, "state": "fertig", "part": 1})
                    continue
                known = known and self.plan[name] > 0
                left = self._left(name, now)
                total += left
                if name == self.name:
                    spent = now - self.t0
                    part = self.done if name == "load" else spent / max(spent + left, 0.1)
                    phases.append({"key": name, "state": "laeuft", "part": round(min(part, 0.99), 3)})
                else:
                    phases.append({"key": name, "state": "offen", "part": 0})
            if known:
                spent = now - self.start
                self.high = max(self.high, min(spent / max(spent + total, 0.1), 0.995))
            return {"progress": round(self.high, 4), "eta": round(now + total, 1) if known else None,
                    "phases": phases}
