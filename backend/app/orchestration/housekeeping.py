"""Moves on what waits, when nobody is there to do it.

Every ``interval`` seconds, and once as soon as the server starts:

- approval requests nobody decided in time expire, so the runs that wait for
  them go on without;
- tool calls that were approved and did not get to run (the server stopped in
  between) run, after every check is made again;
- waiting runs whose calls are settled go on: those settled while the server
  was down, or by another process such as the command line.

All of it is safe to do twice: an action is claimed before it runs
(:mod:`app.tools.operations`) and a waiting run before it goes on.
"""

from __future__ import annotations

import asyncio
import logging

from .engine import Orchestrator

logger = logging.getLogger(__name__)


class Housekeeping:
    def __init__(self, orchestrator: Orchestrator, *, interval: float = 30.0):
        self.orchestrator = orchestrator
        self.interval = interval
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Begin, from a running event loop."""
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="housekeeping")

    async def run_once(self) -> None:
        if not self.orchestrator.accepting:
            return  # Shutting down: the next start takes it up.
        tools = self.orchestrator.tools
        if tools is not None and tools.approvals is not None:
            await tools.approvals.tidy()
        self.orchestrator.continue_ready()

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except Exception:
                logger.exception("housekeeping failed; trying again in %gs", self.interval)
            await asyncio.sleep(self.interval)

    async def aclose(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
