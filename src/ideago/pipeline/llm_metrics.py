"""LLM call metrics handed from a pipeline stage to the graph node that ran it."""

from __future__ import annotations

import asyncio
from typing import Any


class TaskLLMMetrics:
    """Keeps the latest LLM metrics per asyncio task.

    Stages are shared across concurrent runs, so metrics are keyed by the
    running task; the node pops them right after awaiting the stage.
    """

    def __init__(self) -> None:
        self._llm_metrics_by_task: dict[int, dict[str, Any]] = {}

    def pop_llm_metrics_for_current_task(self) -> dict[str, Any]:
        task = asyncio.current_task()
        if task is None:
            return {}
        return self._llm_metrics_by_task.pop(id(task), {})

    def _store_metrics_for_current_task(self, metrics: dict[str, Any]) -> None:
        task = asyncio.current_task()
        if task is None:
            return
        self._llm_metrics_by_task[id(task)] = metrics
