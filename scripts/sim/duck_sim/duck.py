"""The duck's side of the bridge: a virtual radio between the VM's btd and a central we drive.

QEMU exposes a usb-serial on a TCP port; the image attaches it with btattach
(microduck-qemu-sim), so BlueZ in the VM drives a Bumble controller here. A second
Bumble controller on the same in-memory link is the central that stands in for the phone:
it pairs with btd, reads, writes and subscribes the way the phone asks it to.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from bumble.att import ATT_INVALID_HANDLE_ERROR, ATT_Error
from bumble.controller import Controller
from bumble.core import UUID, AdvertisingData
from bumble.device import Advertisement, Connection, Device, Peer
from bumble.gatt_client import CharacteristicProxy
from bumble.hci import Address
from bumble.host import Host
from bumble.link import LocalLink
from bumble.pairing import PairingConfig, PairingDelegate
from bumble.transport import Transport, open_transport

from duck_sim.peripheral import COMPANY_ID, RPC_UUID, SERVICE_UUID

log = logging.getLogger("duck")

T = TypeVar("T")

DUCK_ADDRESS = "F0:F1:F2:F3:F4:F5"
CENTRAL_ADDRESS = "F0:F1:F2:F3:F4:F6"
# btd re-registers its service 5 s after a session ends; give it twice that.
DISCOVERY_ATTEMPTS = 10
# How long to wait for QEMU to listen for the Bluetooth bridge.
QEMU_WAIT_S = 60


class Duck:
    def __init__(
        self,
        transport: str,
        on_notify: Callable[[bytes], None],
        on_rename: Callable[[str], None],
    ) -> None:
        self._spec = transport
        self._on_notify = on_notify
        self._on_rename = on_rename
        self._transport: Transport | None = None
        self._central: Device | None = None
        self._connection: Connection | None = None
        self._rpc: CharacteristicProxy | None = None
        self._lock = asyncio.Lock()
        self.name = "duck"
        self.manufacturer_data = b""
        self.found = asyncio.Event()
        # As advertised, with its type: btd advertises from its public address.
        self._address: Address | None = None
        self._subscribed = False
        # The phone is subscribed: what connect() restores after btd drops the link.
        self._wanted = False
        self._peer: Peer | None = None

    async def _open(self) -> Transport:
        """QEMU opens its socket a moment after it starts; the launcher starts both at once."""
        for _ in range(QEMU_WAIT_S * 2):
            try:
                return await open_transport(self._spec)
            except ConnectionRefusedError:
                await asyncio.sleep(0.5)
        raise SystemExit(f"nothing answers on {self._spec}: is QEMU running?")

    async def start(self) -> None:
        log.info("waiting for QEMU on %s", self._spec)
        self._transport = await self._open()
        link = LocalLink()
        # LocalLink stamps every ACL packet with the sender's *random* address, so each
        # controller's random address must be the one its peer knows it by.
        duck = Controller(
            "vm",
            host_source=self._transport.source,
            host_sink=self._transport.sink,
            link=link,
            public_address=DUCK_ADDRESS,
        )
        duck.random_address = duck.public_address
        # The VM's BlueZ may still hold this port's previous controller, configured, when
        # QEMU did not replug the usb-serial. An HCI Hardware Error event (H4 event 0x10)
        # makes its kernel reset and re-initialise whatever is now behind it.
        self._transport.sink.on_packet(bytes([0x04, 0x10, 0x01, 0x00]))
        host = Host()
        controller = Controller("central", link=link, public_address=CENTRAL_ADDRESS)
        controller.random_address = controller.public_address
        host.controller = controller
        central = Device("bridge", address=Address(CENTRAL_ADDRESS), host=host)
        central.pairing_config_factory = lambda _connection: PairingConfig(
            sc=True, mitm=False, bonding=True, delegate=PairingDelegate()
        )
        central.on("advertisement", self._on_advertisement)
        await central.power_on()
        await central.start_scanning(filter_duplicates=False)
        self._central = central

    def _on_advertisement(self, advertisement: Advertisement) -> None:
        data = advertisement.data
        uuids = data.get(AdvertisingData.COMPLETE_LIST_OF_128_BIT_SERVICE_CLASS_UUIDS) or []
        if UUID(SERVICE_UUID) not in uuids:
            return
        name = data.get(AdvertisingData.COMPLETE_LOCAL_NAME) or data.get(
            AdvertisingData.SHORTENED_LOCAL_NAME
        )
        if isinstance(name, str) and name != self.name:
            log.info("the duck advertises as %s", name)
            self.name = name
            # A rename, from the app or robotctl: the bridge advertises the new name too.
            if self.found.is_set():
                self._on_rename(name)
        raw = data.get(AdvertisingData.MANUFACTURER_SPECIFIC_DATA, raw=True)
        if isinstance(raw, bytes) and int.from_bytes(raw[:2], "little") == COMPANY_ID:
            self.manufacturer_data = raw[2:]
        # The name comes in the scan response, after the first report: wait for it, since
        # the phone finds the duck by the name the bridge advertises.
        if isinstance(name, str):
            self._address = advertisement.address
            self.found.set()

    async def connect(self) -> None:
        """Connect, pair, find btd's characteristic, and subscribe if the phone is
        subscribed. Idempotent: every phone request calls it, so a lost link or a moved
        service (a btd restart) comes back with the phone's subscription, which a phone still
        connected to this computer never redoes.

        At the largest MTU: a phone usually subscribes before it reveals its own, so the
        peripheral re-chunks btd's notifications to the phone's MTU instead.
        """
        async with self._lock:
            if self._connection is None:
                await self._open_link()
            if self._rpc is None:
                await self._discover()
            if self._rpc is not None and self._wanted and not self._subscribed:
                await self._rpc.subscribe(lambda value: self._on_notify(bytes(value)))
                self._subscribed = True

    async def _open_link(self) -> None:
        central = self._central
        if central is None:
            raise RuntimeError("Duck.start() first")
        await self.found.wait()
        await central.stop_scanning()
        if self._address is None:
            raise RuntimeError("the duck has not advertised")
        connection = await central.connect(self._address)
        connection.on("disconnection", self._on_disconnection)
        await connection.pair()
        self._peer = Peer(connection)
        mtu = await self._peer.request_mtu(517)
        self._connection = connection
        await self._discover()
        log.info("connected to btd, mtu %d", mtu)
        # Keep listening: btd's busy advertisement carries a rename made in this session.
        await central.start_scanning(filter_duplicates=False)

    async def _discover(self) -> None:
        """Find btd's characteristic. btd re-registers its service after every session, so
        this runs again on a new link, as a phone does on Service Changed; the service
        is away for btd's 5 s retry delay, hence the patience."""
        peer = self._peer
        if peer is None:
            raise RuntimeError("not connected to btd")
        for _ in range(DISCOVERY_ATTEMPTS):
            await peer.discover_services([UUID(SERVICE_UUID)])
            for service in peer.services:
                await service.discover_characteristics()
            found = peer.get_characteristics_by_uuid(UUID(RPC_UUID))
            if found:
                self._rpc = found[0]
                return
            await asyncio.sleep(1)
        raise RuntimeError("btd's service did not come back")

    async def subscribe(self) -> None:
        """Mirror a phone's subscription: btd opens its session on it."""
        self._wanted = True
        await self.connect()

    def _on_disconnection(self, reason: int) -> None:
        log.info("btd disconnected (reason 0x%02X)", reason)
        self._connection, self._peer, self._rpc, self._subscribed = None, None, None, False

    async def disconnect(self) -> None:
        """The phone left: end btd's session, and do not bring it back."""
        self._wanted = False
        async with self._lock:
            if self._connection is not None:
                await self._connection.disconnect()

    async def read(self) -> bytes:
        return bytes(await self._on_btd(lambda rpc: rpc.read_value()))

    async def write(self, value: bytes, with_response: bool) -> None:
        await self._on_btd(lambda rpc: rpc.write_value(value, with_response=with_response))

    async def _on_btd(self, request: Callable[[CharacteristicProxy], Awaitable[T]]) -> T:
        """One request to btd's characteristic, found again if btd re-registered it.

        A btd restart (an update) keeps the link and moves the handles: a phone hears Service
        Changed and rediscovers, and so does this, then resubscribes and retries once.
        """
        for attempt in (1, 2):
            await self.connect()
            if self._rpc is None:
                raise RuntimeError("no characteristic on btd")
            try:
                return await request(self._rpc)
            except ATT_Error as error:
                if error.error_code != ATT_INVALID_HANDLE_ERROR or attempt == 2:
                    raise
                log.info("btd's service moved (a restart?); finding it again")
                self._rpc, self._subscribed = None, False
        raise AssertionError("unreachable")
