#!/bin/sh
# Test microduck-osupdate hawkbit: enrolling, what a poll installs, and what it
# tells the server -- an install never reboots, a refusal closes the action as
# failed, a reason to wait (battery) leaves it open, boot-report's outcome is sent.
#
# Runs the real script against fake curl (serving $SRV, logging every request),
# rauc, robotctl, fw_printenv and systemctl, in a temporary directory:
#
#   sh scripts/test-osupdate-hawkbit.sh
#   TEST_SH=dash sh scripts/test-osupdate-hawkbit.sh
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
script=$here/meta-microduck/recipes-microduck/microduck-osupdate/files/microduck-osupdate
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
bin=$work/bin; srv=$work/srv; mkdir -p "$bin"

# Logs "METHOD URL BODY" to $WORK/requests, and the URL to $WORK/with-token when
# a header file (the token) is sent. GETs serve $SRV/<url without https:// and
# query>.body; /enroll answers $ENROLL, feedback $FEEDBACK (an HTTP status, or
# "down"); anything else that sends data succeeds; $BUCKET_DOWN makes
# huggingface.co unreachable.
cat > "$bin/curl" <<'EOF'
#!/bin/sh
url=; out=; data=; method=; w=; auth=; f=
while [ $# -gt 0 ]; do
	case $1 in
	-o) out=$2; shift ;;
	-d) data=$2; [ "$data" != @- ] || data=$(cat); shift ;;
	-X) method=$2; shift ;;
	-w) w=$2; shift ;;
	-H) case $2 in @*) auth=1 ;; esac; shift ;;
	-C | --max-time | --retry | --retry-delay | --speed-limit | --speed-time) shift ;;
	--*) ;;
	-*f*) f=1 ;;
	-*) ;;
	*) url=$1 ;;
	esac
	shift
done
[ -n "$method" ] || { [ -n "$data" ] && method=POST || method=GET; }
printf '%s %s %s\n' "$method" "$url" "$data" >> "$WORK/requests"
[ -z "$auth" ] || echo "$url" >> "$WORK/with-token"
case $url in
https://huggingface.co/*) [ -z "${BUCKET_DOWN:-}" ] || exit 6 ;;
*/enroll) [ -n "$w" ] && printf '%s' "${ENROLL:-201}"; exit 0 ;;
*/feedback) [ "$FEEDBACK" != down ] || exit 7
	[ -z "$f" ] || [ "$FEEDBACK" -lt 400 ] || exit 22
	[ -z "$w" ] || printf '%s' "$FEEDBACK"; exit 0 ;;
esac
[ "$method" = GET ] || exit 0
src=$SRV/${url#https://}; src=${src%%\?*}.body
[ -f "$src" ] || exit 22
if [ -n "$out" ]; then cat "$src" > "$out"; else cat "$src"; fi
EOF
cat > "$bin/rauc" <<'EOF'
#!/bin/sh
case $1 in
info) [ -n "$SIGNED" ] || { echo "signature verification failed" >&2; exit 1; }
	printf "RAUC_MF_BUILD='%s'\n" "$SIGNED" ;;
