#!/bin/sh
# Point a QEMU dev VM's daemons at a MuJoCo body on the host (README, "Without a
# robot"), then stand the duck up. Runs in the VM; /run drop-ins, so a reboot
# undoes it:
#   ssh -p 2222 root@127.0.0.1 sh -s < scripts/qemu-sim.sh
set -e
host=10.0.2.2   # the host, from inside QEMU's user network
bin=/opt/robot/daemon/current/bin

dropin() {
	mkdir -p "/run/systemd/system/$1.service.d"
	printf '[Service]\nExecStart=\nExecStart=%s\n' "$2" > "/run/systemd/system/$1.service.d/sim.conf"
}

# The size duck-body renders.
printf '[media]\nquality = "360p30"\n' > /run/mediad-sim.toml

dropin robotd "$bin/robotd --socket /run/robotd.sock --sim $host:7801"
dropin tofd "$bin/tofd --sim $host:7801"
# A serial number the VM lacks, and the wifi calls served without a radio.
dropin configd "$bin/configd --allow-user btd,nfcd --simulated sim-vm-a --fake-net"
# --rotate 90: the body's camera is mounted like the Zero 3W's.
dropin mediad "$bin/mediad --sim-camera $host:7901 --rotate 90 --config /run/mediad-sim.toml"

systemctl daemon-reload
systemctl restart configd robotd tofd mediad
# robotd needs a moment to find the body before it takes the enable.
i=0
until robotctl robot enable; do
	i=$((i + 1))
	[ $i -lt 10 ] || exit 1
	sleep 1
done
