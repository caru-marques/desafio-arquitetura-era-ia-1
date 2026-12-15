from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from openai import APIError

from . import classification, extraction, report, suggestion
from .gateway import GatewayLLM
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)

app = FastAPI(title="Helpdesk")

# Único ponto de composição: instancia o cliente concreto do gateway e o injeta
# nas features. Nenhum componente de feature importa o cliente concreto.
llm = GatewayLLM()


@app.exception_handler(APIError)
async def gateway_api_error(request: Request, exc: APIError) -> JSONResponse:
    # Limitação do gateway: quando a cadeia de fallback se esgota (nenhum
    # modelo disponível), o LiteLLM só propaga um 500 opaco do último provider.
    # Traduzimos aqui para uma falha explícita, em vez de um 500 "Internal
    # Server Error". 5xx/timeout/falha de conexão => 503 (indisponível); 4xx
    # (não ocorre no fluxo do app) => 502. É o que torna a extração — que
    # propositalmente não tem fallback com `mini` — uma falha deliberada.
    status_code = getattr(exc, "status_code", None)
    if status_code is not None and status_code < 500:
        return JSONResponse(status_code=502, content={"detail": "Falha na requisição ao gateway de IA"})
    return JSONResponse(status_code=503, content={"detail": "Nenhum modelo disponível para esta capacidade"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(llm, ticket)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggestion.suggest(llm, ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(llm, ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return report.topics(llm, period)
