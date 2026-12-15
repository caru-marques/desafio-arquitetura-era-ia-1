from collections.abc import Iterator

from openai import OpenAI

from . import config
from .interfaces import LLM


class GatewayLLM(LLM):
    """Cliente concreto do gateway de IA.

    É o único componente de `app/` que chama o gateway. Fala um único
    protocolo (OpenAI-compatible) e recebe **nomes lógicos** de capacidade
    (`capability`), nunca nomes físicos de modelo.
    """

    def __init__(self) -> None:
        # timeout explícito + retry desligado: o retry/fallback é política do
        # gateway, não do app. Se o app também retentasse, os retries se
        # multiplicariam (SDK do app × gateway × SDK do provider) — o
        # `/admin/calls` mostraria isso na hora.
        self._client = OpenAI(
            api_key=config.GATEWAY_KEY,
            base_url=config.GATEWAY_BASE_URL,
            timeout=config.GATEWAY_TIMEOUT,
            max_retries=0,
        )

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=config.MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content

    def stream(self, capability: str, task: str, content: str) -> Iterator[str]:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=config.MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            stream=True,
        )
        for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta is not None and delta.content:
                yield delta.content
