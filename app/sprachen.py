"""Zielsprachen: alles, was je Sprache verschieden ist. Quelle ist immer Englisch.

Die Stimme (Chatterbox) und die Uebersetzung (TranslateGemma) sind je ein Modell fuer
alle Sprachen, deshalb muss fuer eine neue Sprache nichts geladen werden.
Hebraeisch fehlt mit Absicht: Ohne ein weiteres Modell fuer die Vokale ist es unverstaendlich.
"""
import re
from typing import NamedTuple


class Sprache(NamedTuple):
    name: str           # fuer Dateinamen beim Herunterladen
    slug: str           # fuer Dateien im Projektordner
    english: str        # fuer die Anweisung an das Uebersetzungsmodell
    iso3: str           # Kennzeichnung der Tonspur im Video
    code: str = ""      # Kuerzel fuer das Uebersetzungsmodell, falls es abweicht
    tempo: float = 15.0     # gesprochene Zeichen je Sekunde, ungefaehr


SPRACHEN = {
    "tr": Sprache("Türkisch", "tuerkisch", "Turkish", "tur"),
    "de": Sprache("Deutsch", "deutsch", "German", "deu"),
    "ar": Sprache("Arabisch", "arabisch", "Arabic", "ara", tempo=11),
    "zh": Sprache("Chinesisch", "chinesisch", "Chinese", "zho", "zh-Hans", tempo=3.5),
    "da": Sprache("Dänisch", "daenisch", "Danish", "dan"),
    "fi": Sprache("Finnisch", "finnisch", "Finnish", "fin", tempo=12),
    "fr": Sprache("Französisch", "franzoesisch", "French", "fra"),
    "el": Sprache("Griechisch", "griechisch", "Greek", "ell", tempo=11),
    "hi": Sprache("Hindi", "hindi", "Hindi", "hin", tempo=12),
    "it": Sprache("Italienisch", "italienisch", "Italian", "ita"),
    "ja": Sprache("Japanisch", "japanisch", "Japanese", "jpn", tempo=6),
    "ko": Sprache("Koreanisch", "koreanisch", "Korean", "kor", tempo=7),
    "ms": Sprache("Malaiisch", "malaiisch", "Malay", "msa", tempo=12),
    "nl": Sprache("Niederländisch", "niederlaendisch", "Dutch", "nld"),
    "no": Sprache("Norwegisch", "norwegisch", "Norwegian", "nor"),
    "pl": Sprache("Polnisch", "polnisch", "Polish", "pol"),
    "pt": Sprache("Portugiesisch", "portugiesisch", "Portuguese", "por"),
    "ru": Sprache("Russisch", "russisch", "Russian", "rus"),
    "sv": Sprache("Schwedisch", "schwedisch", "Swedish", "swe"),
    "sw": Sprache("Suaheli", "suaheli", "Swahili", "swa"),
    "es": Sprache("Spanisch", "spanisch", "Spanish", "spa"),
}
STANDARD = "tr"
OHNE_LEERZEICHEN = {"zh", "ja"}


def files(lang: str) -> dict:
    """Art -> (Datei im Projektordner, Name beim Herunterladen)."""
    s = SPRACHEN[lang]
    # Der Originalton kann je Sprache anders verlangsamt sein. Tuerkisch behaelt den alten Namen
    original = "ton_original" + ("" if lang == STANDARD else "_" + s.slug)
    return {
        "video": (f"video_{s.slug}.mp4", f"{s.name}.mp4"),
        "ton_tr": (f"ton_{s.slug}.m4a", f"nur Stimme {s.name}.m4a"),
        "ton_orig": (original + ".m4a", "Originalton.m4a"),
        "srt_tr": (s.slug + ".srt", s.name + ".srt"), "srt_en": ("englisch.srt", "Englisch.srt"),
        "txt_tr": (s.slug + ".txt", s.name + ".txt"), "txt_en": ("englisch.txt", "Englisch.txt"),
    }


def chunks(text: str, lang: str, limit: int = 260) -> list:
    """Sehr langen Text an Satzzeichen teilen, sonst verschluckt das Modell Teile."""
    limit = limit * SPRACHEN[lang].tempo / 15
    gap = "" if lang in OHNE_LEERZEICHEN else " "
    out, cur = [], ""
    for part in re.split(r"(?<=[.!?…,;:؟،؛।])\s+|(?<=[。！？、，；：])\s*", text):
        if not part:
            continue
        if cur and len(cur) + len(part) + 1 > limit:
            out.append(cur)
            cur = part
        else:
            cur = (cur + gap + part).strip()
    return out + [cur] if cur else out


# Je Sprache aufgehoben, damit beim Wechseln nichts verloren geht
FELDER = ("tr", "speed", "lag", "at", "at_end")


def switch(segments: list, old: str, new: str) -> None:
    """Legt Text und Zeiten der alten Sprache weg und holt die der neuen hervor.
    Das Feld "tr" ist immer der Text in der gerade gewaehlten Sprache."""
    if old == new:
        return
    for s in segments:
        store = s.setdefault("andere", {})
        store[old] = {k: s.pop(k) for k in FELDER if k in s}
        s["tr"] = ""
        s.update(store.pop(new, {}))
