#!/bin/bash
# Boot a build's image (dev or shipping) with runqemu and run the board tests on it
# (system suite only).
#
#   scripts/qemu-board-test.sh <image>.qemuboot.conf [<bundle>.raucb]
#
# The conf's folder holds what the build deployed beside it: the image's .wic.zst
# and the kernel (Image*). With a bundle, also check that it carries the booted
# build. RUNQEMU is oe-core's scripts/runqemu (default: on PATH).
# Needs qemu-system-arm, zstd, squashfs-tools for the bundle; no root. ~40 s on x86.
# Exits 1 if a test fails, 2 if the image never answers ssh.
set -euo pipefail

conf=$(realpath "${1:?usage: $0 <image>.qemuboot.conf [<bundle>.raucb]}")
bundle=${2:+$(realpath "$2")}
here=$(cd "$(dirname "$0")/.." && pwd)
BOOT_TIMEOUT=600

work=$(mktemp -d)
qemu=
# shellcheck disable=SC2329 # run by the trap
cleanup() {
	# setsid below: the group is runqemu and its QEMU, which runqemu does not kill.
	[ -z "$qemu" ] || kill -- "-$qemu" 2>/dev/null || true
	rm -rf "$work"
}
trap cleanup EXIT

# The shipping image refuses root and serves ssh on USB-C only: log in as microduck.
# microduck-qemuboot.inc's cmdline opens ssh on every interface.
user=root
case "${conf##*/}" in
*-dev-*) ;;
*)
	user=microduck
	printf '#!/bin/sh\necho microduck\n' > "$work/askpass" && chmod +x "$work/askpass"
	export SSH_ASKPASS="$work/askpass" SSH_ASKPASS_REQUIRE=force BOARD_SUDO_PASS=microduck
	;;
esac

echo "booting ${conf##*/} with runqemu (~30 s without KVM)..."
# OECORE_NATIVE_SYSROOT=/: the host's QEMU, not a build's qemu-helper-native.
# snapshot: the .wic.zst is unpacked beside it and the VM's writes are thrown away.
OECORE_NATIVE_SYSROOT=/ setsid "${RUNQEMU:-runqemu}" "$conf" nographic slirp snapshot \
	> "$work/console.log" 2>&1 < /dev/null &
qemu=$!

# Not always 2222: runqemu moves on when it is taken, as it is while the previous
# run's VM shuts down (CI boots the dev and shipping images back to back).
port=
for _ in $(seq 120); do
	port=$(sed -n 's/.*hostfwd=tcp:127\.0\.0\.1:\([0-9]*\)-:22.*/\1/p' "$work/console.log" | head -1)
	[ -z "$port" ] || break
	kill -0 "$qemu" 2>/dev/null || break
	sleep 1
done
[ -n "$port" ] || { echo "runqemu printed no ssh port; console:" >&2; tail -20 "$work/console.log" >&2; exit 2; }

# A throwaway VM on loopback, new host key every boot.
export BOARD_SSH_OPTS="-p $port -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
# shellcheck disable=SC2086
vm() { ssh $BOARD_SSH_OPTS -o ConnectTimeout=5 "$user@127.0.0.1" "$@"; }

waited=0
until vm true 2>/dev/null; do
	kill -0 "$qemu" 2>/dev/null || { echo "runqemu exited; console:" >&2; tail -20 "$work/console.log" >&2; exit 2; }
	[ "$waited" -lt "$BOOT_TIMEOUT" ] || { echo "no ssh after ${BOOT_TIMEOUT}s; console:" >&2; tail -20 "$work/console.log" >&2; exit 2; }
	sleep 10
	waited=$((waited + 10))
done
echo "ssh answered after ~${waited}s; waiting for the tested daemons..."
# Startup never completes in a VM (device jobs for absent hardware wait 90 s), so
# wait for the daemons cukinia.conf checks instead. Keep the two lists in step.
for _ in $(seq 60); do
	vm 'systemctl is-active updaterd configd btd NetworkManager' | grep -qvx active || break
	sleep 2
done

# Build stamp: nothing was RAUC-installed in the VM, so compare the bundle with the
# booted rootfs here (stamp.sh does it on a board).
os_build=$(vm 'sed -n "s/^BUILD_ID=\"\{0,1\}\([^\"]*\)\"\{0,1\}$/\1/p" /usr/lib/os-release')
stamp=SKIP stamp_out="no bundle given; rootfs os-release BUILD_ID ${os_build:-?}"
if [ -n "$bundle" ]; then
	bundle_build=$(unsquashfs -cat "$bundle" manifest.raucm | sed -n 's/^build=//p')
	stamp=FAIL
	[ -z "$bundle_build" ] || [ "$bundle_build" != "$os_build" ] || stamp=PASS
	stamp_out="bundle manifest build ${bundle_build:-?}, rootfs os-release BUILD_ID ${os_build:-?}"
fi

rc=0
touch "$work/started"
"$here/scripts/board-test.sh" 127.0.0.1 "$user" || rc=$?

# This run's folder only: an older one must not get this run's results.
out=$(find . -maxdepth 1 -name 'board-test-127.0.0.1-*' -newer "$work/started" | sort | tail -1)
if [ -n "$out" ]; then
	cp "$work/console.log" "$out/qemu-console.log"
	printf '[{"name": "Bundle build is the rootfs os-release BUILD_ID", "status": "%s", "output": "%s"}]\n' \
		"$stamp" "$stamp_out" > "$out/build.json"
	python3 "$here/scripts/board-report.py" "$out" > /dev/null || rc=1
else
	rc=1
fi
echo "[$stamp] build stamp: $stamp_out"
[ "$stamp" != FAIL ] || rc=1
exit $rc
