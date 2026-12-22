# New session details

Read this only when a spawn reports a warning or a refusal, or when the person asks about
the model, the effort or the config directory.

## Where sessions live

New sessions use the supported `--bg` (Claude Code 2.1.284+), with the project's existing
trust confirmation. Use `CLAUDE_BIN` exactly as configured: never auto-discover another
installation, look inside a launcher, or change the person's setup to make a command work.

**Same config directory.** The helper reads `CLAUDE_CONFIG_DIR` (default `~/.claude`)
and the CLI it runs inherits the same value. Each directory has its own supervisor
and sessions. Most people never set it: leave it unset then. Use an absolute path:
the CLI takes `~` literally and resolves a relative path from its own folder, so the
two may look at different directories (the helper says so on stderr and goes on). If
`CLAUDE_BIN` is a launcher that selects its own directory, export `CLAUDE_CONFIG_DIR`
with that directory too, or the helper looks at another one.

## The task text

The brief and the text of `--prompt-file` are one argument of one `claude --bg` call, so
nothing in them is run by a shell. A file that is missing or is not UTF-8 text starts no
session. A text that starts with `-`, such as a page's front matter, gets a line break in
front, so the CLI does not read it as an option. A text too long for one command on this
computer is refused: save it in the project folder and name that file in the brief.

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
build are left alone and still take replies (`send-details.md`).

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
