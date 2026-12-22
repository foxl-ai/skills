# Send details

Read this only when a send is refused or unknown, or before replacing an old
installation of this helper. Policy, evidence and limits: `compatibility.md`.

## Same session, one request

A follow-up goes into the same native session, working or idle, and never becomes a new
task. Use a stable request ID for the person's action and reuse it on transport retries.
Without a key, the helper deduplicates identical text for that session. To repeat
identical text later on purpose, use a new key only for a genuinely new request. Never
change keys to evade an `unknown` outcome.

A unique name or full session UUID may resolve to the exact ID, but ambiguous names are
refused. Legacy copy IDs are never silently redirected: inspect the history, confirm the
current ID, then use that ID.

## The native route and its refusals

Native `send` is an **unsupported private POSIX bridge**, not an official CLI command.
On Windows use the agents UI for replies. Spawn, list, status and stop remain
normal CLI operations there; no POSIX process probes or receipt writes run.
**Version differences never block a send by themselves**. Claude Code updates
often, and older sessions keep running under a newer supervisor (the updater may
even delete their old binary). `doctor` and `send` report the available versions
and the route. A failed or timed-out `claude --version` is informational; the
configured CLI must still identify the exact session. `skew: true` is a routing
condition, not an error: on acceptance, report normal skew and any unreviewed
structure in one line, not as a failure or a reason to upgrade or restart.
What decides is the live capability: integer protocol 1 and `carriedPromptsFormat: 1`. A build
whose reply structure has not been reviewed yet is reported as
`negotiated-unreviewed-build` (`reviewed_build: false`), not refused.

How a skewed session is reached: the supervisor only queues "next turn" messages
for a worker of its own build. For a different-build worker the helper sends the
same request the `claude agents` reply box sends (`route: agents-ui-reply`), once.
That route treats text like typed input, so it refuses (before saving a receipt)
text starting with `/` or `!` (`ECOMMAND`), terminal control characters
(`EMESSAGE`), and a session waiting on a question, permission or dialog
(`EBLOCKED`, `doctor` shows `send_ready: false`). Rephrase, wait until it is busy
or idle, or answer in the agents UI. Same-build sessions keep `next-turn-queue`.

Still refused, because sending would be unsafe or impossible: failed negotiation
(`EPROTO`, including native `2.1.293` without the queue format), a wrong,
ambiguous, dying, stopped or non-daemon target (`ETARGET`), unsafe or foreign
socket, key or executable paths (`EPATH`, `EAUTHFILE`, `EPEER`), rejected auth
(`EAUTH`), a supervisor, worker or worker build that changes mid-request
(`ECHANGED`), and an absent endpoint (`ENODAEMON`). Do not restart the daemon,
edit a fingerprint, or downgrade security to make a send work. Use the manual route
below if blocked. See `reference/compatibility.md` for the policy and proof limits;
`reference/standalone-compatibility.md` retains the earlier standalone evidence.

## What to report

`accepted: true, queued: true` means the supervisor acknowledged the reply for the
same ID. For `next-turn-queue`, say **"queued in the existing session"**;
for `agents-ui-reply`, say **"accepted for the existing session via the agents UI reply route"**.
The shared `queued` field does not give the agents UI route next-turn semantics.
Neither acknowledgement means Claude has read it. Native scheduling may combine
messages in one turn; there is no guaranteed queue position or one turn per message.
`observed: false` explicitly means unverified.
The bridge queues ordinary prompt text. It does not answer permission dialogs,
select a structured question's choice, or execute `/model`, `/stop` and other
slash commands. Use the agents peek panel or attach for those interactions.

`rejected`/`refused` (exit 4) means it was not accepted. `unknown` (exit 5) means
it may have arrived. The helper saves an unknown receipt **before sending**,
never automatically resends, and retains receipt keys without pruning. A
repeated request returns the existing receipt, not another reply. This is local
at-most-one-attempt protection, not daemon exactly-once delivery. Changing
`CC_SESSIONS_STATE`, deleting receipts, a new key or another client defeats that
protection. For unknown outcomes, inspect the session before any manual action.

When unavailable, give this manual route: open `claude agents`, select the exact
session, press **Space** to peek, and reply there. Ordinary agents dispatch creates
new work. Never substitute `--resume`, `--bg --resume`, `stop` plus restart,
`--force`, an extra session, direct edits to Claude's registry/queue, or an auth
bypass. A stopped session needs an explicit user decision, not automatic revival.

For status reports, run `overview --json` ONCE and answer from it: the counts,
then one line per blocked or working session (what it is doing, branch/PR), then
what finished. Names are only handles. Run `status ID` only for a session the
person asks about, and read nothing unrelated to the question. `blocked_kind` is
`question` only when the job recorded one; otherwise it may be awaiting review.
Report results from transcripts separately from send acknowledgement receipts.

## Old installations of this helper

The old helper watcher and stop/resume delivery path are retired. `_watch` now
refuses. Reading `list`, `status` or `queue` never starts or repairs a watcher.
Legacy pending entries remain disabled history and are never replayed. `stop`
and explicit `queue --clear` cancel them across recorded copy lineage.

Before replacing an old installation, explicitly retire any already-running old
watcher processes. New send/stop refuse when a legacy watcher PID or lock is live,
but cannot disable old code running elsewhere. Do not run old and new helpers
concurrently. Receipt state defaults to `~/.local/state/claude-code-sessions/`
(or `$XDG_STATE_HOME/claude-code-sessions`); `CC_SESSIONS_STATE` overrides it.
Native registry, roster and queue files are never modified by this helper.
