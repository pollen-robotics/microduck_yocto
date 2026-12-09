# microduck_os — working notes for agents

Yocto OS image for the microduck robot (RK3566, Rockchip vendor BSP 6.1).
See `README.md` for what this is and how to build it; this file is about *how to
work in here*.

Workspace-level conventions live in `../../AGENTS.md`.

## The one rule: verify, don't assume

Almost every bug in a Yocto layer is a wrong assumption about an upstream layer —
a branch that doesn't exist, a recipe named differently, a variable set somewhere
you didn't look. This repo already has a scar for each:

- `poky` has **no `wrynose` branch** (it stops at `walnascar`), which is why we
  use `openembedded-core` + `bitbake` separately. The distro does not use poky's
  conf either (no meta-yocto): `microduck.conf` stands on oe-core's defaults.
- meta-rockchip sets neither `RK_UBOOT_SPL` nor `RK_UBOOT_CFG` in any machine
  conf, so its only tested U-Boot path is the Rockchip Miniloader with generic
  `rk3568_defconfig` — not what radxa's defconfig expects.
- `u-boot-rockchip`'s `SRC_URI` has a **second** git entry (`rkbin`, with
  `destsuffix=rkbin`) that `make.sh` requires. Replacing `SRC_URI` wholesale
  silently drops it and breaks the build.
- `linux-rockchip.inc` assembles its defconfig with
  `cat rockchip_linux_defconfig ${RK_SOC_FAMILY}_linux.config > ... || true` —
  **but only if `KBUILD_DEFCONFIG` is not already a file in the tree**, and
  `rockchip-common.inc` sets it to `rockchip_linux_defconfig`, which every
  Rockchip tree has. So that step never ran: we got the tree's family-wide
  defconfig alone, and **no SoC-specific config override was ever applied**.
  Nor can it be fed: with `KBUILD_DEFCONFIGS` set it writes an *empty*
  defconfig (a `$CONFIGS` typo, and the variable is not exported). The kernel
  is now Armbian's tree with radxa's defconfig installed into it by our own
  prefunc (`linux-rockchip_6.1.bbappend`). Never trust the effective kernel
  config from the defconfig name — read `${B}/.config` after `do_configure`.
- **Name a bbappend after the upstream *filename*, not the recipe's version.**
  `_%.bbappend` matches `<name>_<version>.bb`. meta-rockchip's U-Boot recipe file
  is `u-boot-rockchip.bb` with `PV` set *inside* it, and meta-rauc's config recipe
  is `rauc-conf.bb` — for both, the correct append has no `_%`. An unmatched
  bbappend is not ignored; it fails the entire parse with `ERROR: No recipes in
  default available for: <path>`. This has now cost two builds. `ls` the upstream
  directory before you name the file.
- **Never put `${WORKDIR}` in `S` at all** — not `${WORKDIR}/git`, and not
  `${WORKDIR}/sources` either. The pinned oe-core's `do_qa_unpack`
  (`insane.bbclass:1448`) checks the *unexpanded* value and fails any `S` that
  contains `${WORKDIR}`, whatever it expands to. It also fails
  `S = "${UNPACKDIR}/git"` on a git recipe. For a git recipe, omit `S`: the
  fetcher unpacks to `${UNPACKDIR}/${BP}`, which bitbake.conf's default already
  points at. For loose `file://`/`https://` files, use `S = "${UNPACKDIR}"`, the
  idiom oe-core's own `systemd-conf` and `base-files` use. The narrower wording
  this rule used to have let `microduck-policies` through review with
  `${WORKDIR}/sources`, and `main` failed every build from 2026-09-21 to
  2026-09-25 on it.
- `do_patch` is a **Python** task (patch.bbclass). `do_patch:append() { ... }`
  with a shell body makes bitbake parse shell as Python and fail with a
  `TabError`. Use `do_patch[postfuncs] += "your_shell_func"`.
- meta-rockchip's `wrynose` branch does not always match oe-core's `wrynose` tip.
  It has been wrong twice: the `xserver-xorg` fork tag, and the above. Treat it as
  the least trustworthy layer here.
