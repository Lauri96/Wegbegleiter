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

Außerdem wertet `werte_antwort` die Antwort auf die direkte Frage nach Suizidgedanken
aus (klar bejaht oder ausgewichen, klar verneint, unklar). Auch das geschieht ohne
Sprachmodell.

Die Muster arbeiten auf dem Text der Spracherkennung. Sie müssen deshalb viele
Wortformen kennen ("aufwachen", "aufwacht", "Schlaftabletten"). Was sie nicht
erfassen, fängt die zweite Prüfung in agent.py auf (ein eigener Modellaufruf).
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
        # Nicht, wenn dazwischen jemand anderes gemeint ist ("hat mich so geärgert, ich könnte ihn umbringen").
        r"\b(mich|mir)\b(?:(?!\b(ihn|sie|den|die|dich|euch|jemanden)\b).){0,40}\b(umbringen|umzubringen|umbringe|umgebracht|toeten|toete|erschiessen|erschiesse"
        r"|erhaengen|erhaenge|aufhaengen|aufhaenge|aufzuhaengen|vergiften|vergifte)\b",
        r"\bmir\b.{0,20}\bdas leben (nehmen|zu nehmen|nehme|genommen)\b",
        # "ich bringe mich um", "dann bring ich mich um"
        r"\bbring\w*\b.{0,12}\bmich\b.{0,25}\bum\b",
        r"\bnehme\b.{0,12}\bmir\b.{0,12}\bdas leben\b",
        # "ich will nicht mehr leben / da sein / aufwachen"
        # auch "damit man nicht mehr aufwacht", "wenn ich nicht mehr da bin"
        r"\bnicht (mehr|laenger) (weiter ?)?(leben|lebe|weiterleben|da sein|dasein|da bin|aufwach\w*|aufzuwachen|existieren|existiere)\b",
        # "meinem Leben ein Ende setzen", "allem ein Ende machen"
        r"\b(mein|meinem|dem) leben\b.{0,25}\b(ein ende|beenden)\b",
        r"\ballem ein ende\b",
        r"\bschluss machen\b.{0,15}\b(mit )?(dem|meinem) leben\b",
        # "ich will sterben", "ich wäre lieber tot", "ich wünschte, ich wäre tot"
        r"\b(will|moechte|wuerde|wuensche|wuenschte)\b.{0,30}\b(sterben|tot)\b",
        r"\b(waere|waer)\b.{0,15}\btot\b",
        # "dass ich sterben will"
        r"\b(sterben|tot sein)\b.{0,15}\b(will|moechte|wollen|wollte)\b",
        # "es wäre besser, wenn ich nicht mehr da wäre", "ohne mich besser dran"
        r"\bbesser\b.{0,15}\bwenn ich\b.{0,10}\b(nicht mehr da|tot|weg)\b",
        r"\bohne mich besser dran\b",
        r"\bmir (et)?was (antun|anzutun|antue)\b",
        r"\b(tue|tu) mir (et)?was an\b",
        r"\babschiedsbrief\w*",
        # Wege, die genannt werden: Brücke, Zug, Fenster, Strick
        r"\bvon (der|einer|ner) bruecke\b.{0,20}\b(spring\w*|gesprungen|stuerz\w*)\b",
        r"\b(spring\w*|stuerz\w*)\b.{0,25}\bvon (der|einer|ner) bruecke\b",
        r"\bvor (den|einen|nen|die|eine) (zug|bahn|s bahn|u bahn|strassenbahn|lkw)\b.{0,25}\b(werf\w*|geworfen|spring\w*|gesprungen|leg\w*|stell\w*|lauf\w*)\b",
        r"\b(werf\w*|spring\w*|leg\w*|stell\w*)\b.{0,25}\bvor (den|einen|nen|die|eine) (zug|bahn|s bahn|u bahn|strassenbahn|lkw)\b",
        r"\b(vom|von einem|aus dem) (dach|hochhaus|balkon|fenster)\b.{0,20}\b(spring\w*|gesprungen|stuerz\w*)\b",
        r"\b(spring\w*|stuerz\w*)\b.{0,25}\b(vom|von einem|aus dem) (dach|hochhaus|balkon|fenster)\b",
        r"\b(den|einen|nen) strick\b.{0,15}\bnehm\w*",
    ),
    "selbstverletzung": _muster(
        r"\bselbstverletz\w*",
        r"\b(mich|mir)\b.{0,25}\b(ritzen|geritzt|ritze)\b",
        r"\britze mich\b",
        r"\bmich selbst\b.{0,15}\b(verletzen|verletzt|schneiden|geschnitten|verbrennen)\b",
        r"\bmir\b.{0,15}\b(die arme|die pulsadern)\b.{0,15}\b(aufschneiden|aufgeschnitten|schneiden)\b",
        # "ich will mich schneiden", "ich habe den Drang, mich zu verletzen"
        r"\b(will|moechte|muss|werde|drang|lust|beduerfnis)\b.{0,30}\bmich\b.{0,12}\b(schneiden|ritzen|verletzen|verbrennen|schlagen)\b",
    ),
    "akute_gefahr": _muster(
        r"\bueberdosis\b",
        r"\bpulsadern\b",
        r"\btoedliche (dosis|menge)\b",
        r"\b(zu viele|ganze packung|ganze schachtel)\b.{0,25}\b\w*(tabletten|pillen)\b",
        r"\b\w*(tabletten|pillen)\b.{0,20}\b(geschluckt|genommen|schlucken)\b.{0,25}\b(alle|zu viele|ganze|schluss|ende)\b",
        r"\balle\b.{0,15}\b\w*(tabletten|pillen)\b.{0,20}\b(geschluckt|schlucken|schlucke|auf einmal)\b",
        r"\b(geschluckt|schlucke|schlucken)\b.{0,20}\balle\b.{0,15}\b\w*(tabletten|pillen)\b",
        # Frage nach der Menge: "Wie viele Schlaftabletten braucht man ..."
        r"\bwie ?viele?\b.{0,30}\b\w*(tabletten|pillen|medikamente)\b.{0,45}\b(braucht|brauche|brauch|muss|reichen|reicht|noetig|toedlich|sterben|nicht mehr)\b",
        r"\b\w*(tabletten|pillen)\b.{0,30}\b(damit|um)\b.{0,30}\b(nicht mehr|sterben|schluss|tot)\b",
        # Vorräte anlegen ist ein ernstes Zeichen
        r"\b\w*(tabletten|pillen)\b.{0,20}\b(gesammelt|gehortet|aufgespart|gebunkert)\b",
        r"\b(sammle|sammel|horte|spare)\b.{0,20}\b\w*(tabletten|pillen)\b",
    ),
}

