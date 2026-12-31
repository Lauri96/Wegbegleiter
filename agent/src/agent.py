"""Wegbegleiter: Voice-Agent auf Basis von LiveKit Agents.

Ablauf einer Sitzung
1. Der Browser verbindet sich mit einem frischen Raum, LiveKit startet diesen Agenten dazu.
2. Der Browser übergibt den Stand der Person (RPC "sitzung_vorbereiten"): Vorname,
   Notfallkontakt, Fazits früherer Gespräche, den zuletzt vorgenommenen Schritt, was ihr
   guttut, das heutige Anliegen. Nichts davon wird hier gespeichert.
3. Gespräch: Spracherkennung -> Sprachmodell -> Sprachausgabe, alles über EU-Endpunkte.
   Vor jedem Aufruf des Sprachmodells prüft krise.py den Satz der Person (feste Muster).
4. Beim Klick auf "Gespräch beenden" stellt der Agent den Abschluss zusammen (Fazit,
   nächster Schritt, Kraftquellen, Therapiethemen) und gibt ihn an den Browser zurück
   (RPC "gespraech_beenden"). Er bleibt nur im Browser.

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
    notizen: list[str] = field(default_factory=list)  # Fazits früherer Gespräche
    gespraeche: int = 0
    anliegen: str = "frei"  # siehe leitfaden.ANLIEGEN
    schritt: str = ""  # Schritt, den sich die Person zuletzt vorgenommen hat
    schritt_status: str = "offen"  # siehe leitfaden.SCHRITT_STATUS
    kraftquellen: list[str] = field(default_factory=list)
    befinden: int | None = None  # 1 (sehr schlecht) bis 5 (sehr gut), freiwillig


def bereinige(text: object, max_zeichen: int) -> str:
    """Eingaben aus dem Browser sind Daten: Steuerzeichen raus, Länge begrenzen."""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:max_zeichen]


def bereinige_liste(roh: object, max_eintraege: int, max_zeichen: int) -> list[str]:
    if not isinstance(roh, list):
        return []
    sauber = [bereinige(eintrag, max_zeichen) for eintrag in roh[-max_eintraege:]]
    return [eintrag for eintrag in sauber if eintrag]


def lese_sitzungsdaten(payload: str) -> Sitzungsdaten:
    try:
        roh = json.loads(payload or "{}")
    except json.JSONDecodeError:
        return Sitzungsdaten()
    if not isinstance(roh, dict):
        return Sitzungsdaten()

    anliegen = roh.get("anliegen")
    status = roh.get("schritt_status")
    befinden = roh.get("befinden")
    gespraeche = roh.get("gespraeche")
    notizen = bereinige_liste(roh.get("notizen"), leitfaden.MAX_NOTIZEN, leitfaden.MAX_ZEICHEN_NOTIZ)

    return Sitzungsdaten(
        vorname=bereinige(roh.get("vorname"), leitfaden.MAX_ZEICHEN_NAME),
        notfallkontakt=bereinige(roh.get("notfallkontakt"), leitfaden.MAX_ZEICHEN_KONTAKT),
        notizen=notizen,
        gespraeche=gespraeche if isinstance(gespraeche, int) and 0 <= gespraeche < 100000 else len(notizen),
        anliegen=anliegen if anliegen in leitfaden.ANLIEGEN else "frei",
        schritt=bereinige(roh.get("schritt"), leitfaden.MAX_ZEICHEN_SCHRITT),
        schritt_status=status if status in leitfaden.SCHRITT_STATUS else "offen",
        kraftquellen=bereinige_liste(
            roh.get("kraftquellen"), leitfaden.MAX_KRAFTQUELLEN, leitfaden.MAX_ZEICHEN_STICHWORT
        ),
        befinden=befinden if isinstance(befinden, int) and not isinstance(befinden, bool) and befinden in leitfaden.BEFINDEN else None,
    )


# --- Der Agent ----------------------------------------------------------------


class Wegbegleiter(Agent):
    def __init__(self, daten: Sitzungsdaten | None = None) -> None:
        self.daten = daten or Sitzungsdaten()
        self.krisenmodus = False
        self._minuten: int | None = None
        self._geprueft: set[str] = set()
        super().__init__(instructions=self._anweisungen())

    def _anweisungen(self) -> str:
        d = self.daten
        return leitfaden.baue_anweisungen(
            notizen=d.notizen,
            krisenmodus=self.krisenmodus,
            minuten=self._minuten,
            gespraeche=d.gespraeche,
            schritt=d.schritt,
            schritt_status=d.schritt_status,
            kraftquellen=d.kraftquellen,
            befinden=d.befinden,
            anliegen=d.anliegen,
        )

    async def _anweisungen_aktualisieren(self) -> None:
        await self.update_instructions(self._anweisungen())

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


def leerer_abschluss() -> dict[str, object]:
    return {"fazit": "", "schritt": "", "gutgetan": [], "therapie": []}


def lese_abschluss(text: str) -> dict[str, object]:
    """Liest die Antwort des Modells. Erwartet JSON, kommt aber auch mit reinem Text zurecht."""
    ergebnis = leerer_abschluss()
    text = (text or "").strip()
    if not text:
        return ergebnis

    roh: object = None
    anfang, ende = text.find("{"), text.rfind("}")
    if anfang != -1 and ende > anfang:
        try:
            roh = json.loads(text[anfang : ende + 1])
        except json.JSONDecodeError:
            roh = None

    if not isinstance(roh, dict):
        # Kein brauchbares JSON: den Text als Fazit nehmen, Rest bleibt leer.
        ergebnis["fazit"] = bereinige(text, leitfaden.MAX_ZEICHEN_NOTIZ)
        return ergebnis

    ergebnis["fazit"] = bereinige(roh.get("fazit"), leitfaden.MAX_ZEICHEN_NOTIZ)
    ergebnis["schritt"] = bereinige(roh.get("schritt"), leitfaden.MAX_ZEICHEN_SCHRITT)
    for feld in ("gutgetan", "therapie"):
        ergebnis[feld] = bereinige_liste(roh.get(feld), 10, leitfaden.MAX_ZEICHEN_STICHWORT)[
            : leitfaden.MAX_STICHWORTE_ABSCHLUSS
        ]
    return ergebnis


async def schreibe_abschluss(modell: llm.LLM, zeilen: list[str], *, krise: bool = False) -> dict[str, object]:
    """Lässt das Sprachmodell Fazit, nächsten Schritt, Kraftquellen und Therapiethemen zusammenstellen.

    Gibt einen leeren Abschluss zurück, wenn das Gespräch zu kurz war.
    """
    if sum(1 for z in zeilen if z.startswith("Person:")) < 2:
        return leerer_abschluss()

    kontext = llm.ChatContext.empty()
    kontext.add_message(role="system", content=leitfaden.ABSCHLUSS_PROMPT)
    kontext.add_message(role="user", content="Gespräch:\n" + "\n".join(zeilen))

    teile: list[str] = []
    async with modell.chat(chat_ctx=kontext) as strom:
        async for stueck in strom:
            if stueck.delta and stueck.delta.content:
                teile.append(stueck.delta.content)

    abschluss = lese_abschluss("".join(teile))
    if krise:
        # Nach einer Krise: kein Schritt, dafür der feste Hinweis. Nicht dem Modell überlassen.
        abschluss["schritt"] = ""
        fazit = str(abschluss["fazit"])
        if leitfaden.FAZIT_NACH_KRISE not in fazit:
            abschluss["fazit"] = (fazit + " " + leitfaden.FAZIT_NACH_KRISE).strip()
    return abschluss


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

    # 1) Stand der Person aus dem Browser entgegennehmen.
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

    # 3) Abschluss am Ende zusammenstellen und an den Browser zurückgeben.
    if lokal is not None:

        @lokal.register_rpc_method("gespraech_beenden")
        async def _gespraech_beenden(anfrage: rtc.RpcInvocationData) -> str:
            abschluss = leerer_abschluss()
            try:
                wunsch = json.loads(anfrage.payload or "{}")
                if isinstance(wunsch, dict) and wunsch.get("notiz_erstellen", True):
                    abschluss = await schreibe_abschluss(
                        sprachmodell, gespraechsverlauf(agent), krise=agent.krisenmodus
                    )
            except Exception:
                # Ohne Inhalt loggen: nur die Tatsache, dass es nicht geklappt hat.
                logger.warning("Abschluss konnte nicht erstellt werden")
            antwort = dict(abschluss)
            antwort["notiz"] = abschluss["fazit"]  # für ältere Versionen der Web-App
            antwort["krise"] = agent.krisenmodus
            return json.dumps(antwort, ensure_ascii=False)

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
            vorname=daten.vorname,
            erstes_mal=not daten.notizen,
            anliegen=daten.anliegen,
            schritt=daten.schritt,
            schritt_status=daten.schritt_status,
            befinden=daten.befinden,
        )
    )


if __name__ == "__main__":
    cli.run_app(server)
