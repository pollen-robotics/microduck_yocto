"""A phone reaches the duck in the VM through this computer's own Bluetooth.

    duck-ble-bridge [--qemu tcp-client:127.0.0.1:9955]

The host's Bluetooth advertises as the duck, with btd's service; every read, write and
subscription the phone makes is replayed by a central on a virtual radio inside this process,
to which the VM's btd is attached (`duck_sim.duck`). No root, no dongle, and the computer keeps
its Bluetooth. What is not the duck's: the bond (the phone bonds with this computer) and the
radio timing.
"""

import argparse
import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from duck_sim.duck import Duck
from duck_sim.peripheral import Handlers, Peripheral, open_peripheral

log = logging.getLogger("bridge")

# How long a phone stays unsubscribed before the bridge takes it as gone.
LEAVE_AFTER_S = 5.0


@dataclass
class Operation:
    what: str
    step: Callable[[], Awaitable[object]]
    done: asyncio.Future[object]


class Bridge:
    def __init__(self, duck_transport: str, adapter: str | None) -> None:
        self.duck = Duck(duck_transport, self._on_duck_notify, self._on_duck_rename)
        self.phone: Peripheral = open_peripheral(adapter)
        # Everything the phone does goes to btd in the order the phone did it, through one
        # queue drained by one task: BlueZ dispatches each D-Bus call as its own task, and a
        # write that overtakes its subscription, or a reordered chunk, fails silently at btd.
        self._operations: asyncio.Queue[Operation] = asyncio.Queue()
        self._notifies: asyncio.Queue[bytes] = asyncio.Queue()
        self._renames: set[asyncio.Task[None]] = set()
        self._leaving: asyncio.Task[None] | None = None

    def _on_duck_notify(self, value: bytes) -> None:
        self._notifies.put_nowait(value)

    def _on_duck_rename(self, name: str) -> None:
        task = asyncio.get_running_loop().create_task(self.phone.rename(name))
        self._renames.add(task)
        task.add_done_callback(self._renames.discard)

    def _queue(self, what: str, step: Callable[[], Awaitable[object]]) -> asyncio.Future[object]:
        done: asyncio.Future[object] = asyncio.get_running_loop().create_future()
        self._operations.put_nowait(Operation(what, step, done))
        return done

    async def _read(self) -> bytes:
        value = await self._queue("read", self.duck.read)
        if not isinstance(value, bytes):
            raise TypeError(f"btd's read gave {type(value).__name__}")
        return value

    async def _write(self, value: bytes, with_response: bool) -> None:
        done = self._queue("write", lambda: self.duck.write(value, with_response))
        if with_response:
            await done

    async def _subscribed(self) -> None:
        log.info("the phone subscribed")
        if self._leaving is not None:
            self._leaving.cancel()
            self._leaving = None
        self._queue("subscribe", self.duck.subscribe)

    async def _unsubscribed(self) -> None:
        log.info("the phone unsubscribed")
        # Not passed on at once: Android turns notifications off and on again around
        # encryption, and each unsubscribe ends btd's session, which re-registers its service
        # 5 s later; the phone's requests time out in that gap. Only a lasting silence is a
        # phone that left, and CoreBluetooth reports nothing else for a disconnect.
        if self._leaving is None:
            self._leaving = asyncio.get_running_loop().create_task(self._leave())

    async def _leave(self) -> None:
        await asyncio.sleep(LEAVE_AFTER_S)
        self._leaving = None
        log.info("the phone left; ending btd's session")
        self._queue("disconnect", self.duck.disconnect)

    async def _drain_operations(self) -> None:
        while True:
            operation = await self._operations.get()
            try:
                result = await operation.step()
            except Exception as error:
                log.warning("%s refused: %s", operation.what, error)
                operation.done.set_exception(error)
                # Nobody awaits a subscribe's or a write-without-response's outcome.
                operation.done.exception()
                continue
            operation.done.set_result(result)

    async def _drain_notifies(self) -> None:
        while True:
            await self.phone.notify(await self._notifies.get())

    async def run(self) -> None:
        await self.duck.start()
        await self.duck.found.wait()
        handlers = Handlers(self._read, self._write, self._subscribed, self._unsubscribed)
        await self.phone.start(self.duck.name, self.duck.manufacturer_data, handlers)
        log.info("advertising as %s; waiting for a phone", self.duck.name)
        try:
            await asyncio.gather(self._drain_operations(), self._drain_notifies())
        finally:
            await self.phone.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--qemu",
        default="tcp-client:127.0.0.1:9955",
        help="Bumble transport to QEMU's usb-serial (default: %(default)s)",
    )
    parser.add_argument("--adapter", help="the host adapter to advertise on (Linux, e.g. hci0)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if args.verbose:
        # The bridge's own loggers; Bumble's debug output is every HCI packet.
        for name in ("bridge", "duck", "bluez", "corebluetooth"):
            logging.getLogger(name).setLevel(logging.DEBUG)
    asyncio.run(Bridge(args.qemu, args.adapter).run())


if __name__ == "__main__":
    main()
