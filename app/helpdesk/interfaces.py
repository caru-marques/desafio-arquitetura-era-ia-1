from collections.abc import Iterator
from typing import Protocol


class LLM(Protocol):
    """Abstração do que as features precisam de um modelo de linguagem.

    As features dependem apenas deste Protocolo (nunca do cliente concreto
    do gateway), permitindo inverter a dependência e compor o cliente em
    `main.py`.
    """

    def complete(self, capability: str, task: str, content: str) -> str:
        """Executa `task` sobre `content` na capacidade lógica `capability`."""
        ...

    def stream(self, capability: str, task: str, content: str) -> Iterator[str]:
        """Executa `task` sobre `content` na capacidade `capability`, em streaming.

        Devolve os trechos de texto na ordem em que são gerados. Um erro no
        meio da geração é sinalizado como exceção durante a iteração.
        """
        ...
