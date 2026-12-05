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
# default 12 s, clamped to 1-120, in whole seconds, since /bin/bash 3.2 reads
# no fractional -t. A caller that writes and keeps the pipe open must not
# hold the CLI past it.
native_deadline=12
if [[ "${GHOSTTY_NOTIFY_HOOK_DEADLINE:-}" =~ ^([0-9]+)(\.[0-9]*)?$ ]]; then
    native_deadline=${BASH_REMATCH[1]}
    if ((${#native_deadline} > 3)); then
        native_deadline=120
    else
        native_deadline=$((10#$native_deadline))
        ((native_deadline < 1)) && native_deadline=1
        ((native_deadline > 120)) && native_deadline=120
    fi
fi
native_end=$((SECONDS + native_deadline))
# Drain even on failure so the CLI never gets EPIPE. No jq or quiet fallback.
if [[ ! -t 0 ]]; then
    while native_left=$((native_end - SECONDS)); ((native_left > 0)); do
        native_line=""
        IFS= read -r -t "$native_left" native_line
        native_read=$?
        # Over 128: timed out, whatever partial line it holds is dropped.
        ((native_read > 128)) && break
        if [[ -n "$native_warn" && -z "$native_session" &&
            "$native_line" =~ \"session_id\"[[:space:]]*:[[:space:]]*\"([0-9A-Fa-f-]+)\" ]]; then
            native_session="${BASH_REMATCH[1]}"
        fi
        # Non-zero below 129: end of input, after a last line without newline.
        ((native_read == 0)) || break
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
