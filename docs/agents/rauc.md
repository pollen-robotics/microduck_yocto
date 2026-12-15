# A/B updates with RAUC — what an agent needs to know

Where it stands; `README.md` has the overview, and this is the list of things
that will bite you.

| stage | what | state |
|---|---|---|
| 1 | RAUC userspace, signed verity bundles, install to the inactive slot | verified on hardware 2026-09-18 |
| — | `data` partition at `/var/lib/robot`, wifi profiles on it | verified on hardware 2026-09-21 / 2026-09-29 |
| 2a | writable U-Boot environment, `fw_setenv` from Linux | verified on hardware 2026-09-25 |
| — | first 16 MiB moved to Rockchip's layout | verified on hardware 2026-09-25 |
| 2b | U-Boot picks the slot, `bootloader=uboot` | verified on hardware 2026-09-29: A→B, boot B, rollback to A |
| — | kernel and DTB in the slot | verified on hardware (Zero 3W): kernel update and rollback |
| — | OS updates from a published channel (`microduck-osupdate`) | verified on hardware (Zero 3W): install from the list, switch back |
| 3 | move the daemon hooks' OS work into the image; `updaterd` keeps the daemon binaries | not started |

The bundle wraps the dev image (`RAUC_SLOT_rootfs` in
`recipes-core/bundles/microduck-bundle.bb`); switch it to `microduck-image`
before shipping. U-Boot itself is not in a slot.

## The partition table is load-bearing, and one name is not ours

`meta-microduck-bsp/files/wic/microduck-ab.wks.in`. Every partition has an explicit
`--offset` and `--fixed-size`, so wic fails rather than shifting anything. A
bundle built against one layout writing into another is the failure this prevents.

**The kernel partition is named `boot`, not `boot_a`, and you cannot rename it.**
Vendor U-Boot finds the kernel by GPT partition name — its environment carries
`name=boot,size=32M,bootable` and `bootcmd=boot_android ...;boot_fit;bootrkp;run
distro_bootcmd;`. Called `boot_a`, the card flashes perfectly, RKNS is at sector
64, a valid `ANDROID!` image sits in the slot, and the board never loads a kernel:
no wifi, no BLE, looks dead.

That was the vendor chain. Ours no longer runs it (next section), **but `boot`
must still exist, holding U-Boot's own device tree.** Vendor U-Boot reads it at
init (`init_kernel_dtb()`, long before the boot script), from the `rk-kernel.dtb`
entry of the Rockchip resource section, and sets itself up from it. Without it,
it falls back to a generic built-in tree that cannot reach the OTP, so
`rockchip_set_serialno()` (`arch/arm/mach-rockchip/board.c`) gets no serial. Measured on a beta,
2026-11-10: a fresh flash with no `boot` booted, with no
`/proc/device-tree/serial-number` and an empty `serial#`. The serial feeds the USB
gadget's MACs (`microduck-usb-gadget`: the same on every robot without it) and the
Zero 3W's robot identity (`robotd-params`).

Not the Wi-Fi MAC, though it looked like it: the chip's permanent address is fixed
(`ip link` shows it as `permaddr`), and what changes on every boot of a fresh flash
is NetworkManager's random scanning MAC (`addr_assign_type` 3), used while no Wi-Fi
network is configured, with or without `boot`.

**Test this from a fresh flash only.** Our bootcmd's `saveenv` stores `serial#`
in the environment with everything else, so a board that once booted with `boot`
keeps its serial after `boot` is zeroed or deleted. Two such tests passed before
the fresh flash showed the loss.

