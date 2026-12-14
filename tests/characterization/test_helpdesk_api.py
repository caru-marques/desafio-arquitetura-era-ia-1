"""Suíte de caracterização da v1 do Helpdesk.

Exercita as quatro features pela borda HTTP pública (edge em `localhost:8000`)
e fixa, para cada caso, o status HTTP **e** o corpo completo da resposta
(campos e valores), não apenas o status.

A suíte é deliberadamente acoplada ao contrato atual: ela é o registro
observável do comportamento da v1. Deve passar sem alterações nas tags
`v1-coupled` e `v2-decoupled` (comportamento externo idêntico) e só será
atualizada na `main` quando o contrato mudar (Etapa 6).

Roda contra a aplicação já em execução no compose:

    python3 -m unittest discover -s tests/characterization -v

O host pode ser sobrescrito com a variável `HELPDESK_BASE_URL`.
"""

import json
import os
import unittest
from pathlib import Path
from urllib import error as urlerror
from urllib import request

BASE_URL = os.environ.get("HELPDESK_BASE_URL", "http://localhost:8000")
FIXTURES = Path(__file__).with_name("fixtures")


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


def fixture(name: str):
    """Carrega o corpo esperado gravado em `fixtures/<name>.json`."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class HelpdeskApiCharacterization(unittest.TestCase):
    def assert_exact(self, path, payload, expected_status, fixture_name):
        status, body = post_json(path, payload)
        self.assertEqual(expected_status, status, f"status em {path}")
        self.assertEqual(fixture(fixture_name), body, f"corpo em {path}")

    # F1 — classificação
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

    # F2 — sugestão de resposta
    def test_suggestion_ok(self):
        self.assert_exact(
            "/tickets/reply-suggestion",
            {"ticket_id": "TK-00001", "text": "O código de rastreio do pedido não mostra nenhuma atualização."},
            200,
            "f2_suggestion_ok",
        )

    def test_suggestion_input_error(self):
        self.assert_exact(
            "/tickets/reply-suggestion",
            {"ticket_id": "TK-X", "text": ""},
            422,
            "f2_suggestion_empty_text",
        )

    # F3 — relatório de temas
    def test_topics_ok(self):
        self.assert_exact(
            "/reports/topics",
            {"start": "2026-08-01", "end": "2026-08-01"},
            200,
            "f3_topics_ok",
        )

    def test_topics_input_error(self):
        self.assert_exact(
            "/reports/topics",
            {"start": "2026-08-31", "end": "2026-08-01"},
            422,
            "f3_topics_inverted_period",
        )

    # F4 — extração de dados do pedido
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
