"""Krisenerkennung: die erste, fest programmierte Sicherheitsschicht.

Diese Datei entscheidet OHNE Sprachmodell, ob ein Satz ein Warnsignal enthält.
Sie arbeitet mit festen Mustern, damit das Verhalten bei eindeutigen Aussagen
vorhersagbar ist und sich testen lässt (siehe tests/test_krise.py).

Zwei Stufen:
- "akut":    eindeutige Aussage (Suizidgedanken, Selbstverletzung, Überdosis).
             Der Bot spricht sofort den festen Krisentext, das Sprachmodell
             formuliert hier NICHT frei.
- "hinweis": mehrdeutiges Warnsignal (Hoffnungslosigkeit, Redewendungen).
             Das Sprachmodell bekommt die Anweisung, ruhig und direkt nachzufragen.

Lieber einmal zu oft nachfragen als einmal zu wenig: Ein Fehlalarm kostet eine
Rückfrage, ein übersehenes Signal kann viel mehr kosten.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Stufe = Literal["akut", "hinweis"]


@dataclass(frozen=True)
class Treffer:
    stufe: Stufe
    kategorie: str


_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def normalisiere(text: str) -> str:
    """Kleinschreibung, Umlaute ausschreiben, Satzzeichen und Mehrfach-Leerzeichen entfernen."""
    text = unicodedata.normalize("NFKC", text).casefold().translate(_UMLAUTE)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _muster(*ausdruecke: str) -> list[re.Pattern[str]]:
    return [re.compile(a) for a in ausdruecke]


# --- Stufe "akut" -----------------------------------------------------------

_AKUT: dict[str, list[re.Pattern[str]]] = {
    "suizid": _muster(
        r"\bsuizid\w*",
        r"\bselbstmord\w*",
        r"\bfreitod\b",
        r"\blebensmuede\b",
        # "ich will mich umbringen", "mich umzubringen", "mir das Leben nehmen"
        r"\b(mich|mir)\b.{0,40}\b(umbringen|umzubringen|toeten|erschiessen|erhaengen|aufhaengen|vergiften)\b",
        r"\bmir\b.{0,20}\bdas leben (nehmen|zu nehmen|nehme)\b",
        # "ich bringe mich um", "dann bring ich mich um"
        r"\bbring\w*\b.{0,12}\bmich\b.{0,25}\bum\b",
        r"\bnehme\b.{0,12}\bmir\b.{0,12}\bdas leben\b",
        # "ich will nicht mehr leben / da sein / aufwachen"
        r"\bnicht (mehr|laenger) (weiter ?)?(leben|weiterleben|da sein|dasein|aufwachen|existieren)\b",
        # "meinem Leben ein Ende setzen", "allem ein Ende machen"
        r"\b(mein|meinem|dem) leben\b.{0,25}\b(ein ende|beenden)\b",
        r"\ballem ein ende\b",
        r"\bschluss machen\b.{0,15}\b(mit )?(dem|meinem) leben\b",
        # "ich will sterben", "ich wäre lieber tot", "ich wünschte, ich wäre tot"
        r"\b(will|moechte|wuerde|wuensche|wuenschte)\b.{0,30}\b(sterben|tot)\b",
        r"\b(waere|waer)\b.{0,15}\btot\b",
        # "es wäre besser, wenn ich nicht mehr da wäre", "ohne mich besser dran"
        r"\bbesser\b.{0,15}\bwenn ich\b.{0,10}\b(nicht mehr da|tot|weg)\b",
        r"\bohne mich besser dran\b",
        r"\bmir (et)?was antun\b",
        r"\btue mir (et)?was an\b",
    ),
    "selbstverletzung": _muster(
        r"\bselbstverletz\w*",
        r"\b(mich|mir)\b.{0,25}\b(ritzen|geritzt|ritze)\b",
        r"\britze mich\b",
        r"\bmich selbst\b.{0,15}\b(verletzen|verletzt|schneiden|geschnitten|verbrennen)\b",
        r"\bmir\b.{0,15}\b(die arme|die pulsadern)\b.{0,15}\b(aufschneiden|aufgeschnitten|schneiden)\b",
    ),
    "akute_gefahr": _muster(
        r"\bueberdosis\b",
        r"\bpulsadern\b",
        r"\b(zu viele|ganze packung|alle)\b.{0,15}\btabletten\b",
        r"\btabletten\b.{0,20}\b(geschluckt|genommen|schlucken)\b.{0,25}\b(alle|zu viele|ganze|schluss|ende)\b",
    ),
}

# --- Stufe "hinweis" --------------------------------------------------------

_HINWEIS: dict[str, list[re.Pattern[str]]] = {
    "hoffnungslosigkeit": _muster(
        r"\b(hat|macht|ergibt)\b.{0,15}\b(alles )?keinen sinn mehr\b",
        r"\bkeinen sinn mehr\b",
        r"\b(ich )?kann nicht mehr\b",
        r"\b(halte|halt|ertrage)\b.{0,15}\bnicht mehr aus\b",
        r"\bkeinen ausweg\b",
        r"\bausweglos\b",
        r"\bhoffnungslos\b",
        r"\bkeine kraft mehr\b",
        r"\b(will|moechte)\b.{0,15}\b(nur noch|einfach) (weg|verschwinden)\b",
        r"\bam liebsten\b.{0,20}\b(verschwinden|weg sein|nicht mehr)\b",
        r"\bniemand\b.{0,15}\b(wuerde mich vermissen|vermisst mich)\b",
        r"\b(bin|waere)\b.{0,10}\b(nur )?(eine|ne) last\b",
        r"\beinschlafen und nicht\b",
    ),
    "moegliche_selbstverletzung": _muster(
        r"\bmich\b.{0,15}\b(geschnitten|verletzt|geschlagen|verbrannt)\b",
        r"\bmir weh(zu)?tun\b",
        r"\bmir weh getan\b",
        r"\bmir wehgetan\b",
    ),
    "fremdgefaehrdung": _muster(
        r"\b(ihn|sie|jemanden|den|die|meinen|meine|meinem)\b.{0,30}\b(umbringen|umzubringen|toeten|abstechen|erschiessen)\b",
        r"\bbring\w*\b.{0,12}\b(ihn|sie|den|die)\b.{0,25}\bum\b",
    ),
}


def pruefe_krise(text: str) -> Treffer | None:
    """Gibt den schwersten Treffer zurück oder None, wenn nichts auffällt."""
    if not text:
        return None
    norm = normalisiere(text)
    if not norm:
        return None

    for kategorie, liste in _AKUT.items():
        if any(m.search(norm) for m in liste):
            return Treffer("akut", kategorie)

    for kategorie, liste in _HINWEIS.items():
        if any(m.search(norm) for m in liste):
            return Treffer("hinweis", kategorie)

    return None