So `boot.img` is the Android header plus the resource section, **with no
kernel**: the kernel recipe rebuilds it with an empty kernel
(`microduck_boot_img_dtb_only`), about 0.2 MiB in a 4 MiB partition. Verified on
a fresh flash of a beta (2026-11-10, build 6af2f3c3): `serial-number` and `serial#`
back (the same value the board had before), the USB MAC back to its old value, and
then an update into slot B, `reboot loader`, and a slot with no kernel given up
on in favour of the other. (#98 removed
`boot` entirely and a fresh flash reset before Linux; that build also hard-coded
the slot numbers, and its cause was never found. Reverted in #105.)
`check-wks-layout.py` fails a wks without `boot`.

**The 2026-11-09/10 layout** dropped `boot_b` (reserved for a kernel A/B that
never came: the kernel moved into the slots instead), shrank `boot` to 4 MiB with
no kernel, kept the slots at 48 MiB (20..48 MiB unallocated), made them 4 GiB,
and made `data` 1 GiB in the image, grown to the end of the disk on first boot by
`microduck-data-grow` (`recipes-core/microduck-data`). The slot size is the
ceiling for every OS update a shipped robot takes; the table never changes after
flashing.

## The kernel is in the slot (2026-10-16)

Each rootfs carries `/boot/Image` and `/boot/microduck.dtb` (a symlink to the
machine's DTB, so one bootcmd serves both boards). After picking the slot,
U-Boot's script `ext4load`s both from that slot's partition and `booti`s them.
So a bundle carries the kernel, DTB and modules together, and a kernel or
toolchain change is an ordinary update instead of a reflash. Rockchip's chain is
not run at all (since 2026-11-10; before, a slot without a kernel fell through to
it and to the `boot` partition's kernel, which did not match the slot's modules;
`boot` now has none).
A slot whose kernel does not load or boot has its counter zeroed and the board
resets onto the next slot in `BOOT_ORDER`; with that slot alone in `BOOT_ORDER`
U-Boot stops instead of looping, and a power cycle tries again. With no kernel in
either slot it gives up on the first, marks it (`rauc_nokernel` in the
environment), and stops on the second rather than reset into "no slot has attempts
left" and round again for ever. Traps:

- **By GUID, not label or number.** `ext4load` takes `mmc <dev>:<part>`, and this
  U-Boot has no `part number`, so the script walks partitions 1-12 with
  `part uuid` and takes the one whose GPT partition GUID is the slot's (fixed in
  the wks: `614e0000-…` for A, `614e0001-…` for B). The numbers differ between
  layouts (6/7 with `boot` and `boot_b`, 5/6 now, 4/5 on a card flashed by a
  #98 build); looking them up keeps one U-Boot right on all of them, so `flash-emmc.sh
  recover` with a new U-Boot still boots an older card. No GUID found means no
  partition is guessed: the slot is handled as one without a kernel.
  `check-wks-layout.py` compares the GUIDs in the wks with the boot script, and
  `test-uboot-bootcmd.sh` runs every layout.
- **The bundle hook checks the bootcmd U-Boot will run**, from `fw_printenv`, not
  the U-Boot binary: a saved environment keeps its bootcmd, and a card that kept
  an old environment would boot the `boot` partition's kernel against the slot's
  new modules. It refuses with "reflash it".
- **`booti` still gets Rockchip's DTB fix-ups and the `/chosen/bootargs` merge**:
  they live in `image_setup_libfdt()`, the generic path, not in `bootrkp`. What
  goes are the `androidboot.*` arguments, which nothing here reads. Check
  `/proc/cmdline` on hardware anyway after touching this.
- `scripts/test-uboot-bootcmd.sh` covers it with a real ext4 card image (symlinks
  included) and a stubbed `booti`.

**`uboot_env` is written at flash time** (#24): the wks rawcopies
`u-boot-initial-env.bin` (oe-core's `UBOOT_INITIAL_ENV_BINARY`, 32 KiB) into it.
It used to be a hole, which `bmaptool` never writes, so a reflashed card kept the
previous card's environment: its `BOOT_ORDER`, and its saved bootcmd.

`scripts/check-wks-layout.py` catches overlaps, unplaced partitions, line
continuations and artifacts that no longer fit, in 0.1 s. Run it before any
build that touches the wks. It is keyed by `--part-name`, so it moves with renames.

`--fixed-size` on idblock is a **bound, not a size**. idblock has no GPT entry,
so wic cannot detect it overlapping anything, and `uboot_env` starts 32 KiB past
the bound. Do not remove it because "nothing reads its length".

## Where RAUC's files are on wrynose

`system.conf` and the keyring install to **`/usr/lib/rauc/`**, not `/etc/rauc/`.
meta-rauc moved them in wrynose; most RAUC docs and the upstream `rk-rauc-demo`
still say `/etc`. The keyring `path=` in system.conf must be absolute.

Config adaptations go in `rauc-conf.bbappend`, not `rauc_%.bbappend`.

## Two things the machine conf used to get wrong about RAUC

- **RAUC does not need `CONFIG_BOOTCOUNT_LIMIT`.** `grep -ri bootcount` over
  RAUC's own docs returns nothing. The retry counter is `BOOT_<slot>_LEFT`, a
  plain env variable our own boot script decrements. What the `uboot` backend
  genuinely needs is a writable environment (`CONFIG_ENV_IS_IN_*`),
  `CONFIG_CMD_SETEXPR`, and `fw_printenv`/`fw_setenv` + `/etc/fw_env.config`.
- **`BOOT_<slot>_LEFT` is hex.** `g_ascii_strtoull(..., 16)` in
  `src/bootloaders/uboot.c`. The stage 2 boot script must say `0x${BOOT_A_LEFT}`.
  A bare `test ${BOOT_A_LEFT} -gt 0` is wrong from 10 upward and for A–F.

Still true from that note: Rockchip's `CONFIG_SPL_AB`/`CONFIG_AVB_LIBAVB_AB` is a
*different, conflicting* A/B mechanism. Do not enable both.

## Stage 2: how the kernel cmdline is actually built, and the trap in it

Read before touching bootargs. All of this is vendor U-Boot 2017.09 at the SRCREV
meta-rockchip pins, read at that exact ref.

**The env var `bootargs` is the single accumulator, and the DT does not win by
being the DT — it wins by being merged last.** Three sources fold into one var:

1. `boot.img`'s header cmdline is appended to env `bootargs`
   (`common/image-android.c:241-259`).
2. `boot_android` assembles its cmdline starting from env `bootargs` as chunk 0
   (`common/android_bootloader.c:403-405`), then writes the result back with
   `env_update` (`:1370-1371`).
3. The DTB's `/chosen/bootargs` is read out and merged *into the env var*
   (`arch/arm/mach-rockchip/board.c:1300-1333`), and the final env value is what
   `board_fdt_chosen_bootargs()` returns as the kernel's cmdline (`:1372-1376`).

So a boot script setting `bootargs` **does** reach the kernel. That is the good
news and it means one `boot.img` can serve both slots.

**The trap: `env_update()` replaces a same-key argument, it does not append.**
`cmd/nvedit.c:406-535` tokenises both strings on spaces, splits each on `=`, and
on a matching key calls `env_replace` (`:511-513`). So if the DTB's
`/chosen/bootargs` carries a `root=` — ours does — it **silently overwrites the
`root=` a boot script set**, with no error from either side. The guard that strips
the DT's `root=` (`board.c:1328`) is compiled only under `CONFIG_ANDROID_AB`,
which `rk3568_defconfig` does not set. This is why "set bootargs in boot.scr" is
not on its own a design.

Three ways out, and the second is ours because it deletes code rather than adding
a mechanism:

1. Set env `android_rootdev` instead — a purpose-built hook that becomes `root=`
   (`android_bootloader.c:432-445`). Still loses to a DT `root=`.
2. **Strip `root=` from the chosen-node patch**, keeping `rw rootwait
   console=ttyFIQ0 console=tty0`. Then the env's `root=` is the only one. Note
   `console=tty0` is load-bearing when `MICRODUCK_MOTOR_UART = "1"`.
3. Enable `CONFIG_ANDROID_AB` for the filter — pulls in Rockchip's *conflicting*
   AVB A/B machinery. No.

Two more facts that shape the rest of stage 2:

- **The kernel partition name is an exact `strcmp` against the literal `"boot"`**
  (`include/android_image.h:14`, `disk/part.c:727`), with no env override. The
  suffix-append path needs `CONFIG_ANDROID_AB`, which is off. So `boot_b` is inert
  — safe to leave reserved — and there is no runtime way to point this U-Boot at
  it. Kernel A/B needs a different mechanism than rootfs A/B, and is not stage 2.
- `bootcmd` is `boot_android ${devtype} ${devnum};boot_fit;bootrkp;run
  distro_bootcmd;` (`include/configs/rockchip-common.h:172-176`). `distro_bootcmd`
  — and therefore any `boot.scr` autodiscovery — runs **last**, only if all three
  earlier arms fail. A `boot.scr` that must be authoritative needs
  `CONFIG_BOOTCOMMAND` changed, not just a file dropped on a partition.

## `bootloader=noop` is deliberate, and two outputs look wrong because of it

The board has no boot-time slot selection: `root=` is compiled into the DTB
inside `boot.img`. So `noop` is the honest backend, and it produces:

- `noop bootloader: ignore setting slot rootfs.1 as primary` on install — success,
  not failure. RAUC did everything it owns and stopped where the board's
  capability ends.
- `boot status: bad` on **both** slots in `rauc status`. `noop` cannot answer,
  RAUC's default for unknown is bad. Becomes real under `bootloader=uboot`.
  Consequence: `rauc install` may need `--target-slot rootfs.1` explicitly,
  because it will not auto-pick when every slot reads bad.

## Build the bundle, not the image

`HFJOB_TARGET=microduck-bundle` builds the bundle **and** the image it wraps,
because `RAUC_SLOT_rootfs` is a dependency. On this branch that is
`microduck-image-dev`, so card and bundle are the same thing. It was briefly
`microduck-image` (prod), which built a card with no password-less root that came
up, answered ping, and could not be logged into. Flip it back to prod when stage 2
can boot slot B and "does a prod rootfs come up" becomes the question.

`RAUC_SLOT_rootfs[fstype] = "ext4"` is required: `bundle.bbclass` defaults to
the first entry of `IMAGE_FSTYPES`, which is oe-core's `tar.zst` here.

## The signing key

Lives at `$KAS_BUILD_DIR/rauc-keys/development-1.{key,cert}.pem`, generated once
with meta-rauc's `scripts/openssl-ca.sh` (README.md has the commands). **Never in
this repo, never in the image.** Only the public CAs (`ca-dev.cert.pem`,
`ca-prod.cert.pem`) are committed.

`scripts/build-hfjob.sh` sends the pair to the job **only for a bundle target**,
the key as `-s` (secret), the cert as `-e`. It refuses locally in 0.1 s if either
is unreadable, because `bundle.bbclass` only checks the key in `do_bundle` —
task 7561 of 7568 — so without the guard a missing key costs a full image build.

That key has been on HF's compute. It is a development key forever; the production
key is a different key under its own CA (below).

## Two CAs

| CA | Signs | Trusted by |
|---|---|---|
| `ca-dev.cert.pem` (meta-rauc's script, valid from 1970) | every CI bundle, in the HF job | the dev image only (`rauc-conf-dev-ca`) |
| `ca-prod.cert.pem` (2026-10-29 to 2046) | released builds only, never in a build job | both images |

RAUC reads one keyring file, `/usr/lib/rauc/keyring.pem`. `rauc-conf` installs the
production CA there; `rauc-conf-dev-ca`, in `microduck-image-dev` alone, appends
the dev CA in its postinst at `do_rootfs`. So a robot running `microduck-image`
refuses every dev-signed bundle in RAUC itself, whatever a channel file says.
The CA's private key is kept offline; only a signing certificate it issued
(`prod-signing-1`, to 2031) is ever used.

`microduck-osupdate` picks its channel from the keyring: `dev` if
`/usr/lib/rauc/ca-dev.cert.pem` exists, `stable` if not. On such a production
board it also refuses a build older than the installed one; going back there is
`switch`, to the other slot. The channel manifests are unsigned, so every board
also refuses a bundle whose signed build (`rauc info`'s `RAUC_MF_BUILD`) is not
the manifest's `BUILD`: a manifest cannot pass an old bundle off as a new one.

Traps:

- **The production certificates start on 2026-10-29**, unlike the dev CA's 1970.
  RAUC checks validity against the clock, and the board has no RTC: an install
  before time sync fails as "not yet valid". osupdate fetches over HTTPS, which
  already needs the time; an offline `rauc install` from a USB stick does not.
- **A board flashed before this keyring trusts the dev CA only**, so it refuses a
  production-signed bundle. One dev-signed bundle from after it moves the board
  over: the slot it writes carries the new keyring.

## Promoting a build to stable

1. Every CI build makes two bundles in one job: `microduck-bundle` (dev image) to
   `dev` and `microduck-bundle-shipping` (shipping image) to `candidate`; from a
   branch, `dev-<branch>` and `candidate-<branch>`. Both are dev-signed.
2. A dev board installs a candidate to test it. **The slot it lands in runs the
   shipping image, so it trusts the production CA only** and follows `stable`:
   from there it takes no dev or candidate build. Go back with `switch` (the
   other slot), not with a download.
3. `promote-os.yml` (Actions → promote-os → Run workflow, `production`
   environment) releases one commit for every beta board (not the Zero 3W, which
   CI builds only on demand): a `patch`/`minor`/`major`
   bump, and a commit (empty = the commit of the beta's newest candidate).
   Each board takes its newest candidate built from that commit; a board without
   one fails the run before anything is signed. There are no release candidates;
   candidate builds tested on dev boards play that part. It re-signs the bundles
   with the production key and publishes each to its board's `stable`. `rauc
   resign` changes the signature only, so the build ids and payloads are the
   tested ones. The version is the highest `microduck-os-v<X.Y.Z>` release bumped
   (from 0.0.0), shared by every board, and it is what robots show ("updated to
   1.0.0"). The index names dev and candidate builds `<newest release>+<build>`
   (`scripts/os-release.sh`). Inside the build, the bundle's RAUC version (`rauc
   info`) and the image's `/etc/os-release` both show the build id, never a
   release number: the number is chosen here, after the build, and re-signing
   cannot change the payload (issue #122: a 1.3.0 robot said 1.2.0). The one
   GitHub release,
   `microduck-os-v<X.Y.Z>` titled `v<X.Y.Z>`, is tagged at the commit and carries
   each board's re-signed bundle (`microduck-os-v<X.Y.Z>-<board>.raucb`) plus its
   shipping card (`.wic.zst`, `.bmap`) from the same job. The cards come from
   `deploy/<job>/`, pruned after 14 days, so a commit older than that has to be
   rebuilt first. A re-run after a failure reuses its release's version, found by
   the sentence "Stable OS build <build> for" in the notes: keep those lines when
   editing them.
   GitHub releases made by hand (`build-image.yml`'s `release` path) carry the
   dev image and dev bundle only.
4. The release's notes are drafted by OpenCode (`scripts/release_notes/`, skill
   `.opencode/skills/microduck-os-release-notes/`, ported from reachy_mini): the
   PRs merged since the previous `microduck-os-v*` release (the newest other
   release for the first one) up to the release's commit. A validator checks the
   draft names exactly those PRs and loops the model on the difference. If the
   model fails, or is not configured, the release gets plain notes; it never holds
   a promotion back. Edit the notes on GitHub afterwards; a re-run keeps them.
   Setup, the same as reachy_mini's: secret `RELEASE_NOTES_HF_TOKEN` (an HF token
   with Inference Providers), variables `RELEASE_NOTES_MODEL`
   (`huggingface/zai-org/GLM-5.3`) and `OPENCODE_VERSION` (`1.19.4`). Preview locally:
   `GITHUB_TOKEN=$(gh auth token) RELEASE_NOTES_MODEL=... python -m
   scripts.release_notes.generate_release_notes --since v0.1.0 --head main
   --version microduck-os-preview-zero3 --title "preview"`
   (needs `pip install PyGithub` and opencode logged in to huggingface).
   Only PRs count: a commit pushed straight to main is not in the notes, and a
   `#<number>` that is not one of the release's PRs (an issue) gets its line
   removed by the validator. Link issues by full URL.

To move a board flashed before the two CAs straight to a release, install that
build from `candidate` *before* promoting it: afterwards its list entry points
at the production-signed bundle, which the old keyring refuses.

Traps:

- **The two bundles of one run share `DATETIME`.** `microduck-bundle-shipping.bb`
  takes `DATETIME` + 1 s as its build id; everything that keys on build ids
  (osupdate's "already running", `builds/<build>.env`) would collide otherwise.
- **The signing certificate expires in 2031.** After that, stable's bundle stops
  verifying. Before then, issue `prod-signing-2` from the CA (kept offline),
  replace `RAUC_PROD_KEY`/`RAUC_PROD_CERT`, and re-promote the current stable build.
- `production` allows `main` only, so `promote-os.yml` can only run once merged.

## User data survives; know exactly what that means

`data` is ext4, 1 GiB in the image and grown to the end of the disk on first boot
(`microduck-data-grow`), mounted at `/var/lib/robot` by `recipes-core/microduck-data/`.
That is where the daemon already keeps everything a user adds — `POLICY_LIBRARY`,
the sound bank, `StateDirectory=robot/*` — so **no daemon change was needed**,
and that was checked: the policy installer's `fs::rename` calls stay inside the
library root, so nothing crosses a filesystem boundary.

- Survives: daemon updates (never touched it) and RAUC slot switches (neither
  slot touches it).
- Does **not** survive: a reflash of the whole `.wic`, which zeros that region.
  Do not describe it as if it did.
- **Anything outside it is per-slot**, and an install writes a whole fresh slot.
  BlueZ's bonds in `/var/lib/bluetooth` were: every OTA unpaired the gamepad
  (measured 2026-10-30: both slots' trees dated from their own install, no pad
  in either). `var-lib-bluetooth.mount` now bind-mounts them from
  `/var/lib/robot/bluetooth`, the way the journal and the wifi profiles moved.
  So are `/var/lib/mapd` (the onboard map), `/var/lib/autod` (where the duck has
  been) and `/var/lib/endurance` (`robotctl endurance` runs), since 2026-12-15:
  on the read-only rootfs they were RAM, lost at every reboot. A daemon release
  that adds a `StateDirectory=` outside `robot/` needs the same, and
  `tests/cukinia/state.sh` fails until it has it.
- **A failed mount cascades, and this cost a board its updater.** The daemon
  units carry `StateDirectory=robot/config` and `robot/updater`; systemd turns
  those into an implicit `RequiresMountsFor=/var/lib/robot/...`, i.e. a
  `Requires=` on `var-lib-robot.mount`. When that mount *failed* (unformatted
  partition), `configd` and `updaterd` never started — "Dependency failed for
  Robot config service (wifi, identity)". `WantedBy` on the mount did nothing
  for this; only a *skipped* unit satisfies `Requires=`. Hence
  `ConditionPathExists=/dev/disk/by-label/data`: udev creates `by-label/<x>`
  only when blkid finds a filesystem labelled `<x>`, so one path answers both
  "is there a partition" and "is it formatted", and a blank one degrades to the
  rootfs directories with all daemons up. Verified live on the failing board.
- A `.mount` unit, not a wic `--mountpoint`: the latter writes `/etc/fstab`, and
  a missing partition there is an emergency shell.
- `data-directory=/var/lib/robot/rauc` in system.conf puts RAUC's own bookkeeping
  there too. Without it RAUC keeps per-slot status that a slot rewrite erases.

`/opt/robot/daemon` stays **on the rootfs** on purpose: it is core, replaced by
the image, reseeded on flash. On the dev image a slot switch reverts the daemon
to the image's seed and `updaterd` converges it again. On the shipping image the
daemon is the image's and nothing else (next section).

## Read-only rootfs (shipping image)

The shipping image's `/` is ext4 mounted read-only; the dev image's is not.
Not squashfs: U-Boot 2017.09 cannot read it, and it loads the kernel from the
slot. The slot type stays ext4, so it ships as an ordinary bundle.

- **`ro` is on the cmdline**, in `/chosen/bootargs` of both DTS files. U-Boot
  merges `/chosen` from the DTB it boots (`bootargs_add_dtb_dtbo(fdt)` in
  `arch/arm/mach-rockchip/board.c`), which is the slot's own, so a bundle carries
  the change and U-Boot needs none. The dev image's fstab says `defaults`, so
  `systemd-remount-fs` makes its `/` read-write early in boot; the shipping
  fstab says `ro` (oe-core's `read_only_rootfs_hook`).
- **Daemon, policy and detector sets come with the OS only.** A daemon release's
  `hooks/postinstall` writes units into `/etc/systemd/system` and `sysusers.d`
  into `/usr/lib`, fatally, so on a read-only `/` every `updaterd` apply would
  roll back. The shipping `updater.toml` pins the daemon to the image's version,
  drops `check_interval` and sets `auto_apply = "off"`
  (`microduck_read_only_rootfs` in `microduck-image.bb`). Decided 2026-11-20: a
  shipping robot updates through RAUC; whoever wants another daemon needs root,
  and with it can remount `/` read-write.
- **What is written, and where:**
  | what | where |
  |---|---|
  | journal, wifi profiles, BlueZ bonds, ssh host keys, RAUC state, robot config | data, as before |
  | timesyncd's clock file (the clock's floor at boot, no RTC) | data: `var-lib-systemd-timesync.mount` |
  | the map, autod's memory, endurance runs | data: `var-lib-mapd.mount`, `var-lib-autod.mount`, `var-lib-endurance.mount` |
  | the rest of `/var/lib` (NetworkManager state and leases, random seed) | RAM: oe-core's `volatile-binds` overlays it with a tmpfs when it is read-only |
  | `/etc/resolv.conf` | a link to NetworkManager's in `/run` (`man-resolv-conf`) |
  | `/etc/machine-id` | committed once per flashed slot (below) |
  | RAUC's slot and bundle mounts | `/run/rauc` (`mountprefix`; `/mnt/rauc` cannot be created) |
- **`var-lib-robot.mount` is ordered after `var-volatile-lib.service`.** The
  tmpfs overlay on `/var/lib` would hide the data partition if it came second.
- **ssh keeps its key on data.** `read_only_rootfs_hook` switches sshd to
  `sshd_config_readonly`, whose host keys default to `/var/run/ssh`, a new key
  every boot. `openssh_%.bbappend` points it at the data directory too.
- **machine-id.** An installed slot gets the running one from the bundle hook,
  as before. A flashed slot has oe-core's empty file, so systemd makes a
  transient id on a read-only `/`, and a new journal directory every boot. A
  drop-in on `systemd-machine-id-commit.service` remounts `/` read-write for
  the commit and back. Still open: a fresh card's slot B, booted by a `switch`
  with no install, commits an id of its own (as it did before).
- **`x-systemd.growfs` is dropped** from the shipping fstab: it cannot grow a
  read-only `/`, and with no daemon installs nothing needs the room.
- **The dev image cannot catch any of this**: its `/` is writable. Test read-only
  work by installing a **candidate** bundle on a board.

Verified on hardware 2026-11-20 (face-board-v1, `duck-583a`, build
`20261120152915`, installed into A from the dev image in B): `ro` in
`/proc/cmdline` and on `/`; no failed units; slot-health passed and
`BOOT_ORDER=A`; HTTPS to huggingface.co (the shipping image has no `getent`, use
`curl`); NTP synced; `/var/lib` an overlay of 16 KiB in RAM, with data,
bluetooth and timesync bound over it; the hook's `machine-id`, the ssh host key
and the journal the same across two boots; `machine-id-commit` skipped (an
installed slot); no remount of `/` besides `systemd-remount-fs`'s ro one;
`robotctl update check` says "component is pinned to 0.21.1"; `robotctl
health` healthy. Expected noise: tmpfiles cannot create `/root/.ssh`.
Power cut (off button, USB-C unplugged): the RK809 came back at 2017-08-04 and
timesyncd "advanced to recorded timestamp" 16:03:08 from the clock file on
data, before NTP answered; same `machine-id` and host key, no failed units.
Fresh flash of the shipping card (same build, `wl 0` over the whole eMMC): the
first boot committed the transient id (`systemd-machine-id-commit` ran the
drop-in, status 0); the next boot kept it and skipped the unit
("ConditionPathIsMountPoint=/etc/machine-id was not met"), so `/` is not
remounted rw again; one journal directory, both boots listed; no failed units.

**A RAUC-written slot's filesystem is the image's size, not the slot's.** `rauc
install` writes the bundle's ext4 raw into the 4 GiB slot. The image is ~740 MB with
~90 MB free, so after one daemon release (~51 MB, and updaterd keeps `golden` and
`current`), the next update failed preflight (`DiskSpace`, 2026-10-02). Only a
flashed slot A got 4 GiB, from wic's `--fixed-size`. The root line of fstab
carries `x-systemd.growfs` (`recipes-core/base-files`). systemd-fstab-generator
turns that into `systemd-growfs-root.service`, which grows `/` online at boot; on
the board it took 69 ms. Do not "fix" this with `IMAGE_ROOTFS_SIZE`: every bundle
would then carry 4 GiB. Dev image only since the shipping image's `/` went read-only.

## Fallback only on trial

**U-Boot switches slots on its own only while a slot is on trial**: from a `rauc
install` or a `switch` (`rauc status mark-active`) to that slot's first good boot.
After that the robot stays on it, whatever happens to its boots.

**A slot on trial that fails `microduck-slot-health` reboots at once** (2026-11-05), so its three attempts go in minutes rather than
waiting for three power cycles. Only that slot -- first in `BOOT_ORDER`, the other
slot listed after it with attempts left. A slot that already passed, or the
fallback slot after a failed trial, fails without rebooting, or it would loop on
itself or bounce between two bad OSes.

Why, from a beta board on 2026-11-04. U-Boot's script spends one of
`BOOT_<slot>_LEFT`'s three attempts on every boot, and only `rauc-mark-good` gives
them back — ~93 s in on that board (a 90 s wait for `/dev/ttyFIQ0`), ~25 s on a
healthy one. With both slots in `BOOT_ORDER`, three boots in a row cut before that
(the journal shows two at ~37 s with no shutdown) moved the robot onto its other OS.
Nothing was wrong with the OS; the motor bus was what was being debugged. A missing
motor never fails the health gate itself (robotd waits for its hardware), but a robot
that does not move gets power-cycled.

How, with no U-Boot change (a bundle cannot update U-Boot):

- `microduck-slot-trial`, run as `ExecStartPost=` of `rauc-mark-good.service`
  (drop-in in `recipes-microduck/microduck-slot-health`), sets `BOOT_ORDER` to the
  booted slot alone once it has passed. On a one-slot order, running out of
  attempts resets both counters and boots the same slot again, as a fresh card
  always has.
- RAUC's `set_primary` (`src/bootloaders/uboot.c`, v1.15.2) builds the new order as
  the new slot followed by **every slot already in `BOOT_ORDER`**, so from `"B"` an
  install into A gives `"A B"`: on trial, with B as its fallback. Verified by
  reading the source at the pinned version, not yet on hardware.
- RAUC calls a slot `good` only if `BOOT_ORDER` names it (`r_uboot_get_state`), so
  after a trial **`rauc status` shows the other slot as `bad` whatever it holds**.
  `microduck-osupdate switch` refused bad slots, so the script also keeps
  `/var/lib/robot/slot-health/good`: one `<bootname>@<installed timestamp>` per OS
  known good on this board, the same id `microduck-slot-health` uses. It records
  the other slot too if RAUC still calls it good at that moment (read before the
  order changes), and drops an id once its slot is rewritten. `other_good` in
  osupdate accepts either RAUC's word or that record.

What it gives up: an OS that has passed once and later stops booting on its own
(a corrupted filesystem, a hang that started later) no longer falls back
automatically; the robot loops on it. That is `switch` (if it is reachable) or a
reflash. The trade is deliberate: such a robot is rare, and one reverted over a
battery or a motor is not. An update that never comes up still rolls back.

A panic or a hang reboots on its own (2026-11-05):
`CONFIG_PANIC_TIMEOUT=10` in the kernel, and systemd feeding the SoC's hardware
watchdog with `RuntimeWatchdogSec=30s` (`meta-microduck-bsp/recipes-core/systemd`).
Each of those reboots spends an attempt, so a slot on trial that never reaches
`microduck-slot-health` falls back like one that fails it.

`scripts/test-slot-trial.sh` runs every case (CI: `script-tests.yml`).

## What is not done

- No bootloader update: a bundle never writes the idblock or U-Boot, so both stay
  as flashed. Rockchip packs U-Boot as two copies in `uboot` (a damaged first one
  falls back to the second), which is redundancy, not a safe update path.
- **A fresh card seeds `BOOT_ORDER="A"`**, not `"A B"`, so B is only booted when
  a RAUC install or a `switch` puts it first. It started (2026-10-06) as a
  temporary pin after bring-up kept landing on B; it is now the design (next
  section), and the U-Boot patch's "put A B back" note is obsolete. Since
  `uboot_env` is written at flash time (#24), every flashing tool gives a fresh
  card that order.
- **A fresh card fills `rootfs_b` with the same rootfs as A** (since
  2026-10-06). Before that it was empty, and U-Boot's script still falls back
  to B once `BOOT_A_LEFT` reaches 0, booting the shared kernel onto nothing: a
  panic, and on the beta board a solid face LED and full fan, every boot until
  B's attempts ran out too. Three reboots before rauc-mark-good runs are
  enough to get there.
- Nothing can select a slot at boot yet. **Stage 2a is verified on hardware
  (2026-09-25)**: a writable U-Boot environment
  (`recipes-bsp/u-boot/files/rauc-env.cfg`) plus `/etc/fw_env.config` and
  U-Boot's default env as `/etc/u-boot-initial-env`, both installed by oe-core's
  `u-boot.inc` into `u-boot-rockchip-env` (an RDEPENDS of our `rauc-conf`, by
  its RPROVIDES `u-boot-default-env`); `fw_printenv`/`fw_setenv` arrive via
  meta-rauc's own RDEPENDS. The proof is that **U-Boot reads what Linux
  writes**, not merely that Linux reads back its own write: `fw_setenv bootargs
  microduck.envprobe=1`, reboot, and the token led `/proc/cmdline`. `bootargs` is
  the accumulator U-Boot builds the kernel cmdline from, so only a U-Boot that
  loaded our region could have put it there. (Verified at the old 0x80000 offset;
  the layout has since moved it to Rockchip's 0x3F8000 — see the next item — so
  the next flash re-runs this same probe.) A probe variable also
  survived, the board booted normally, 0 failed units.
  Build-time evidence, for when this is suspected: the deployed `uboot-*.bin`
  gains `setexpr` (0 → 8 occurrences) and `ENV_BLK` (0 → 2) against a pre-2a
  build. The `bb.note` from the `do_configure` postfunc is *not* in the job log —
  it goes to the per-recipe log that `rm_work` deletes — so its absence means
  nothing.
  **The default-env file is load-bearing, and the first image lacked it.** A
  fresh card's env region is zeros, so the CRC fails; without
  `/etc/u-boot-initial-env`, `fw_setenv X 1` writes an environment holding only
  `X`, with a valid CRC, and U-Boot then imports that in place of its defaults —
  no `bootcmd`, board stuck at an invisible prompt. It was copied onto the test
  board by hand before any write; the image now ships it (not yet rebuilt).
  Stage 2b's first flash (build `6ab677a0`, 2026-09-25) **did not boot**, and
  the card said why without a console. U-Boot had saved the environment, so it
  ran the script, but with `BOOT_A_LEFT=3 BOOT_B_LEFT=3` and no `rauc_slot`:
  the give-up branch, on every boot, followed by `reset`. The kernel never
  mounted `rootfs_a`. Cause: `test 0x${BOOT_A_LEFT} -gt 0`, RAUC's own idiom, is
  always false on this U-Boot. `test` calls `simple_strtol(..., 10)`, and the
  vendor's `lib/strto.c` honours that base, so `0x3` parses as 0. Mainline's
  parser switches to hex on `0x` regardless, which is why the idiom works
  elsewhere and why the mainline sandbox passed. Fixed by comparing the
  counter as a string against `"0"`. The sandbox now builds with the vendor's
  `strto.c`, and with it reproduced the board failure exactly (8 of 9 cases)
  before passing the fix (9 of 9). The failed card also proved U-Boot's own
  `saveenv` works.
  Stage 2b is **verified on hardware (2026-09-29, build `6ab69578`)**: A→B via
  `rauc install`, a boot from B, user data intact across the switch, and
  rollback to A after `rauc status mark-bad booted`, with no power-cycle.
  **One thing that switch exposed, and it looks exactly like a failed boot:** a
  slot with no wifi profile. NetworkManager kept profiles in the rootfs, so B
  came up healthy and unreachable, and it took two power-cycles and Bluetooth
  provisioning to tell the two apart. Profiles now live on the data partition
  (`recipes-core/microduck-data`), verified on hardware the same day: a switch
  to a slot with no profile of its own came back on wifi by itself, 21 s into
  boot. When a slot "does not boot", check over BLE
  (`duckctl scan`, `duckctl health`) before concluding it did not.
  Stage 2b was first **written and sandbox-tested (2026-09-25)**: the U-Boot header patch that prepends slot selection to
  `bootcmd`, the chosen node without `root=`, and `bootloader=uboot`. Before
  editing the script, run `scripts/test-uboot-bootcmd.sh <v2017.09 sandbox>`.
  The header of that script explains why a mainline sandbox is a faithful stand-in
  and how to build one. Two facts it established that are easy to get wrong:
  `CONFIG_SYS_CBSIZE` (1024) does **not** limit `bootcmd`, since a 4000-character
  script ran to the end; and `saveenv` cannot be tested there, because the
  sandbox has no env storage. It is proven on hardware instead: the card that
  failed to boot carried an environment U-Boot itself had saved.
  The fallback is `radxa/u-boot next-dev-v2024.10`, which boots via extlinux
  (see `conf/machine/microduck-zero3.conf`).
- **Fixed and verified on hardware 2026-09-25: U-Boot was corrupting its own
  primary copy on first boot.** Rockchip "vendor storage" (MAC address, serial number)
  lives at a fixed `EMMC_VENDOR_PART_OFFSET = 1024 * 7` sectors = **3.5 MiB
  absolute**, 128 sectors = 64 KiB (`arch/arm/mach-rockchip/vendor.c:30-35`).
  The old layout, copied from JeffyCN's generic wks, put `uboot` at 2–6 MiB, so
  that window was 1.5 MiB into `uboot.img` — two identical 2 MiB FIT copies,
  hence inside the **primary**. Measured on the board: a freshly flashed card
  differed from the `.wic` in exactly that 64 KiB and nowhere else, after the
  first boot generated a MAC and wrote it back (`board.c` `need_write`). It still
  booted, inferred from the backup copy (no console to see it).
  The fix is to stop improvising the first 16 MiB: they now follow Rockchip's
  table (opensource.rock-chips.com/wiki_Partitions, as transcribed by upstream
  Yocto meta-rockchip) — `v_storage` reserved at sector 7168, `uboot_env` at
  8128 = `0x3F8000` (the vendor default, so the offset override is no longer
  working around anything), `uboot` at 8 MiB (the loader's default, and still
  named `uboot`, so both by-name and by-sector lookup find it). Everything after
  shifts down 10 MiB. `scripts/check-wks-layout.py` now asserts those three fixed
  offsets and cross-checks the wks, `rauc-env.cfg` and `fw_env.config`, which
  previously agreed only because comments said they must.
  Verified on the flashed card (build `6ab6290c`): after first boot *and* after a
  second reboot, the `uboot` partition hashes identically to the `.wic`'s
  8–12 MiB region (`179013ba…`), and `v_storage` holds U-Boot's data, so the
  MAC went where it belongs. The environment probe passed again at `0x3F8000`:
  `microduck.envprobe=1` led `/proc/cmdline` after reboot. This time
  `/etc/u-boot-initial-env` came from the image, so the first `fw_setenv` saved
  the 43 defaults plus the probe with nothing copied by hand. 0 failed units.
- The `data` partition is **done, both paths on hardware**. Blank partition:
  mount skipped, every daemon up (2026-09-18, incomplete-download card). Correctly
  flashed card, first boot, no hand-formatting (2026-09-21): wic's own `mkfs`
  produced `by-label/data`, `var-lib-robot.mount` came up (`/dev/mmcblk1p7 ext4
  7.7G`), `StateDirectory=` created `config/` and `updater/` on the empty
  filesystem, all five daemons active, zero failed units, no RAUC
  data-directory warning. Note that image was built from `c15f752`, *before* the
  Condition fix in `e8130b0` — which is fine, a correct flash never takes the
  degraded path — but it means **no image containing `e8130b0` has been built**.
  The next `HFJOB_TARGET=microduck-bundle` run picks it up; nothing to test, the
  condition is already proven live as a runtime drop-in.
- `updater-design.md` in the daemon repo (`:46`) still records A/B as rejected
  ("would be over-engineering"). Its premise — "the OS is static" — expired the
  week the camera DTS and three GStreamer patches each needed a reflash. Update
  it rather than leave it contradicting the code.
