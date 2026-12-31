"""Ein Sprachmodell-Ersatz für Tests: antwortet immer gleich und merkt sich, womit es gefragt wurde."""

from __future__ import annotations

from typing import Any

from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions, llm


class _Strom(llm.LLMStream):
    async def _run(self) -> None:
        self._event_ch.send_nowait(
            llm.ChatChunk(
                id="attrappe",
                delta=llm.ChoiceDelta(role="assistant", content=self._llm.antwort),  # type: ignore[attr-defined]
            )
        )


class AttrappenLLM(llm.LLM):
    def __init__(self, antwort: str = "Okay.") -> None:
        super().__init__()
        self.antwort = antwort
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
        return _Strom(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)