install) echo "$2" >> "$WORK/installed" ;;
status) echo "$*" >> "$WORK/rauc-status" ;;
*) exit 1 ;;
esac
EOF
cat > "$bin/robotctl" <<'EOF'
#!/bin/sh
case "$1 $2" in
"system info") printf 'name    duck-test\nserial  abc123\nuptime  1m\n' ;;
"health --json") [ -z "${PCT:-}" ] || printf '{\n "battery": {\n  "volts": 7.4,\n  "percent": %s\n }\n}\n' "$PCT" ;;
esac
EOF
printf '#!/bin/sh\n' > "$bin/fw_printenv"
printf '#!/bin/sh\n[ "$1" != reboot ] || : > "$WORK/rebooted"\n' > "$bin/systemctl"
printf '#!/bin/sh\n' > "$bin/sleep"
chmod +x "$bin"/*

m=microduck-zero3; installed=20261101000000; target=20261110000000
host=pollen-robotics-microduck-hawkbit.hf.space
ctl=https://$host/DEFAULT/controller/v1/abc123
RAUC_JSON=$(printf '{"compatible":"%s","booted":"A","slots":[{"rootfs.0":{"bootname":"A","state":"booted","boot_status":"good","slot_status":{"bundle":{"build":"%s"}}}},{"rootfs.1":{"bootname":"B","state":"inactive","boot_status":"bad","slot_status":{"bundle":{"build":"20261001000000"},"installed":{"timestamp":"2026-10-01T00:00:00Z"}}}}]}' "$m" "$installed")
# The set names the build only; the bucket has its manifest and bundle.
bucket=huggingface.co/buckets/pollen-robotics/microduck-os/resolve/os/$m
mkdir -p "$srv/$host/DEFAULT/controller/v1/abc123/deploymentBase" "$srv/$bucket/builds" "$srv/$bucket/$target"
bundle=$srv/$bucket/$target/stable.raucb.body
echo bundle > "$bundle"
sha=$(sha256sum "$bundle" | cut -d' ' -f1); size=$(wc -c < "$bundle")
printf 'VERSION=1.5.0\nBUILD=%s\nURL=https://%s/%s/stable.raucb\nSHA256=%s\nSIZE=%s\nCOMPATIBLE=%s\nCHANNEL=stable\n' \
	"$target" "$bucket" "$target" "$sha" "$size" "$m" > "$srv/$bucket/builds/$target.env.body"

serve() {  # version: the poll offers action 7 with this set
	printf '{"config":{"polling":{"sleep":"00:05:00"}},"_links":{"deploymentBase":{"href":"%s/deploymentBase/7?c=-123"}}}' "$ctl" \
		> "$srv/$host/DEFAULT/controller/v1/abc123.body"
	printf '{"id":"7","deployment":{"download":"forced","update":"forced","chunks":[{"part":"os","version":"%s","name":"%s","artifacts":[]}]}}' \
		"$1" "$m" > "$srv/$host/DEFAULT/controller/v1/abc123/deploymentBase/7.body"
}
idle() { printf '{"config":{"polling":{"sleep":"00:05:00"}},"_links":{}}' > "$srv/$host/DEFAULT/controller/v1/abc123.body"; }

fresh() { rm -rf "$work/state" "$work/hb" "$work/run" "$work/installed" "$work/rebooted" "$work/requests" "$work/with-token" "$work/rauc-status"; }
run() {  # [command args...]: one run, as root's timer would; its output in $work/out
	[ $# -gt 0 ] || set -- hawkbit
	PATH="$bin:$PATH" WORK=$work SRV=$srv RAUC_JSON=$RAUC_JSON SIGNED=${SIGNED-$target} \
		PCT=${PCT:-} ENROLL=${ENROLL:-201} FEEDBACK=${FEEDBACK:-200} BUCKET_DOWN=${BUCKET_DOWN:-} \
		MICRODUCK_RAUC_DEV_CA=${DEV_CA:-$work/no-dev-ca} \
		MICRODUCK_OSUPDATE_STATE=$work/state MICRODUCK_SLOT_GOOD=$work/good \
		MICRODUCK_HAWKBIT_STATE=$work/hb MICRODUCK_HAWKBIT_RUN=$work/run \
		${TEST_SH:-sh} "$script" "$@" > "$work/out" 2>&1
}
requested() { grep -q -- "$1" "$work/requests" 2>/dev/null; }

fails=0
check() {  # description condition...
	d=$1; shift
	if "$@"; then echo "ok   $d"; else echo "FAIL $d"; fails=1; fi
}
no() { ! "$@"; }

fresh; idle; run
check "enrolls with its serial, board and build" requested "POST https://$host/enroll {\"controllerId\":\"abc123\",\"token\":\"[0-9a-f]\{48\}\",\"name\":\"duck-test\",\"compatible\":\"$m\",\"build\":\"$installed\"}"
check "sends its attributes, channel included" requested "PUT $ctl/configData {\"mode\":\"replace\",\"data\":{\"compatible\":\"$m\",\"build\":\"$installed\",\"channel\":\"stable\",\"updates\":\"auto\"}}"
check "keeps its token private" test "$(stat -c %a "$work/hb/token")" = 600
run
check "enrolls once per boot, not on every poll" test "$(grep -c /enroll "$work/requests")" = 1
check "...but polls every time" test "$(grep -c "GET $ctl " "$work/requests")" = 2

rm "$srv/$host/DEFAULT/controller/v1/abc123.body"; run; idle; run
check "a refused poll (target deleted in the UI) enrolls again on the next try" test "$(grep -c /enroll "$work/requests")" = 2

fresh; mkdir -p "$work/hb"; printf 'beta-tester\nnot-a-tag\n' > "$work/hb/tags"; idle; run
check "opts in to the rings listed in tags, nothing else" requested '"tags":\["beta-tester"\]}$'

fresh; serve "1.5.0+$target"; run
check "installs the assigned build" test -f "$work/installed"
check "...downloaded from the bucket" requested "GET https://$bucket/$target/stable.raucb"
check "...which never sees the token" no grep -q huggingface.co "$work/with-token"
check "...while hawkBit does" grep -q "^$ctl" "$work/with-token"
check "...without rebooting" test ! -f "$work/rebooted"
check "...and keeps the action for boot-report" grep -qx "ACTION=$ctl/deploymentBase/7" "$work/state/pending.env"
check "...and says it is proceeding" requested "POST $ctl/deploymentBase/7/feedback .*\"execution\":\"proceeding\""
rm -f "$work/requests" "$work/installed"; run
check "the next poll leaves an install waiting for its boot alone" no test -f "$work/installed"
check "...and does not close it" no requested "/feedback"
check "...nor fetches the deployment again (the server logs every fetch)" no requested "GET $ctl/deploymentBase/7"

fresh; serve "1.5.0+20261111000000"; run
check "a build with no manifest in the bucket is refused" requested '"closed","result":{"finished":"failure"},"details":\["no manifest at'

fresh; serve "1.5.0+$target"; BUCKET_DOWN=1 run
check "an unreachable bucket installs nothing" no test -f "$work/installed"
check "...and leaves the action open" no requested '"closed"'

fresh; serve "1.4.0+$installed"; run
check "an assigned build already running is closed as success" requested "POST $ctl/deploymentBase/7/feedback .*\"closed\",\"result\":{\"finished\":\"success\""
check "...without installing" no test -f "$work/installed"

fresh; serve "1.5.0+$target"; SIGNED=20261001000000 run
check "a bundle whose signed build differs is refused" no test -f "$work/installed"
check "...and the action closed as failed" requested "\"closed\",\"result\":{\"finished\":\"failure\"},\"details\":\[\"the bundle is build 20261001000000, but its manifest says $target\"\]"

fresh; serve "1.5.0+$target"; PCT=10 run
check "a low battery installs nothing" no test -f "$work/installed"
check "...and leaves the action open for the next poll" no requested '"closed"'

printf 'VERSION=1.5.0\nBUILD=20261112000000\nURL=https://elsewhere.example/stable.raucb\nSHA256=%s\nSIZE=%s\nCOMPATIBLE=%s\n' \
	"$sha" "$size" "$m" > "$srv/$bucket/builds/20261112000000.env.body"
fresh; serve "1.5.0+20261112000000"; run
check "a manifest pointing outside the bucket is refused and closed" requested '"finished":"failure"},"details":\["manifest: URL outside'
check "...without downloading it" no requested "GET https://elsewhere.example"

fresh; idle; mkdir -p "$work/hb"
printf 'ACTION=%s/deploymentBase/7\nFINISHED=success\nMESSAGE=updated to 1.5.0\n' "$ctl" > "$work/hb/outcome"; run
check "boot-report's outcome is sent once the network is up" requested "POST $ctl/deploymentBase/7/feedback .*\"closed\",\"result\":{\"finished\":\"success\"},\"details\":\[\"updated to 1.5.0\"\]"
check "...and then forgotten" test ! -f "$work/hb/outcome"

fresh; serve "1.5.0+$target"; ENROLL=409 run
check "a refused token stops before polling" no requested "GET $ctl"

fresh; mkdir -p "$work/state"
printf 'VERSION=1.5.0\nBUILD=%s\nFROM=B\nACTION=%s/deploymentBase/7\n' "$installed" "$ctl" > "$work/state/pending.env"
run boot-report
check "boot-report keeps an updated boot's outcome for hawkBit" grep -qx "FINISHED=success" "$work/hb/outcome"

fresh; mkdir -p "$work/state"
printf 'VERSION=1.5.0\nBUILD=%s\nFROM=A\nACTION=%s/deploymentBase/7\n' "$target" "$ctl" > "$work/state/pending.env"
run boot-report
check "a build that rolled back is kept as a failure" grep -qx "FINISHED=failure" "$work/hb/outcome"
serve "1.5.0+$target"; FEEDBACK=503 run
check "an outcome the server did not take stops the poll" no requested "GET $ctl "
check "...so the build that rolled back is not installed again" no test -f "$work/installed"
check "...and is kept for the next try" test -f "$work/hb/outcome"
FEEDBACK=down run
check "...as when the server cannot be reached" test -f "$work/hb/outcome"
run
check "the next try sends it as a failure" requested "POST $ctl/deploymentBase/7/feedback .*\"closed\",\"result\":{\"finished\":\"failure\"}"

for gone in 410 404 401; do
	fresh; idle; mkdir -p "$work/hb"
	printf 'ACTION=%s/deploymentBase/7\nFINISHED=success\nMESSAGE=x\n' "$ctl" > "$work/hb/outcome"
	FEEDBACK=$gone run
	check "an outcome for an action closed in the UI or gone ($gone) is dropped" test ! -f "$work/hb/outcome"
	check "...and the poll goes on" requested "GET $ctl "
done

# A dev board: the dev CA is there.
dev=20261113000000
cp "$bundle" "$srv/$bucket/$dev.raucb.body"
printf 'VERSION=1.5.0\nBUILD=%s\nURL=https://%s/%s.raucb\nSHA256=%s\nSIZE=%s\nCOMPATIBLE=%s\nCHANNEL=dev\n' \
	"$dev" "$bucket" "$dev" "$sha" "$size" "$m" > "$srv/$bucket/builds/$dev.env.body"
fresh; serve "1.5.0+$target"; DEV_CA=$bundle run
check "a dev board refuses a stable build from hawkBit" no test -f "$work/installed"
check "...and closes the action" requested '"finished":"failure"},"details":\["this dev board takes only dev builds'
fresh; serve "1.5.0+$dev"; DEV_CA=$bundle SIGNED=$dev run
check "...but installs a dev one" test -f "$work/installed"
for c in dev-hawkbit:20261114000000 candidate:20261115000000; do
	cp "$bundle" "$srv/$bucket/${c#*:}.raucb.body"
	printf 'VERSION=1.5.0\nBUILD=%s\nURL=https://%s/%s.raucb\nSHA256=%s\nSIZE=%s\nCOMPATIBLE=%s\nCHANNEL=%s\n' \
		"${c#*:}" "$bucket" "${c#*:}" "$sha" "$size" "$m" "${c%%:*}" > "$srv/$bucket/builds/${c#*:}.env.body"
done
fresh; serve "1.5.0+20261114000000"; DEV_CA=$bundle SIGNED=20261114000000 run
check "...and a branch's dev build (dev-<branch>)" test -f "$work/installed"
fresh; serve "1.5.0+20261115000000"; DEV_CA=$bundle SIGNED=20261115000000 run
check "...but not a candidate, a shipping image" no test -f "$work/installed"

# Automatic updates off: a demo that must not change, or an owner who updates by hand.
fresh; serve "1.5.0+$target"; run auto off; run
check "automatic updates off: an assigned build is not installed" no test -f "$work/installed"
check "...its deployment not even fetched" no requested "GET $ctl/deploymentBase/7"
check "...and its action left open" no requested '/feedback'
check "...and hawkBit is told" requested '"updates":"manual"}}'
run status
check "status says so" grep -q '"auto_updates":false' "$work/out"
run auto on; run
check "turned on again, the waiting build installs" test -f "$work/installed"
check "...and hawkBit is told again" requested '"updates":"auto"}}'

fresh; serve "1.5.0+$target"; run
check "(hawkBit's install waits for the next boot)" test -f "$work/state/pending.env"
run auto off
check "turning updates off puts it back: the next boot keeps this build" grep -qx "status mark-active booted" "$work/rauc-status"
check "...and forgets it" test ! -f "$work/state/pending.env"

fresh; mkdir -p "$work/state"
printf 'VERSION=1.5.0\nBUILD=%s\nFROM=A\n' "$target" > "$work/state/pending.env"; run auto off
check "...but an update applied by hand stays" test -f "$work/state/pending.env"
check "...untouched" test ! -f "$work/rauc-status"

fresh; mkdir -p "$work/state"; echo downloading > "$work/state/phase"; echo "downloading 1.5.0" > "$work/state/message"
flock "$work/state/lock" sh -c ': > "$1/held"; while [ -f "$1/held" ]; do sleep 0.1; done' _ "$work" &
while [ ! -f "$work/held" ]; do sleep 0.1; done
run auto off; busy=$?; rm -f "$work/held"; wait
check "turning updates off while an update runs is refused" test "$busy" -ne 0
check "...without marking that update idle or failed" grep -qx downloading "$work/state/phase"
check "...or touching its message" grep -qx "downloading 1.5.0" "$work/state/message"
check "...and updates stay on" test ! -e "$work/hb/manual"

fresh; run rings beta-tester; idle; run
check "rings: joins a ring at the next enrolment" requested '"tags":\["beta-tester"\]}$'
run status
check "...and status says which" grep -q '"auto_updates":true,"ring":"beta-tester"' "$work/out"
run rings none; run
check "rings none: leaves every ring" requested '"tags":\[\]}$'
run rings gamma
check "rings: nothing else" test -z "$(cat "$work/hb/tags")"

fresh; printf 'POST /api/auto?set=off HTTP/1.1\r\nX-Microduck: 1\r\n\r\n' | run http
check "the page's POST /api/auto turns updates off" test -f "$work/hb/manual"
printf 'POST /api/auto?set=on HTTP/1.1\r\n\r\n' | run http
check "...not without the X-Microduck header" test -f "$work/hb/manual"
printf 'POST /api/rings?set=gamma HTTP/1.1\r\nX-Microduck: 1\r\n\r\n' | run http
check "...nor with an unknown value" grep -q ' 400 ' "$work/out"
exit $fails
