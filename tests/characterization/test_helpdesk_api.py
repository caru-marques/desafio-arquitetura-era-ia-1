"""Suíte de caracterização do Helpdesk.

Exercita as quatro features pela borda HTTP pública (edge em `localhost:8000`)
e fixa, para cada caso, o status HTTP **e** o corpo completo da resposta
(campos e valores), não apenas o status.

A suíte é deliberadamente acoplada ao contrato atual (Etapa 6): F1 e F4 são
síncronas (JSON), F2 é streaming (`text/event-stream`) e F3 é assíncrona
(202 + `Location` + `Retry-After` → status → 303 → resultado). Ela é o registro
observável do comportamento da `main`; as tags `v1-coupled` e `v2-decoupled`
continuam apontando para a versão anterior da suíte, que registra o contrato
antigo (F2 e F3 síncronas).

Roda contra a aplicação já em execução no compose, provider em modo normal:

    python3 -m unittest discover -s tests/characterization -v

O host pode ser sobrescrito com a variável `HELPDESK_BASE_URL`.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import unittest
from pathlib import Path
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request

BASE_URL = os.environ.get("HELPDESK_BASE_URL", "http://localhost:8000")
FIXTURES = Path(__file__).with_name("fixtures")

_parsed = urlparse.urlparse(BASE_URL)
_connection = (
    http.client.HTTPSConnection
    if _parsed.scheme == "https"
    else http.client.HTTPConnection
)


def post_json(path: str, payload: dict):
    """POST `payload` como JSON em `path` e devolve (status, corpo)."""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        BASE_URL + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urlerror.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def raw_request(method: str, path: str, payload: dict | None = None):
    """Faz a requisição e devolve (status, headers, corpo) sem seguir redirects.

    Necessário para F3: `urlopen` segue o `303 See Other` automaticamente e
    esconderia o redirect do contrato assíncrono. `headers` é um dicionário com
    chaves em minúsculas.
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    conn = _connection(_parsed.hostname, _parsed.port)
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        data = resp.read().decode("utf-8")
        return status, resp_headers, data
    finally:
        conn.close()


def parse_sse(raw: str):
    """Parseia um corpo `text/event-stream` em eventos `(nome_do_evento, dados)`.

    O nome é `None` para os eventos `data:` sem `event:` (os trechos do F2).
    """
    events = []
    event_name = None
    data_lines = []
    for line in raw.replace("\r\n", "\n").split("\n"):
        if line == "":
            if data_lines:
                events.append((event_name, json.loads("\n".join(data_lines))))
                event_name = None
                data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[len("event:"):].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].strip())
    return events


def fixture(name: str):
    """Carrega o corpo esperado gravado em `fixtures/<name>.json`."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class HelpdeskApiCharacterization(unittest.TestCase):
    def assert_exact(self, path, payload, expected_status, fixture_name):
        status, body = post_json(path, payload)
        self.assertEqual(expected_status, status, f"status em {path}")
        self.assertEqual(fixture(fixture_name), body, f"corpo em {path}")

    # F1 — classificação (síncrona)
    def test_classification_ok(self):
        self.assert_exact(
            "/tickets/classification",
            {"ticket_id": "TK-00002", "text": "O produto veio quebrado na caixa, pedido #605065."},
            200,
            "f1_classification_ok",
        )

    def test_classification_input_error(self):
        self.assert_exact(
            "/tickets/classification",
            {"ticket_id": "TK-X", "text": ""},
            422,
            "f1_classification_empty_text",
        )

    # F2 — sugestão de resposta (streaming `text/event-stream`)
    def test_suggestion_streams_ok(self):
        status, headers, body = raw_request(
            "POST",
            "/tickets/reply-suggestion",
            {"ticket_id": "TK-00001", "text": "O código de rastreio do pedido não mostra nenhuma atualização."},
        )
        self.assertEqual(200, status, "status em /tickets/reply-suggestion")
        self.assertIn("text/event-stream", headers.get("content-type", ""), "Content-Type do streaming")

        events = parse_sse(body)
        self.assertGreater(len(events), 1, "stream com trechos + evento final")
        self.assertEqual("end", events[-1][0], "último evento é `end`")
        self.assertEqual("TK-00001", events[-1][1]["ticket_id"], "ticket_id no `end`")

        text = "".join(data["chunk"] for name, data in events if name is None)
        self.assertEqual(fixture("f2_suggestion_ok")["suggestion"], text, "trechos remontam a sugestão completa")

    def test_suggestion_input_error(self):
        self.assert_exact(
            "/tickets/reply-suggestion",
            {"ticket_id": "TK-X", "text": ""},
            422,
            "f2_suggestion_empty_text",
        )

    # F3 — relatório de temas (assíncrono: 202 → status → 303 → resultado)
    def test_topics_async_ok(self):
        status, headers, _ = raw_request(
            "POST",
            "/reports/topics",
            {"start": "2026-08-01", "end": "2026-08-01"},
        )
        self.assertEqual(202, status, "status em /reports/topics")
        location = headers.get("location")
        self.assertTrue(location, "header Location presente")
        self.assertEqual("5", headers.get("retry-after"), "header Retry-After: 5")

        result_location = None
        deadline = time.time() + 60
        while time.time() < deadline:
            status, headers, body = raw_request("GET", location)
            if status == 303:
                result_location = headers.get("location")
                break
            self.assertEqual(200, status, "status enquanto não concluído")
            state = json.loads(body)
            self.assertIn(state["state"], ("pending", "running"), "estado pendente/running")
            time.sleep(0.5)
        self.assertTrue(result_location, "chegou a `done` (303) em até 60 s")

        status, _, body = raw_request("GET", result_location)
        self.assertEqual(200, status, "status do resultado")
        self.assertEqual(fixture("f3_topics_ok"), json.loads(body), "relatório completo")

    def test_topics_input_error(self):
        self.assert_exact(
            "/reports/topics",
            {"start": "2026-08-31", "end": "2026-08-01"},
            422,
            "f3_topics_inverted_period",
        )

    # F4 — extração de dados do pedido (síncrona)
    def test_extraction_ok(self):
        self.assert_exact(
            "/tickets/extraction",
            {"ticket_id": "TK-X", "text": "Quero trocar o notebook 14 polegadas do pedido #481516 porque veio pequeno."},
            200,
            "f4_extraction_ok",
        )

    def test_extraction_input_error(self):
        self.assert_exact(
            "/tickets/extraction",
            {"ticket_id": "TK-X", "text": ""},
            422,
            "f4_extraction_empty_text",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
