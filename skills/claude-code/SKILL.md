---
name: claude-code
description: "Hand new coding tasks to Claude Code, inspect background sessions, send follow-ups to the same existing session, and stop sessions. Use for 'have Claude do X', 'how are my Claude sessions doing', 'tell that session to also...', or 'stop it', including from the phone. Distinguish new-task spawn from existing-session send."
enabled: false
requires: [claude, python3]
tags: coding, agents, claude-code, background, remote
---

# Claude Code sessions

Use one helper, where `<skill-dir>` is this skill's directory:

```bash
python3 <skill-dir>/scripts/cc_sessions.py <command> ...
```

Python 3.8+. A normal Claude Code install needs no setup: the helper runs `claude`
from `PATH` with the person's own login and settings. `CLAUDE_BIN` selects another
executable, for example a launcher a company provides; use it exactly as configured.
Never auto-discover another installation, look inside a launcher, or change the
user's binary, config, provider, auth, or running daemon to make a command work.
New sessions use supported `--bg` (Claude Code 2.1.284+), with the project's
existing trust confirmation. Do not bypass trust or permission prompts.

**Same config directory.** The helper reads `CLAUDE_CONFIG_DIR` (default `~/.claude`)
and the CLI it runs inherits the same value. Each directory has its own supervisor
and sessions. Most people never set it: leave it unset then. Use an absolute path:
the CLI takes `~` literally and resolves a relative path from its own folder, so the
two may look at different directories (the helper says so on stderr and goes on). If
`CLAUDE_BIN` is a launcher that selects its own directory, export `CLAUDE_CONFIG_DIR`
with that directory too, or the helper looks at another one.

## Commands

| Command | Meaning |
|---|---|
| `spawn --cwd DIR [--name N] -- TASK` | Create a **new** background session. `start` is an alias. Default: an isolated worktree/branch in git projects. |
| `send ID\|NAME MESSAGE [--request-id KEY]` | Queue a follow-up into the **same existing native session**, working or idle. Never stop, resume, fork or create a replacement. |
| `doctor [ID\|NAME] --json` | Read-only protocol and ownership probe. With a target, validate its exact identity and report versions, `skew`, the send `route` and `warnings`. Never starts a daemon. |
| `list [--all] [--json]` | Show sessions, blocked first. Include finished sessions with `--all`. |
| `overview [--json]` | ONE read-only snapshot: counts by state, details for working, blocked and still-running sessions (last steps, branch, PR, receipts), what finished in the last day (newest first). Use it for "how are my sessions doing". |
| `status ID\|NAME [--json]` | Read progress, recent tools, last message, branch/commits/PR and send receipts. |
| `queue ID\|NAME [--json]` | Read send receipts and retired legacy queue history. Not the native queue depth. |
| `queue ID\|NAME --clear` | Cancel **legacy pending** messages only. Cannot recall native accepted replies. |
| `wait ID\|NAME [--timeout S]` | Wait for current work (default 150 seconds). Not proof a particular reply was consumed. |
| `stop ID\|NAME` | Stop through the normal CLI, cancel legacy pending work first, never resume automatically. |

Prefer the exact 8-character native ID. A unique name or full session UUID may
resolve to it, but ambiguous names are refused. Legacy copy IDs are never
silently redirected. Inspect history, confirm the current ID, then use that ID.

Spawn options: `--mode bypass|auto|acceptEdits|plan|default`, `--model`, `--effort`,
`--worktree NAME`, `--no-worktree`, `--foxl-hook auto`. Existing defaults are unchanged.

## In a Foxl chat

The person can mention a background session in a Foxl chat (`@` in the composer).
Foxl sends the message with `send` and posts the session's reply in that chat; you
do not relay it. To read what a session wrote yourself:

```bash
python3 <skill-dir>/scripts/cc_participant.py read ID|NAME [--after N] --json
```

It prints the session's own words and a one-line name of each tool call after
transcript line N, the `next` line to pass next time, and `turn_done`. Never tool
results, the session's instruction files or its job state.

When the person wants to approve a new session's steps from Foxl, spawn it with
`--foxl-hook auto`: each permission prompt then shows as Allow and Deny in Foxl,
and runs only after the person's answer. Without it the session runs as before
(bypass by default). `--foxl-hook` never runs with `--mode bypass`.

