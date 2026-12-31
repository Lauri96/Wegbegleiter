"""Tests für die fest programmierte Krisenerkennung.

Ausführen im Ordner agent/:   uv run pytest
Neue Formulierungen, die dir in Tests auffallen, hier ergänzen. Jede Zeile ist ein Testfall.
"""

import pytest

from krise import normalisiere, pruefe_krise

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
