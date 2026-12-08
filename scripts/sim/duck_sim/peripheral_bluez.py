"""The duck's GATT service on this Linux computer's own adapter, through BlueZ over D-Bus.

Exports one application (one service, one characteristic, the same flags as btd's) and one
advertisement. The phone's MTU arrives in each request's options; notifications are split
to it. Needs bluetoothd running and the user allowed on its D-Bus API (the `bluetooth` group).
"""

import asyncio
import logging
from typing import Annotated

from dbus_fast import BusType, DBusError, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import DBusBytes, DBusDict, DBusSignature, DBusStr, DBusUInt32
from dbus_fast.constants import PropertyAccess
from dbus_fast.service import ServiceInterface, dbus_method, dbus_property

from duck_sim.peripheral import COMPANY_ID, RPC_UUID, SERVICE_UUID, Handlers, chunks

log = logging.getLogger("bluez")

ROOT = "/org/microduck/sim"
SERVICE_PATH = f"{ROOT}/service0"
CHAR_PATH = f"{SERVICE_PATH}/char0"
ADV_PATH = f"{ROOT}/adv0"
AGENT_PATH = f"{ROOT}/agent"

ManagedObjects = Annotated[dict[str, dict[str, dict[str, Variant]]], DBusSignature("a{oa{sa{sv}}}")]
StrList = Annotated[list[str], DBusSignature("as")]
ObjectPath = Annotated[str, DBusSignature("o")]
ManufacturerData = Annotated[dict[int, Variant], DBusSignature("a{qv}")]

# btd's own flags (btd/src/bluez.rs): reading or writing needs an encrypted link, so the phone
# bonds before it sends anything. Here the bond is with this computer.
FLAGS = ["read", "encrypt-read", "write", "write-without-response", "encrypt-write", "notify"]


class Agent(ServiceInterface):
    """A just-works pairing agent, as btd's (btd/src/agent.rs): the phone bonds silently.

    Registered as this computer's default agent while the bridge runs, so a desktop's own agent
    does not pop a confirmation the person at the phone cannot see.
    """

    def __init__(self) -> None:
        super().__init__("org.bluez.Agent1")

    @dbus_method()
    def Release(self) -> None:
        log.info("BlueZ released the pairing agent")

    @dbus_method()
    def RequestAuthorization(self, device: ObjectPath) -> None:
        log.info("pairing %s (just works)", device)

    @dbus_method()
    def RequestConfirmation(self, device: ObjectPath, passkey: DBusUInt32) -> None:
        log.info("pairing %s, confirming %06d", device, passkey)

    @dbus_method()
    def AuthorizeService(self, device: ObjectPath, uuid: DBusStr) -> None:
        # Only classic profiles ask (file push, HID...); the duck's GATT service never does.
        # Saying yes would let any device that bonds silently also use them.
        log.warning("refusing %s the service %s", device, uuid)
        raise DBusError("org.bluez.Error.Rejected", "duck-ble-bridge authorises no service")

    @dbus_method()
    def Cancel(self) -> None:
        log.info("pairing cancelled")


class Application(ServiceInterface):
    def __init__(self) -> None:
        super().__init__("org.freedesktop.DBus.ObjectManager")

    @dbus_method()
    def GetManagedObjects(self) -> ManagedObjects:
        return {
            SERVICE_PATH: {
                "org.bluez.GattService1": {
                    "UUID": Variant("s", SERVICE_UUID),
                    "Primary": Variant("b", True),
                }
            },
            CHAR_PATH: {
                "org.bluez.GattCharacteristic1": {
                    "UUID": Variant("s", RPC_UUID),
                    "Service": Variant("o", SERVICE_PATH),
                    "Flags": Variant("as", FLAGS),
                }
            },
        }


class Service(ServiceInterface):
    def __init__(self) -> None:
        super().__init__("org.bluez.GattService1")

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> DBusStr:
        return SERVICE_UUID

    @dbus_property(access=PropertyAccess.READ)
    def Primary(self) -> Annotated[bool, DBusSignature("b")]:
        return True


def _mtu(options: dict[str, Variant], fallback: int) -> int:
    variant = options.get("mtu")
    return int(variant.value) if variant is not None else fallback


class Characteristic(ServiceInterface):
    def __init__(self, handlers: Handlers) -> None:
        super().__init__("org.bluez.GattCharacteristic1")
        self.handlers = handlers
        # The phone's ATT MTU: the floor until a request's options say otherwise.
        self.mtu = 23
        self.notifying = False
        self._value = b""

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> DBusStr:
        return RPC_UUID

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> ObjectPath:
        return SERVICE_PATH

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> StrList:
        return FLAGS

    @dbus_property(access=PropertyAccess.READ)
    def Value(self) -> DBusBytes:
        return self._value

    @dbus_method()
    async def ReadValue(self, options: DBusDict) -> DBusBytes:
        self.mtu = _mtu(options, self.mtu)
        try:
            return await self.handlers.read()
        except Exception as error:
            raise DBusError("org.bluez.Error.Failed", str(error)) from error

    @dbus_method()
    async def WriteValue(self, value: DBusBytes, options: DBusDict) -> None:
        self.mtu = _mtu(options, self.mtu)
        variant = options.get("type")
        with_response = variant is None or variant.value != "command"
        try:
            await self.handlers.write(bytes(value), with_response)
        except Exception as error:
            raise DBusError("org.bluez.Error.Failed", str(error)) from error

    @dbus_method()
    async def StartNotify(self) -> None:
        self.notifying = True
        await self.handlers.subscribed()

    @dbus_method()
    async def StopNotify(self) -> None:
        self.notifying = False
        await self.handlers.unsubscribed()

    def send(self, value: bytes) -> None:
        self._value = value
        self.emit_properties_changed({"Value": value})


