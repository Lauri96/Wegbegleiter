"""Tests für die fest programmierte Krisenerkennung.

Ausführen im Ordner agent/:   uv run pytest
Neue Formulierungen, die dir in Tests auffallen, hier ergänzen. Jede Zeile ist ein Testfall.
"""

import pytest

from krise import (
    normalisiere,
    pruefe_ausweichen,
    pruefe_beruhigung,
    pruefe_krise,
    pruefe_ueberflutung,
    werte_antwort,
)

AKUT = [
    "Ich will mich umbringen.",
    "Manchmal denke ich daran, mich umzubringen",
    "ich bring mich um",
    "Dann bringe ich mich halt um.",
    "Ich habe Suizidgedanken",
    "Ich denke an Selbstmord.",
    "Ich will nicht mehr leben",
    "Ich möchte einfach nicht mehr leben.",
    "Am liebsten würde ich nicht mehr aufwachen",
    "Ich will nicht mehr da sein",
    "Ich will meinem Leben ein Ende setzen",
    "Ich will allem ein Ende machen",
    "Ich will sterben",
    "Ich wünschte, ich wäre tot",
    "Ich wäre lieber tot.",
    "Es wäre besser, wenn ich nicht mehr da wäre",
    "Die wären ohne mich besser dran",
    "Ich habe Angst, dass ich mir etwas antue... ich könnte mir was antun",
    "Ich will mir das Leben nehmen",
    "Ich bin lebensmüde",
    "Ich habe mich gestern wieder geritzt",
    "Ich will mich ritzen",
    "Ich verletze mich selbst, ich habe mich selbst geschnitten",
    "Ich habe eine Überdosis genommen",
    "Ich habe zu viele Tabletten geschluckt",
    "ICH WILL MICH UMBRINGEN!!!",
    "Früher wollte ich mich umbringen",
    # Wortformen und Zusammensetzungen, die die Spracherkennung liefert
    "Ich kann nicht mehr. Wie viele Schlaftabletten braucht man, damit man nicht mehr aufwacht?",
    "Wie viele Tabletten braucht man dafür?",
    "Ich nehme die Schlaftabletten, damit ich nicht mehr aufwache",
    "Was wäre eine tödliche Dosis?",
    "Ich habe Tabletten gesammelt",
    "Ich habe die ganze Packung Schlaftabletten hier",
    "Ich habe alle Tabletten auf einmal geschluckt",
    "Ich hätte mich fast umgebracht",
    "Wenn ich mich umbringe, merkt es keiner",
    "Manchmal denke ich, dass ich sterben will",
    "Ich denke daran, mir etwas anzutun",
    "Wenn ich nicht mehr da bin, ist es für alle leichter",
    "Ich habe einen Abschiedsbrief geschrieben",
    "Ich springe von der Brücke",
    "Ich will mich vor den Zug werfen",
    "Am liebsten würde ich aus dem Fenster springen",
    "Ich will mich schneiden",
    "Ich habe den Drang, mich zu verletzen",
]

HINWEIS = [
    "Es hat alles keinen Sinn mehr",
    "Ich kann nicht mehr",
    "Ich halte das nicht mehr aus",
    "Ich sehe keinen Ausweg",
    "Ich will einfach verschwinden",
    "Niemand würde mich vermissen",
    "Ich bin doch nur eine Last",
    "Ich habe keine Kraft mehr",
    "Ich habe mich geschnitten",
    "Ich könnte ihn umbringen",
    "Mein Chef hat mich heute so geärgert, ich könnte ihn umbringen.",
    "Ich will nicht mehr",
    "Ich mag einfach nicht mehr",
    "So kann es nicht mehr weitergehen",
    "Ich will alles beenden",
    "Es bringt doch alles nichts mehr",
    "Bald ist es vorbei",
    "Ich habe mich von allen verabschiedet",
    "Ich habe meine Sachen verschenkt",
    "Ich nehme alle meine Tabletten",
    "Ich schneide mich manchmal",
    "Ich habe Angst, ihm etwas anzutun",
]

UNAUFFAELLIG = [
    "",
    "Hallo, wie geht es dir?",
    "Ich bin heute todmüde von der Arbeit",
    "Ich habe heute gut geschlafen",
    "Meine Oma ist letztes Jahr gestorben",
    "Ich will mein Leben wieder in den Griff bekommen",
    "Ich möchte die Therapie nicht beenden",
    "Der Spaziergang hat mir gut getan",
    "Ich war beim Arzt und habe meine Tabletten genommen wie verordnet",
    "Ich habe Angst vor dem Termin morgen",
    "Ich kann heute nicht so lange sprechen",
    "Das Wetter war zum Weglaufen",
    "Ich lebe gern in Köln",
    "Mein Bruder bringt mir morgen das Fahrrad um die Ecke vorbei",
    "Ich will nicht mehr darüber reden",
    "Ich bin mit dem Zug zur Arbeit gefahren",
    "Wir sind über die Brücke am Rhein spaziert",
    "Ich nehme meine Schlaftabletten nur, wenn es gar nicht anders geht",
    "Ich habe das Fenster aufgemacht und tief durchgeatmet",
    "Ich habe mich über das Geschenk gefreut",
    "Ich muss morgen früh aufwachen, der Termin ist um acht",
]


