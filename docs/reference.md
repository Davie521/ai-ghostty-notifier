# Reference

Everything the [README](../README.md) leaves out: the manual install, the exact
behavior, every setting, how it works, troubleshooting, the test suites and uninstall.
The quickest install is to hand [agent-install.md](agent-install.md) to a coding
agent; this file is the same ground, written for a person.

## Manual install


The companion **ClaudeGhosttyNotify.app is required**. Its Swift executable
handles hook input, terminal binding, notification policy and fallback delivery.
The shell files are only stable launchers; hooks need neither jq nor Python.
The resident process does not have to stay running, but the app must remain
installed.

One command does steps 1–3 below from the current [release](releasing.md), a
signed and notarized build, with no clone and no Swift toolchain. It is the
path [agent-install.md](agent-install.md) tries first:

```bash
curl -fsSL https://github.com/Davie521/ai-ghostty-notifier/releases/latest/download/setup.sh | bash
```

With more than one Claude configuration directory, run it once more for each
of the others, with `CLAUDE_CONFIG_DIR=<dir>` in front of `bash` and
`--claude --no-codex` after `bash -s --`.

### 1. Build and install the required app

Use macOS with Ghostty's AppleScript support and a Swift 6 toolchain. Build from
a checkout containing the native hooks:

```bash
bash scripts/build-agent.sh --build-only
bash scripts/install-agent.sh
```

The first command only builds and signs the checkout's app. The second
**installs or replaces the app and restarts its service**, registers a LaunchAgent
and opens the notification-permission flow. Do not use the install command when
you only want to test a build.

Upgrading while sessions are in use is fine. Before it stops the previous
version, the installer takes the execute bit off the installed binary and leaves
a marker beside it, so that a hook firing in those seconds cannot start a process
of the old version that would outlive the replacement. Hooks registered from a
checkout or a plugin honour the marker too, rather than starting the build beside
them. Until the new copy is in place, usually a second or two and at most about a minute, hooks do nothing:
a notification due in that window is not shown. The previous version is replaced
only once none of its processes is left. If that cannot be confirmed, or the
install fails or is interrupted, the bit goes back on, its LaunchAgent is loaded
again and the previous version keeps working. Only `kill -9` on the installer
can leave the way in shut; rerun the installer to put that right.

The app is copied to
`~/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app`.
Both hook entrypoints and launchd use this durable location, so moving the source
checkout does not break them. Building alone does not update that installed copy.

### 2. Register Claude Code hooks

For this checkout, run:

```bash
bash install.sh --register-settings
```

