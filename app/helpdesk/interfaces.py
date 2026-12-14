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
