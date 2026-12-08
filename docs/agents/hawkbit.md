# hawkBit fleet updates — what an agent needs to know

From the stable after 1.4.2 (likely 1.5.0), stable robots update automatically
by default: an admin starts a rollout in the hawkBit UI, robots install it. An
owner can turn that off (below). 1.4.2 robots get there with one manual update
from the phone app.

| | where |
|---|---|
| Server (public HF Space) | `pollen-robotics/microduck-hawkbit`, repo `microduck_hawkbit/` in the workspace |
| UI (private HF Space, org members) | `pollen-robotics/microduck-hawkbit-ui` |
| Robot side | `microduck-osupdate hawkbit`, run by `microduck-osupdate-hawkbit.timer` once per boot (2 min in), retried every 10 min while it fails |
| Tests | `scripts/test-osupdate-hawkbit.sh` (fake curl/rauc/robotctl) |

## Why not rauc-hawkbit-updater

meta-rauc ships it, and it would install a bundle by calling RAUC directly.
That skips everything `microduck-osupdate apply` checks before touching the
other slot: the battery, the daemon-update lock (`updaterd` must not be mid
install when the slot switches), downgrade refusal on a production board (the
script does it, not RAUC), the bundle's signed build against what was asked
for, and the slot-health good record. It also reports success as soon as RAUC
returns, so a new slot that fails the health gate and rolls back still counts
as a success in the rollout. So hawkBit only says *which* build; `apply`'s
`install_target` installs it, and `boot-report` closes the action from the
boot that settles it.

## What a poll does

1. Identity: the id is the SoC serial from `robotctl system info` (the same
   value remote access uses). The token is 24 random bytes, made once in
   `/var/lib/robot/hawkbit/token` (data partition, survives slot switches,
   not a reflash).
2. `boot-report`'s outcome, if any (`/var/lib/robot/hawkbit/outcome`), is sent,
   since boot-report runs before the network is up. Nothing is polled until
   the server has it: its action is still open, and a poll would install the
   build that just rolled back again.
3. `POST /enroll` (trust on first use, see `enroll.py` in the server repo) with
   board, build and the tags in `/var/lib/robot/hawkbit/tags`
   (`alpha-tester`/`beta-tester`, one per line; an empty file opts out, no file
   leaves the tags alone). Then the attributes `compatible`, `build`, `channel`.
   Once per boot, again when the body changes.
4. Poll. hawkBit only names the build: a set's version must end in the
   14-digit build id (`scripts/hawkbit-register.sh` names them `<VERSION>+<BUILD>`; `promote-os.yml`
   runs it for each new stable build, as the server's `ci` user, which can
   create sets but not roll them out), and
   sets carry **no artifact**. The robot reads `os/<machine>/builds/<BUILD>.env`
   from the public OS bucket, exactly as `apply BUILD` does, and downloads from
   the bucket's CDN without the token: serving 145 MB per robot through the
   Space would not hold for a fleet. So only a published build (CI's dev,
   candidate or stable) can go through hawkBit. The sha256, the size and RAUC's
   signature are checked, and the signed build must be the one hawkBit named.
   An unreachable bucket leaves the action open; a build with no manifest there
   closes it as failed.
5. Install with `install_target`, **no reboot**: the slot is made active and
   starts at the next boot. The action stays "running" until then.

A refusal (signature, build mismatch, downgrade, bad deployment) closes the
action as failed. A reason to wait (battery under 30 %, a daemon update, a
failed download, which resumes) leaves it open for the next poll. Before an
install starts, nothing the poll hits is written to the page's message, so an
offline robot does not show a warning on every retry; it goes to the journal.

## Things that bite

- **Rollout filters must name the board and the channel.** hawkBit does not
  know either. Filter on `attribute.compatible==microduck-face-board-v1` (the
  customer board) and `attribute.channel==stable`. A dev board trusts both
  CAs, so a stable build would turn it into a shipping board (no root ssh):
  the robot refuses any build whose manifest `CHANNEL` is not `dev`, and the
  action closes as failed. Without the channel filter, a stable rollout would
  count every dev board as a failure.
- **An owner can turn automatic updates off** (`microduck-osupdate auto off`,
  the 8090 page, `auto_updates` in `status`): for a demo that must not
  change, or to update by hand only (`apply`). The robot still enrolls,
  reports and sends outcomes, with the attribute `updates=manual`, but leaves
  an assigned action open, unfetched, until updates are on again. Turning it
  off also puts back an install hawkBit staged for the next boot (`rauc status
  mark-active booted`); one applied by hand stays. Rollout filters add
  `attribute.updates==auto`, or every such robot holds its group at
  "running". `rings alpha-tester|beta-tester|none` writes the tags file the
  same way; both take effect at the next poll.
- **An outcome nobody can take is dropped.** A result for an action closed in
  the UI (Force Quit: 410), gone (404) or a deleted target (401) is not kept,
  or the robot would never poll again. A network error or a 5xx keeps it.
- **A reflash makes a new token**, and `/enroll` refuses it (409) for a known
  id. Delete the target in the UI and the robot enrolls at its next poll.
- **A cancel is not answered**: force it in the UI. The server's polling time
  is ignored: a robot polls once per boot.
- **An update takes two boots.** The poll of one boot installs it; the next
  boot runs it, and its poll reports the outcome. A robot that is never
  restarted never takes an update.
- **An image older than this branch drops the outcome.** Its boot-report knows
  no `ACTION`, so an install hawkBit made into such an image stays "running".