It verifies that the native app is installed, copies the small launchers to
`<config>/hooks/` and the [`ghostty-nudge` skill](#when-claude-needs-you) to
`<config>/skills/`, and merges the launchers' entries into
`<config>/settings.json`, where `<config>` is `$CLAUDE_CONFIG_DIR` when set and
`~/.claude` otherwise. The merge keeps everything else in the file, copies it
aside first as
`settings.json.ghostty-notify-backup-<time>`, adds nothing to an event that
already runs one of these launchers, and writes nothing when the file does not
parse or when the plugin is enabled. With more than one configuration
directory, run it once per directory with `CLAUDE_CONFIG_DIR` set. Without
`--register-settings` it only prints the snippet to merge by hand;
[example-settings.json](../example-settings.json) contains the complete example.

Alternatively, a plugin containing this same native-hook revision auto-registers
the hooks through [hooks/hooks.json](../hooks/hooks.json). Install the app first,
then register the plugin in Claude Code:

```text
/plugin marketplace add Davie521/ai-ghostty-notifier
/plugin install ai-ghostty-notifier@ai-ghostty-notifier
```

Choose manual or plugin registration, not both. To test a checkout, use the
manual install: the marketplace serves the last published version, not your
working copy. Without the app the plugin cannot notify; the first prompt of
each session then says so, with the command that installs it (not inside tmux,
where no notifications are posted anyway).

### 3. Register Codex CLI hooks, if used

For a Codex CLI with lifecycle hooks, run from the same checkout:

```bash
python3 scripts/install-codex.py
```

Python 3.11+ is needed **only for this installer**. It copies launchers into
`~/.codex/ghostty-notify/`, adds `UserPromptSubmit` and `Stop` entries to
`~/.codex/hooks.json`, puts the [`ghostty-nudge` skill](#when-claude-or-codex-needs-you)
in `~/.codex/skills/`, and preserves unrelated settings/hooks. `CODEX_HOME`
is supported. Start Codex in Ghostty and use `/hooks` to trust new entries.

Re-running the installer preserves existing hook definitions and positions where
possible. If retiring an old entry moves another hook's trust position, the
installer reports it. It also removes this project's old `notify` callback,
including a recognized `--previous-notify` wrapper, while keeping the wrapper's
own callback. Changed existing config files receive private backups under
`~/.codex/backups/`.

The installer narrows Codex's built-in TUI notifications to
`["approval-requested", "plan-mode-prompt"]` when needed, avoiding duplicate
turn-complete alerts while keeping those prompts.

### 4. Permissions and restart

Allow notifications and, when requested, Automation control of Ghostty.
In **System Settings → Notifications → AI Ghostty Notifier**, choose
**Persistent** if you want the alert and its action to remain visible.
Allow the app in any Focus modes you use. External notification backends require
their own notification authorization.

If you keep Ghostty windows on more than one Space, also allow
**Accessibility** when macOS asks. It asks the first time a click finds the
session's window on a Space you are not looking at, or cannot rule that out
without the permission: going there takes bringing that window forward the way
window switchers do, or else a press of your own "Move left/right a space"
shortcut, and macOS allows either only with this permission. Without it the click still selects the tab but
brings its window to the Space you are on, and the menu bar item says what is
missing. Nothing else uses the permission.

Restart open Claude/Codex sessions to load their hook registrations and settings.
The app's menu bar item shows authorization and alert-style status — a problem
System Settings can fix links straight to it — and lists the sessions waiting
on you; click one to jump to its tab.

Tasks under the minimum duration (3 minutes by default) never notify, so a
quick prompt shows nothing. To check an install, send a test notification
through the resident app:

```bash
"$HOME/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" --test
```

Its **Go to tab** returns to the tab that was in front when you ran it, and it
withdraws itself after two minutes. When it cannot send, it says why (the
agent is not running, notifications are not allowed) and exits 1.
`setup.sh` sends one at the end of an install.

### Runtime-only installation (no resident service)

The app is required; keeping its resident process running is optional:

```bash
bash scripts/build-agent.sh --build-only
bash scripts/install-agent.sh --no-start
```

This copies and verifies the app without starting a LaunchAgent, registering
with LaunchServices or opening permission prompts. It refuses an existing
LaunchAgent installation or a live resident (including a manually started app);
use the normal installer to upgrade either safely. `--test` goes through the
resident, so here it only reports that the agent is not running; check with a
task longer than the minimum duration instead.

Install `terminal-notifier` for display-only fallback when the resident is not
ready or authorized: `brew install terminal-notifier`. It has no click-to-jump,
focus watcher or expiry timer; a new prompt clears its notification. Set
`GHOSTTY_NOTIFY_AGENT_APP` to an empty string in hook settings to prevent
automatic resident routing/launch. Hook processing and the temporary worker are
still **Swift**, not a shell fallback. With neither an available resident nor an
external notification backend, the hook cannot display notifications.

### Upgrade from the shell-based version

Build and install the new app **before** updating hook registrations/files.
Then rerun the appropriate hook installer (or update a matching plugin) and
restart open CLI sessions. Stable launcher filenames preserve hook trust;
round/rate records and older agent state remain readable.

Missing or old app bundles cause hook installers to fail before copying hooks.
At runtime a missing app produces a diagnostic, drains stdin and exits
successfully to avoid blocking the CLI, but sends no notification.
Uninstalling the app no longer activates a complete shell implementation.

Private `GHOSTTY_NOTIFY_FOCUS_SCRIPT` and `GHOSTTY_NOTIFY_CLEAR_SCRIPT`
overrides are retired; focus and clearing are native operations. Old helper
files may remain in upgraded directories but are not invoked or reinstalled.

## Behavior

| Task duration | Notification |
| --- | --- |
| Under 3 minutes | None |
| 3–10 minutes | Silent notification |
| 10 minutes or more | Notification with a sound |

<img src="assets/notification.png" alt="A real notification: Claude, 200-second timer test — my-app, Finished after 3m 24s" width="344">

Defaults are configurable ([every setting](#configuration)).
The sound is the app's own, a soft electric-piano chord; a nudge (below), when
`GHOSTTY_NOTIFY_NUDGE_SOUND=1` gives it one, has a falling two-note call
instead, so you can tell the two apart without looking.
Both are made at build time by [scripts/make-sounds.py](../scripts/make-sounds.py).
Without the app, terminal-notifier plays macOS's Glass and Ping in their place.
Resident notifications expire after 20 minutes unless cleared
earlier. Focusing the session's tab or submitting another prompt withdraws its
notification. Permission/input prompts are silent unless
`GHOSTTY_NOTIFY_ON_PROMPT=1`.

A Claude turn that ends while background work it started is still running (a
command sent to the background, a background subagent, a workflow, a monitor)
is paused, not finished: Claude wakes the session when that work ends. Such a
stop does not notify. The report that wakes the session (a
`<task-notification>`, or a subagent's `<agent-message>` hand-back) continues
the same run, if it comes while the round is held and from the same Claude
process (only the awaited work's report is crossed off the list of what the
round waits on), so when the session is really done the notification
counts the whole wait, from the first tool call after your prompt. A message you send while
the turn is running joins that run too. Work still running from before your
last prompt, such as a dev server, does not count, and neither do Claude's own
housekeeping tasks, which do not wake the session; a turn that itself leaves a
long-lived process running, such as a dev server it just started, is taken as
waiting on it and does not notify. In a session's first round every monitor
counts as already running, since a plugin may start one; and while a subagent
or workflow from an earlier round is still running, new background commands
and monitors do not count either, as they may be its own. A round is only held when what already ran
at its start is on record, so whenever that is not known it notifies as
before: after a turn you interrupted, in the first round of a session that was
resumed or already open when this version was installed, and with an older
Claude Code that does not say what is running.
A Claude stop goes to the resident app only if it advertises `clock-id-v1`;
an older one would clear the clock of a turn the round went on with, so a
worker of the hook's own version takes the stop instead.
`GHOSTTY_NOTIFY_WAIT_BACKGROUND=0` turns this off.

<a id="when-claude-needs-you"></a>

### When Claude or Codex needs you

The notifications above come when a run ends. When Claude Code or Codex CLI
needs you part-way through (Face ID on your phone, a verification code, a QR scan, a
decision it cannot make for you), it can call you itself:

```bash
"$HOME/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" --nudge "Pick which of the two migrations to run first"
```

The installers put a `ghostty-nudge` skill in `<config>/skills/` for Claude
Code and in `$CODEX_HOME/skills/` for Codex, and the plugin carries the same
one. It tells the agent when to run this: only when it
needs you to act and you may not be watching, once for each thing it needs,
never for progress or for the end of a run.

A nudge is the session's own notification. It is silent unless
`GHOSTTY_NOTIFY_NUDGE_SOUND=1`: the agent asks while you are usually still
nearby, and a sound is kept for the long runs you walked away from. It carries the
session's title and project, and its Go to tab returns to the session's tab.
The menu bar lists it, and it clears like the others: when you return to the
tab, when you send a prompt, or after `GHOSTTY_NOTIFY_TIMEOUT`. A later nudge,
or the run's completion notification, replaces it. Inside tmux nothing is
posted: `--nudge` says so and exits 1.

Some steps you do somewhere else, a captcha to slide on your phone say, and
there is nothing to come back to the tab for. For those the agent adds
`--no-return`:

```bash
"$HOME/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" --nudge --no-return "Slide the captcha in Taobao on the iPhone"
```

Such a nudge has no Go to tab button, and since you never come back to clear
it, it does not wait for you. The agent watches for your step anyway, and once
it lands it takes the nudge back:

```bash
"$HOME/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" --nudge-done
```

Either way the nudge goes by itself after fifteen seconds (sooner if
`GHOSTTY_NOTIFY_TIMEOUT` is shorter): you take it in as it comes up, and the
step itself is on your phone. Quitting the app from the menu bar takes it too,
since nothing would be left to run that timer. `--nudge-done` takes back only a nudge:
should the run's completion notification have replaced it already, that one
stays. Both need an app at least as new as the command; an older one still
running is reported, not sent to, so restart it after an update. The app
bundle carries `Contents/Resources/nudge-v2` from the version that knows them
on, and the skill looks for it first, since a plugin update can bring the skill
before the app.

It finds its session through `CLAUDE_CODE_SESSION_ID` or `CODEX_THREAD_ID`,
which Claude Code and Codex set for the commands they run (with both set, as
in Codex started from Claude Code, the CLI nearest above the command wins), and
the tab through what that session's hooks recorded, so it never touches the
terminal. A Codex session's hooks record its tab only at the end of a run long
enough to notify, because while Codex works it rewrites the tab title ten
times a second; until then the app looks for the one tab titled after the
session (Codex shows its thread name there), and when none or several are,
Go to tab only brings Ghostty forward. It goes through the resident app only. Codex's sandbox refuses
writes under `~/.claude`, so there the nudge goes to a second queue in the
user's own temporary directory, which the sandbox leaves writable and from
which the app takes nudges and `--nudge-done` and nothing else; it needs no escalation. When it cannot send (no session, the app not running, notifications not
allowed), it exits 1 and says why; the skill then has Claude say what it needs
in its reply instead. A nudge the app has not taken within five seconds is
taken back, so it does not turn up later after the agent has already asked in
its reply.

Notifications, the menu bar and the alert-style guidance are in English or
Simplified Chinese. macOS chooses per app from your language list; to give this
app a different language from the system, use System Settings › General ›
Language & Region › Applications. A session title or a message from the CLI is
shown as it came.

<a id="jump-to-what-is-waiting"></a>

### Jump to what's waiting, from a key or a pedal

```bash
"$HOME/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" --jump-waiting
```

goes where a click on the newest notification would: to the tab of the session
that notified you last and is still waiting, the top row of the menu bar list.
Its notification comes down, as it would for a click. Bind it to anything that
can run a command (a keyboard shortcut, a mouse button, a foot pedal); the app
does not care which, and without one nothing changes. It prints nothing when it
works, and its exit status says whether anything moved:

| Exit | Meaning |
|---|---|
| 0 | The app was asked to go there |
| 1 | Nothing is waiting; nothing moved |
| 2 | The app is not running or cannot be reached; nothing moved |

So a binding can do something else when nothing is waiting. This one, as a
Karabiner-Elements `shell_command` for example, goes to the waiting session,
else to Ghostty's next tab:

```sh
"$HOME/Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" --jump-waiting || osascript -e 'tell application "Ghostty" to perform action "next_tab" on focused terminal of selected tab of front window'
```

The first time the fallback runs, macOS asks whether the program running it
may control Ghostty.

## Configuration

Claude reads environment variables from its `settings.json` `env` block.
Codex reads `~/.codex/ghostty-notify/config.json`; environment entries win,
**even when explicitly empty**. On first Codex installation, public notification
preferences are copied from Claude's settings when present. Source-specific
paths and private helper controls are not copied.

| Variable | Default | Meaning |
| --- | --- | --- |
| `GHOSTTY_NOTIFY_MIN_ELAPSED` | `180` | Minimum duration for a completion alert, seconds |
| `GHOSTTY_NOTIFY_SOUND_ELAPSED` | `600` | Minimum duration for a completion sound |
| `GHOSTTY_NOTIFY_NUDGE_SOUND` | `0` | `1`, `true`, `yes`, `on` give a nudge its sound |
| `GHOSTTY_NOTIFY_WAIT_BACKGROUND` | `1` | `0`, `false`, `no`, `off` notify when a Claude turn stops even if its background work is still running |
| `GHOSTTY_NOTIFY_TIMEOUT` | `1200` | Expiry in seconds; `0` disables automatic expiry |
| `GHOSTTY_NOTIFY_BACKEND` | `auto` | Ready resident first, then display-only terminal-notifier; explicit `terminal-notifier` skips resident delivery. `agent` behaves like `auto`; the retired `alerter` and unknown values behave like `terminal-notifier` |
| `GHOSTTY_NOTIFY_ON_PROMPT` | `0` | Only `1` enables immediate Claude permission/input alerts |
| `GHOSTTY_NOTIFY_CLEAR_ON_FOCUS` | `1` | `0`, `false`, `no`, `off` disable focus clearing |
| `GHOSTTY_NOTIFY_AGENT_APP` | discovered | Resident bundle path; empty disables resident use, not the required native runtime |
| `GHOSTTY_NOTIFY_NATIVE_APP` | installed app | Environment-only bootstrap override for the native executable's app; not read from Codex config |
| `GHOSTTY_NOTIFY_MENU_BAR` | `1` | Resident-process setting; false-like values hide its menu bar item |
| `GHOSTTY_NOTIFY_SPACE_TRAVEL` | switch | Resident-process and `--focus` setting; `walk` makes a jump to another Space press the "Move left/right a space" shortcut instead of switching straight there |
| `GHOSTTY_NOTIFY_HOOK_DEADLINE` | `12` | Seconds before a hook process gives up and exits successfully; clamped to 1–120. Without the app, the launcher's input drain is bounded by it too. Read from the process environment only: for Codex, `config.json` is read too late for it |
| `GHOSTTY_NOTIFY_APP_NAME` | `Claude` | App name in Claude notifications; Codex is always `Codex` |
| `GHOSTTY_NOTIFY_GROUP_PREFIX` | `ghostty-notify` | Group prefix for external-backend delivery and removal; Codex defaults to `codex-ghostty-notify` |
| `GHOSTTY_NOTIFY_SESSION_DIR` | `<notifications>/ghostty-sessions` | Per-session state; `<notifications>` is `~/.claude/notifications` or `$CODEX_HOME/notifications` |
| `GHOSTTY_NOTIFY_RATE_DIR` | `<notifications>/state` | Rate-limit state, same base directory |
| `GHOSTTY_NOTIFY_TTY` | inspected | Terminal device override, a character device under `/dev/`. A Claude session with no terminal at all (a headless `claude -p`) is ignored unless this names one; a Codex session still needs a terminal CLI ancestor |
| `GHOSTTY_NOTIFY_CODEX_SETTLE` | `1.5` | Seconds Codex waits after Stop for its TUI title to settle before binding |
| `GHOSTTY_NOTIFY_MARKER_RETRY_DELAYS` | Codex `0.5 1 2 3`, Claude none | Whitespace-separated delays between tab-lookup retries, at most 8; explicit empty disables retries |
| `CODEX_HOME`, `CODEX_SQLITE_HOME` | `~/.codex`, `$CODEX_HOME` | Where Codex title and state lookup reads; SQLite is opened read-only |

A hook never holds the CLI for long: each terminal query is bounded, the hook
process ends itself at `GHOSTTY_NOTIFY_HOOK_DEADLINE`, and the shipped hook
entries set `"timeout": 15`. Keep that field if you write the entries by hand.
Without it Claude Code waits up to 600 seconds for a command hook, which is how
a stuck hook once looked like a hung session
([incident](incident-2026-09-17-pretooluse-hang.md)).

Elapsed/timeout settings accept nonnegative integers; missing, empty or invalid
values use their defaults. Empty means something different per setting: the
path and prefix settings fall back to their defaults, `GHOSTTY_NOTIFY_AGENT_APP`
disables resident delivery, and `GHOSTTY_NOTIFY_MARKER_RETRY_DELAYS` disables
retries. Relative paths resolve against the hook's working directory and `~/`
against the sender's HOME. Codex `config.json` only contributes
`GHOSTTY_NOTIFY_*` keys; null values are ignored, and a malformed file is
reported while the hook still exits successfully.

Settings from before the native runtime are ignored: `GHOSTTY_NOTIFY_ALERTER`,
`GHOSTTY_NOTIFY_FOCUS_POLL`, and the `GHOSTTY_NOTIFY_FOCUS_SCRIPT` /
`GHOSTTY_NOTIFY_CLEAR_SCRIPT` helper substitutions, which have no native
replacement and should be removed when upgrading.

For example, in Claude's settings:

```json
"env": {
  "GHOSTTY_NOTIFY_MIN_ELAPSED": "30",
  "GHOSTTY_NOTIFY_SOUND_ELAPSED": "300",
  "GHOSTTY_NOTIFY_TIMEOUT": "1200"
}
```

## How it works

What the notification is able to say, and how it finds the tab:

- Session identity, not the project folder, distinguishes tabs. An OSC 2 marker
  and an in-process AppleScript query capture the tab; binding is cached and
  invalidated when the owning CLI or Ghostty process changes.
- Claude titles prefer the hook's `session_title`, then the transcript's latest
  custom title, then its latest AI title. Codex prefers its stored thread name,
  then the session's first prompt.
- Claude timing starts at the first tool call after a prompt. A report that
  resumes a round held on background work, or a message you send while the
  turn is running, does not restart it. Codex timing starts at the prompt,
  including reasoning and hosted-tool time. Recognized Codex rollout
  continuations do not notify or reset the timer.
- Codex binds after Stop, normally allowing 1.5 seconds for its animated TUI title
  to settle. Desktop and MCP-server processes without a terminal CLI owner are
  skipped.
- A Claude session with no terminal at all — a headless `claude -p` started by
  a server or a script — is skipped too, even when it inherited `TERM_PROGRAM`
  from something launched in Ghostty: it has no tab to notify about or jump to.
  `GHOSTTY_NOTIFY_TTY` names a terminal for a session that has none of its own.
- A session running inside tmux (a non-empty `TMUX`) gets no notifications:
  the hooks skip it (no banner, no tab binding, no title change) and `--nudge`
  posts nothing and exits non-zero, so the agent that ran it asks in its reply.
  The binding marker is a terminal title, and tmux keeps it as the pane's own
  title; only with `set-titles` on (off by default) does it reach the Ghostty
  tab. So no tab could be found and the marker was left on the pane. Without a tab a
  click could only bring Ghostty forward, and a tmux session used from another
  machine over ssh would put the banner on a screen nobody is looking at.
  The skip lives in the app (0.12.3 and later): a plugin update alone leaves an
  older app in place, which still writes the marker, so update the app too
  (the setup command in [Install](#manual-install) replaces it).
- The resident app uses its own notification identity, exact per-session
  withdrawal, activation events and a menu bar list of waiting sessions.
- A click's jump is checked, not assumed: after focusing the tab the resident
  reads back which tab is selected. A read that arrives before Ghostty has
  finished the switch gets one settle re-read, and a selection that truly did
  not move gets one more focus command; the log records which of these it took.
- A click takes you to the window, not the window to you. When the session's
  window is on a Space you are not looking at and Ghostty has a window in view
  elsewhere, macOS moves the window to your Space as Ghostty brings it forward
  (#63). So the jump first asks the window server which Space the window is on
  — which of Ghostty's windows is the session's it tells by title when the
  titles of all of them, on every Space, are the ones Ghostty lists, and by
  the order of the two lists otherwise, which can be off — and brings that
  window forward the way window switchers do. When neither tells, read again
  twice — with the screen locked, Accessibility reads no window at all — the
  jump does not focus on a guess, since a focus is what pulls a window over:
  it goes to the likeliest window out of view (the one seen under the tab's
  title, else the one the order pairs with it) and looks again there. It
  focuses the tab only once it sees the window in view; if it still cannot
  tell, it stays there, brings Ghostty forward and selects nothing, which the
  log calls `not placed`. Bringing the window forward: the window
  server makes Ghostty the front app with that window key, and Accessibility
  raises it. macOS then shows the window's Space in one slide, without the
  Spaces between and without moving the window; only then does the jump focus
  the tab. When no display has switched within a second — the window server's
  half of this once fronted nothing on a two-display Mac — it walks instead:
  it presses your "Move left/right a space" shortcut on that display, with the
  pointer moved there for the moment, until that Space shows. A walk shows
  every Space between for as long as each press takes, which, with Ghostty
  windows on several Spaces, often looks like a jump to the wrong window
  first; that is why it comes second. Every press is checked, and a press that
  switched another display is undone and tried again, twice at most. A display
  the request switched anywhere but the window's Space is walked back before
  the walk starts. `GHOSTTY_NOTIFY_SPACE_TRAVEL=walk` in the app's or the
  `--focus` mode's environment leaves the request out. A trip that cannot finish
  walks back to the Space it started from, and one that arrives where the
  window turns out not to be is walked back before the plain focus the jump
  falls back to. Quitting the app during a jump, or
  stopping the `--focus` mode with SIGTERM, stops it the same way: the trip
  walks back, the pointer goes back where it was, and nothing is focused. The
  app waits up to 18 seconds for that as it quits; a trip so long and so slow
  that it cannot walk back by then stops where it got to, the pointer still put
  back. A process with an end in sight — the `--focus` mode, given 30 seconds,
  or the app as it quits — starts no press onward unless it could still walk
  back over every Space passed, two presses on another display undone on the
  way included. The looks after a trip, that check it arrived at the window,
  keep that time too; a jump with no time left for one walks back and gives
  up. One jump runs at a time, the app's and the
  `--focus` mode's alike, and a jump that finds another still under way 10
  seconds after its click or command does nothing at all: by then the user may
  be elsewhere, and even a plain focus could pull a window onto a Space the
  other jump is only passing through. This needs the Accessibility
  permission and both shortcuts switched on under **System Settings → Keyboard
  → Keyboard Shortcuts → Mission Control**, one to go and the other to come
  back — a switch straight there too, since the way back from a wrong window is
  a walk; without them, the jump focuses as before.
  `ghostty-notify-agent --where <tab-id>` prints what a jump to that tab would
  find, and changes nothing.
  Switching tabs inside Ghostty activates no app, so while Ghostty is in front
  and a notification waits on a known tab, the app also reads the selected tab
  once a second; that stops as soon as either no longer holds. Neither clears
  anything while a jump is under way: the window a trip arrives at shows its
  own selected tab until the jump selects the one asked for, which says
  nothing about where you went. The app looks again once the jump is over.
  External backends are optional alternatives; their limitations are under
  [Troubleshooting and limits](#troubleshooting-and-limits).

```text
CLI hook → thin shell launcher → same Swift executable, --hook
                                  ├─ capture JSON / process / TTY / round
                                  ├─ ready resident: atomic event spool
                                  └─ otherwise: same executable, --worker
```

The hook process performs the ancestry-sensitive work. Claude's first tab binding
and title-restoration attempt finish before it returns. Typed native code owns
locking, retries, title parsing, rate limits, stale-event rejection and cleanup.
A newer prompt invalidates pending work for an older round.

The resident posts through `UNUserNotificationCenter`. A temporary native worker
can instead invoke an external backend with literal arguments. No runtime
business helper launches Bash, jq, ps, osascript, sleep or the sqlite3 CLI.
SQLite lookup uses its read-only C API. Build/install scripts can remain shell.

Why the app is required, and why there is no shell fallback: before the native
runtime, the shell hooks had accumulated JSON parsing, state files, locks,
process watchers and terminal recovery. Moving only the resident path to Swift
would have left a second, complete implementation to keep in step and test. The
app's executable already existed, so it also runs as the short-lived hook
process and the temporary worker. The cost is that installing or upgrading
needs the built app before the hooks work, and removing it turns notifications
off; the launchers then report the missing runtime and exit 0. A Python hook
client was considered and rejected: it adds an interpreter to every hook
without removing any of the macOS-specific integration.

## Troubleshooting and limits

- **No notification:** send a test first ([step 4](#4-permissions-and-restart)).
  If it arrives, the app and its permission work: check the minimum duration and
  hook registration/trust. If it does not, it says why; check Focus settings
  too. Native runtime
  diagnostics go to hook stderr; resident state/logs live under
  `~/.claude/notifications/ghostty-agent/`. Claude session records are under
  `~/.claude/notifications/ghostty-sessions/`; Codex uses its own
  `notifications/` directory.
- **The app stays up until you quit it from its menu.** launchd starts it at
  login and starts it again whenever it stops for any other reason, the quit
  macOS sends every app when a logout or restart begins included: a logout you
  cancel no longer leaves it quit for the rest of the day. After Quit in the
  menu bar launchd leaves it stopped, though the next hook may still start it
  (see the next entry).
- **Resident stopped:** normally the hook attempts an app launch and handles the
  current event in a native worker. External delivery still needs an installed,
  authorized backend. Explicit empty `AGENT_APP` disables the launch attempt.
- **No menu bar icon:** on a Mac with a notch, macOS hides menu bar icons that
  do not fit, and says nothing. Quit a few menu bar apps, or use a menu bar
  manager such as Ice or Bartender.
- **An old icon, or a click that starts an old copy:** macOS also knows other
  copies of the app, such as one in the Trash or a moved build. Installing again
  unregisters them and lists those still on disk; delete those, or macOS may
  register them again. An icon already cached goes with
  `killall NotificationCenter usernoted`.
- **Click only dismisses:** use resident delivery. alerter is retired, and
  terminal-notifier deliberately has no click-to-jump
  action, since its execute action can also run on dismissal.
- **Duplicate alerts:** check that manual and plugin hooks are not both
  registered, and disable other completion notifiers. Claude Code's own desktop
  notification still comes about a minute after a reply you haven't typed
  after; set `"preferredNotifChannel": "terminal_bell"` in `settings.json` to
  turn it into a terminal bell (in Ghostty, by default, the Dock icon bounces
  once and 🔔 goes in the tab title). For ECC's desktop notifier the existing
  opt-out is
  `ECC_DISABLED_HOOKS=stop:desktop-notify`.
- **No precise tab:** Ghostty must expose its AppleScript interface and permit
  Automation. Title redraws can defeat the marker (tmux sessions are not
  handled by the hooks, see [How it works](#how-it-works)). Failed or ambiguous
  binding degrades to activation only, with retry/backoff; a closed tab cannot
  be reopened by clicking. Title restoration is best effort during terminal or
  Automation failures, not an unconditional guarantee.
- **A click brings the window to your Space instead of taking you there:**
  allow Accessibility for the app (the menu bar item links to it) and keep
  "Move left/right a space" switched on. A press can land on the other display,
  for instance when the mouse moves at that moment; it is undone and tried
  again, and after the third such press the jump falls back to focusing. The
  log's `jump:` line says which way it went: `switched straight to the Space`,
  `travelled N left/right` for a walk, `a guess by the order` for a trip made
  without knowing, and every trip when there was more than one.
- **Old notifications after an upgrade:** dismiss stale pre-upgrade notices and
  test a freshly posted one; macOS may no longer route the old sender identity.
- macOS/Ghostty only. Terminal CLI ownership is required for Codex notifications,
  and a terminal for Claude's.
  Tests do not replace manual checks of visible banners, sound and real tab jumps.

## Verification

Run in the checkout, without installing over a working app:

```bash
swift test --package-path agent --quiet
bash scripts/build-agent.sh --build-only
codesign --verify --deep --strict build/ClaudeGhosttyNotify.app
NATIVE_TEST_BINARY="$PWD/build/ClaudeGhosttyNotify.app/Contents/MacOS/ghostty-notify-agent" python3 -m unittest discover -s tests -p 'test_native_hooks.py'
python3 -m unittest discover -s tests -p 'test_native_install.py'
bash tests/test-agent.sh
```

### Builds and notification clicks

macOS resolves a click on a notification by bundle identifier, and
LaunchServices may pick any copy of the app it knows, not the installed one. It
gets to know a copy in two ways, both measured here: starting the agent from a
bundle registers it, and the registration outlives the process; and a bundle
that merely sits in a directory Spotlight indexes, a checkout on the Desktop
for instance, is registered within a minute without ever having run.
`lsregister -u` removes it for about that long. A copy inside a directory
named `*.noindex` was not picked up.

What a wrongly chosen copy does depends on the installed agent. Once the
installed agent has the single-instance lock, the copy finds the lock taken and
exits, and that click goes nowhere. An installed agent from before the lock
holds none: a click can start a build sitting next to it, and two residents
then drain one spool until the stray is stopped.

So do not keep a build around on a machine you use: delete `build/` when you
are done, or take the execute bit off its binary. `tests/test-agent.sh`
unregisters the build it ran, which helps only until the bundle is found
again.

The resident integration suite requires Aqua and test-only jq; it explicitly
reports SKIP without Aqua. Installation tests use private homes, the real signed
bundle and service-command tripwires. They do not install a LaunchAgent or test
the human permission flow. jq is not a production hook dependency.

Two further checks are opt-in, because they need a running Ghostty and CI has
none. Run them before deploying a build that touches Apple Events or native
process setup:

```bash
bash tests/test-live-binding.sh
python3 tests/test-live-worker.py
```

Open a new Ghostty tab for them, a plain shell with nothing drawing in it, and
run them there. From elsewhere, name that tab's terminal device, which `tty`
prints inside it: `GHOSTTY_NOTIFY_TTY=/dev/ttys012`. The first check sends
unbound `PreToolUse` hooks through the real tab lookup. The second does the same
from a `--worker` process, with a recording notification backend, so nothing is
posted.

Both test the installed app unless a build is selected, and both take the same
two settings, so one setting cannot leave them testing different things.
`GHOSTTY_NOTIFY_NATIVE_APP` names an app bundle, such as
`"$PWD/build/ClaudeGhosttyNotify.app"`, and `NATIVE_TEST_BINARY` an executable;
the executable wins when both are set. Each script starts by printing the binary
it tests.

A third check, `bash tests/test-live-focus.sh <source-tab-id> <target-tab-id>`,
needs two Ghostty windows already open. It focuses the source tab, asks the
runtime to focus the target, and asserts that the target's window actually came
to the front, because Ghostty's own selected-tab property reported success while
the window stayed behind. It takes `GHOSTTY_NOTIFY_NATIVE_APP` only.

A fourth, `bash tests/test-live-space-hop.sh [executable]`, is the regression
for #63. It needs a display with at least two Spaces whose current Space has
none of your Ghostty windows, Accessibility for Ghostty (the script's shell
inherits it), and the default Control-arrow shortcuts. It opens a two-tab
window of its own and parks it on that display. With a second display it also
opens a one-tab window there and gives it the keyboard focus, so the check
tells the display under the pointer from the display with the key window.
Then it switches the first display one Space away and runs the jump through
`--focus`. It passes when the display is back
on the window's Space, no other display moved, and the background tab is
selected; then it closes its window and puts every display back. Keep your
hands off the mouse while it runs, because the shortcut acts on the display
under the pointer. It tests the installed app unless given a build's
executable, which needs the `--where` mode this check reads. With
`--interrupt` it checks quitting mid-trip instead: the window is parked two
Spaces away, the jump walks (`GHOSTTY_NOTIFY_SPACE_TRAVEL=walk`: a switch
straight there has no middle to stop in), and one Space into the trip it is
sent SIGTERM. It passes
when the display is back where the trip began, the pointer is back, the
window has not moved, nothing was focused, and the process ended within its
grace. Exit 3 means the trip arrived before the signal; run it again.

The tab is the fixture. Each check writes markers into its title, expects every
lookup to find them, and leaves the tab with Ghostty's default title, whatever
it said before. That is why the tab has to be idle: a program that sets the
title while a check runs, as Claude Code does twice a second while it works,
overwrites the markers, fails the runs and loses its own title. Why these checks
exist is in `docs/incident-2026-09-17-pretooluse-hang.md`.

## Uninstall

Remove hook registrations first and restart open CLI sessions. For plugin
installs, use `/plugin uninstall ai-ghostty-notifier@ai-ghostty-notifier`. For manual Claude
installs remove this project's entries from `settings.json` and the
`<config>/skills/ghostty-nudge/` folder; for Codex remove `~/.codex/skills/ghostty-nudge/` and
entries containing `ghostty-notify/codex-hook.sh` from `hooks.json`.

After unregistering hooks for **both** CLIs, remove the shared app: the first
command from a checkout, the second after an install from a release.

```bash
bash scripts/install-agent.sh --uninstall
curl -fsSL https://github.com/Davie521/ai-ghostty-notifier/releases/latest/download/setup.sh | bash -s -- --uninstall
```

This removes its LaunchAgent and installed bundle, but keeps session state.
There is no complete shell fallback. You can then remove this project's unused
launcher files and state; preserve unrelated hooks and Codex configuration.
Codex configuration backups remain under `~/.codex/backups/`.

