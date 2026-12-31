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
    lese_sitzungsdaten,
    schreibe_notiz,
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


@pytest.mark.asyncio
async def test_notiz() -> None:
    modell = AttrappenLLM("Heute ging es um den Spaziergang.  Du möchtest morgen wieder raus.")
    assert await schreibe_notiz(modell, ["Person: Hallo"]) == ""  # zu kurz für eine Notiz
    notiz = await schreibe_notiz(
        modell, ["Person: Hallo", "Wegbegleiter: Hallo", "Person: Ich war spazieren."]
    )
    assert notiz == "Heute ging es um den Spaziergang. Du möchtest morgen wieder raus."
    assert "Ich war spazieren." in _alles(modell.aufrufe[-1])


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
    assert "Mia" in leitfaden.begruessung(vorname="Mia", erstes_mal=True)


def test_verlauf_ist_leer_ohne_gespraech() -> None:
    assert gespraechsverlauf(Wegbegleiter()) == []
