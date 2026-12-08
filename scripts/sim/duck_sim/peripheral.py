"""What the bridge needs from the host's own Bluetooth: to look like a duck to a phone.

Each platform backend implements [`Peripheral`]; [`open_peripheral`] picks one. The bridge
owns the logic, a backend only translates its OS's GATT server API.
"""

import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

# The duck's GATT contract (microduck_daemon's duck-ble/src/gatt.rs).
SERVICE_UUID = "6f5d2a10-3b47-4c8e-9a1f-2d7e8c4b6019"
RPC_UUID = "6f5d2a11-3b47-4c8e-9a1f-2d7e8c4b6019"
# btd's manufacturer data, which carries the duck's address (duck-ble/src/adv.rs).
COMPANY_ID = 0xFFFF


@dataclass
class Handlers:
    """The bridge's side of a phone's requests. A write's bool is "with response"."""

    read: Callable[[], Awaitable[bytes]]
    write: Callable[[bytes, bool], Awaitable[None]]
    subscribed: Callable[[], Awaitable[None]]
    unsubscribed: Callable[[], Awaitable[None]]


class Peripheral(Protocol):
    async def start(self, name: str, manufacturer_data: bytes, handlers: Handlers) -> None:
        """Serve the duck's service and advertise as `name`."""
        ...

    async def notify(self, value: bytes) -> None:
        """Send `value` to the subscribed phone, split to fit the phone's own MTU."""
        ...

    async def rename(self, name: str) -> None:
        """Advertise under a new name, as btd does after a rename."""
        ...

    async def stop(self) -> None: ...


def open_peripheral(adapter: str | None) -> Peripheral:
    if sys.platform == "linux":
        from duck_sim.peripheral_bluez import BlueZPeripheral

        return BlueZPeripheral(adapter)
    if sys.platform == "darwin":
        from duck_sim.peripheral_macos import CoreBluetoothPeripheral

        return CoreBluetoothPeripheral()
    raise SystemExit(f"no BLE peripheral backend for {sys.platform}")


def chunks(value: bytes, mtu: int) -> list[bytes]:
    """Split a notification into ATT payloads. btd frames by newline, so any split is safe."""
    size = max(mtu - 3, 20)
    return [value[i : i + size] for i in range(0, len(value), size)] or [b""]
