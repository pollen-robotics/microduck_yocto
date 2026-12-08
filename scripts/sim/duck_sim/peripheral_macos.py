"""The duck's GATT service on this Mac's own Bluetooth, through CoreBluetooth (PyObjC).

CoreBluetooth calls the delegate on a private dispatch queue; every callback is handed to the
asyncio loop. The phone's MTU is the subscribed central's `maximumUpdateValueLength`, and a
full transmit queue (`updateValue` returning NO) waits for `IsReadyToUpdateSubscribers`.

Not tested on a Mac by its author: the first run is the test.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import objc
from CoreBluetooth import (
    CBUUID,
    CBAdvertisementDataLocalNameKey,
    CBAdvertisementDataServiceUUIDsKey,
    CBATTErrorSuccess,
    CBATTErrorUnlikelyError,
    CBAttributePermissionsReadEncryptionRequired,
    CBAttributePermissionsWriteEncryptionRequired,
    CBCharacteristicPropertyNotify,
    CBCharacteristicPropertyRead,
    CBCharacteristicPropertyWrite,
    CBCharacteristicPropertyWriteWithoutResponse,
    CBManagerStatePoweredOn,
    CBMutableCharacteristic,
    CBMutableService,
    CBPeripheralManager,
)
from Foundation import NSData, NSObject
from libdispatch import DISPATCH_QUEUE_SERIAL, dispatch_queue_create

from duck_sim.peripheral import RPC_UUID, SERVICE_UUID, Handlers, chunks

log = logging.getLogger("corebluetooth")


class _Delegate(NSObject):
    """CBPeripheralManagerDelegate: forwards each callback to the asyncio loop."""

    def initWithForward_(self, forward: Callable[..., None]) -> "_Delegate":
        self = objc.super(_Delegate, self).init()
        self.forward = forward
        return self

    def peripheralManagerDidUpdateState_(self, manager: Any) -> None:
        self.forward("state", manager.state())

    def peripheralManager_didAddService_error_(
        self, manager: Any, service: Any, error: Any
    ) -> None:
        self.forward("added", error)

    def peripheralManagerDidStartAdvertising_error_(self, manager: Any, error: Any) -> None:
        self.forward("advertising", error)

    def peripheralManager_central_didSubscribeToCharacteristic_(
        self, manager: Any, central: Any, characteristic: Any
    ) -> None:
        self.forward("subscribed", central.maximumUpdateValueLength() + 3)

    def peripheralManager_central_didUnsubscribeFromCharacteristic_(
        self, manager: Any, central: Any, characteristic: Any
    ) -> None:
        self.forward("unsubscribed")

    def peripheralManagerIsReadyToUpdateSubscribers_(self, manager: Any) -> None:
        self.forward("ready")

    def peripheralManager_didReceiveReadRequest_(self, manager: Any, request: Any) -> None:
        self.forward("read", request)

    def peripheralManager_didReceiveWriteRequests_(self, manager: Any, requests: Any) -> None:
        self.forward("write", list(requests))


class CoreBluetoothPeripheral:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._handlers: Handlers | None = None
        self._manager: Any = None
        self._char: Any = None
        self._mtu = 23
        self._powered = asyncio.Event()
        self._added: asyncio.Future[Any] | None = None
        self._advertising: asyncio.Future[Any] | None = None
        self._ready = asyncio.Event()
        # Requests are answered in order: one task per kind, fed from the delegate.
        self._writes: asyncio.Queue[list[Any]] = asyncio.Queue()
        self._tasks: list[asyncio.Future[None]] = []

    def _forward(self, event: str, *args: Any) -> None:
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._on_event, event, *args)

    def _on_event(self, event: str, *args: Any) -> None:
        handlers = self._handlers
        if event == "state":
            if args[0] == CBManagerStatePoweredOn:
                self._powered.set()
            else:
                log.warning("Bluetooth is not on (state %s)", args[0])
                self._powered.clear()
        elif event == "added" and self._added is not None and not self._added.done():
            self._added.set_result(args[0])
        elif (
            event == "advertising"
            and self._advertising is not None
            and not self._advertising.done()
        ):
            self._advertising.set_result(args[0])
        elif event == "ready":
            self._ready.set()
        elif event == "subscribed" and handlers is not None:
            self._mtu = args[0]
            log.info("a phone subscribed (mtu %d)", self._mtu)
            self._spawn(handlers.subscribed())
        elif event == "unsubscribed" and handlers is not None:
            self._spawn(handlers.unsubscribed())
        elif event == "read":
            self._spawn(self._answer_read(args[0]))
        elif event == "write":
            self._writes.put_nowait(args[0])

    def _spawn(self, coroutine: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coroutine)
        self._tasks.append(task)
        task.add_done_callback(self._tasks.remove)

    async def _answer_read(self, request: Any) -> None:
        if self._handlers is None:
            return
        try:
            value = await self._handlers.read()
        except Exception as error:
            log.warning("read refused: %s", error)
            self._manager.respondToRequest_withResult_(request, CBATTErrorUnlikelyError)
            return
        value = value[request.offset() :]
        request.setValue_(NSData.dataWithBytes_length_(value, len(value)))
        self._manager.respondToRequest_withResult_(request, CBATTErrorSuccess)

    async def _drain_writes(self) -> None:
        while True:
            requests = await self._writes.get()
            result = CBATTErrorSuccess
            for request in requests:
                if self._handlers is None:
                    break
                try:
                    # CoreBluetooth does not say which kind of write a request was; an
                    # acknowledged write to btd keeps a refusal visible either way.
                    await self._handlers.write(bytes(request.value()), True)
                except Exception as error:
                    log.warning("write refused: %s", error)
                    result = CBATTErrorUnlikelyError
                    break
            # One answer for the whole batch, to its first request (Apple's rule).
            self._manager.respondToRequest_withResult_(requests[0], result)

    async def start(self, name: str, manufacturer_data: bytes, handlers: Handlers) -> None:
        # macOS does not let an app advertise manufacturer data; the duck's address travels
        # in net.status anyway, which is where the app learns it.
        del manufacturer_data
        self._loop = asyncio.get_running_loop()
        self._handlers = handlers
        delegate = _Delegate.alloc().initWithForward_(self._forward)
        queue = dispatch_queue_create(b"duck-sim.ble", DISPATCH_QUEUE_SERIAL)
        self._manager = CBPeripheralManager.alloc().initWithDelegate_queue_(delegate, queue)
        self._delegate = delegate
        await asyncio.wait_for(self._powered.wait(), 10)

        self._char = CBMutableCharacteristic.alloc().initWithType_properties_value_permissions_(
            CBUUID.UUIDWithString_(RPC_UUID),
            CBCharacteristicPropertyRead
            | CBCharacteristicPropertyWrite
            | CBCharacteristicPropertyWriteWithoutResponse
            | CBCharacteristicPropertyNotify,
            None,
            # As btd: reading or writing needs an encrypted link, so the phone bonds first.
            CBAttributePermissionsReadEncryptionRequired
            | CBAttributePermissionsWriteEncryptionRequired,
        )
        service = CBMutableService.alloc().initWithType_primary_(
            CBUUID.UUIDWithString_(SERVICE_UUID), True
        )
        service.setCharacteristics_([self._char])
        self._added = self._loop.create_future()
        self._manager.addService_(service)
        if error := await self._added:
            raise SystemExit(f"CoreBluetooth refused the service: {error}")

        await self._advertise(name)
        self._spawn(self._drain_writes())
        log.info("serving the duck's service on this Mac")

    async def _advertise(self, name: str) -> None:
        if self._loop is None:
            raise RuntimeError("start() first")
        self._advertising = self._loop.create_future()
        self._manager.startAdvertising_(
            {
                CBAdvertisementDataLocalNameKey: name,
                CBAdvertisementDataServiceUUIDsKey: [CBUUID.UUIDWithString_(SERVICE_UUID)],
            }
        )
        if error := await self._advertising:
            raise SystemExit(f"CoreBluetooth refused to advertise: {error}")

    async def rename(self, name: str) -> None:
        self._manager.stopAdvertising()
        await self._advertise(name)
        log.info("advertising as %s", name)

    async def notify(self, value: bytes) -> None:
        for piece in chunks(value, self._mtu):
            data = NSData.dataWithBytes_length_(piece, len(piece))
            while True:
                self._ready.clear()
                if self._manager.updateValue_forCharacteristic_onSubscribedCentrals_(
                    data, self._char, None
                ):
                    break
                # The transmit queue is full: CoreBluetooth calls back when it has room.
                await self._ready.wait()

    async def stop(self) -> None:
        if self._manager is not None:
            self._manager.stopAdvertising()
            self._manager.removeAllServices()
