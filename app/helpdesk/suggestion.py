from collections.abc import Iterator

from .interfaces import LLM
from .schemas import TicketInput

CAPABILITY = "reply-suggestion"


def stream(llm: LLM, ticket: TicketInput) -> Iterator[str]:
    """Gera a sugestão de resposta em trechos, na ordem do texto (streaming)."""
    yield from llm.stream(CAPABILITY, "suggest", ticket.text)
