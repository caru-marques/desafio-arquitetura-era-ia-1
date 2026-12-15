import json
from collections.abc import Callable

from fastapi import HTTPException

from . import config, tickets
from .interfaces import LLM
from .schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "topics-report"


def topics(
    llm: LLM,
    period: PeriodInput,
    on_progress: Callable[[int, int], None] | None = None,
) -> TopicsReport:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    selected = tickets.in_period(period.start, period.end)
    total = len(selected)
    if on_progress:
        on_progress(0, total)

    # O mês inteiro não cabe numa chamada: processa em lotes, um depois do outro.
    totals: dict[str, dict] = {}
    processed = 0
    for first in range(0, total, config.TICKETS_PER_CALL):
        batch = selected[first:first + config.TICKETS_PER_CALL]
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        answer = json.loads(llm.complete(CAPABILITY, "topics", content))
        for item in answer["topics"]:
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]
        processed += len(batch)
        if on_progress:
            on_progress(processed, total)

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=total, topics=items)
