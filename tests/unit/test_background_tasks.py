"""Fire-and-forget tasks are held until they finish (code audit): asyncio keeps only a weak reference to a task, so
an unreferenced WebSocket broadcast, alarm ring or nudge could be garbage-collected before it ran to the end."""
from __future__ import annotations

import asyncio
import gc

from service.api.ws import WsHub
from service.services import Services


class _Ws:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send_text(self, msg: str) -> None:
        await asyncio.sleep(0)
        self.sent.append(msg)


def test_hub_keeps_a_broadcast_until_it_is_sent() -> None:
    async def main() -> list[str]:
        hub = WsHub()
        hub.bind(asyncio.get_running_loop())
        ws = _Ws()
        hub.clients.add(ws)  # type: ignore[arg-type]
        hub.publish("state_updated", {"revision": 7})
        assert len(hub._tasks) == 1
        gc.collect()
        for _ in range(5):
            await asyncio.sleep(0)
        assert not hub._tasks  # dropped once done
        return ws.sent

    sent = asyncio.run(main())
    assert len(sent) == 1 and '"revision": 7' in sent[0]


def test_services_spawn_holds_the_task_until_done() -> None:
    done: list[int] = []

    async def job() -> None:
        await asyncio.sleep(0.01)
        done.append(1)

    async def main() -> None:
        s = object.__new__(Services)  # only _spawn is needed, not the whole container
        s._spawn(job())
        assert len(s.__dict__["_bg_tasks"]) == 1
        gc.collect()
        await asyncio.sleep(0.05)
        assert not s.__dict__["_bg_tasks"]

    asyncio.run(main())
    assert done == [1]
