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
        self._client = OpenAI(
            api_key=config.GATEWAY_KEY,
            base_url=config.GATEWAY_BASE_URL,
        )

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=config.MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content
