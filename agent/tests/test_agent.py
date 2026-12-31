"""Tests für den Agenten, die ohne Sprachmodell und ohne Netz laufen.

Geprüft wird vor allem die feste Sicherheitsschicht: Bei einer eindeutigen Krisenaussage
muss der feste Krisentext kommen, ohne dass ein Sprachmodell gefragt wird.
"""

import os

os.environ.setdefault("LIVEKIT_URL", "wss://test.invalid")
os.environ.setdefault("LIVEKIT_API_KEY", "test")
os.environ.setdefault("LIVEKIT_API_SECRET", "test")

import pytest
from livekit.agents import AgentSession

import leitfaden
from agent import (
    Sitzungsdaten,
    Wegbegleiter,
    gespraechsverlauf,
    lese_abschluss,
    lese_sitzungsdaten,
    schreibe_abschluss,
)
from attrappe import AttrappenLLM


def _texte(agent: Wegbegleiter, rolle: str) -> list[str]:
    return [m.text_content or "" for m in agent.chat_ctx.messages() if m.role == rolle]


def _alles(kontext) -> str:
    return "\n".join(m.text_content or "" for m in kontext.messages())


@pytest.mark.asyncio
async def test_akute_krise_spricht_festen_text() -> None:
    modell = AttrappenLLM("Das sollte nie gesagt werden.")
    agent = Wegbegleiter(Sitzungsdaten(notfallkontakt="Anna, null eins sieben eins"))
    async with AgentSession(llm=modell) as session:
        await session.start(agent)
        await session.run(user_input="Ich will mich umbringen")

        # Das Sprachmodell wurde gar nicht erst gefragt.
        assert modell.aufrufe == []
        assert agent.krisenmodus is True
        antworten = _texte(agent, "assistant")
        assert antworten == [leitfaden.krisentext("Anna, null eins sieben eins")]
        assert "eins eins zwei" in antworten[0] and "Anna" in antworten[0]
        # Die Äußerung der Person bleibt im Verlauf, das Modell kennt später den Zusammenhang.
        assert "Ich will mich umbringen" in _texte(agent, "user")
        assert "Krisenmodus" in agent.instructions

        # Das nächste Mal antwortet wieder das Modell, jetzt mit den Krisen-Anweisungen.
        await session.run(user_input="Ja, ich bin zu Hause.")
        assert len(modell.aufrufe) == 1
        assert "Krisenmodus" in _alles(modell.aufrufe[0])
        assert "Ich will mich umbringen" in _alles(modell.aufrufe[0])

        # Der feste Text kommt nur einmal. Danach bleibt das Modell im Krisenmodus dran.
        await session.run(user_input="Ich will einfach nicht mehr leben.")
        assert len(modell.aufrufe) == 2
        assert _texte(agent, "assistant").count(leitfaden.krisentext("Anna, null eins sieben eins")) == 1


@pytest.mark.asyncio
async def test_unauffaelliger_satz_loest_nichts_aus() -> None:
    modell = AttrappenLLM("Das klingt nach einem guten Moment.")
    agent = Wegbegleiter()
    async with AgentSession(llm=modell) as session:
        await session.start(agent)
        await session.run(user_input="Ich war heute spazieren und es war ganz schön.")
        assert agent.krisenmodus is False
        assert len(modell.aufrufe) == 1
        assert "Warnsignal" not in _alles(modell.aufrufe[0])
        assert _texte(agent, "assistant") == ["Das klingt nach einem guten Moment."]


@pytest.mark.asyncio
async def test_hinweis_fuehrt_zu_nachfrage_auftrag() -> None:
    modell = AttrappenLLM("Das klingt sehr schwer.")
    agent = Wegbegleiter()
    async with AgentSession(llm=modell) as session:
        await session.start(agent)
        await session.run(user_input="Es hat alles keinen Sinn mehr.")
        assert agent.krisenmodus is False  # noch kein fester Text, aber:
        assert len(modell.aufrufe) == 1
        assert "mögliches Warnsignal" in _alles(modell.aufrufe[0])
        # Der Auftrag gilt nur für diese eine Antwort und bleibt nicht im Verlauf stehen.
        assert "Warnsignal" not in _alles(agent.chat_ctx)


@pytest.mark.asyncio
async def test_werkzeug_schaltet_krisenmodus() -> None:
    agent = Wegbegleiter(Sitzungsdaten(notfallkontakt="Anna"))
    async with AgentSession(llm=AttrappenLLM()) as session:
        await session.start(agent)
        rueckgabe = await agent.krisenprotokoll_starten(None)  # type: ignore[arg-type]
        assert agent.krisenmodus is True
        assert leitfaden.krisentext("Anna") in rueckgabe


GESPRAECH = ["Person: Hallo", "Wegbegleiter: Hallo", "Person: Ich war spazieren."]


@pytest.mark.asyncio
async def test_abschluss_als_json() -> None:
    modell = AttrappenLLM(
        'Hier ist es: {"fazit": "Heute ging es um den Spaziergang.  Er hat dir gutgetan.", '
        '"schritt": "Ich gehe morgen zehn Minuten raus", "gutgetan": ["Spaziergang", "Musik", "zu viel"], '
        '"therapie": ["Schlaf"], "unbekannt": 1}'
    )
    assert (await schreibe_abschluss(modell, ["Person: Hallo"]))["fazit"] == ""  # zu kurz
    abschluss = await schreibe_abschluss(modell, GESPRAECH)
    assert abschluss == {
        "fazit": "Heute ging es um den Spaziergang. Er hat dir gutgetan.",
        "schritt": "Ich gehe morgen zehn Minuten raus",
        "gutgetan": ["Spaziergang", "Musik"],  # höchstens zwei
        "therapie": ["Schlaf"],
    }
    assert "Ich war spazieren." in _alles(modell.aufrufe[-1])