- **Vendor U-Boot finds the kernel by GPT partition *name*, and the name is
  `boot`.** Its environment carries `name=boot,size=32M,bootable` and a `bootcmd`
  of `boot_android ...;boot_fit;bootrkp;run distro_bootcmd;`. Rename that
  partition and the card flashes perfectly, verifies perfectly, and never loads a
  kernel — no wifi, no BLE, looks dead. It cost a flash. `docs/agents/rauc.md`.
  That chain is no longer run: our boot script boots the kernel in the chosen
  slot, which it finds by partition GUID, not number (`docs/agents/rauc.md`).
  **But `boot` must stay**, because U-Boot reads its *own* DTB from it at init.
  Without it a fresh flash still boots, with no `serial-number` (beta,
  2026-11-10). So since 2026-11-10 `boot` is 4 MiB and holds only that DTB, no
  kernel; a fresh flash of it has the serial back (verified the same day).
  Testing it on a board that already
  ran hides this: the serial survives in U-Boot's saved environment. Only a
  fresh flash shows it. (#98 removed `boot` and a fresh flash then reset
  before Linux; that build's cause was never found, and it was reverted.)
- **Never name an image file in a wks comment.** meta-rockchip's `do_fixup_wks`
  greps the whole wks for `[^=]*\.img`, comments included, splits each match into
  words, and deletes every line holding `file=<word>` for a word that is not a
  deployed file. A comment saying "every boot ... boot" followed by the image
  name deleted the `boot` partition line itself: two builds came out with no
  `boot` and nothing in any log (2026-11-10). `check-wks-layout.py` refuses it.
- **In Loader mode, `rkdeveloptool rl` returns `0xCC` past 32 MiB.** Vendor
  U-Boot's rockusb refuses reads beyond `RKUSB_READ_LIMIT_ADDR` (`cmd/rockusb.c`)
  and fills the buffer instead; writes are not limited. It reads exactly like
  a flash that never landed, and was taken for one. Read a rootfs from Maskrom.
- **A build target picks the image.** `HFJOB_TARGET=microduck-bundle` builds
  whatever `RAUC_SLOT_rootfs` names and nothing else; when that was the prod
  image, the result was a card with no password-less root that answered ping
  and could not be logged into. Check the `.wic` filename before flashing.

So before adding a recipe or a bbappend that leans on meta-rockchip or oe-core,
go read the thing you are leaning on. `git ls-remote`, the GitHub contents API
and `https://git.openembedded.org/<repo>/plain/<path>?h=wrynose` are all cheap
and answer these in seconds.

**When something cannot be verified, say so in the file.** Do not write a
confident comment over a guess.

## Deeper notes

Topics too long for this file, each a list of things that bite:

- `docs/agents/rauc.md` — A/B updates: the partition table, why `boot` cannot be
  renamed, `bootloader=noop`, the signing key, what "user data survives" means.
- `docs/agents/hawkbit.md` — automatic fleet updates: why `microduck-osupdate`
  installs what hawkBit assigns instead of `rauc-hawkbit-updater`, a robot's
  identity and token, the rollout filters a stable rollout must have.
- `docs/agents/hf-jobs.md` — building on HF Jobs: why every job reported
  `ERROR` for a week (`bash -lc` + `.bash_logout` + `set -e`) and the probe
  technique that found it, verifying an artifact before flashing, what is
  blocked for an agent.
- `docs/agents/beta-board.md` — the custom PCB's first spin (`microduck-beta`):
  how it differs from the Zero 3W, flashing its eMMC over USB-C, the order to
  bring it up in, and why its DTS is a claim to check rather than a fact.
- `docs/agents/zero3-board.md` — the Zero 3W stand-in: which wifi module it
  has, its U-Boot, the AIC8800's Bluetooth (`hciattach`, rfkill twice) and the
  gamepad-pairing workaround.
- `docs/agents/daemon-recipe.md` — why each line of `microduck-daemon_*.bb`
  is there: the pin, the bmi088 git dep, users and groups, the release tree,
  the package splits, every runtime dependency. The recipe keeps only pointers.
- `docs/agents/kernel.md` — the kernel append: why Armbian's tree with radxa's
  DTS and defconfig, the CVE backports, the DTB-only `boot.img`, the board patches.
- `docs/agents/media.md` — the GStreamer plugins the image installs and how
  to re-measure them, the MPP/RGA device permissions, the MPP encoders that
  only exist on hardware.
- `docs/agents/gst-tracers.md` — measuring the media pipeline (dev image): why
  `mediad` needs `RUST_LOG=gst=debug` and a WebRTC consumer before tracers say
  anything, why the CSV tracers never write from inside it, and the measured
  capture-to-WebRTC latency breakdown.

## Layer pins

`kas/microduck.yml` pins every upstream layer to an explicit `commit:` next to
its `branch:`. Never drop the commit and float on a branch — the whole point of
choosing Yocto over `reachy_mini_os`'s pi-gen build is that a build is
reproducible. `reachy_mini_os` pins its kernel with apt `Pin-Priority: -1`
because a point release broke BLE; we should not recreate that failure mode.

To bump a pin: change `commit:`, build, and note what moved in the commit
message.

## Where things go

```
kas/microduck.yml         layer pins + build config. NO absolute paths.
kas/local.env             per-host paths, as env vars, git-ignored (see below).
meta-microduck-distro/conf/distro/microduck.conf
                          what the robot runs: DISTRO_FEATURES, init, network
                          stack, default services, BBMASK. Not local_conf_header,
                          which is for build-host behaviour only (rm_work, fetch).
meta-microduck-bsp/conf/machine/microduck-zero3.conf
                          the Radxa Zero 3W stand-in board.
meta-microduck-bsp/conf/machine/microduck-beta.conf
                          the beta board, the custom PCB's first spin.
meta-microduck-bsp/recipes-kernel/linux/files/rk3566-microduck-beta.dts
                          its whole device tree, copied into the kernel tree at
                          build time (MICRODUCK_BOARD_DTS).
kas/beta.yml              compose last to build the beta board.
meta-microduck-bsp/conf/machine/microduck-face-board-v1.conf
                          the beta with the V1.0 face board: beta overrides +
                          a DTS that includes the beta's (docs/agents/beta-board.md).
kas/face-board-v1.yml     compose last to build it.
meta-microduck-bsp/conf/machine/include/microduck-common.inc
                          anything shared with the future custom PCB.
```

Three layers, split the way `yocto-check-layer` requires (one layer cannot be
both DISTRO and BSP):

- `meta-microduck-bsp`: what is true because of the *board*: machine confs,
  kernel, U-Boot, radio drivers and attach, board support (fan, USB gadget,
  audio routing, reboot voltage, camera tuning), the partition layout
  (`files/wic`), SoC multimedia pins (MPP, gstreamer-rockchip).
- `meta-microduck-distro`: `conf/distro/microduck.conf` only.
- `meta-microduck`: the robot's software: images, packagegroups, the daemon,
  policies, ONNX Runtime, the RAUC bundle and config, data partition, media.

A recipe that would make sense on a different board goes in `meta-microduck`.
So does anything that needs a daemon's user or group, even when it names a
board device (the face-LED, NFC and ToF udev rules): the BSP layer must not
depend on the software layer, and `yocto-check-layer` fails it if it does.

Paths are **environment variables in `kas/local.env`, not `local_conf_header`
entries.** kas-container bind-mounts `KAS_BUILD_DIR`, `DL_DIR` and `SSTATE_DIR`;
a path written into `local.conf` names a host directory the container cannot see,
so the build fails or silently writes somewhere useless. `TMPDIR` needs no
setting — it defaults to `$KAS_BUILD_DIR/tmp`, which is already mounted.

The machine conf is deliberately thin over meta-rockchip's `rk356x.inc`. The
custom PCB is now exactly that: `microduck-beta.conf` plus its own DTS,
reusing `microduck-common.inc` — so put board-specific things in the
machine conf and shared things in the include, not the other way round.

Never commit a host's `kas/local.env`. Paths are the
only thing that may differ between hosts; anything else belongs in
`microduck.yml` (build behaviour) or the distro conf (the rootfs).

## Hardware constraints that shape recipes

- **UART2 is contested.** `MICRODUCK_MOTOR_UART` in `microduck-common.inc`
  switches UART2 between the serial console and `robotd`'s Dynamixel bus. It
  defaults to `1` (motors) since 2026-09-10, and only a machine conf can set it:
  the kernel recipe and `SERIAL_CONSOLES` never see an image recipe's value.
  Through bring-up it was `0`, but
  no UART adapter was ever attached to read that console and `robotd` needs
  `/dev/ttyS2`. Note it only silences *Linux* — U-Boot's
  `CONFIG_DEBUG_UART_BASE` is UART2 too, so U-Boot still prints onto the motor
  wires at power-on. And when its boot script stops (no slot with a bootable
  kernel left), U-Boot sits at its prompt *reading* UART2: anything on the bus
  is taken as typed commands. Nothing drives the bus then (no `robotd`, and the
  servos only answer), but never leave a board stopped there with a servo
  master attached.

  Setting the flag is **two halves**, and the kernel fragment alone does
  nothing. `motorbus.cfg` turns `CONFIG_FIQ_DEBUGGER` off, which frees the
  driver; a dts patch enables `&uart2` and disables the `fiq_debugger` node,
  which frees the hardware. Rockchip's `rk3568-linux.dtsi` leaves `&uart2`
  disabled and assigns UART2 to the debugger, so with only the fragment the
  board came up with neither `ttyFIQ0` nor `ttyS2`.
- **Bluetooth needs `hciattach`, never `btattach`.** The AIC8800's BT is HCI
  over **uart1** (`/dev/ttyS1`, 1500000) — a different port from the motor bus.
  `btattach` produces an `hci0` that transmits and never receives, which reads
  exactly like dead silicon and is not; `hciattach -n -s 1500000 /dev/ttyS1 any
  1500000 flow` works, because `-s` sets the speed before the line discipline
  attaches. rfkill must be cleared **twice** — BlueZ adds a second, blocked
  rfkill node for `hci0` once the adapter exists. `aic8800-bt-attach.service`
  does all of this; `bt_test` (dev image) is the vendor tool that talks to the
  chip directly when you need to tell hardware faults from stack faults. Full
  writeup in `docs/agents/zero3-board.md`.
- **No RTC.** `updaterd`'s preflight check exists because a 1970 clock fails TLS
  with an opaque error. Anything that fetches over HTTPS depends on timesyncd
  working. Verify with `timedatectl`; do not assume.
- **The image must stay lean.** Dev headers belong in the SDK
  (`-c populate_sdk`), not on the robot. `reachy_mini_os` ships
  `build-essential`, `gdb` and four `gstreamer*-dev` packages on the device
  purely because PyGObject compiles on-target; do not repeat that.

## Working with microduck_daemon

The daemon is a **separate repo** (`../../microduck_daemon/`) and cross-compiles
on its own via `cargo board`. Do not add a Yocto recipe step to someone's
edit-test loop:

1. Pure-Rust change → `cargo board`, rsync to the board. No Yocto involved.
2. Links native libs (`mediad` against GStreamer/MPP) → Yocto SDK.
3. Iterating on a recipe already in the image → `devtool modify` /
   `devtool deploy-target`.

Three recipe constraints, all load-bearing:

- `rustls` resolves to the **`aws-lc-rs`** provider, whose build script invokes
  CMake → the recipe needs `cmake-native`. No OpenSSL in the *Rust build* --
  the rootfs has it regardless, via `ssh-server-openssh`.
- `serialport` must keep `default-features = false`. Its `libudev` feature needs
  a pkg-config sysroot the cross-build does not have and breaks the aarch64 build
  outright. `grep -c libudev Cargo.lock` should stay `0`.
- **Anything the daemon's install scripts fetch, the image has to provide.**
  `hooks/postinstall` and `scripts/install.sh` are where a provisioned Armbian
  board gets its policies, its duck detector and its voice bank; an image
  installs through neither, so on this image nobody ever ran them. Two have
  already cost a board: ONNX Runtime, looked for in a directory the recipe did
  not write (`recipes-microduck/onnxruntime`), and the policy set, whose absence
  makes `robotd` report `unhealthy` and every attempted update roll back
  (`docs/agents/daemon-recipe.md`, "Policy set").
  So when reading a daemon release, read `hooks/postinstall` for what it does to
  a board, not just the units it installs — and give the scripts themselves what
  they ask for: they are POSIX shell and fetch with `curl`, which the daemon
  recipe therefore pulls in.

And the **paths** and one rule that the image now depends on, so a daemon change that moves
any of them breaks A/B without touching a single Yocto file:

- `/var/lib/robot` is a **mount point** for the persistent `data` partition.
  Everything a user adds — `POLICY_LIBRARY`, the sound bank,
  `StateDirectory=robot/*` — lives under it and survives a slot switch *because*
  it lives there. Anything that must persist goes under this root; nothing that
  renames across it and the rootfs is atomic.
- `/opt/robot/daemon` stays **on the rootfs**, on purpose. It is core: replaced
  by the image, reseeded on flash, converged by `updaterd` on the dev image only.
  The shipping image's `/` is read-only, so there the daemon is the image's and
  `updater.toml` pins it (`docs/agents/rauc.md`, "Read-only rootfs"). Do not move
  it to `/var/lib/robot` to "make it persist" — that would let a slot switch and a
  daemon update disagree about which release is installed.
- **Nothing may write to `/` at runtime on the shipping image.** A new service
  that keeps state puts it on data (`/var/lib/robot`) or in RAM; the dev image's
  `/` is writable, so only a candidate bundle on a board shows the mistake.
- `/var/lib/robot/updater/update.lock` is the lock `updaterd` holds for a
  daemon install, rollback or select, from download to health check, and
  `microduck-osupdate` holds it through an OS update until it asks for the
  reboot. The directory is `state_dir` in the daemon's `deploy/updater.toml`.
  It has to stay a `flock` there: an `fcntl` lock does not conflict with one,
  so the two would quietly overlap again.

Also: the daemon recipe is **pinned**, bumped by `scripts/bump-daemon.sh` in a
commit (README.md, "Which daemon the image seeds"), and `SRCREV_daemon` is a **release** commit, never
`main` — the manifest's `source_revision`. Same version string on different code
is how `updaterd` decides there is nothing to do.

**When you bump `SRCREV_daemon`, check mediad's GStreamer elements against
`packagegroup-microduck-media`.** The image installs only the plugins mediad
loads, by name, not the whole plugin sets. A daemon release that starts using a
new element (audio, an overlay, another encoder) still builds, and mediad then
fails on the robot with "no element ...". Read the release's
`ElementFactory::make` calls in `mediad/src`, and for anything new add its
plugin's package to the packagegroup and its plugin name to the list in
`tests/cukinia/cukinia.conf`. `docs/agents/media.md` says how the list was
measured and how to measure it again. CI then checks it under QEMU on every
build; run `scripts/board-test.sh` on a board too (README, "Testing an image on
a board").

**The same goes for every path, unit or port `tests/cukinia/` checks.** Moving
one without its test breaks only the hardware checks, which CI's QEMU run skips
(#173 moved the duck detector and the NPU check failed on every board): grep
`tests/cukinia/` for what you touched, and add a check for anything new
(README, "Contributing").

## Comments

Default: no comment. Add one only for the *why* a reader would otherwise
"fix", in one to three lines, in recipes, confs and scripts alike. Never what
the next line does. Investigations, measurements and history go in the commit message or
`docs/agents/`, and the comment points there. When touching a recipe, trim its
long comments in the same change.

## Commits

Per the workspace convention, no `Co-Authored-By:`. Use a single
`Assisted-by: Claude:<model-id>` trailer.

The checks that matter before pushing: bitbake parses, the target still builds,
and — if the wks changed — `scripts/check-wks-layout.py` says `layout ok`. That
last one runs in 0.1 s and has caught two mistakes a build would have taken 50
minutes to report.

oelint-adv must be clean too; CI runs it on every push and PR
(`.github/workflows/oelint.yml`), in seconds:

    uvx oelint-adv==9.11.2 $(git ls-files 'meta-microduck*' | grep -E '\.(bb|bbappend|bbclass|inc|conf)$')

It runs only the rules in `.oelint-rules.json`; `.oelint.cfg` says why. A
finding that is intended gets `# nooelint: <rule id>` on the line above it and a
comment saying why, as in `microduck-image-dev.bb`.

Anything that changes the partition layout or the bootloader goes on a branch in
its own worktree, never straight to `main`: `main` is what a colleague flashes,
and every push to it costs a ~50-minute CI build.
