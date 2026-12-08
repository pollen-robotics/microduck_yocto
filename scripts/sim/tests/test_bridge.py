"""The bridge's two rules that broke on a real phone: order, and when a phone has left."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from duck_sim import bridge
from duck_sim.bridge import Bridge


class FakeDuck:
    """Records what reaches btd. A slow subscribe is what let a write overtake it once."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def subscribe(self) -> None:
        await asyncio.sleep(0.02)
        self.calls.append("subscribe")

    async def write(self, value: bytes, with_response: bool) -> None:
        del with_response
        self.calls.append(f"write {value.decode()}")

    async def read(self) -> bytes:
        self.calls.append("read")
        return b"\x44"

    async def disconnect(self) -> None:
        self.calls.append("disconnect")


def run(scenario: Callable[[Bridge, FakeDuck], Awaitable[None]]) -> list[str]:
    async def main() -> list[str]:
        subject = Bridge("tcp-client:127.0.0.1:1", None)
        duck = FakeDuck()
        subject.duck = duck  # ty: ignore[invalid-assignment]
        drain = asyncio.create_task(subject._drain_operations())
        try:
            await scenario(subject, duck)
        finally:
            drain.cancel()
        return duck.calls

    return asyncio.run(main())


@pytest.fixture(autouse=True)
def short_leave(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "LEAVE_AFTER_S", 0.1)


def test_btd_sees_the_phones_order() -> None:
    async def scenario(subject: Bridge, _duck: FakeDuck) -> None:
        await subject._subscribed()
        await subject._write(b"a", False)
        await subject._write(b"b", True)
        assert await subject._read() == b"\x44"

    assert run(scenario) == ["subscribe", "write a", "write b", "read"]


def test_a_brief_unsubscribe_keeps_btds_session() -> None:
    async def scenario(subject: Bridge, _duck: FakeDuck) -> None:
        await subject._subscribed()
        await subject._unsubscribed()
        await asyncio.sleep(0.05)
        await subject._subscribed()
        await asyncio.sleep(0.3)

    assert "disconnect" not in run(scenario)


def test_a_phone_that_stays_away_ends_btds_session() -> None:
    async def scenario(subject: Bridge, _duck: FakeDuck) -> None:
        await subject._subscribed()
        await subject._unsubscribed()
        await asyncio.sleep(0.3)

    assert run(scenario)[-1] == "disconnect"