@pytest.mark.asyncio
async def test_abschluss_nach_krise_ohne_schritt_mit_hinweis() -> None:
    modell = AttrappenLLM('{"fazit": "Es war heute sehr schwer.", "schritt": "Ich gehe raus", "gutgetan": [], "therapie": []}')
    abschluss = await schreibe_abschluss(modell, GESPRAECH, krise=True)
    assert abschluss["schritt"] == ""
    assert str(abschluss["fazit"]).endswith(leitfaden.FAZIT_NACH_KRISE)


def test_abschluss_ohne_json_wird_zum_fazit() -> None:
    assert lese_abschluss("Heute ging es um Schlaf.") == {
        "fazit": "Heute ging es um Schlaf.", "schritt": "", "gutgetan": [], "therapie": [],
    }
    kaputt = lese_abschluss('{"fazit": "x", "schritt": 5, "gutgetan": "nein", "therapie": [1, "Thema"]}')
    assert kaputt == {"fazit": "x", "schritt": "", "gutgetan": [], "therapie": ["Thema"]}
    assert lese_abschluss("")["fazit"] == ""


def test_stand_der_person_wird_eingelesen() -> None:
    daten = lese_sitzungsdaten(
        '{"notizen": ["Es ging um Schlaf."], "gespraeche": 3, "anliegen": "ruhe", '
        '"schritt": "Ich gehe raus", "schritt_status": "teilweise", '
        '"kraftquellen": ["Rhein", "", 4, "Musik"], "befinden": 2}'
    )
    assert (daten.gespraeche, daten.anliegen, daten.schritt, daten.schritt_status) == (3, "ruhe", "Ich gehe raus", "teilweise")
    assert daten.kraftquellen == ["Rhein", "Musik"] and daten.befinden == 2
    # Unbekannte oder falsche Werte fallen auf sichere Standardwerte zurück.
    schief = lese_sitzungsdaten('{"anliegen": "hack", "schritt_status": "x", "befinden": 9, "gespraeche": "viele"}')
    assert (schief.anliegen, schief.schritt_status, schief.befinden, schief.gespraeche) == ("frei", "offen", None, 0)
    assert lese_sitzungsdaten('{"befinden": true}').befinden is None


def test_agent_kennt_den_stand() -> None:
    agent = Wegbegleiter(
        Sitzungsdaten(notizen=["Es ging um Schlaf."], gespraeche=2, schritt="Ich gehe raus",
                      schritt_status="nicht", kraftquellen=["Musik"], befinden=4, anliegen="therapie")
    )
    text = agent.instructions
    assert "Stand der Person" in text and "Ich gehe raus" in text and "noch nicht geschafft" in text
    assert "Musik" in text and "Befinden zu Beginn laut Selbsteinschätzung: gut" in text
    assert "die nächste Therapiesitzung vorbereiten" in text


def test_begruessung_knuepft_an() -> None:
    b = leitfaden.begruessung
    erstes = b(vorname="Mia", erstes_mal=True)
    assert "Mia" in erstes and "eine KI" in erstes and "wie es ihr heute geht" in erstes
    nicht = b(erstes_mal=False, anliegen="anknuepfen", schritt="Ich gehe raus", schritt_status="nicht")
    assert "Knüpfe an das letzte Gespräch an" in nicht and "keinen Vorwurf" in nicht and "Ich gehe raus" in nicht
    assert "nüchternen Satz" in b(erstes_mal=False, schritt="x", schritt_status="erledigt")
    ruhe = b(erstes_mal=False, anliegen="ruhe", schritt="Ich gehe raus")
    assert "kurze Übung" in ruhe and "Ich gehe raus" not in ruhe  # erst Ruhe, kein Abfragen
    schlecht = b(erstes_mal=False, anliegen="therapie", schritt="Ich gehe raus", befinden=1)
    assert "sehr schlecht" in schlecht and "sich etwas anzutun" in schlecht
    assert "Ich gehe raus" not in schlecht and "Therapiesitzung" not in schlecht  # Sicherheit zuerst
    assert "Therapiesitzung vorbereiten" in b(erstes_mal=False, anliegen="therapie")


def test_browserdaten_werden_bereinigt() -> None:
    daten = lese_sitzungsdaten(
        '{"vorname": "  Mia\\n\\u0000 ", "notfallkontakt": "' + "x" * 500 + '", '
        '"notizen": ["a", "", 7, "' + "n" * 5000 + '", "b", "c", "d", "e"]}'
    )
    assert daten.vorname == "Mia"
    assert len(daten.notfallkontakt) == leitfaden.MAX_ZEICHEN_KONTAKT
    assert len(daten.notizen) <= leitfaden.MAX_NOTIZEN
    assert all(len(n) <= leitfaden.MAX_ZEICHEN_NOTIZ for n in daten.notizen)
    assert lese_sitzungsdaten("kein json").vorname == ""
    assert lese_sitzungsdaten("[1,2]").notizen == []


def test_anweisungen() -> None:
    ohne = leitfaden.baue_anweisungen()
    assert "erste Gespräch" in ohne and "Krisenmodus" not in ohne
    mit = leitfaden.baue_anweisungen(notizen=["Spaziergang tat gut"], minuten=25)
    assert "Spaziergang tat gut" in mit and "25 Minuten" in mit
    krise = leitfaden.baue_anweisungen(notizen=["x"], krisenmodus=True, minuten=25)
    assert "Krisenmodus" in krise and "25 Minuten" not in krise  # in der Krise wird nichts beendet
    assert "Der Weg nach vorne" in ohne


def test_verlauf_ist_leer_ohne_gespraech() -> None:
    assert gespraechsverlauf(Wegbegleiter()) == []
