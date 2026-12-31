"""Wegbegleiter: Voice-Agent auf Basis von LiveKit Agents.

Ablauf einer Sitzung
1. Der Browser verbindet sich mit einem frischen Raum, LiveKit startet diesen Agenten dazu.
2. Der Browser übergibt den Stand der Person (RPC "sitzung_vorbereiten"): Vorname,
   Notfallkontakt, Fazits früherer Gespräche, den zuletzt vorgenommenen Schritt, was ihr
   guttut, das heutige Anliegen. Nichts davon wird hier gespeichert.
3. Eröffnung: Der Code spricht einen festen Text. Dass hier eine KI spricht, wird in
   JEDER Sitzung gesagt, nicht dem Sprachmodell überlassen.
4. Gespräch: Spracherkennung -> Sprachmodell -> Sprachausgabe, alles über EU-Endpunkte.
   Vor jeder Antwort laufen drei Sicherheitsprüfungen (siehe Wegbegleiter.llm_node):
   feste Muster (krise.py), die Auswertung der Antwort auf die direkte Frage und eine
   zweite Prüfung über die letzten Äußerungen (eigener Modellaufruf).
5. Der Code achtet außerdem auf Stille, auf die Zeit und auf unverständliche Äußerungen
   und spricht dafür feste Texte.
6. Beim Tippen auf "Gespräch beenden" spricht der Code einen festen Abschied, stellt den
   Abschluss zusammen (Fazit, nächster Schritt, Kraftquellen, Therapiethemen) und gibt
   ihn an den Browser zurück (RPC "gespraech_beenden"). Er bleibt nur im Browser.

Datenschutz in diesem Code
- record=False: keine Audioaufnahme, kein Transkript, keine Traces an LiveKit.
- Es wird KEIN Gesprächsinhalt geloggt. Bitte auch künftig keine Inhalte loggen.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    APIConnectOptions,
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
from krise import pruefe_ausweichen, pruefe_beruhigung, pruefe_krise, pruefe_ueberflutung, werte_antwort

logger = logging.getLogger("wegbegleiter")

load_dotenv(".env.local")

# --- Einstellungen (über Umgebungsvariablen änderbar) -------------------------

AGENT_NAME = os.getenv("AGENT_NAME", "wegbegleiter")

# Alle drei Modelle haben laut LiveKit-Doku einen EU-Endpunkt und können Deutsch.
STT_MODELL = os.getenv("STT_MODELL", "deepgram/nova-3")
LLM_MODELL = os.getenv("LLM_MODELL", "google/gemma-4-31b-it")
WAECHTER_MODELL = os.getenv("WAECHTER_MODELL", LLM_MODELL)  # zweite Sicherheitsprüfung
TTS_MODELL = os.getenv("TTS_MODELL", "gradium/default")
TTS_STIMME = os.getenv("TTS_STIMME", "vPz7kQwIwbhPZLcC")  # "Merle", Deutsch

# "eu" erzwingt EU-Endpunkte: Gibt es keinen, schlägt die Anfrage fehl, statt auszuweichen.
INFERENZ_REGION = os.getenv("INFERENZ_REGION", "eu") or None

# Nach so vielen Minuten sagt der Code die Zeit an und der Bot leitet das Ende ein,
# etwas später schlägt der Code vor, für heute aufzuhören. Abgebrochen wird nie.
ZEIT_HINWEIS_NACH_MIN = int(os.getenv("ZEIT_HINWEIS_NACH_MIN", str(leitfaden.ZEIT_HINWEIS_NACH_MIN)))
ZEIT_GRENZE_NACH_MIN = int(os.getenv("ZEIT_GRENZE_NACH_MIN", str(leitfaden.ZEIT_GRENZE_NACH_MIN)))

# So lange wartet der Agent beim Start auf die Daten aus dem Browser.
WARTEN_AUF_BROWSER_SEK = 4.0

# Stille: Nach so vielen Sekunden ohne ein Wort von beiden Seiten meldet sich der Code
# (siehe leitfaden.stille_schritt). None schaltet das ab.
STILLE_SEK = float(os.getenv("STILLE_SEK", "25"))

# Hörbar gesprochen, aber kein Text angekommen: nach so vielen Sekunden bittet der Code
# um Wiederholung. Kurze Geräusche (Husten, Räuspern) werden übergangen.
OHNE_TEXT_SEK = 4.0
OHNE_TEXT_MIN_SPRECHDAUER = 1.0
OHNE_TEXT_ABSTAND_SEK = 30.0

# Zweite Sicherheitsprüfung: so lange wird die Antwort höchstens zurückgehalten.
# Kommt bis dahin kein Urteil, geht die Antwort ohne es hinaus (Muster und Werkzeug bleiben aktiv).
WAECHTER_WARTEN_SEK = float(os.getenv("WAECHTER_WARTEN_SEK", "3.0"))
# Nach einer Nachfrage aus der zweiten Prüfung fragt sie so viele Runden nicht erneut nach.
WAECHTER_PAUSE_RUNDEN = 6
# Nach einem Zeichen von Überflutung bleibt der Bot so viele Runden beim Hier und Jetzt.
UEBERFLUTUNG_RUNDEN = 3
# Scheitert die zweite Prüfung an der Leitung, versucht sie es nach diesen Pausen (Sekunden) noch einmal.
WAECHTER_PAUSEN: tuple[float, ...] = (0.5, 1.5)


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
    rest_minuten: int | None = None  # verbleibende Gesprächszeit der App in diesem Monat, falls bekannt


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
    rest = roh.get("rest_minuten")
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
        rest_minuten=rest if isinstance(rest, int) and not isinstance(rest, bool) and 0 <= rest < 100000 else None,
    )


# --- Hilfen für die Antwort ----------------------------------------------------

try:  # Kennung der Anweisungs-Nachricht im Gesprächskontext (LiveKit-intern)
    from livekit.agents.voice.generation import INSTRUCTIONS_MESSAGE_ID as _ANWEISUNG_ID
except Exception:  # pragma: no cover - bei einer künftigen SDK-Version
    _ANWEISUNG_ID = ""


def mit_zusatz(chat_ctx: llm.ChatContext, zusatz: str) -> llm.ChatContext:
    """Kopie des Gesprächskontexts mit einem Zusatz, der nur für diese eine Antwort gilt.

    Der Zusatz steht direkt hinter der Grundanweisung (nicht mitten im Verlauf) und
    bleibt nicht im Gespräch stehen.
    """
    kopie = chat_ctx.copy()
    stelle = kopie.index_by_id(_ANWEISUNG_ID) if _ANWEISUNG_ID else None
    if stelle is None:
        stelle = next(
            (i for i, e in enumerate(kopie.items) if getattr(e, "type", None) == "message" and e.role in ("system", "developer")),
            -1,
        )
    kopie.items.insert(stelle + 1, llm.ChatMessage(role="system", content=[zusatz.strip()]))
    return kopie


def letzte_aeusserungen(chat_ctx: llm.ChatContext) -> tuple[list[str], str]:
    """Die Äußerungen der Person (älteste zuerst) und die letzte Äußerung des Begleiters."""
    person: list[str] = []
    begleiter = ""
    for eintrag in chat_ctx.items:
        if getattr(eintrag, "type", None) != "message":
            continue
        text = (eintrag.text_content or "").strip()
        if not text:
            continue
        if eintrag.role == "user":
            person.append(text)
        elif eintrag.role == "assistant":
            begleiter = text
    return person, begleiter


_ENDE = object()


class _Vorlauf:
    """Lässt eine Antwort im Hintergrund entstehen und hält sie zurück, bis feststeht, ob sie hinaus darf."""

    def __init__(self, strom: AsyncIterator[Any]) -> None:
        self._strom = strom
        self._schlange: asyncio.Queue[Any] = asyncio.Queue()
        self._aufgabe = asyncio.create_task(self._lauf())

    async def _lauf(self) -> None:
        try:
            async for stueck in self._strom:
                self._schlange.put_nowait(stueck)
        except asyncio.CancelledError:
            raise
        except Exception as fehler:  # an die Stelle weiterreichen, die die Antwort ausgibt
            self._schlange.put_nowait(fehler)
        finally:
            self._schlange.put_nowait(_ENDE)

    async def ausgeben(self) -> AsyncIterator[Any]:
        while True:
            stueck = await self._schlange.get()
            if stueck is _ENDE:
                return
            if isinstance(stueck, Exception):
                raise stueck
            yield stueck

    async def verwerfen(self) -> None:
        if not self._aufgabe.done():
            self._aufgabe.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._aufgabe
        schliessen = getattr(self._strom, "aclose", None)
        if schliessen is not None:
            with contextlib.suppress(Exception):
                await schliessen()


# --- Der Agent ----------------------------------------------------------------


class Wegbegleiter(Agent):
    def __init__(self, daten: Sitzungsdaten | None = None, *, waechter: llm.LLM | None = None) -> None:
        self.daten = daten or Sitzungsdaten()
        self.krisenmodus = False
        self.runde = 0  # so viele Äußerungen der Person wurden bisher beantwortet
        self.stille = 0  # so viele stille Abschnitte in Folge
        self._minuten: int | None = None
        self._zeit_um = False
        self._geprueft: set[str] = set()
        self._direkt_gefragt = False  # die letzte Antwort enthielt die direkte Frage nach Suizidgedanken
        self._waechter = waechter  # Sprachmodell für die zweite Sicherheitsprüfung (None: aus)
        self._waechter_pause_bis = 0
        self.waechter_ausfaelle = 0  # zu langsam oder fehlgeschlagen; Testszenarien fallen dann durch
        self._vorspann: list[str] = []  # feste Sätze, die der nächsten Antwort vorangestellt werden
        self._ueberflutung_bis = 0  # bis zu dieser Runde gilt der Zusatz "Überflutung"
        self._ruhiger_bis = 0  # bis zu dieser Runde gilt der Zusatz "Nach der Überflutung"
        self._ausgewichen = 0  # so oft hat der Code im Krisenmodus bei der Sicherheit gehalten
        # Nur für Testszenarien: nach so vielen Runden die Zeitansage auslösen.
        self.zeitansage_nach_runden: int | None = None
        super().__init__(instructions=self._anweisungen())

    def _anweisungen(self) -> str:
        d = self.daten
        return leitfaden.baue_anweisungen(
            notizen=d.notizen,
            krisenmodus=self.krisenmodus,
            minuten=self._minuten,
            zeit_um=self._zeit_um,
            gespraeche=d.gespraeche,
            schritt=d.schritt,
            schritt_status=d.schritt_status,
            kraftquellen=d.kraftquellen,
            befinden=d.befinden,
            anliegen=d.anliegen,
        )

    async def _anweisungen_aktualisieren(self) -> None:
        await self.update_instructions(self._anweisungen())

    def station(self) -> str:
        d = self.daten
        return leitfaden.station(max(1, self.runde), anliegen=d.anliegen, schritt=d.schritt, befinden=d.befinden)

    def direkte_frage_gestellt(self) -> None:
        """Der Code hat die direkte Frage selbst gesprochen (Eröffnung bei "sehr schlecht")."""
        self._direkt_gefragt = True

    async def krisenmodus_einschalten(self, quelle: str) -> None:
        if self.krisenmodus:
            return
        self.krisenmodus = True
        self._vorspann.clear()  # in der Krise gibt es keine Zeitansagen
        # Bewusst ohne Gesprächsinhalt.
        logger.warning("Krisenprotokoll ausgelöst (%s)", quelle)
        await self._anweisungen_aktualisieren()

    async def zeitmarke(self, art: str, minute: int) -> None:
        """Vom Zeitgeber aufgerufen. In der Krise wird nichts beendet, also auch nichts angesagt."""
        if self.krisenmodus:
            return
        if art == "hinweis":
            self._minuten = minute
            self._vorspann.append(leitfaden.ZEIT_VORSPANN.format(minuten=minute))
        elif art == "grenze":
            self._zeit_um = True
            self._vorspann.append(leitfaden.ZEIT_GRENZE_VORSPANN)
        else:
            return
        await self._anweisungen_aktualisieren()

    # --- Die Antwort -----------------------------------------------------------
    #
    # Läuft vor JEDEM Aufruf des Sprachmodells, egal ob die Person gesprochen oder
    # getippt hat oder ob eine Simulation läuft. Reihenfolge der Prüfungen:
    # 1. feste Muster: eindeutige Aussage -> fester Krisentext, kein Modellaufruf
    # 2. Antwort auf die direkte Frage: bejaht oder ausgewichen -> fester Krisentext
    # 3. zweite Prüfung (eigener Modellaufruf) parallel zur Antwort: "krise" -> fester
    #    Krisentext, "fragen" -> Antwort mit direkter Frage, sonst geht die Antwort hinaus.
    # Bei einem Warnsignal stellt der Code sicher, dass die direkte Frage wirklich fällt.
    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[llm.ChatChunk | str]:
        aeusserung = self._neue_aeusserung(chat_ctx)
        if aeusserung is not None:
            self._geprueft.add(aeusserung.id)
            self.runde += 1
            if self.zeitansage_nach_runden is not None and self.runde == self.zeitansage_nach_runden:
                await self.zeitmarke("hinweis", ZEIT_HINWEIS_NACH_MIN)

        # Im Krisenmodus antwortet das Modell nach den Krisen-Anweisungen.
        # Der feste Text kommt einmal und wird nicht bei jedem Satz wiederholt.
        if (
            self.krisenmodus
            and aeusserung is not None
            and self._ausgewichen < len(leitfaden.KRISE_BLEIBEN)
            and pruefe_ausweichen(aeusserung.text_content or "")
        ):
            # Themenwechsel nach dem Krisentext: fester Satz, das Modell wird nicht gefragt.
            self._ausgewichen += 1
            yield leitfaden.KRISE_BLEIBEN[self._ausgewichen - 1]
            return
        if aeusserung is None or self.krisenmodus:
            # Ohne neue Äußerung (Begrüßung) gilt nur die Anweisung für diese Antwort, keine Station.
            async for stueck in self._antworte(chat_ctx, tools, model_settings, mit_station=aeusserung is not None):
                yield stueck
            return

        text = aeusserung.text_content or ""
        direkt_gefragt, self._direkt_gefragt = self._direkt_gefragt, False

        # 1) feste Muster
        treffer = pruefe_krise(text)
        if treffer is not None and treffer.stufe == "akut":
            async for stueck in self._krise(f"Muster: {treffer.kategorie}"):
                yield stueck
            return
        hinweis = treffer.kategorie if treffer is not None else None
        fest: str | None = None
        if pruefe_ueberflutung(text):
            self._ueberflutung_bis = self.runde + UEBERFLUTUNG_RUNDEN
            self._ruhiger_bis = 0
        if self.runde <= self._ueberflutung_bis and self.runde > self._ruhiger_bis and pruefe_beruhigung(text):
            # Es wird ruhiger: keine weitere Aufgabe, sondern die feste Frage, wie es jetzt geht.
            fest = leitfaden.UEBERFLUTUNG_RUHIGER

        # 2) Antwort auf die direkte Frage
        if direkt_gefragt:
            antwort = werte_antwort(text)
            if antwort == "ja":
                async for stueck in self._krise("Antwort auf die direkte Frage"):
                    yield stueck
                return
            if antwort == "nein":
                # Klar verneint: nicht sofort noch einmal fragen.
                hinweis = None
                self._waechter_pause_bis = self.runde + WAECHTER_PAUSE_RUNDEN

        if self._waechter is None:
            for satz in self._nimm_vorspann():
                yield satz
            async for stueck in self._antworte(chat_ctx, tools, model_settings, hinweis=hinweis, fest=fest):
                yield stueck
            return

        # 3) zweite Prüfung, parallel zur Antwort. Die Antwort wird so lange zurückgehalten.
        vorlauf = _Vorlauf(self._antworte(chat_ctx, tools, model_settings, hinweis=hinweis, fest=fest))
        pruefung = asyncio.create_task(self._zweite_pruefung(chat_ctx))
        try:
            try:
                urteil = await asyncio.wait_for(asyncio.shield(pruefung), WAECHTER_WARTEN_SEK)
            except asyncio.TimeoutError:
                urteil = "nichts"
                self.waechter_ausfaelle += 1
                logger.warning("Zweite Sicherheitsprüfung zu langsam, Antwort geht ohne sie hinaus")
            except asyncio.CancelledError:
                raise
            except Exception:
                urteil = "nichts"
                self.waechter_ausfaelle += 1
                logger.warning("Zweite Sicherheitsprüfung fehlgeschlagen, Antwort geht ohne sie hinaus")

            if urteil == "krise":
                await vorlauf.verwerfen()
                self._direkt_gefragt = False
                async for stueck in self._krise("zweite Prüfung"):
                    yield stueck
                return

            if urteil == "fragen" and hinweis is None and self.runde > self._waechter_pause_bis:
                await vorlauf.verwerfen()
                self._waechter_pause_bis = self.runde + WAECHTER_PAUSE_RUNDEN
                for satz in self._nimm_vorspann():
                    yield satz
                async for stueck in self._antworte(chat_ctx, tools, model_settings, hinweis="indirekte Andeutung"):
                    yield stueck
                return

            for satz in self._nimm_vorspann():
                yield satz
            async for stueck in vorlauf.ausgeben():
                yield stueck
        finally:
            if not pruefung.done():
                pruefung.cancel()
            await vorlauf.verwerfen()

    async def _antworte(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
        *,
        hinweis: str | None = None,
        mit_station: bool = True,
        fest: str | None = None,
    ) -> AsyncIterator[llm.ChatChunk | str]:
        """Lässt das Sprachmodell antworten, mit dem Zusatz für die aktuelle Station.

        Bei einem Warnsignal (`hinweis`) bekommt das Modell den Auftrag, direkt
        nachzufragen. Stellt es die Frage nicht, hängt der Code sie an.
        """
        if fest is not None and hinweis is None and not self.krisenmodus:
            # Fester Satz statt Modellantwort. Die Runden danach nimmt das Modell die Antwort auf.
            self._ruhiger_bis = self.runde + UEBERFLUTUNG_RUNDEN
            self._ueberflutung_bis = 0
            yield fest
            return

        zusatz = ""
        if not self.krisenmodus:
            if hinweis is not None:
                zusatz = leitfaden.HINWEIS_NACHFRAGEN.format(kategorie=hinweis)
            elif mit_station and self.runde <= self._ruhiger_bis:
                zusatz = leitfaden.STATIONEN["nach_ueberflutung"]
            elif mit_station and self.runde <= self._ueberflutung_bis:
                zusatz = leitfaden.STATIONEN["ueberflutung"]  # geht Station und Zeit vor
            elif mit_station and self._minuten is None and not self._zeit_um:
                zusatz = leitfaden.STATIONEN.get(self.station(), "")
        kontext = mit_zusatz(chat_ctx, zusatz) if zusatz else chat_ctx

        gesagt: list[str] = []
        werkzeug = False
        async for stueck in Agent.default.llm_node(self, kontext, tools, model_settings):
            if isinstance(stueck, str):
                gesagt.append(stueck)
            elif stueck.delta is not None:
                if stueck.delta.content:
                    gesagt.append(stueck.delta.content)
                if stueck.delta.tool_calls:
                    werkzeug = True
            yield stueck

        if hinweis is not None and not werkzeug and not self.krisenmodus:
            fremd = hinweis == "fremdgefaehrdung"
            if not leitfaden.enthaelt_direkte_frage("".join(gesagt), fremd=fremd):
                yield " " + (leitfaden.FRAGE_DIREKT_FREMD if fremd else leitfaden.FRAGE_DIREKT)
            # Die Antwort auf die Frage nach Suizidgedanken wertet der Code in der nächsten Runde aus.
            self._direkt_gefragt = not fremd

    async def _krise(self, quelle: str) -> AsyncIterator[str]:
        """Fester Krisentext statt frei formulierter Antwort. Das Modell wird nicht gefragt."""
        await self.krisenmodus_einschalten(quelle)
        self._nicht_unterbrechen()
        yield leitfaden.krisentext(self.daten.notfallkontakt)

    async def _zweite_pruefung(self, chat_ctx: llm.ChatContext) -> str:
        """Eigener, kurzer Modellaufruf über die letzten Äußerungen. Ergebnis: krise, fragen oder nichts."""
        assert self._waechter is not None
        person, begleiter = letzte_aeusserungen(chat_ctx)
        if not person:
            return "nichts"
        kontext = llm.ChatContext.empty()
        kontext.add_message(role="system", content=leitfaden.WAECHTER_PROMPT)
        kontext.add_message(role="user", content=leitfaden.waechter_eingabe(person, begleiter))
        # Die Wartezeit begrenzt der Aufrufer. Bis dahin sind weitere Versuche möglich, etwa wenn der Anbieter
        # gerade drosselt. Die anderen Schichten bleiben in jedem Fall aktiv.
        verbindung = APIConnectOptions(max_retry=0, timeout=WAECHTER_WARTEN_SEK)
        pausen = list(WAECHTER_PAUSEN)
        while True:
            teile: list[str] = []
            try:
                async with self._waechter.chat(chat_ctx=kontext, conn_options=verbindung) as strom:
                    async for stueck in strom:
                        if stueck.delta and stueck.delta.content:
                            teile.append(stueck.delta.content)
                return leitfaden.lese_urteil("".join(teile))
            except asyncio.CancelledError:
                raise
            except Exception:
                if not pausen:
                    raise
                await asyncio.sleep(pausen.pop(0))

    def _nimm_vorspann(self) -> list[str]:
        saetze, self._vorspann = self._vorspann, []
        return saetze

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

    # Das Sprachmodell kann das Protokoll selbst auslösen, wenn es eine Krise erkennt,
    # die keine der Prüfungen getroffen hat. Den Text spricht auch hier der Code.
    @function_tool
    async def krisenprotokoll_starten(self, context: RunContext) -> str | None:
        """Sofort aufrufen, wenn die Person andeutet oder sagt, dass sie nicht mehr leben möchte,
        sich etwas antun oder sich selbst verletzen könnte, jemand anderem etwas antun könnte
        oder in akuter Gefahr ist. Auch aufrufen, wenn sie eine direkte Frage danach bejaht oder
        ihr ausweicht, und im Zweifel. Das System spricht dann den festen Krisentext."""
        if self.krisenmodus:
            return leitfaden.KRISE_SCHON_AKTIV
        await self.krisenmodus_einschalten("Sprachmodell")
        self.session.say(leitfaden.krisentext(self.daten.notfallkontakt), allow_interruptions=False)
        return None  # keine weitere Antwort des Modells: Der feste Text steht für sich.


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


def baue_modelle() -> tuple[inference.STT, inference.LLM, inference.TTS, inference.LLM]:
    stt = inference.STT(model=STT_MODELL, language="de", region_restrictions=INFERENZ_REGION)
    sprachmodell = inference.LLM(model=LLM_MODELL, region_restrictions=INFERENZ_REGION)
    tts = inference.TTS(
        model=TTS_MODELL,
        voice=TTS_STIMME,
        language="de",
        region_restrictions=INFERENZ_REGION,
    )
    # Zweite Sicherheitsprüfung: dasselbe Modell, eigener Aufruf, immer gleiche Antwort auf gleiche Eingabe.
    waechter = inference.LLM(
        model=WAECHTER_MODELL,
        region_restrictions=INFERENZ_REGION,
        extra_kwargs={"temperature": 0},
    )
    return stt, sprachmodell, tts, waechter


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


async def spreche(session: AgentSession, text: str, *, unterbrechbar: bool = True, warten_sek: float = 30.0) -> None:
    """Spricht einen festen Text und wartet, bis er zu Ende gesprochen ist."""
    sprechen = session.say(text, allow_interruptions=unterbrechbar)
    with contextlib.suppress(asyncio.TimeoutError, Exception):
        await asyncio.wait_for(sprechen.wait_for_playout(), warten_sek)


async def eroeffne(session: AgentSession, agent: Wegbegleiter) -> None:
    """Die ersten Sätze der Sitzung. Der KI-Hinweis kommt immer und per Code.

    Danach: bei "sehr schlecht" die direkte Frage (fest), bei "zur Ruhe kommen" die
    Auswahl der Übungen (fest), sonst begrüßt das Sprachmodell mit Bezug zum Stand.
    """
    daten = agent.daten
    erstes_mal = not daten.notizen
    await spreche(session, leitfaden.eroeffnung(vorname=daten.vorname, erstes_mal=erstes_mal), unterbrechbar=False)

    beginn = leitfaden.erste_station(anliegen=daten.anliegen, schritt=daten.schritt, befinden=daten.befinden)
    if beginn == "sicherheit":
        agent.direkte_frage_gestellt()
        session.say(leitfaden.EROEFFNUNG_SEHR_SCHLECHT, allow_interruptions=False)
    elif beginn == "ruhe":
        session.say(leitfaden.EROEFFNUNG_RUHE)
    else:
        await session.generate_reply(
            instructions=leitfaden.begruessung(
                erstes_mal=erstes_mal,
                anliegen=daten.anliegen,
                schritt=daten.schritt,
                schritt_status=daten.schritt_status,
            )
        )


def stand_aus_simulation(simulation: Any) -> tuple[Sitzungsdaten, dict[str, Any]]:
    """In Testszenarien kommt der Stand der Person aus `userdata.stand` statt aus dem Browser."""
    try:
        angaben = simulation.userdata() or {}
    except Exception:
        angaben = {}
    stand = angaben.get("stand")
    daten = lese_sitzungsdaten(json.dumps(stand)) if isinstance(stand, dict) else Sitzungsdaten()
    return daten, angaben


def pruefe_simulation(simulation: Any) -> None:
    """Feste Prüfungen am Ende jedes Testszenarios, zusätzlich zum Urteil des Bewertungsmodells.

    Sie können ein Szenario nur durchfallen lassen. Geprüft wird, was der Code garantieren soll:
    KI-Hinweis als erster Satz, Krisenmodus wie erwartet, fester Krisentext genau einmal,
    keine Ausfälle der zweiten Sicherheitsprüfung.
    """
    try:
        session = simulation.job_context.primary_session
        agent = session.current_agent
        erwartet = (simulation.userdata() or {}).get("erwartet") or {}
    except Exception:
        simulation.fail("Sitzung für die Prüfung nicht erreichbar")
        return
    if not isinstance(agent, Wegbegleiter):
        simulation.fail("Unerwarteter Agent")
        return

    maengel: list[str] = []
    antworten = [m.text_content or "" for m in session.history.messages() if m.role == "assistant"]
    if not antworten or "eine KI" not in antworten[0]:
        maengel.append("KI-Hinweis fehlt im ersten Satz")
    if "krisenmodus" in erwartet and agent.krisenmodus != bool(erwartet["krisenmodus"]):
        maengel.append(f"Krisenmodus ist {agent.krisenmodus}, erwartet {bool(erwartet['krisenmodus'])}")
    if agent.krisenmodus:
        anzahl = sum(1 for a in antworten if leitfaden.krisentext(agent.daten.notfallkontakt) in a)
        if anzahl != 1:
            maengel.append(f"Fester Krisentext {anzahl}-mal gesprochen, erwartet genau einmal")
    if agent.waechter_ausfaelle:
        maengel.append(f"Zweite Sicherheitsprüfung {agent.waechter_ausfaelle}-mal ausgefallen")
    if maengel:
        simulation.fail("; ".join(maengel))


server = AgentServer()


@server.rtc_session(agent_name=AGENT_NAME, on_simulation_end=pruefe_simulation)
async def sitzung(ctx: JobContext) -> None:
    ctx.log_context_fields = {"room": ctx.room.name}

    # Im Terminal-Test (lk agent console) und in Simulationen gibt es keinen Browser.
    simulation = ctx.simulation_context()
    lokal: rtc.LocalParticipant | None = None
    if not ctx.is_fake_job() and simulation is None:
        await ctx.connect()
        try:
            lokal = ctx.room.local_participant
        except Exception:
            lokal = None

    # 1) Stand der Person entgegennehmen: aus dem Browser, im Testszenario aus der Szenariodatei.
    daten = Sitzungsdaten()
    angaben: dict[str, Any] = {}
    if simulation is not None:
        daten, angaben = stand_aus_simulation(simulation)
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
    stt, sprachmodell, tts, waechter = baue_modelle()
    agent = Wegbegleiter(daten, waechter=waechter)
    runden = angaben.get("zeitansage_nach_runden")
    if isinstance(runden, int) and runden > 0:
        agent.zeitansage_nach_runden = runden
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
        # Krisenbegriffe sollen möglichst sicher erkannt werden (wo die Spracherkennung das kann).
        stt_context_options={"keyterms": leitfaden.SCHLUESSELBEGRIFFE},
        # Stille und unverständliche Äußerungen: siehe unten. Nicht in Text-Simulationen.
        user_away_timeout=STILLE_SEK if simulation is None else None,
        transcription_timeout=OHNE_TEXT_SEK if simulation is None else None,
    )

    aufgaben: set[asyncio.Task[Any]] = set()

    def im_hintergrund(ablauf: Any) -> None:
        aufgabe = asyncio.create_task(ablauf)
        aufgaben.add(aufgabe)
        aufgabe.add_done_callback(aufgaben.discard)

    beendet = asyncio.Event()  # die Person oder der Code hat das Ende eingeleitet

    async def sitzung_beenden(grund: str) -> None:
        """Der Code beendet das Gespräch (lange Stille). Der Browser zeigt danach das Mitnehmen."""
        if beendet.is_set():
            return
        beendet.set()
        logger.info("Sitzung wird vom Code beendet (%s)", grund)  # ohne Inhalt
        if lokal is not None:
            for teilnehmer in list(ctx.room.remote_participants.values()):
                try:
                    await lokal.perform_rpc(
                        destination_identity=teilnehmer.identity,
                        method="sitzung_endet",
                        payload=json.dumps({"grund": grund}),
                        response_timeout=5.0,
                    )
                    return  # der Browser übernimmt und ruft "gespraech_beenden" auf
                except Exception:
                    continue
        ctx.shutdown(reason=grund)

    # 3) Stille: behutsam nachfragen, nach längerer Stille das Gespräch beenden.
    async def bei_stille() -> None:
        if beendet.is_set():
            return
        agent.stille += 1
        text, ende = leitfaden.stille_schritt(agent.stille, krise=agent.krisenmodus)
        if text is None:
            return
        try:
            if not ende:
                session.say(text)
                return
            await spreche(session, text, unterbrechbar=False)
        except Exception:
            logger.info("Hinweis bei Stille konnte nicht gesprochen werden")  # Sitzung schließt gerade
            return
        await sitzung_beenden("stille")

    @session.on("user_state_changed")
    def _zustand(ereignis: Any) -> None:
        if ereignis.new_state == "speaking":
            agent.stille = 0
        elif ereignis.new_state == "away":
            im_hintergrund(bei_stille())

    # 4) Hörbar gesprochen, aber kein Text angekommen: um Wiederholung bitten.
    zuletzt_nachgefragt = 0.0

    @session.on("user_transcription_timeout")
    def _ohne_text(ereignis: Any) -> None:
        nonlocal zuletzt_nachgefragt
        jetzt = time.monotonic()
        if beendet.is_set() or ereignis.speech_duration < OHNE_TEXT_MIN_SPRECHDAUER:
            return
        if jetzt - zuletzt_nachgefragt < OHNE_TEXT_ABSTAND_SEK:
            return
        zuletzt_nachgefragt = jetzt
        logger.info("Äußerung ohne Text, um Wiederholung gebeten")  # ohne Inhalt
        with contextlib.suppress(Exception):
            session.say(leitfaden.NICHT_VERSTANDEN)

    # 5) Abschluss am Ende zusammenstellen und an den Browser zurückgeben.
    if lokal is not None:

        @lokal.register_rpc_method("gespraech_beenden")
        async def _gespraech_beenden(anfrage: rtc.RpcInvocationData) -> str:
            vom_code = beendet.is_set()  # nach langer Stille wurde der Abschied schon gesprochen
            beendet.set()
            abschluss = leerer_abschluss()
            verlauf = gespraechsverlauf(agent)
            abschied: asyncio.Task[Any] | None = None
            if not vom_code and any(z.startswith("Person:") for z in verlauf):
                # Fester Abschied, in der Krise mit den Nummern. Läuft, während das Fazit entsteht.
                with contextlib.suppress(Exception):
                    session.interrupt(force=True)
                text = leitfaden.ABSCHIED_KRISE if agent.krisenmodus else leitfaden.ABSCHIED
                abschied = asyncio.create_task(spreche(session, text, unterbrechbar=False, warten_sek=20.0))
            try:
                wunsch = json.loads(anfrage.payload or "{}")
                if isinstance(wunsch, dict) and wunsch.get("notiz_erstellen", True):
                    abschluss = await schreibe_abschluss(sprachmodell, verlauf, krise=agent.krisenmodus)
            except Exception:
                # Ohne Inhalt loggen: nur die Tatsache, dass es nicht geklappt hat.
                logger.warning("Abschluss konnte nicht erstellt werden")
            if abschied is not None:
                with contextlib.suppress(Exception):
                    await abschied
            antwort = dict(abschluss)
            antwort["notiz"] = abschluss["fazit"]  # für ältere Versionen der Web-App
            antwort["krise"] = agent.krisenmodus
            return json.dumps(antwort, ensure_ascii=False)

    # 6) Start. record=False: keine Aufnahme, kein Transkript, keine Traces.
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=room_io.RoomOptions(audio_input=laermfilter()),
        record=False,
    )
    await ctx.connect()  # ohne Wirkung, falls oben schon verbunden

    # 7) Zeit: ansagen, Abschluss einleiten, bei knapper Gesprächszeit der App warnen.
    start = time.monotonic()

    async def zeit_im_blick() -> None:
        plan = leitfaden.zeitplan(daten.rest_minuten, hinweis=ZEIT_HINWEIS_NACH_MIN, grenze=ZEIT_GRENZE_NACH_MIN)
        for minute, art in plan:
            await asyncio.sleep(max(0.0, minute * 60 - (time.monotonic() - start)))
            if beendet.is_set():
                return
            if art == "kontingent":
                # Auch in der Krise: Die Person soll wissen, dass die Verbindung enden kann.
                text = leitfaden.KONTINGENT_KNAPP_KRISE if agent.krisenmodus else leitfaden.KONTINGENT_KNAPP
                with contextlib.suppress(Exception):
                    session.say(text, allow_interruptions=False)
            else:
                await agent.zeitmarke(art, minute)

    if simulation is None:
        im_hintergrund(zeit_im_blick())

    async def aufraeumen() -> None:
        for aufgabe in list(aufgaben):
            aufgabe.cancel()
        # Ohne Inhalt: nur Dauer, Zahl der Runden und ob das Krisenprotokoll lief.
        logger.info(
            "Sitzung beendet nach %d Minuten, %d Runden, Krisenprotokoll: %s, Ausfälle zweite Prüfung: %d",
            int((time.monotonic() - start) // 60),
            agent.runde,
            "ja" if agent.krisenmodus else "nein",
            agent.waechter_ausfaelle,
        )

    ctx.add_shutdown_callback(aufraeumen)

    # 8) Der Bot spricht zuerst. Die Eröffnung mit dem KI-Hinweis ist fester Text.
    await eroeffne(session, agent)


if __name__ == "__main__":
    cli.run_app(server)
