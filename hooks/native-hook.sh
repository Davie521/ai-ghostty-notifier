#!/bin/bash
# Bootstrap only. JSON, process/TTY inspection and all policy live in Swift,
# except telling the user when that Swift is missing.
# Sourced by the stable entry filenames so existing hook trust stays valid.

GHOSTTY_NOTIFY_HOOKS_DIR="$(cd -- "${BASH_SOURCE[0]%/*}" && pwd)"
export GHOSTTY_NOTIFY_HOOKS_DIR
native_app=""
native_problem=""
native_install_dir="$HOME/Library/Application Support/claude-ghostty-notify"
native_installed="$native_install_dir/ClaudeGhosttyNotify.app"
native_candidates=(
    "${GHOSTTY_NOTIFY_AGENT_APP:-}" \
    "$native_installed" \
    "$GHOSTTY_NOTIFY_HOOKS_DIR/../build/ClaudeGhosttyNotify.app" \
    "$GHOSTTY_NOTIFY_HOOKS_DIR/ClaudeGhosttyNotify.app")
if [[ -n "${GHOSTTY_NOTIFY_NATIVE_APP+set}" ]]; then
    native_candidates=("$GHOSTTY_NOTIFY_NATIVE_APP")
fi
# The installed app is being replaced. scripts/install-agent.sh leaves this
# marker beside it, takes the execute bit off its binary, and waits only for
# what runs that binary. The bit alone would close only that copy: these hooks
# would fall through to a build beside them, starting a process nobody waits
# for — and between the two moves of the bundle there is no installed binary
# to have a bit at all. The marker closes the way in for this HOME.
if [[ -e "$native_install_dir/.admission-closed" ]]; then
    native_candidates=("")
    native_problem="the app is being reinstalled; this hook does nothing until it is back"
fi
for candidate in "${native_candidates[@]}"; do
    [[ -n "$candidate" && -f "$candidate/Contents/Resources/native-hook-v1" \
        && -x "$candidate/Contents/MacOS/ghostty-notify-agent" ]] || continue
    native_app="$candidate"
    break
done
if [[ -n "$native_app" ]]; then
    exec "$native_app/Contents/MacOS/ghostty-notify-agent" "$@"
fi
# A hook's stderr reaches only Claude Code's debug log when it exits 0, so on
# its own this failure is silent: a plugin installed without the app does
# nothing and says nothing. Claude's first prompt in each session says it
# instead, through the systemMessage the CLI shows to the user. Not while the
# app is being reinstalled: that ends by itself. Nor inside tmux: the app
# skips those sessions, so installing it would change nothing for this one.
native_warn=""
if [[ -z "$native_problem" && -z "${TMUX:-}" && "${2:-}" == claude \
    && "${3:-}" == UserPromptSubmit ]]; then
    native_warn=1
fi
native_session=""
# The hook deadline holds here too, as in the app (NativeLifecycle.budget):
# default 12 s, clamped to 1-120, for the drain below and what follows it. One
# timer for all of it, so a line arriving late cannot restart the clock. (A
# write blocked on a full stderr pipe defers the signal until it returns; the
# CLI's own hook timeout bounds that.) Its
# end is SIGTERM, answered with exit 0; a drain cut short this way says
# nothing about the missing app (a CLI closes the pipe at once, so in practice
# the drain ends first). awk parses the setting the way Swift's
# Double does for decimal spellings (0001, .5, +1, 1e1).
native_deadline=$(/usr/bin/awk -v v="${GHOSTTY_NOTIFY_HOOK_DEADLINE:-}" 'BEGIN {
    if (v !~ /^[+-]?([0-9]+[.]?[0-9]*|[.][0-9]+)([eE][+-]?[0-9]+)?$/) { print 12; exit }
    v += 0; if (v < 1) v = 1; if (v > 120) v = 120; print v }' 2>/dev/null)
[[ -n "$native_deadline" ]] || native_deadline=12
native_hook=$$
native_watchdog=""
trap 'exit 0' TERM
trap '[[ -n "$native_watchdog" ]] && kill "$native_watchdog" 2>/dev/null' EXIT
# One process, so the EXIT trap above always reaches it (a subshell with its
# own sleep child could be killed before it took care of that child, which
# then lived on). It signals only the hook that is still its parent, never a
# reused pid. Its descriptors go to /dev/null: holding the hook's stdout or
# stderr open would keep the CLI waiting on the pipe. No perl, no bound.
if [[ -x /usr/bin/perl ]]; then
    /usr/bin/perl -e 'select(undef, undef, undef, $ARGV[0]);
        kill("TERM", $ARGV[1]) if getppid() == $ARGV[1]' \
        "$native_deadline" "$native_hook" </dev/null >/dev/null 2>&1 &
    native_watchdog=$!
fi
# Drain even on failure so the CLI never gets EPIPE. No jq or quiet fallback.
if [[ ! -t 0 ]]; then
    while IFS= read -r native_line || [[ -n "$native_line" ]]; do
        if [[ -n "$native_warn" && -z "$native_session" &&
            "$native_line" =~ \"session_id\"[[:space:]]*:[[:space:]]*\"([0-9A-Fa-f-]+)\" ]]; then
            native_session="${BASH_REMATCH[1]}"
        fi
    done
fi
printf 'ghostty-notify: %s.\n' "${native_problem:-native runtime missing or too old; build and install ClaudeGhosttyNotify.app}" >&2
if [[ -n "$native_warn" && -n "$native_session" ]]; then
    # Once per session: an empty directory per session id, made atomically,
    # under a private directory the system clears by itself.
    native_seen="${TMPDIR:-/tmp}/ai-ghostty-notifier-$UID"
    if { /bin/mkdir -m 700 "$native_seen" 2>/dev/null || [[ -d "$native_seen" ]]; } &&
        [[ -O "$native_seen" && ! -L "$native_seen" ]] &&
        /bin/mkdir "$native_seen/$native_session" 2>/dev/null; then
        native_state="is not installed"
        [[ -d "$native_installed" ]] && native_state="is too old for this plugin"
        printf '{"systemMessage": "ai-ghostty-notifier: its companion app %s, so no notifications will appear. Install it with: curl -fsSL https://github.com/Davie521/ai-ghostty-notifier/releases/latest/download/setup.sh | bash"}\n' "$native_state"
    fi
fi
exit 0
