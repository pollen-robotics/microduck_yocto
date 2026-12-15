#!/bin/sh
# Test tests/cukinia/state.sh against fake unit files and fake devices.
#
#   sh scripts/test-state.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
script=$here/../tests/cukinia/state.sh
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
fails=0

# dev_of <path>: the device number in $w/devs, or a failure like stat's.
cat > "$w/dev_of" <<EOF
#!/bin/sh
awk -v p="\$1" '\$1 == p { print \$2; f = 1 } END { exit !f }' "$w/devs"
EOF
chmod +x "$w/dev_of"

# expect <description> <0|1> [text the output must contain]
expect() {
	out=$(UNITS=$w/units DEV_OF=$w/dev_of VARLIB=/v sh "$script" 2>&1) && rc=0 || rc=1
	if [ "$rc" = "$2" ] && case "$out" in *"${3:-}"*) true ;; *) false ;; esac; then
		echo "ok   $1"
	else
		echo "FAIL $1: rc=$rc, $out"; fails=$((fails + 1))
	fi
}

# unit <name> <ExecStart> [StateDirectory]
mkdir "$w/units"
unit() { printf '[Service]\nExecStart=%s\n%s\n' "$2" "${3:+StateDirectory=$3}" > "$w/units/$1.service"; }
unit mapd /opt/robot/daemon/current/bin/mapd mapd
unit configd "/opt/robot/daemon/current/bin/configd --allow-user btd" "robot/config robot/photos"
unit btd /opt/robot/daemon/current/bin/btd
unit other /usr/lib/systemd/systemd-rfkill systemd/rfkill
cat > "$w/devs" <<'EOF'
/v/robot 7
/v/robot/config 7
/v/robot/photos 7
/v/mapd 7
/v/endurance 7
/v/systemd/rfkill 3
EOF
expect "all on data; other services' state is ignored" 0 "state: mapd robot/config robot/photos endurance"

sed -i.bak 's|^/v/mapd 7|/v/mapd 3|' "$w/devs"
expect "a daemon's state in RAM" 1 "not on the data partition: mapd"

sed -i.bak -e 's|^/v/mapd 3|/v/mapd 7|' -e '/endurance/d' "$w/devs"
expect "a missing directory" 1 "not on the data partition: endurance"

rm "$w"/units/*
expect "no unit found is a failure, not a pass" 1 "no daemon service"

[ "$fails" -eq 0 ] || { echo "$fails failed"; exit 1; }
echo "all passed"
