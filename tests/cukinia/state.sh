#!/bin/sh
# Every StateDirectory= of the daemon's services must be on the data partition:
# elsewhere under /var/lib it is RAM on the shipping image, per slot on the dev one,
# and nothing fails. Plus robotctl endurance's directory, which no unit declares.
# Read from the unit files: `systemctl show '*.service'` misses a stopped one.
# UNITS, VARLIB and DEV_OF are for scripts/test-state.sh. Prints one line.
set -eu
lib=${VARLIB:-/var/lib}
dev_of() { ${DEV_OF:-stat -Lc %d} "$1" 2>/dev/null || echo missing; }

dirs=
for u in ${UNITS:-/usr/lib/systemd/system /etc/systemd/system}; do
	for f in "$u"/*.service; do
		grep -qs '^ExecStart=.*/opt/robot/daemon/' "$f" || continue
		dirs="$dirs $(sed -n 's/^StateDirectory=//p' "$f" | tr '\n' ' ')"
	done
done
dirs=$(echo $dirs | tr ' ' '\n' | sort -u)
[ -n "$dirs" ] || { echo "no daemon service has a StateDirectory="; exit 1; }

data=$(dev_of "$lib/robot")
[ "$data" != missing ] || { echo "no $lib/robot"; exit 1; }
off=
for d in $dirs endurance; do
	[ "$(dev_of "$lib/$d")" = "$data" ] || off="$off $d"
done
echo "state:" $dirs endurance"${off:+; not on the data partition:$off}"
[ -z "$off" ]
