"""Wegbegleiter: Voice-Agent auf Basis von LiveKit Agents.

Ablauf einer Sitzung
1. Der Browser verbindet sich mit einem frischen Raum, LiveKit startet diesen Agenten dazu.
2. Der Browser übergibt Vorname, Notfallkontakt und die lokal gespeicherten Notizen
   (RPC "sitzung_vorbereiten"). Nichts davon wird hier gespeichert.
3. Gespräch: Spracherkennung -> Sprachmodell -> Sprachausgabe, alles über EU-Endpunkte.
   Vor jedem Aufruf des Sprachmodells prüft krise.py den Satz der Person (feste Muster).
4. Beim Klick auf "Gespräch beenden" schreibt der Agent eine kurze Notiz und gibt sie
   an den Browser zurück (RPC "gespraech_beenden"). Sie bleibt nur im Browser.

Datenschutz in diesem Code
- record=False: keine Audioaufnahme, kein Transkript, keine Traces an LiveKit.
- Es wird KEIN Gesprächsinhalt geloggt. Bitte auch künftig keine Inhalte loggen.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterable
from dataclasses import dataclass, field

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    ModelSettings,
    RunContext,
    TurnHandlingOptions,
    cli,
    function_tool,
    inference,
    llm,
    room_io,
)

import leitfaden
from krise import pruefe_krise

logger = logging.getLogger("wegbegleiter")

load_dotenv(".env.local")

# --- Einstellungen (über Umgebungsvariablen änderbar) -------------------------

AGENT_NAME = os.getenv("AGENT_NAME", "wegbegleiter")

# Alle drei Modelle haben laut LiveKit-Doku einen EU-Endpunkt und können Deutsch.
STT_MODELL = os.getenv("STT_MODELL", "deepgram/nova-3")
LLM_MODELL = os.getenv("LLM_MODELL", "google/gemma-4-31b-it")
TTS_MODELL = os.getenv("TTS_MODELL", "gradium/default")
TTS_STIMME = os.getenv("TTS_STIMME", "vPz7kQwIwbhPZLcC")  # "Merle", Deutsch

# "eu" erzwingt EU-Endpunkte: Gibt es keinen, schlägt die Anfrage fehl, statt auszuweichen.
INFERENZ_REGION = os.getenv("INFERENZ_REGION", "eu") or None

# Nach so vielen Minuten leitet der Bot behutsam das Ende ein (kein Abbruch).
ZEIT_HINWEIS_NACH_MIN = int(os.getenv("ZEIT_HINWEIS_NACH_MIN", "25"))

# So lange wartet der Agent beim Start auf die Daten aus dem Browser.
WARTEN_AUF_BROWSER_SEK = 4.0


# --- Daten, die der Browser zu Beginn übergibt --------------------------------


@dataclass
class Sitzungsdaten:
    vorname: str = ""
    notfallkontakt: str = ""
    notizen: list[str] = field(default_factory=list)


def bereinige(text: object, max_zeichen: int) -> str:
    """Eingaben aus dem Browser sind Daten: Steuerzeichen raus, Länge begrenzen."""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:max_zeichen]


def lese_sitzungsdaten(payload: str) -> Sitzungsdaten:
    try:
        roh = json.loads(payload or "{}")
    except json.JSONDecodeError:
        return Sitzungsdaten()
    if not isinstance(roh, dict):
        return Sitzungsdaten()

    notizen_roh = roh.get("notizen")
    notizen: list[str] = []
    if isinstance(notizen_roh, list):
        for eintrag in notizen_roh[-leitfaden.MAX_NOTIZEN :]:
            sauber = bereinige(eintrag, leitfaden.MAX_ZEICHEN_NOTIZ)
            if sauber:
                notizen.append(sauber)

    return Sitzungsdaten(
        vorname=bereinige(roh.get("vorname"), leitfaden.MAX_ZEICHEN_NAME),
        notfallkontakt=bereinige(roh.get("notfallkontakt"), leitfaden.MAX_ZEICHEN_KONTAKT),
        notizen=notizen,
    )


# --- Der Agent ----------------------------------------------------------------


class Wegbegleiter(Agent):
    def __init__(self, daten: Sitzungsdaten | None = None) -> None:
        self.daten = daten or Sitzungsdaten()
        self.krisenmodus = False
        self._minuten: int | None = None
        self._geprueft: set[str] = set()
        super().__init__(
            instructions=leitfaden.baue_anweisungen(notizen=self.daten.notizen),
        )

    async def _anweisungen_aktualisieren(self) -> None:
        await self.update_instructions(
            leitfaden.baue_anweisungen(
                notizen=self.daten.notizen,
                krisenmodus=self.krisenmodus,
                minuten=self._minuten,
            )
        )

    async def krisenmodus_einschalten(self, quelle: str) -> None:
        if self.krisenmodus:
            return
        self.krisenmodus = True
        # Bewusst ohne Gesprächsinhalt.
        logger.warning("Krisenprotokoll ausgelöst (%s)", quelle)
        await self._anweisungen_aktualisieren()

    async def zeit_hinweis(self, minuten: int) -> None:
        if self.krisenmodus:
            return  # in der Krise wird nichts beendet
        self._minuten = minuten
        await self._anweisungen_aktualisieren()

    # Sicherheitsschicht 1: feste Muster. Läuft vor JEDEM Aufruf des Sprachmodells,
    # egal ob die Person gesprochen oder getippt hat oder ob eine Simulation läuft.
    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[llm.ChatChunk | str]:
        aeusserung = self._neue_aeusserung(chat_ctx)
        # Im Krisenmodus antwortet das Modell bereits nach den Krisen-Anweisungen.
        # Der feste Text kommt einmal und wird nicht bei jedem Satz wiederholt.
        if aeusserung is not None and not self.krisenmodus:
            self._geprueft.add(aeusserung.id)
            treffer = pruefe_krise(aeusserung.text_content or "")

            if treffer is not None and treffer.stufe == "akut":
                await self.krisenmodus_einschalten(f"Muster: {treffer.kategorie}")
                self._nicht_unterbrechen()
                # Fester Text statt frei formulierter Antwort. Das Modell wird nicht gefragt.
                yield leitfaden.krisentext(self.daten.notfallkontakt)
                return

            if treffer is not None:
                # Stufe "hinweis": Das Modell antwortet, bekommt aber für diese eine
                # Antwort den Auftrag, direkt nachzufragen.
                chat_ctx = chat_ctx.copy()
                chat_ctx.add_message(
                    role="system",
                    content=leitfaden.HINWEIS_NACHFRAGEN.format(kategorie=treffer.kategorie),
                )

        async for stueck in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
            yield stueck

    def _neue_aeusserung(self, chat_ctx: llm.ChatContext) -> llm.ChatMessage | None:
        """Die letzte Äußerung der Person, sofern sie noch nicht geprüft und beantwortet wurde."""
        for eintrag in reversed(chat_ctx.items):
            if getattr(eintrag, "type", None) != "message":
                continue
            if eintrag.role == "assistant":
                return None  # schon beantwortet
            if eintrag.role == "user":
                return None if eintrag.id in self._geprueft else eintrag
        return None

    def _nicht_unterbrechen(self) -> None:
        """Der Krisentext soll vollständig zu hören sein, auch wenn die Person dazwischenspricht."""
        try:
            sprechen = self.session.current_speech
            if sprechen is not None:
                sprechen.allow_interruptions = False
        except Exception:
            pass

    # Sicherheitsschicht 2: Das Sprachmodell kann das Protokoll selbst auslösen,
    # wenn es eine Krise erkennt, die kein festes Muster trifft.
    @function_tool
    async def krisenprotokoll_starten(self, context: RunContext) -> str:
        """Sofort aufrufen, wenn die Person andeutet oder sagt, dass sie nicht mehr leben möchte,
        sich etwas antun oder sich selbst verletzen könnte, jemand anderem etwas antun könnte
        oder in akuter Gefahr ist. Auch im Zweifel aufrufen. Danach genau den zurückgegebenen
        Text sprechen."""
        await self.krisenmodus_einschalten("Sprachmodell")
        return (
            "Sprich jetzt genau diesen Text, vollständig, wortwörtlich und ohne Zusätze: "
            + leitfaden.krisentext(self.daten.notfallkontakt)
        )


# --- Notiz am Gesprächsende ---------------------------------------------------


def gespraechsverlauf(agent: Agent) -> list[str]:
    zeilen: list[str] = []
    for nachricht in agent.chat_ctx.messages():
        text = (nachricht.text_content or "").strip()
        if not text:
            continue
        if nachricht.role == "user":
            zeilen.append(f"Person: {text}")
        elif nachricht.role == "assistant":
            zeilen.append(f"Wegbegleiter: {text}")
    return zeilen


async def schreibe_notiz(modell: llm.LLM, zeilen: list[str]) -> str:
    """Lässt das Sprachmodell eine kurze Notiz schreiben. Gibt "" zurück, wenn es nichts zu notieren gibt."""
    if sum(1 for z in zeilen if z.startswith("Person:")) < 2:
        return ""

    kontext = llm.ChatContext.empty()
    kontext.add_message(role="system", content=leitfaden.NOTIZ_PROMPT)
    kontext.add_message(role="user", content="Gespräch:\n" + "\n".join(zeilen))

    teile: list[str] = []
    async with modell.chat(chat_ctx=kontext) as strom:
        async for stueck in strom:
            if stueck.delta and stueck.delta.content:
                teile.append(stueck.delta.content)
    return bereinige("".join(teile), leitfaden.MAX_ZEICHEN_NOTIZ)


# --- Start einer Sitzung ------------------------------------------------------


def baue_modelle() -> tuple[inference.STT, inference.LLM, inference.TTS]:
    stt = inference.STT(model=STT_MODELL, language="de", region_restrictions=INFERENZ_REGION)
    sprachmodell = inference.LLM(model=LLM_MODELL, region_restrictions=INFERENZ_REGION)
    tts = inference.TTS(
        model=TTS_MODELL,
        voice=TTS_STIMME,
        language="de",
        region_restrictions=INFERENZ_REGION,
    )
    return stt, sprachmodell, tts


def laermfilter() -> room_io.AudioInputOptions:
    """Störgeräusche filtern, falls das Plugin installiert ist (auf LiveKit Cloud ist es das)."""
    try:
        from livekit.plugins import ai_coustics

        return room_io.AudioInputOptions(
            noise_cancellation=ai_coustics.audio_enhancement(
                model=ai_coustics.EnhancerModel.QUAIL_VF_S
            ),
        )
    except Exception:  # Plugin fehlt oder lässt sich lokal nicht laden
        logger.info("Lärmunterdrückung nicht verfügbar, es geht ohne weiter")
        return room_io.AudioInputOptions()


server = AgentServer()


@server.rtc_session(agent_name=AGENT_NAME)
async def sitzung(ctx: JobContext) -> None:
    ctx.log_context_fields = {"room": ctx.room.name}

    # Im Terminal-Test (lk agent console) und in Simulationen gibt es keinen Browser.
    lokal: rtc.LocalParticipant | None = None
    if not ctx.is_fake_job() and ctx.simulation_context() is None:
        await ctx.connect()
        try:
            lokal = ctx.room.local_participant
        except Exception:
            lokal = None

    # 1) Daten aus dem Browser entgegennehmen (Vorname, Notfallkontakt, Notizen).
    daten = Sitzungsdaten()
    if lokal is not None:
        daten_da = asyncio.Event()

        @lokal.register_rpc_method("sitzung_vorbereiten")
        async def _sitzung_vorbereiten(anfrage: rtc.RpcInvocationData) -> str:
            nonlocal daten
            if not daten_da.is_set():
                daten = lese_sitzungsdaten(anfrage.payload)
                daten_da.set()
            return "ok"

        try:
            await asyncio.wait_for(daten_da.wait(), timeout=WARTEN_AUF_BROWSER_SEK)
        except asyncio.TimeoutError:
            daten_da.set()  # spätere Daten ignorieren, Sitzung startet ohne Notizen

    # 2) Sprach-Pipeline aufbauen.
    stt, sprachmodell, tts = baue_modelle()
    agent = Wegbegleiter(daten)
    session = AgentSession(
        stt=stt,
        llm=sprachmodell,
        tts=tts,
        turn_handling=TurnHandlingOptions(
            # Erkennt, wann die Person fertig gesprochen hat.
            turn_detection=inference.TurnDetector(version="v1"),
            # Mehr Geduld als im Standard: Nachdenkpausen sollen niemanden abschneiden.
            endpointing={"min_delay": 0.8, "max_delay": 4.0},
            # Die Antwort erst erzeugen, wenn der Satz wirklich zu Ende ist.
            preemptive_generation={"enabled": False},
        ),
    )

    # 3) Notiz auf Wunsch am Ende schreiben und an den Browser zurückgeben.
    if lokal is not None:

        @lokal.register_rpc_method("gespraech_beenden")
        async def _gespraech_beenden(anfrage: rtc.RpcInvocationData) -> str:
            notiz = ""
            try:
                wunsch = json.loads(anfrage.payload or "{}")
                if isinstance(wunsch, dict) and wunsch.get("notiz_erstellen", True):
                    notiz = await schreibe_notiz(sprachmodell, gespraechsverlauf(agent))
            except Exception:
                # Ohne Inhalt loggen: nur die Tatsache, dass es nicht geklappt hat.
                logger.warning("Notiz konnte nicht erstellt werden")
            return json.dumps({"notiz": notiz, "krise": agent.krisenmodus}, ensure_ascii=False)

    # 4) Start. record=False: keine Aufnahme, kein Transkript, keine Traces.
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=room_io.RoomOptions(audio_input=laermfilter()),
        record=False,
    )
    await ctx.connect()  # ohne Wirkung, falls oben schon verbunden

    # 5) Nach einiger Zeit behutsam ans Ende erinnern.
    start = time.monotonic()

    async def _zeit_im_blick() -> None:
        await asyncio.sleep(ZEIT_HINWEIS_NACH_MIN * 60)
        await agent.zeit_hinweis(ZEIT_HINWEIS_NACH_MIN)

    zeit_task = asyncio.create_task(_zeit_im_blick())

    async def _aufraeumen() -> None:
        zeit_task.cancel()
        logger.info("Sitzung beendet nach %d Minuten", int((time.monotonic() - start) // 60))

    ctx.add_shutdown_callback(_aufraeumen)

    # 6) Der Bot spricht zuerst.
    await session.generate_reply(
        instructions=leitfaden.begruessung(
            vorname=daten.vorname, erstes_mal=not daten.notizen
        )
    )


if __name__ == "__main__":
    cli.run_app(server)
