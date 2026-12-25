"""The loop that moves on what waits: at startup, periodically, and never in
the way of a shutdown."""

import asyncio

from app.orchestration import Housekeeping, RunStatus
from app.tools import ApprovalStatus

from .test_waiting_runs import Process, send


def test_it_works_at_once_and_then_every_interval_whatever_fails():
    class Orch:
        accepting, tools, rounds = True, None, 0

        def continue_ready(self):
            self.rounds += 1
            if self.rounds == 1:
                raise RuntimeError("database is locked")

    async def go():
        orch = Orch()
        housekeeping = Housekeeping(orch, interval=0.01)
        housekeeping.start()
        housekeeping.start()  # one loop, however often it is started
        await asyncio.sleep(0)
        assert orch.rounds == 1
        await asyncio.sleep(0.05)
        await housekeeping.aclose()
        rounds = orch.rounds
        await asyncio.sleep(0.03)
        assert 2 <= rounds == orch.rounds
        await housekeeping.aclose()

    asyncio.run(go())


def test_it_does_nothing_while_the_server_shuts_down(tmp_path):
    p = Process(tmp_path / "app.db", analyst=[send(), "Not sent."])

    async def go():
        run = await p.start()
        p.clock.advance(3601)
        p.orch.accepting = False
        await p.housekeeping()
        assert run.status is RunStatus.WAITING
        assert p.the_approval(run).status is ApprovalStatus.PENDING
        p.orch.accepting = True
        await p.housekeeping()
        return run

    assert asyncio.run(go()).status is RunStatus.COMPLETED
