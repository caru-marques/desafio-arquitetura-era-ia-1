from .interfaces import LLM
from .schemas import ReplySuggestion, TicketInput

CAPABILITY = "reply-suggestion"


def suggest(llm: LLM, ticket: TicketInput) -> ReplySuggestion:
    text = llm.complete(CAPABILITY, "suggest", ticket.text)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
