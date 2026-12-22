---
name: claude-code
description: "Hand new coding tasks to Claude Code, inspect background sessions, send follow-ups to the same existing session, and stop sessions. Use for 'have Claude do X', 'how are my Claude sessions doing', 'tell that session to also...', or 'stop it', including from the phone. Distinguish new-task spawn from existing-session send."
enabled: false
requires: [claude, python3]
tags: coding, agents, claude-code, background, remote
---

# Claude Code sessions

One helper does everything, where `<skill-dir>` is this skill's directory:
`python3 <skill-dir>/scripts/cc_sessions.py COMMAND ...` (Python 3.8+). It runs `claude`
from `PATH` with the person's own login and settings; `CLAUDE_BIN` names another
executable, for example a launcher a company provides.

## New session: one call, a few seconds

For any new, independent task ("have Claude do X", "new session"), follow this section
only. Read nothing else first.

1. **Folder.** The repo the person names, or the one this chat is about. Ask one short
   question only when two fit equally.
2. **Brief.** 3 to 8 sentences in the person's language: the goal in their words, the
   context they gave (a link, a screenshot's path, a PR number), the limits they stated,
   and what to do with the result (commit, push, PR) exactly as they allowed it. Leave
   investigation, design and testing to Claude Code. End with
   `When you finish, end with "result:", "needs input:", or "failed:" and a short outcome.`
3. **Long text.** To hand over a whole article or a long brief, save it once as a UTF-8
   file and add `--prompt-file PATH`. Its text goes after the brief in the same prompt.
4. **Spawn, in one command:**

```bash
python3 <skill-dir>/scripts/cc_sessions.py spawn --cwd DIR --name "short task name" -- "BRIEF"
# with a long text:  ... --name "short task name" --prompt-file /path/article.md -- "BRIEF"
```

5. **Report** the `id` and `branch` from its JSON in two or three sentences, plus
   `version_check.warning` in one line if there is one. Then stop. `created_new: true`
   with an id is the confirmation.

Add no other option unless the person asks: `--mode auto|acceptEdits|plan|default`,
`--model`, `--effort`, `--worktree NAME`, `--no-worktree`, `--foxl-hook auto`. In a git
repo the session gets its own worktree and branch. The default mode is `bypass`
(`--dangerously-skip-permissions`): it runs unattended with the person's file and network
access. Say so once, and use a stricter mode when they want one.

**Each of these only turns seconds into minutes, so do not do them:** read the repo's
instructions, settings, CI or docs; check whether local `main` is behind; search past
chats the person did not point at; fetch a page twice; run `doctor`, `status` or `logs`
or read transcripts after the spawn; wait. For about a minute after a spawn, `doctor ID`
can answer `ETARGET` until the worker registers. That is normal: never start a second
session because of it. If the spawn itself fails, report its message. `not trusted` means
the person has to open Claude Code in that folder once.

## Follow-up to an existing session

"Tell that session to also...", or an answer to its question: use `send`, even while it
is busy. Never a new spawn.

```bash
python3 <skill-dir>/scripts/cc_sessions.py send EXACT_ID "MESSAGE" --request-id STABLE_KEY
```

Use the exact 8-character id. Reuse the same `--request-id` when you retry, and never
take a new one to get past `unknown`. Report `accepted: true, queued: true` as "queued in
the existing session" (`next-turn-queue`) or "accepted via the agents UI reply route"
(`agents-ui-reply`). Neither means Claude has read it. A version difference is reported,
not refused. On a refusal (an `E...` code, exit 4) or `unknown` (exit 5), read
`reference/send-details.md` once and follow it. Never stop, resume, fork or respawn to
force delivery. By hand: `claude agents`, select the session, press Space, reply there.

## Status and stop

| Ask | Command |
|---|---|
| How are my sessions? | `overview --json`, once. Counts, then one row per blocked or working session by task name (what it does, branch or PR), then what finished. |
| One session | `status ID --json` |
| Stop it | `stop ID`. The normal CLI stop; it never resumes. |
| Wait, only when asked | `wait ID --timeout 150` |

`list [--all]`, `queue ID` (send receipts) and `doctor [ID] --json` (read-only probe)
exist too. Each command except `spawn` takes `--project DIR` to look only at sessions
started under that folder. Prefer the exact id: an ambiguous name is refused. A `claude`
open in a terminal has no id to send to or stop; `overview` counts those as
`roster.interactive_not_listed`.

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
and runs only after the person's answer. It never runs with `--mode bypass`.

## Safety

Start work only in a confirmed folder. Keep secrets out of briefs and replies. Worktrees
isolate edits, not permissions. Never bypass a trust prompt; edit Claude's registry,
queues, locks or auth files; change the person's binary, config, provider or auth; or
restart the shared supervisor. Never stop, resume or recreate a session to align
versions. Delete a session or worktree only when the person says so.

Read these only when needed: `reference/spawn-details.md` (version check, config
directory, model and effort), `reference/send-details.md` (refusals, unknown outcomes,
old installations), `reference/compatibility.md` (evidence and limits).