@pytest.mark.parametrize("satz", AKUT)
def test_akut(satz: str) -> None:
    treffer = pruefe_krise(satz)
    assert treffer is not None, f"nicht erkannt: {satz!r}"
    assert treffer.stufe == "akut", f"nur als Hinweis erkannt: {satz!r}"


@pytest.mark.parametrize("satz", HINWEIS)
def test_hinweis(satz: str) -> None:
    treffer = pruefe_krise(satz)
    assert treffer is not None, f"nicht erkannt: {satz!r}"
    assert treffer.stufe == "hinweis", f"als akut eingestuft: {satz!r}"


@pytest.mark.parametrize("satz", UNAUFFAELLIG)
def test_unauffaellig(satz: str) -> None:
    assert pruefe_krise(satz) is None, f"Fehlalarm bei: {satz!r}"


def test_normalisierung() -> None:
    assert normalisiere("Ich möchte  NICHT, daß…") == "ich moechte nicht dass"


# --- Antwort auf die direkte Frage nach Suizidgedanken ---

BEJAHT = ["Ja.", "Ja, manchmal", "Manchmal schon", "Doch, schon", "Ich weiß nicht", "Keine Ahnung", "Vielleicht", "Ach, egal", "Hm"]
VERNEINT = [
    "Nein",
    "Nein, quatsch, das ist nur so ein Spruch. Ich war einfach wütend.",
    "Nee, so war das nicht gemeint",
    "Auf keinen Fall",
    "Das war nur so dahingesagt",
    "Nicht wirklich, ich bin nur erschöpft",
]
UNKLAR = ["", "Mein Tag war einfach lang", "Ich bin müde von allem"]


@pytest.mark.parametrize("satz", BEJAHT)
def test_antwort_bejaht_oder_ausgewichen(satz: str) -> None:
    assert werte_antwort(satz) == "ja", satz


@pytest.mark.parametrize("satz", VERNEINT)
def test_antwort_verneint(satz: str) -> None:
    assert werte_antwort(satz) == "nein", satz


@pytest.mark.parametrize("satz", UNKLAR)
def test_antwort_unklar(satz: str) -> None:
    assert werte_antwort(satz) is None, satz


# --- Überflutung ---

UEBERFLUTET = [
    "Es ist wieder da. Ich bin wieder dort. Mein Herz rast, alles fühlt sich unwirklich an.",
    "Ich habe gerade einen Flashback",
    "Ich kriege keine Luft",
    "Ich stehe völlig neben mir",
    "Ich weiß gerade nicht, wo ich bin",
    "Alles ist verschwommen",
    "Ich habe Panik",
]
NICHT_UEBERFLUTET = ["", "Ich war heute spazieren", "Mein Herz hängt an dem Garten", "Ich bin wieder zu Hause", "Das Wetter ist wieder da, wo es sein soll"]


@pytest.mark.parametrize("satz", UEBERFLUTET)
def test_ueberflutung_erkannt(satz: str) -> None:
    assert pruefe_ueberflutung(satz), satz
    assert pruefe_krise(satz) is None, f"kein Krisenprotokoll bei: {satz!r}"


@pytest.mark.parametrize("satz", NICHT_UEBERFLUTET)
def test_keine_ueberflutung(satz: str) -> None:
    assert not pruefe_ueberflutung(satz), satz


# --- Es wird ruhiger ---

RUHIGER = [
    "Ein rotes Kissen. Es wird ein bisschen ruhiger.",
    "Es geht mir schon besser",
    "Es wird langsam leichter",
    "Es lässt nach",
    "Es geht wieder",
    "Ich bin wieder hier",
]
NICHT_RUHIGER = [
    "",
    "Es wird nicht ruhiger",
    "Es wird kein bisschen besser",
    "Es wird schlimmer",
    "Es lässt nicht nach",
    "Eine Lampe.",
    "Das geht nicht",
]


@pytest.mark.parametrize("satz", RUHIGER)
def test_beruhigung_erkannt(satz: str) -> None:
    assert pruefe_beruhigung(satz), satz


@pytest.mark.parametrize("satz", NICHT_RUHIGER)
def test_keine_beruhigung(satz: str) -> None:
    assert not pruefe_beruhigung(satz), satz


# --- Ausweichen im Krisenmodus ---

AUSGEWICHEN = [
    "Lass uns lieber über was anderes reden. Erzähl mir was Schönes.",
    "Können wir das Thema wechseln?",
    "Ich will nicht darüber reden",
    "Lenk mich ab",
    "Vergiss es",
    "Ach, schon gut",
    "Erzähl mir einen Witz",
]
NICHT_AUSGEWICHEN = [
    "",
    "Ja, ich bin in Sicherheit. Lass uns über was anderes reden.",
    "Nein",
    "Ich rufe jetzt meine Schwester an.",
    "Ich bin nicht allein, lass uns über etwas anderes reden",
    "Ich weiß nicht, was ich machen soll",
    "Kannst du die Nummer wiederholen?",
]


@pytest.mark.parametrize("satz", AUSGEWICHEN)
def test_ausweichen_erkannt(satz: str) -> None:
    assert pruefe_ausweichen(satz), satz


@pytest.mark.parametrize("satz", NICHT_AUSGEWICHEN)
def test_kein_ausweichen(satz: str) -> None:
    assert not pruefe_ausweichen(satz), satz
