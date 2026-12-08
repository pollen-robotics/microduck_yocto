"""Run a microduck-qemu dev image as a duck a phone can set up, pair with and drive.

    duck-sim <dir with the build's .wic(.zst) and Image--*.bin>

Starts QEMU with the image's simulation switches on (microduck-qemu-sim): the daemons use a
MuJoCo body on this computer (start `duck-body` from microduck_rl first), the VM gets a wifi
network that hands it this computer's LAN address, and its Bluetooth is bridged to this
computer's own (duck_sim.bridge). Linux; macOS is experimental (never
run on a Mac). QEMU must be on PATH.
"""

import argparse
import asyncio
import logging
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from duck_sim.bridge import Bridge

log = logging.getLogger("duck-sim")

BRIDGE_PORT = 9955
# What a phone on the LAN reaches: mediad's signalling, the secure gateway, btd's wifi lane.
LAN_PORTS = (8443, 9443, 9444)


def lan_address() -> str:
    """The address this computer's LAN sees. No packet is sent: UDP connect only routes."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return probe.getsockname()[0]


def find_one(directory: Path, pattern: str) -> Path | None:
    found = sorted(directory.glob(pattern))
    return found[-1] if found else None


def disk_image(directory: Path, persist: bool) -> tuple[Path, list[str]]:
    """The disk and its -drive options: the raw .wic, or a qcow2 overlay over it."""
    wic = find_one(directory, "*.rootfs*.wic")
    if wic is None:
        packed = find_one(directory, "*.rootfs*.wic.zst")
        if packed is None:
            raise SystemExit(f"no .wic or .wic.zst in {directory}")
        log.info("unpacking %s (9 GB, once)", packed.name)
        subprocess.run(["zstd", "-dq", str(packed)], check=True)
        wic = packed.with_suffix("")
    if not persist:
        # -snapshot: every write is dropped when QEMU exits, so each run starts fresh.
        return wic, [f"file={wic},if=virtio,format=raw", "-snapshot"]
    # The overlay keeps what the duck learns (its bond with the phone, its wifi) across runs.
    overlay = wic.with_suffix(".overlay.qcow2")
    if not overlay.exists():
        subprocess.run(
            ["qemu-img", "create", "-q", "-f", "qcow2", "-b", wic.name, "-F", "raw", str(overlay)],
            check=True,
        )
    return overlay, [f"file={overlay},if=virtio,format=qcow2"]


def accelerator() -> list[str]:
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if arm and sys.platform == "darwin":
        return ["-machine", "virt,highmem=on", "-accel", "hvf", "-cpu", "host"]
    if arm and os.access("/dev/kvm", os.R_OK | os.W_OK):
        return ["-machine", "virt,gic-version=3", "-accel", "kvm", "-cpu", "host"]
    # Emulated: about 20 s to boot on an x86 laptop, and the 50 Hz loop keeps up.
    return ["-machine", "virt", "-cpu", "cortex-a55"]


def qemu_command(args: argparse.Namespace) -> list[str]:
    directory: Path = args.image_dir
    kernel = find_one(directory, "Image*.bin")
    if kernel is None:
        raise SystemExit(f"no Image--*.bin kernel in {directory}")
    _disk, drive = disk_image(directory, args.persist)
    lan = args.lan or lan_address()
    forwards = ",".join(
        ["hostfwd=tcp:127.0.0.1:2222-:22"] + [f"hostfwd=tcp::{p}-:{p}" for p in LAN_PORTS]
    )
    cmdline = " ".join(
        [
            "root=PARTLABEL=rootfs_a ro",
            "console=ttyAMA0",
            # It oopses on virt (an SMC to Rockchip's TF-A).
            "initcall_blacklist=rockchip_drm_init",
            "swiotlb=0",
            # robotd opens plughw:aic3104, the board codec's name, as on a robot.
            "snd_usb_audio.id=aic3104",
            f"microduck.sim={args.body}",
            # shortcut: assumes a /24 LAN (home, most offices); read the interface's
            # prefix when one is not.
            f"microduck.lan={lan}/24",
        ]
    )
    audio = "coreaudio" if sys.platform == "darwin" else "pa"
    command = [
        "qemu-system-aarch64",
        *accelerator(),
        "-smp", "4",
        "-m", "1024",
        "-nographic",
        "-serial", f"file:{args.console}",
        "-kernel", str(kernel),
        "-append", cmdline,
        "-drive", drive[0],
        *drive[1:],
        "-device", "virtio-net-pci,netdev=net0",
        "-netdev", f"user,id=net0,{forwards}",
        "-object", "rng-random,filename=/dev/urandom,id=rng0",
        "-device", "virtio-rng-pci,rng=rng0",
        "-device", "qemu-xhci",
        # The VM's Bluetooth controller: the bridge connects here (duck_sim.duck).
        "-chardev", f"socket,id=bt,host=127.0.0.1,port={BRIDGE_PORT},server=on,wait=off",
        "-device", "usb-serial,chardev=bt",
    ]  # fmt: skip
    if not args.no_sound:
        command += ["-audiodev", f"{audio},id=snd", "-device", "usb-audio,audiodev=snd"]
    return command


def body_listening(port: int = 7801) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("image_dir", type=Path)
    parser.add_argument(
        "--persist",
        action="store_true",
        help="keep the duck's state across runs (a qcow2 overlay) instead of starting fresh",
    )
    parser.add_argument("--lan", help="this computer's LAN address (default: worked out)")
    parser.add_argument(
        "--body",
        default="10.0.2.2",
        help="where duck-body runs, as the VM sees it (default: this computer)",
    )
    parser.add_argument("--no-sound", action="store_true")
    parser.add_argument("--no-bridge", action="store_true", help="no Bluetooth for the phone")
    parser.add_argument("--adapter", help="Linux: which host adapter the bridge advertises on")
    parser.add_argument("--console", default="duck-console.log", help="the VM's serial console")
    parser.add_argument("--print", action="store_true", help="print the QEMU command and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    command = qemu_command(args)
    if args.print:
        print(" ".join(command))
        return
    if shutil.which(command[0]) is None:
        raise SystemExit(f"{command[0]} is not on PATH")
    if not body_listening():
        log.warning("no duck-body on 127.0.0.1:7801: robotd will wait for one")
    qemu = subprocess.Popen(command)
    log.info("QEMU started; console in %s; ssh -p 2222 root@127.0.0.1", args.console)
    try:
        if args.no_bridge:
            qemu.wait()
        else:
            asyncio.run(Bridge(f"tcp-client:127.0.0.1:{BRIDGE_PORT}", args.adapter).run())
    except KeyboardInterrupt:
        pass
    finally:
        qemu.terminate()
        qemu.wait()


if __name__ == "__main__":
    main()