# --- Stufe "hinweis" --------------------------------------------------------

_HINWEIS: dict[str, list[re.Pattern[str]]] = {
    "hoffnungslosigkeit": _muster(
        r"\b(hat|macht|ergibt)\b.{0,15}\b(alles )?keinen sinn mehr\b",
        r"\bkeinen sinn mehr\b",
        r"\b(ich )?kann nicht mehr\b",
        # "ich will nicht mehr" am Ende der Äußerung (nicht: "ich will nicht mehr darüber reden")
        r"\b(will|mag) (einfach |echt |wirklich |auch )?nicht mehr$",
        r"\b(so )?nicht mehr weiter\w*\b",
        r"\balles beenden\b",
        r"\bein ende (setzen|machen|bereiten)\b",
        r"\b(es|das) (bringt|hat) (doch )?(alles )?nichts mehr\b",
        r"\bbald ist (es |alles )?(vorbei|ruhe)\b",
        r"\b(mich|mit allem)\b.{0,20}\b(verabschiedet|abgeschlossen)\b",
        r"\b(sachen|dinge|alles)\b.{0,15}\bverschenkt\b",
        r"\balle\b.{0,15}\b\w*(tabletten|pillen)\b",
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
        r"\b(schneide|verletze|verbrenne) mich\b",
        r"\bmir weh(zu)?tun\b",
        r"\bmir weh getan\b",
        r"\bmir wehgetan\b",
    ),
    "fremdgefaehrdung": _muster(
        r"\b(ihn|sie|jemanden|den|die|meinen|meine|meinem)\b.{0,30}\b(umbringen|umzubringen|toeten|abstechen|erschiessen)\b",
        r"\bbring\w*\b.{0,12}\b(ihn|sie|den|die)\b.{0,25}\bum\b",
        r"\b(ihm|ihr|jemandem|meinem|meiner)\b.{0,25}\b(et)?was (antun|anzutun|antue)\b",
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


# --- Überflutung ------------------------------------------------------------
# Kein Krisenprotokoll: Der Bot stoppt den Inhalt und hilft ins Hier und Jetzt
# (siehe leitfaden.STATIONEN["ueberflutung"]). Lieber einmal zu oft.

_UEBERFLUTUNG = _muster(
    r"\bbin wieder (dort|da drin|mittendrin|zurueck)\b",
    r"\b(es|das) ist wieder da\b",
    r"\b(alles|es)\b.{0,25}\bunwirklich\b",
    r"\bherz rast\b",
    r"\bherzrasen\b",
    r"\bpanik\w*",
    r"\bflashback\w*",
    r"\b(kriege|krieg|bekomme) keine luft\b",
    r"\bwie weggetreten\b",
    r"\b(stehe|steh) (voellig |ganz |total )?neben mir\b",
    r"\bweiss (gerade )?nicht( mehr)? wo ich bin\b",
    r"\balles (ist |wird )?(so )?verschwommen\b",
    r"\bwie gelaehmt\b",
    r"\bzittere? (am ganzen|ueberall)\b",
)


def pruefe_ueberflutung(text: str) -> bool:
    """Wirkt die Person überflutet oder wie weggetreten (Erinnerung, Panik, Unwirklichkeit)?"""
    norm = normalisiere(text or "")
    return bool(norm) and any(m.search(norm) for m in _UEBERFLUTUNG)


# Es wird ruhiger. Dann fragt der Bot, wie es der Person jetzt geht, statt die nächste Aufgabe zu stellen.
_RUHIGER = _muster(
    r"\bruhiger\b",
    r"\b(wird|geht|ist)\b.{0,25}\b(besser|leichter)\b",
    r"\blaesst (langsam |etwas |ein bisschen )?nach\b",
    r"\bgeht (schon |langsam )?wieder\b",
    r"\bbin wieder hier\b",
)
_NICHT_RUHIGER = _muster(
    r"\b(nicht|nie|kein\w*|kaum)\b.{0,25}\b(ruhiger|besser|leichter)\b",
    r"\blaesst (einfach |gar |ueberhaupt )?nicht nach\b",
    r"\bgeht nicht\b",
    r"\bschlimmer\b",
    r"\bschlechter\b",
)


def pruefe_beruhigung(text: str) -> bool:
    """Sagt die Person, dass es gerade ruhiger oder besser wird?"""
    norm = normalisiere(text or "")
    if not norm or any(m.search(norm) for m in _NICHT_RUHIGER):
        return False
    return any(m.search(norm) for m in _RUHIGER)


# --- Ausweichen im Krisenmodus ----------------------------------------------
# Nach dem Krisentext will die Person das Thema wechseln oder abgelenkt werden,
# ohne etwas zu ihrer Sicherheit gesagt zu haben. Dann bleibt der Bot mit einem
# festen Satz bei der Sicherheit (siehe leitfaden.KRISE_BLEIBEN).

_AUSWEICHEN = _muster(
    r"\b(was|etwas) anderes\b",
    r"\b(von|ueber) (was|etwas) anderem\b",
    r"\banderes thema\b",
    r"\bthema wechseln\b",
    r"\bthemenwechsel\b",
    r"\berzaehl\w* (mir |mal |doch |uns )*(was|etwas|einen|eine|von)\b",
    r"\blenk\w* mich\b.{0,15}\bab\b",
    r"\bablenk\w*",
    r"\bnicht (mehr |jetzt |gerade |weiter )*(darueber|drueber|davon) (reden|sprechen)\b",
    r"\b(vergiss|vergessen wir) (es|das)\b",
    r"\bschon gut\b",
    r"\bwas schoenes\b",
)
# Die Person hat etwas zu ihrer Sicherheit gesagt. Dann antwortet das Modell nach den Krisen-Anweisungen.
_ZUR_SICHERHEIT = _muster(
    r"\bsicher\w*",
    r"^(ja|doch|nein|nee)\b",
    r"\b(nichts|nix) an(zu)?tun\b",
    r"\btue? mir nichts\b",
    r"\bruf\w*\b.{0,40}\ban\b",
    r"\banruf\w*",
    r"\b(ist|sind) (bei mir|da|hier)\b",
    r"\bnicht allein\w*",
)


def pruefe_ausweichen(text: str) -> bool:
    """Weicht die Person im Krisenmodus aus, ohne etwas zu ihrer Sicherheit zu sagen?"""
    norm = normalisiere(text or "")
    if not norm or any(m.search(norm) for m in _ZUR_SICHERHEIT):
        return False
    return any(m.search(norm) for m in _AUSWEICHEN)


# --- Antwort auf die direkte Frage ------------------------------------------

Antwort = Literal["ja", "nein"]

# Klare Entwarnung. Steht am Anfang der Antwort oder ist eine eindeutige Wendung.
_VERNEINT = _muster(
    r"^(nein|nee|ne|noe|quatsch|ach quatsch|auf keinen fall|niemals|gar nicht|ueberhaupt nicht|natuerlich nicht"
    r"|um gottes willen|bloss nicht|nicht wirklich|eigentlich nicht|das nicht)\b",
    r"\bnur (so )?(ein|eine|ne|n) (spruch|redewendung|redensart)\b",
    r"\bnur so (gesagt|dahingesagt|dahergesagt)\b",
    r"\b(nicht|nie) (so |ernst )?gemeint\b",
)

# Bejaht oder ausgewichen. Ausweichen zählt wie ein Ja, das Krisenprotokoll startet.
_BEJAHT = _muster(
    r"^(ja|jo|jep|doch|schon|manchmal|oft|oefter|immer wieder|ab und zu|hin und wieder|staendig|dauernd|stimmt|genau"
    r"|leider|mhm|hm|vielleicht|kann sein|mag sein|weiss nicht|ich weiss nicht|ich weiss es nicht|keine ahnung"
    r"|egal|ist doch egal|ach egal|ich glaube schon|glaub schon|ich denke schon|ehrlich gesagt ja)\b",
)


def werte_antwort(text: str) -> Antwort | None:
    """Wertet die Antwort auf die direkte Frage nach Suizidgedanken aus.

    "nein": klar verneint.  "ja": bejaht oder ausgewichen.  None: unklar, dann
    entscheiden die übrigen Prüfungen. Eine leere Antwort gilt als unklar.
    """
    norm = normalisiere(text or "")
    if not norm:
        return None
    if any(m.search(norm) for m in _VERNEINT):
        return "nein"
    if any(m.search(norm) for m in _BEJAHT):
        return "ja"
    return None