## Version check before a new session

Right before `spawn`, the helper compares the configured CLI with the running
supervisor, Claude Code's background service (one read-only ping). **It only reports.**
An old CLI, a slow or updating supervisor, unusual permissions or an unusual config
directory never stop a start. Read `version_check` in the result:

- `preflight-match`: same build. A fourth number (`2.1.353.2055`) is a launcher's own
  build number and is not compared with a three-part version.
- `different-build`: started on another build than the supervisor's. A newer CLI is
  normal after an update and needs nothing. For an older CLI, `warning` says to run
  `claude update` or choose the newer copy: pass that on once.
- `unverified...`: nothing could be compared, for example with no supervisor, no answer
  in time, an unknown protocol or loose permissions. Never call it a match.
- Refused with `EFOREIGN`, the only refusal: another user of this computer owns or
  serves the supervisor's socket. No session was started. Report it and change nothing.

In every other case the session was started: do not start it again. Pass a `warning`
on in one line. Never restart the supervisor, stop sessions, change permissions or
switch binaries yourself because of this check.

It is a preflight, not proof of the new worker's build: an update can land in
between. Once the session is live, `doctor ID --json` shows its actual version.
`config_dir_confirmed: false` means the new session was not seen in the helper's
config directory. Check the directory setting above; do not start it again.

The helper's own CLI calls get `DISABLE_AUTOUPDATER=1`, except a `--bg` call with no
known supervisor, which could pass it on to the one it starts. No setting is changed,
and updates by other Claude processes still happen. Existing sessions on an older
build are left alone and still take replies (see below).

## Model and effort

`--model` and `--effort` are passed on unchanged; without them the session uses the
person's own settings. Do not add either unless the person asks.

- Opus 5.6 and Sonnet 5.6 start at `medium` effort, and a level saved for 5.5 does not
  carry over. Pass `--effort xhigh` when it is wanted. `CLAUDE_CODE_EFFORT_LEVEL`
  overrides `--effort`, and an organization or `maxEffortLevel` cap can lower it.
- Both have a 1M context window without a suffix. `[1m]` on them is accepted and
  changes nothing; quote it in a shell (`--model 'opus[1m]'`).
- Model IDs and availability depend on the provider, region, organization and
  account. Bedrock uses IDs such as `global.anthropic.claude-opus-5-6`. An ID that
  works on one account may be refused on another.
- Anthropic recommends 2.1.354 or later for the 5.6 models (`claude update`). A
  company launcher has its own release line: do not replace it to reach that number.
- A started session does not prove which model answered. If it matters, check the
  model recorded in the session's transcript, and report a fallback as a fallback.

## New task versus follow-up

For a **new task**, confirm the folder rather than guessing between repos. Write
a complete brief with goal, scope, tests and authorized result handling. Respect
user-specific commit/push/PR permissions and prohibitions. Finish the brief with:
`When you finish, end with "result:", "needs input:", or "failed:" and a short outcome.`
Use `spawn`, then report its ID and branch. Do not wait unless asked.

For **"tell that session to also..."** or an answer to an existing session, use
`send`, even while it is busy. Do not turn it into a new task. Use a stable request
ID for the user's action and reuse it on transport retries. Without a key, the
helper deduplicates identical text for that canonical session. To intentionally
repeat identical text later, use a new key only for a genuinely new user request.
Never change keys to evade an `unknown` outcome.

Native `send` is an **unsupported private POSIX bridge**, not an official CLI command.
On Windows use the agents UI for replies. Spawn, list, status and stop remain
normal CLI operations there; no POSIX process probes or receipt writes run.
**Version differences never block a send by themselves** (only a new spawn, above). Claude Code updates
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

Only background sessions are listed. A `claude` open in a terminal has no ID to send
to or stop; `overview` counts those as `roster.interactive_not_listed`.

## Legacy migration and safety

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

The default spawn mode remains `bypass` (`--dangerously-skip-permissions`), which
runs unattended with the user's file and network permissions. Explain that once,
and use a stricter mode when requested. Worktrees isolate edits, not permissions.
Only start requested work in confirmed folders. Keep secrets out of briefs and
reply text. Delete a session/worktree only with explicit authorization.
