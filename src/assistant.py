"""Compatibility exports; keep legacy ask() rendering outside application services."""

from src.clients.gemini import GeminiAPI
from src.core.config import AISettings
from src.entrypoints.cli_output import print_answer
from src.services.assistant import answer_question, configure_assistant
from src.storage.state import SyncState

__all__ = ["answer_question", "configure_assistant", "ask"]


def ask(settings: AISettings, api: GeminiAPI, state: SyncState, store_id: str, question: str) -> bool:
    return print_answer(answer_question(settings, api, state, store_id, question))
