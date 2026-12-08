#!/bin/sh
# hawkbit-register.sh <machine> <manifest>: make a published build assignable in
# hawkBit (docs/agents/hawkbit.md). <manifest> is a channel or build manifest in
# the OS bucket, without .env: `stable`, `dev`, `builds/20261120113737`.
#
# Creates software module + distribution set `<COMPATIBLE>` / `<VERSION>+<BUILD>`
# (the version the robot reads the build id from). No artifact: the robot reads
# os/<machine>/builds/<BUILD>.env from the bucket and downloads from its CDN. Does
# nothing if the set already exists, so a re-run is safe. promote-os.yml runs it
# for each new stable build, as the server's `ci` user.
#
# Env: HAWKBIT_AUTH=user:password, HAWKBIT_URL (default: the Space).
set -eu
MACHINE=$1 MANIFEST=$2
: "${HAWKBIT_AUTH:?user:password}"
API=${HAWKBIT_URL:-https://pollen-robotics-microduck-hawkbit.hf.space}/rest/v1
BUCKET=https://huggingface.co/buckets/pollen-robotics/microduck-os/resolve/os

die() { echo "$0: $*" >&2; exit 1; }
env=$(curl -sfL --retry 3 "$BUCKET/$MACHINE/$MANIFEST.env") || die "no manifest $MACHINE/$MANIFEST"
get() { printf '%s\n' "$env" | sed -n "s/^$1=//p" | head -n 1; }
VERSION=$(get VERSION) BUILD=$(get BUILD) COMPATIBLE=$(get COMPATIBLE) CHANNEL=$(get CHANNEL)
[ "$COMPATIBLE" = "$MACHINE" ] || die "$MANIFEST is for '$COMPATIBLE', not $MACHINE"
printf '%s' "$BUILD" | grep -Eqx '[0-9]{14}' || die "$MANIFEST: bad BUILD '$BUILD'"
[ -n "$VERSION" ] || die "$MANIFEST: no VERSION"
case $VERSION in *"$BUILD") ;; *) VERSION=$VERSION+$BUILD ;; esac

# No pipes into jq: a refused request must stop the script, not feed jq nothing.
api() { curl -sS --fail-with-body -u "$HAWKBIT_AUTH" "$@"; }
json() { api -H 'Content-Type: application/json' "$@"; }

q=$(printf 'name==%s;version==%s' "$COMPATIBLE" "$VERSION" | sed 's/+/%2B/g')
found=$(api "$API/distributionsets?q=$q") || die "cannot list sets: $found"
if [ "$(printf '%s' "$found" | jq '.total')" != 0 ]; then
	echo "$COMPATIBLE $VERSION: already registered"
	exit 0
fi

meta=$(jq -n --arg n "$COMPATIBLE" --arg v "$VERSION" --arg d "$CHANNEL build $BUILD" \
	'[{name: $n, version: $v, description: $d, type: "os"}]')
if ! r=$(json -d "$meta" "$API/softwaremodules"); then
	# hawkBit keeps a deleted module that an action used, out of every listing,
	# and it still takes the name and version.
	case $r in *entityAlreadyExists*) die "$COMPATIBLE $VERSION was registered and deleted: hawkBit keeps its name, it cannot be registered again" ;; esac
	die "software module not created: $r"
fi
sm=$(printf '%s' "$r" | jq '.[0].id')
r=$(json -d "$(printf '%s' "$meta" | jq --argjson sm "$sm" '.[0].modules = [{id: $sm}]')" \
	"$API/distributionsets") || die "set not created: $r"
printf '%s' "$r" | jq -r '.[0] | "registered \(.name) \(.version) as set \(.id)"'