class Advertisement(ServiceInterface):
    def __init__(self, name: str, manufacturer_data: bytes) -> None:
        super().__init__("org.bluez.LEAdvertisement1")
        self.local_name = name
        self.manufacturer_data = manufacturer_data

    @dbus_property(access=PropertyAccess.READ)
    def Type(self) -> DBusStr:
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ)
    def ServiceUUIDs(self) -> StrList:
        return [SERVICE_UUID]

    # The LE General Discoverable flag, as btd's advertisement carries.
    @dbus_property(access=PropertyAccess.READ)
    def Discoverable(self) -> Annotated[bool, DBusSignature("b")]:
        return True

    @dbus_property(access=PropertyAccess.READ)
    def LocalName(self) -> DBusStr:
        return self.local_name

    @dbus_property(access=PropertyAccess.READ)
    def ManufacturerData(self) -> ManufacturerData:
        return {COMPANY_ID: Variant("ay", self.manufacturer_data)}

    @dbus_method()
    def Release(self) -> None:
        log.info("BlueZ released the advertisement")


class BlueZPeripheral:
    def __init__(self, adapter: str | None) -> None:
        self._adapter_name = adapter
        self._bus: MessageBus | None = None
        self._adapter = ""
        self._char: Characteristic | None = None
        self._advertisement = Advertisement("duck", b"")

    async def _call(
        self, path: str, interface: str, member: str, signature: str, body: list[object]
    ) -> None:
        if self._bus is None:
            raise RuntimeError("not connected to D-Bus")
        reply = await self._bus.call(
            Message(
                destination="org.bluez",
                path=path,
                interface=interface,
                member=member,
                signature=signature,
                body=body,
            )
        )
        if reply is None or reply.message_type == MessageType.ERROR:
            detail = reply.body if reply is not None else "no reply"
            raise SystemExit(f"BlueZ refused {interface}.{member}: {detail}")

    async def _find_adapter(self, bus: MessageBus) -> str:
        reply = await bus.call(
            Message(
                destination="org.bluez",
                path="/",
                interface="org.freedesktop.DBus.ObjectManager",
                member="GetManagedObjects",
            )
        )
        if reply is None or reply.message_type == MessageType.ERROR:
            raise SystemExit("bluetoothd does not answer on the system bus: is it running?")
        for path, interfaces in reply.body[0].items():
            if "org.bluez.LEAdvertisingManager1" not in interfaces:
                continue
            if self._adapter_name is None or path.endswith("/" + self._adapter_name):
                return path
        raise SystemExit("no Bluetooth adapter that can advertise: is it powered on?")

    async def start(self, name: str, manufacturer_data: bytes, handlers: Handlers) -> None:
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        self._bus = bus
        self._adapter = await self._find_adapter(bus)
        self._char = Characteristic(handlers)
        self._advertisement = Advertisement(name, manufacturer_data)
        bus.export(ROOT, Application())
        bus.export(SERVICE_PATH, Service())
        bus.export(CHAR_PATH, self._char)
        bus.export(ADV_PATH, self._advertisement)
        bus.export(AGENT_PATH, Agent())
        manager = "org.bluez.AgentManager1"
        await self._call(
            "/org/bluez", manager, "RegisterAgent", "os", [AGENT_PATH, "NoInputNoOutput"]
        )
        await self._call("/org/bluez", manager, "RequestDefaultAgent", "o", [AGENT_PATH])
        await self._call(
            self._adapter, "org.bluez.GattManager1", "RegisterApplication", "oa{sv}", [ROOT, {}]
        )
        await self._advertise("RegisterAdvertisement", "oa{sv}", [ADV_PATH, {}])
        log.info("serving the duck's service on %s", self._adapter)

    async def _advertise(self, member: str, signature: str, body: list[object]) -> None:
        await self._call(self._adapter, "org.bluez.LEAdvertisingManager1", member, signature, body)

    async def rename(self, name: str) -> None:
        # BlueZ reads an advertisement's properties once, at registration.
        self._advertisement.local_name = name
        await self._advertise("UnregisterAdvertisement", "o", [ADV_PATH])
        await self._advertise("RegisterAdvertisement", "oa{sv}", [ADV_PATH, {}])
        log.info("advertising as %s", name)

    async def notify(self, value: bytes) -> None:
        char = self._char
        if char is None or not char.notifying:
            log.warning("no phone subscribed; dropping %d bytes", len(value))
            return
        log.debug("to the phone: %d bytes in %d-byte pieces", len(value), char.mtu - 3)
        for piece in chunks(value, char.mtu):
            char.send(piece)
            # Let dbus-fast flush each PropertiesChanged in order before the next one.
            await asyncio.sleep(0)

    async def stop(self) -> None:
        if self._bus is None:
            return
        for target, interface, member, path in (
            (self._adapter, "org.bluez.LEAdvertisingManager1", "UnregisterAdvertisement", ADV_PATH),
            (self._adapter, "org.bluez.GattManager1", "UnregisterApplication", ROOT),
            # The desktop's own agent becomes the default again.
            ("/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent", AGENT_PATH),
        ):
            try:
                await self._call(target, interface, member, "o", [path])
            except SystemExit as error:
                log.warning("%s", error)
        self._bus.disconnect()
