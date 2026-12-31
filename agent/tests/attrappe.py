"""Ein Sprachmodell-Ersatz für Tests: antwortet wie vorgegeben und merkt sich, womit es gefragt wurde."""

from __future__ import annotations

import asyncio
from typing import Any

from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions, llm

WERKZEUG = {"werkzeug": "krisenprotokoll_starten"}  # als Antwort: Das Modell ruft das Werkzeug auf.


class _Strom(llm.LLMStream):
    def __init__(self, modell: AttrappenLLM, antwort: Any, **kwargs: Any) -> None:
        super().__init__(modell, **kwargs)
        self._antwort = antwort
        self._modell = modell

    async def _run(self) -> None:
        if self._modell.verzoegerung:
            await asyncio.sleep(self._modell.verzoegerung)
        if self._modell.fehler is True:
            raise RuntimeError("Attrappe: Fehler")
        if self._modell.fehler:  # Zahl: nur die ersten n Aufrufe scheitern
            self._modell.fehler -= 1
            raise RuntimeError("Attrappe: Fehler")
        if isinstance(self._antwort, dict):
            delta = llm.ChoiceDelta(
                role="assistant",
                tool_calls=[llm.FunctionToolCall(name=self._antwort["werkzeug"], arguments="{}", call_id="aufruf-1")],
            )
        else:
            delta = llm.ChoiceDelta(role="assistant", content=self._antwort)
        self._event_ch.send_nowait(llm.ChatChunk(id="attrappe", delta=delta))


class AttrappenLLM(llm.LLM):
    """`antworten` werden der Reihe nach gegeben, danach immer `antwort`."""

    def __init__(
        self,
        antwort: str = "Okay.",
        *,
        antworten: list[Any] | None = None,
        verzoegerung: float = 0.0,
        fehler: bool | int = False,
    ) -> None:
        super().__init__()
        self.antwort = antwort
        self.antworten = list(antworten or [])
        self.verzoegerung = verzoegerung
        self.fehler = fehler
        self.aufrufe: list[llm.ChatContext] = []

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[Any] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        **_: Any,
    ) -> llm.LLMStream:
        self.aufrufe.append(chat_ctx.copy())
        antwort = self.antworten.pop(0) if self.antworten else self.antwort
        return _Strom(self, antwort, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)
