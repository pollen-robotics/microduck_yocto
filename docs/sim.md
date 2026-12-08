# A duck on your computer (Linux; macOS experimental)

Run a microduck image under QEMU, with a simulated body, sound, Bluetooth and wifi,
and use the phone app on it as on a robot: find it, pair, set up its wifi, drive it
and see through its eye. No dongle and no root; the daemon and the app are the ones
that ship.

Three programs run side by side, each in its own terminal:

| What | Where | Gives the duck |
|---|---|---|
| `duck-body` | microduck_rl | a body in MuJoCo: motors, IMU, camera |
| `duck-sim` | `scripts/sim` here | the VM, its sound, and Bluetooth through this computer's own |
| the app | your phone | the phone a user has |

## Once

**Packages** (Debian or Ubuntu; names differ elsewhere):

```sh
sudo apt install qemu-system-arm qemu-system-gui qemu-utils zstd
curl -LsSf https://astral.sh/uv/install.sh | sh
```

`qemu-system-arm` has `qemu-system-aarch64`, `qemu-system-gui` its PulseAudio sound
backend (PipeWire's PulseAudio server works too), `qemu-utils` the `qemu-img` that
`--persist` needs.

**Bluetooth**: bluetoothd running and powered on (`bluetoothctl show` says
`Powered: yes`), and your user allowed on its D-Bus API, which on Debian means the
`bluetooth` group:

```sh
sudo usermod -aG bluetooth "$USER"    # then log out and in again
```

**The body**: `git clone https://github.com/pollen-robotics/microduck_rl` (branch
`develop`) and `uv sync` in it.

**The image**: a `microduck-qemu` dev image from a Hugging Face Jobs build, in the
private `pollen-robotics/microduck-yocto-cache` bucket (`uvx hf auth login` with an
account in the org). Find the newest such build, then copy its kernel and disk:

```sh
uvx hf jobs ps -a --namespace pollen-robotics | grep microduck-qemu   # take a COMPLETED job id
JOB=6b17dc2bee3e16bc21b755ee
mkdir -p ~/duck-image && cd ~/duck-image
uvx hf buckets ls pollen-robotics/microduck-yocto-cache/deploy/$JOB/ | grep -E 'Image--|wic.zst'
uvx hf buckets cp hf://buckets/pollen-robotics/microduck-yocto-cache/deploy/$JOB/<Image--…bin> .
uvx hf buckets cp hf://buckets/pollen-robotics/microduck-yocto-cache/deploy/$JOB/<…dev….wic.zst> .
```

Take the image whose name has `microduck-image-dev-microduck-qemu`: the dev image has
password-less root ssh and the software encoder mediad needs without hardware.
`duck-sim` unpacks the `.wic.zst` the first time (9 GB).

## Every time

**1. The body**, in microduck_rl, first:

```sh
uv run duck-body --port 7801 --keyframe SIT --cameras a --camera-fps 30 \
  --scene src/mjlab_microduck/robot/microduck/scene_backlash.xml
```

A MuJoCo window opens with the duck sitting. It serves one VM and exits when that
VM goes away: start it again before each `duck-sim`.

**2. The duck**, in `scripts/sim` of this repo:

```sh
uv run duck-sim ~/duck-image
```

It works out this computer's LAN address, starts QEMU and then the Bluetooth bridge.
The duck boots in about 30 s on an x86 laptop (the CPU is emulated), says hello on
your speakers, and the bridge logs `advertising as duck-sim`. It stays sitting in
the MuJoCo window until the app wakes it, as a robot out of the box. The VM's console goes to `duck-console.log`; a shell is
`ssh -p 2222 root@127.0.0.1`.

Options worth knowing:

- `--persist` keeps what the duck learns (its pairing, its wifi, a rename) across
  runs, in a `.overlay.qcow2` beside the image. Without it every run starts fresh,
  as a new robot out of the box.
- `--lan <address>` when the address it works out is the wrong one (a VPN that
  takes the default route).
- `--no-sound`, `--no-bridge`, and `--print` to see the QEMU command and stop.

**3. The phone**, on the same wifi network as this computer:

1. In the app, set up a new duck: **duck-sim** is in the list. The PIN is `000000`
   (the factory one; the VM has no label).
2. **Connect it to wifi**: the duck sees one network, **Duck Sim**; its password is
   `quackquack`.
3. The duck is now on your LAN, at this computer's address: **Drive** shows its eye
   and walks it.

**Stop** with Ctrl-C in the `duck-sim` terminal: the bridge stops advertising, QEMU
stops, and the body exits by itself. (Ctrl-C prints a `KeyboardInterrupt` traceback
for now; nothing is left behind.)

## What is real and what is not

Real: the image, its kernel and every daemon, unchanged; btd's Bluetooth service,
pairing and session; configd joining a WPA2 network through NetworkManager; mediad's
WebRTC session; robotd's 50 Hz loop and the sounds it plays.

Stand-ins: the body and camera (MuJoCo); the wifi network (`mac80211_hwsim` and an
access point inside the VM, whose DHCP hands the duck this computer's LAN address,
so a phone reaches it through QEMU's forwarded ports 8443, 9443 and 9444); the radio
(`duck-ble-bridge` advertises the duck's service from this computer and replays the
phone's requests to btd over a virtual controller). So the phone bonds with this
computer, not with the duck, and radio timing is this computer's.

How it works, in more depth: `microduck-qemu-sim` (the image side, off unless the
kernel command line asks) and `scripts/sim/duck_sim` (the host side), whose module
docstrings say what each part does and why.

## When it does not work

- **No duck-sim in the app.** Check the bridge logged `advertising as duck-sim`.
  `bluetoothctl show` must say `Powered: yes`; a desktop that switched Bluetooth off
  (rfkill) blocks it.
- **"Lost the Bluetooth connection" after you restarted `duck-sim`.** The phone
  still holds the old link: switch the phone's Bluetooth off and on.
- **An old duck in My ducks** (from another run, under another name): it is the
  same computer. Tap it and the app learns the new name, or remove it and set up
  again.
- **"Connect it to wifi" works but Drive shows no video.** The phone must be on the
  same network as this computer, and this computer's firewall must let TCP 8443, 9443
  and 9444 in.
- **robotd unhealthy, "no robot on the motor bus".** The body is not running, or it
  exited with the previous VM: start `duck-body` again.
- **The app stops answering after a daemon update or `systemctl restart btd`.** The
  link survives a btd restart but the app does not log in again; go back to My ducks
  and open the duck again. (A board behaves the same; an open issue.)

## macOS (experimental)

`duck-sim` has a macOS side (HVF acceleration, CoreAudio sound, a CoreBluetooth
peripheral for the bridge), but it has never run on a Mac: expect to debug it.
The steps should be the ones above, with `brew install qemu zstd uv` for the
packages and no `bluetooth` group; macOS asks once whether the terminal may use
Bluetooth, answer Allow. Report what breaks.

Not covered here: U-Boot and A/B slots, the robot's own radios, the real camera,
the NPU and the hardware encoder. Those need a board.
