import json
import threading
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from openai import APIError

from . import classification, extraction, report, suggestion
from .gateway import GatewayLLM
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport

app = FastAPI(title="Helpdesk")

# Único ponto de composição: instancia o cliente concreto do gateway e o injeta
# nas features. Nenhum componente de feature importa o cliente concreto.
llm = GatewayLLM()

# ---------- estado assíncrono da F3 (relatório de temas) ---------------------
# A F3 passou de síncrono para Asynchronous Request-Reply (requisito 6). Como
# sobreviver a um reinício do app com tarefas em andamento está fora de escopo
# (ver README, "Fora de escopo"), o estado vive em memória, neste processo.
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _failure_reason(exc: Exception) -> str:
    """Traduz uma exceção em um motivo visível para o estado `failed` da F3."""
    if isinstance(exc, APIError):
        status_code = getattr(exc, "status_code", None)
        if status_code is not None and status_code < 500:
            return "Falha na requisição ao gateway de IA"
        return "Nenhum modelo disponível para esta capacidade"
    return str(exc) or type(exc).__name__


def _run_report(job_id: str, period: PeriodInput) -> None:
    def on_progress(processed: int, total: int) -> None:
        with _jobs_lock:
            _jobs[job_id]["state"] = "running"
            _jobs[job_id]["progress"] = f"{processed}/{total}"

    with _jobs_lock:
        _jobs[job_id]["state"] = "running"

    try:
        result = report.topics(llm, period, on_progress)
    except Exception as exc:  # inclui APIError (fallback esgotado) e erros de parse
        with _jobs_lock:
            _jobs[job_id]["state"] = "failed"
            _jobs[job_id]["reason"] = _failure_reason(exc)
    else:
        with _jobs_lock:
            _jobs[job_id]["result"] = result
            _jobs[job_id]["state"] = "done"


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


# F1 — síncrona: cliente espera, saída curta, cabe em 3 s.
@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(llm, ticket)


# F4 — síncrona: automação espera, saída curta, cabe em 3 s.
@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(llm, ticket)


# F2 — streaming: atendente espera, mas a saída é longa e consumível aos poucos.
@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    return StreamingResponse(
        _sse_suggestion(ticket),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse_suggestion(ticket: TicketInput):
    def emit(event: str | None, data: dict) -> str:
        payload = json.dumps(data, ensure_ascii=False)
        if event:
            return f"event: {event}\ndata: {payload}\n\n"
        return f"data: {payload}\n\n"

    try:
        for chunk in suggestion.stream(llm, ticket):
            yield emit(None, {"chunk": chunk})
        yield emit("end", {"ticket_id": ticket.ticket_id})
    except Exception:
        # O status 200 já foi enviado; um erro no meio do stream só pode ser
        # sinalizado como evento `error`, no formato dos Contratos sugeridos.
        yield emit("error", {"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"})


# F3 — assíncrona (Asynchronous Request-Reply): ninguém espera, não cabe no
# orçamento e o relatório é um todo agregado (não consumível aos poucos).
@app.post("/reports/topics")
def topics_report(period: PeriodInput, background: BackgroundTasks) -> Response:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")
    job_id = uuid.uuid4().hex[:6]
    with _jobs_lock:
        _jobs[job_id] = {"state": "pending", "progress": None, "result": None, "reason": None}
    background.add_task(_run_report, job_id, period)
    return Response(
        status_code=202,
        headers={
            "Location": f"/reports/topics/status/{job_id}",
            "Retry-After": "5",
        },
    )


@app.get("/reports/topics/status/{job_id}")
def topics_status(job_id: str):
    job = _jobs.get(job_id)
    if job is None:
        return JSONResponse(status_code=404, content={"detail": "Tarefa não encontrada"})
    if job["state"] == "done":
        return RedirectResponse(url=f"/reports/topics/{job_id}", status_code=303)
    body: dict = {"state": job["state"]}
    if job["state"] == "running":
        body["progress"] = job["progress"] or "0/?"
    if job["state"] == "failed":
        body["reason"] = job["reason"]
    return JSONResponse(status_code=200, content=body)


@app.get("/reports/topics/{job_id}")
def topics_result(job_id: str) -> TopicsReport:
    job = _jobs.get(job_id)
    if job is None or job["state"] != "done":
        raise HTTPException(status_code=404, detail="Relatório não encontrado ou ainda não concluído")
    return job["result"]
