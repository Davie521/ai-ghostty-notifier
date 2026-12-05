"""Exercise installed launchers + the real native binary, with private state.

Codex ancestry is a compiled process owning a private PTY, not a fake ps.
Notification executables are recording native fixtures. Apple Events and real
notifications are deliberately not used; terminal-binding state is unit-tested.
"""
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parent.parent
SID = "deadbeef-1010-2020"


class NativeHookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        candidate = os.environ.get("NATIVE_TEST_BINARY")
        if candidate:
            cls.binary = Path(candidate)
        else:
            output = subprocess.check_output(["swift", "build", "--package-path", str(REPO / "agent"),
                                              "--show-bin-path"], text=True).strip()
            cls.binary = Path(output) / "ghostty-notify-agent"
        if not cls.binary.is_file():
            raise RuntimeError("Build the native runtime before running this suite")
        version = subprocess.check_output([str(cls.binary), "--hook-runtime-version"], text=True).strip()
        if version != "native-hook-v1":
            raise RuntimeError("Native runtime is stale")
        cls.fixture = tempfile.TemporaryDirectory(prefix="ghostty-native-fixture-")
        cls.host = Path(cls.fixture.name) / "host"
        subprocess.run(["/usr/bin/clang", str(REPO / "tests/fixtures/native-host.c"),
                        "-Wall", "-Wextra", "-Werror", "-o", str(cls.host)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ghostty-native-test-")
        self.addCleanup(self.temp.cleanup)
        # Registered after the directory's own cleanup, so it runs before it.
        self.addCleanup(self.drain)
        self.root = Path(self.temp.name)
        self.hooks = self.root / "hooks"
        self.hooks.mkdir()
        for script in (REPO / "hooks").glob("*.sh"):
            shutil.copy2(script, self.hooks / script.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("codex", "claude", "alerter", "terminal-notifier"):
            shutil.copy2(self.host, self.bin / name)
        self.app = self.root / "Fixture.app"
        executable = self.app / "Contents/MacOS/ghostty-notify-agent"
        executable.parent.mkdir(parents=True)
        executable.symlink_to(self.binary)
        resources = self.app / "Contents/Resources"
        resources.mkdir()
        (resources / "native-hook-v1").write_text("native-hook-v1\n")
        self.log = self.root / "calls.jsonl"
        # TMUX too: run from a tmux pane, every hook here would be skipped.
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GHOSTTY_NOTIFY_") and k not in ("TMUX", "TMUX_PANE")}
        self.env.update({
            "HOME": str(self.root), "CODEX_HOME": str(self.root / "codex-home"),
            "PATH": str(self.bin), "TERM_PROGRAM": "ghostty", "GHOSTTY_RESOURCES_DIR": "",
            "GHOSTTY_NOTIFY_NATIVE_APP": str(self.app), "GHOSTTY_NOTIFY_AGENT_APP": "",
            "GHOSTTY_NOTIFY_BACKEND": "terminal-notifier", "GHOSTTY_NOTIFY_CLEAR_ON_FOCUS": "0",
            "GHOSTTY_NOTIFY_MIN_ELAPSED": "0", "GHOSTTY_NOTIFY_SOUND_ELAPSED": "0",
            "GHOSTTY_NOTIFY_CODEX_SETTLE": "0", "GHOSTTY_NOTIFY_TIMEOUT": "1",
            "GHOSTTY_NOTIFY_TTY": "/not-a-terminal-fixture", "NOTIFY_TEST_LOG": str(self.log),
        })

    def state(self, source="claude"):
        base = self.root / ("codex-home" if source == "codex" else ".claude")
        return base / "notifications/ghostty-sessions"

    def invoke(self, event, source="claude", payload=None, env=None, owner=True, stdout=""):
        entry = {"PreToolUse": "ghostty-tab-save.sh", "UserPromptSubmit": "ghostty-round-reset.sh"}.get(event, "ghostty-notify.sh")
        command = ["/bin/bash", str(self.hooks / ("codex-hook.sh" if source == "codex" else entry))]
        if source == "codex": command.append(event)
        command = [str(self.bin / source)] + ([] if owner else ["--without-tty"]) + command
        data = payload if payload is not None else {"session_id": SID, "hook_event_name": event, "cwd": "/work/中文项目"}
        result = subprocess.run(command, input=data if isinstance(data, str) else json.dumps(data), text=True,
                                capture_output=True, env={**self.env, **(env or {})}, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        if stdout is not None:
            self.assertEqual(result.stdout, stdout)
        return result

    def session(self, env=None):
        """One Claude process for a sequence of hooks, as in a real session:
        every hook finds the same CLI ancestor, so the same owner."""
        loop = ('while IFS= read -r hook && IFS= read -r data; do '
                'printf "%s" "$data" | /bin/bash "$hook" >/dev/null; echo "done $?"; done')
        proc = subprocess.Popen([str(self.bin / "claude"), "/bin/bash", "-c", loop],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                env={**self.env, **(env or {})})

        def close():
            if proc.poll() is None:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)

        self.addCleanup(close)

        def run(event, payload):
            entry = {"PreToolUse": "ghostty-tab-save.sh",
                     "UserPromptSubmit": "ghostty-round-reset.sh"}.get(event, "ghostty-notify.sh")
            proc.stdin.write(str(self.hooks / entry) + "\n" + json.dumps(payload) + "\n")
            proc.stdin.flush()
            self.assertEqual(proc.stdout.readline().strip(), "done 0")
        return run

    def recorded(self, name, turn, **extra):
        # Shapes as Claude Code 2.1.329 sends them (recorded). A new session:
        # the transcript does not exist at its first prompt.
        return {"session_id": SID, "hook_event_name": name, "cwd": "/work/中文项目",
                "prompt_id": turn, "permission_mode": "auto",
                "transcript_path": str(self.root / "transcript.jsonl"), **extra}

    def recorded_stop(self, turn, tasks):
        return self.recorded("Stop", turn, stop_hook_active=False, last_assistant_message="waiting",
                             effort={"level": "medium"}, session_crons=[], background_tasks=[
                                 {"id": t, "type": "shell", "status": "running",
                                  "description": "Take the phone lock", "command": "lock acquire"}
                                 for t in tasks])

    def fixture_processes(self):
        # A worker calls setsid() and its hook exits, so neither a process group
        # nor a parent link leads to it. What it runs does: workers and
        # notification backends are executables under self.root, and only this
        # fixture puts executables there. That is ownership. A process that
        # merely names a fixture file, say someone's `tail -f` on the call log,
        # runs from elsewhere and is left alone.
        listing = subprocess.check_output(["/bin/ps", "-axww", "-o", "pid=,stat=,comm="], text=True)
        found = []
        for line in listing.splitlines():
            fields = line.split(None, 2)
            if (len(fields) == 3 and not fields[1].startswith("Z")
                    and fields[2].startswith(str(self.root) + "/")):
                found.append(int(fields[0]))
        return found

    def drain(self):
        # A worker that outlives its test writes agent.log back into a directory
        # TemporaryDirectory has already removed. Let one that is about to
        # finish do so, then stop what is left, before anything is deleted.
        for sent, patience in ((None, 3), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            remaining = self.fixture_processes()
            if not remaining:
                return
            for pid in remaining if sent is not None else []:
                # Asked again right before the signal: the pid may have been
                # reused since the listing a moment ago.
                if pid in self.fixture_processes():
                    try:
                        os.kill(pid, sent)
                    except ProcessLookupError:
                        pass
            deadline = time.monotonic() + patience
            while time.monotonic() < deadline and self.fixture_processes():
                time.sleep(0.02)
        self.assertEqual(self.fixture_processes(), [], "fixture processes survived cleanup")

    def wait(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate(): return
            time.sleep(0.02)
        self.fail("Timed out waiting for native work")

    def calls(self):
        if not self.log.exists(): return []
        results = []
        for line in self.log.read_text().splitlines():
            try: results.append(json.loads(line))
            except json.JSONDecodeError: pass
        return results

    def notices(self):
        return [args for args in self.calls() if "-title" in args or "--title" in args]

    def start(self, source="claude"):
        self.invoke("UserPromptSubmit", source=source)
        if source == "claude": self.invoke("PreToolUse")
        (self.state(source) / (SID + ".start")).write_text(str(int(time.time()) - 700) + "\n")

    def test_claude_round_and_external_delivery_need_no_jq_ps_shell_worker(self):
        # PATH contains only the native recording backends; no jq/ps/osascript/
        # sqlite3/sleep/python/bash can be resolved by runtime subprocesses.
        self.start()
        self.invoke("Stop")
        self.wait(lambda: len(self.notices()) == 1)
        args = self.notices()[0]
        self.assertIn("Glass", args)
        self.assertIn("Task Complete — 中文项目", args)
        self.assertNotIn("-execute", args)
        self.assertNotIn("-activate", args)
        self.assertFalse((self.state() / (SID + ".watch-pid")).exists())
        self.assertFalse((self.state() / (SID + ".start")).exists())

    def test_codex_owner_is_real_native_process_with_tty(self):
        self.start("codex")
        owner = (self.state("codex") / (SID + ".codex-owner")).read_text()
        self.assertRegex(owner, r"^[0-9]+:ttys[0-9]+:[0-9]+\.[0-9]+\n$")
        self.invoke("Stop", source="codex")
        self.wait(lambda: len(self.notices()) == 1)
        self.assertIn("codex-ghostty-notify-" + SID, self.notices()[0])
        self.assertIn("Codex", self.notices()[0])

    def test_no_native_owner_subagent_or_wrong_event_does_not_create_state(self):
        self.invoke("UserPromptSubmit", source="codex", owner=False)
        self.assertFalse(self.state("codex").exists())
        self.invoke("UserPromptSubmit", source="codex", payload={"session_id": SID, "hook_event_name": "Stop"})
        self.invoke("UserPromptSubmit", source="codex", payload={"session_id": SID, "agent_id": "child", "hook_event_name": "UserPromptSubmit"})
        self.assertFalse(self.state("codex").exists())

    def test_headless_claude_posts_and_records_nothing(self):
        # Issue #9: a `claude -p` started by a server or a script inherits
        # TERM_PROGRAM from whoever launched it but owns no terminal, and so no
        # tab. Each run used to post a banner and be anchored to whichever tab
        # was focused. No GHOSTTY_NOTIFY_TTY, as a real one has none.
        headless = {"GHOSTTY_NOTIFY_TTY": ""}
        other = "feedface-3030-4040"
        def payload(event):
            return {"session_id": other, "hook_event_name": event, "cwd": "/work/headless"}
        self.invoke("UserPromptSubmit", payload=payload("UserPromptSubmit"), env=headless, owner=False)
        self.assertFalse(self.state().exists())
        # Not even a round long enough to notify about.
        self.state().mkdir(parents=True)
        (self.state() / (other + ".start")).write_text(str(int(time.time()) - 700) + "\n")
        self.invoke("Stop", payload=payload("Stop"), env=headless, owner=False)
        # The same fixture does notify for a session with a terminal, and in
        # the time that takes the headless round would have been posted too.
        self.start()
        self.invoke("Stop")
        self.wait(lambda: len(self.notices()) == 1)
        time.sleep(0.5)
        self.assertEqual(len(self.notices()), 1)
        self.assertNotIn("ghostty-notify-" + other, self.notices()[0])
        self.assertEqual([p.name for p in self.state().iterdir() if other in p.name], [other + ".start"])

    def test_a_session_inside_tmux_posts_and_records_nothing(self):
        # Under tmux the binding marker lands on the pane, never on a Ghostty
        # tab, and was left there; the banner could not lead back to the pane.
        # Ghostty's own variables are inherited from the tab tmux runs in.
        tmux = {"TMUX": "/private/tmp/tmux-501/default,4242,0", "TMUX_PANE": "%1",
                "TERM_PROGRAM": "tmux",
                "GHOSTTY_RESOURCES_DIR": "/Applications/Ghostty.app/Contents/Resources/ghostty"}
        other = "feedface-5050-6060"
        def payload(event):
            return {"session_id": other, "hook_event_name": event, "cwd": "/work/tmux"}
        self.invoke("UserPromptSubmit", payload=payload("UserPromptSubmit"), env=tmux)
        self.invoke("PreToolUse", payload=payload("PreToolUse"), env=tmux)
        self.assertFalse(self.state().exists())
        self.state().mkdir(parents=True)
        (self.state() / (other + ".start")).write_text(str(int(time.time()) - 700) + "\n")
        self.invoke("Stop", payload=payload("Stop"), env=tmux)
        self.invoke("Notification", payload={**payload("Notification"), "message": "needs input"},
                    env=tmux)
        # The same fixture outside tmux does notify, and in the time that takes
        # the tmux round would have been posted too.
        self.start()
        self.invoke("Stop")
        self.wait(lambda: len(self.notices()) == 1)
        time.sleep(0.5)
        self.assertEqual(len(self.notices()), 1)
        self.assertNotIn("ghostty-notify-" + other, self.notices()[0])
        self.assertEqual([p.name for p in self.state().iterdir() if other in p.name], [other + ".start"])

    def test_a_nudge_inside_tmux_is_not_sent(self):
        env = {**self.env, "TMUX": "/private/tmp/tmux-501/default,4242,0", "TERM_PROGRAM": "tmux",
               "GHOSTTY_RESOURCES_DIR": "/Applications/Ghostty.app/Contents/Resources/ghostty",
               "CLAUDE_CODE_SESSION_ID": SID}
        result = subprocess.run([str(self.binary), "--nudge", "Approve on the phone"], env=env,
                                capture_output=True, text=True, timeout=25)
        # Not delivered, so not 0: the nudge skill reads 0 as delivered.
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("inside tmux", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse((self.root / "Library").exists())
        self.assertFalse(self.state().exists())
        self.assertEqual(self.notices(), [])

    def test_malformed_and_non_ghostty_inputs_are_fail_open(self):
        for value in ("{", "[]", '{"session_id":"../escape","hook_event_name":"Stop"}'):
            self.invoke("Stop", payload=value)
        self.invoke("Stop", payload={"session_id": "ＡＢＣ-１２３", "hook_event_name": "Stop"})
        self.invoke("Stop", env={"TERM_PROGRAM": "iTerm.app"})
        self.assertFalse(self.state().exists())
        self.assertEqual(self.notices(), [])

    def test_missing_runtime_is_reported_and_large_stdin_is_drained(self):
        result = self.invoke("Stop", payload="x" * 200000,
                             env={"GHOSTTY_NOTIFY_NATIVE_APP": str(self.root / "missing.app")})
        self.assertIn("native runtime missing", result.stderr)
        self.assertFalse(self.state().exists())

    def missing_app_hook(self, deadline, extra=None):
        """The launcher alone, the app missing, its stdin left open."""
        env = {**self.env, **self.missing_app(), "GHOSTTY_NOTIFY_HOOK_DEADLINE": deadline,
               **(extra or {})}
        # Unbuffered: nothing is left to flush into a pipe the hook has closed.
        hook = subprocess.Popen(["/bin/bash", str(self.hooks / "ghostty-round-reset.sh")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, bufsize=0)

        def cleanup():
            if hook.poll() is None:
                hook.kill()
            hook.wait(timeout=5)
            for stream in (hook.stdin, hook.stdout, hook.stderr):
                if stream is not None:
                    stream.close()

        self.addCleanup(cleanup)
        return hook

    def test_a_missing_app_does_not_hold_an_open_pipe_past_the_deadline(self):
        # Issue #102. The fallback drain waited for end of input; a caller that
        # wrote the payload and kept the pipe open held it forever. A line
        # arriving part-way must not restart the clock, and every spelling the
        # app reads as one second ("0001", ".5", "+1") is one second here too.
        for deadline, late in (("1", True), ("0001", False), (".5", False), ("+1", False)):
            with self.subTest(deadline=deadline):
                started = time.monotonic()
                hook = self.missing_app_hook(deadline)
                hook.stdin.write((json.dumps(self.prompt(SID)) + "\n").encode())
                hook.stdin.flush()
                # Lines keep arriving: no read may restart the clock, and no
                # whole-second rounding may end it early or late.
                while late and hook.poll() is None and time.monotonic() - started < 3:
                    time.sleep(0.25)
                    try:
                        hook.stdin.write(b"more\n")
                        hook.stdin.flush()
                    except BrokenPipeError:
                        break
                try:
                    code = hook.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    self.fail("the hook was still waiting on an open pipe after 6 seconds")
                elapsed = time.monotonic() - started
                self.assertEqual(code, 0, hook.stderr.read())
                self.assertGreater(elapsed, 0.9)
                self.assertLess(elapsed, 1.5)

    def test_a_missing_app_drain_survives_errexit(self):
        # SHELLOPTS=errexit is inherited by /bin/bash: end of input must not
        # turn into a failing hook, nor skip the prompt about the missing app.
        hook = self.missing_app_hook("5", {"SHELLOPTS": "errexit"})
        stdout, stderr = hook.communicate((json.dumps(self.prompt(SID)) + "\n").encode(), timeout=6)
        self.assertEqual(hook.returncode, 0, stderr)
        self.assertIn("is not installed", json.loads(stdout)["systemMessage"])

    def missing_app(self):
        # A private TMPDIR: the once-per-session marker lives there, and one
        # left by an earlier run would silence the first prompt of this one.
        temporary = self.root / "tmp"
        temporary.mkdir(exist_ok=True)
        return {"GHOSTTY_NOTIFY_NATIVE_APP": str(self.root / "missing.app"), "TMPDIR": str(temporary)}

    def prompt(self, session):
        return {"session_id": session, "hook_event_name": "UserPromptSubmit", "prompt": "hi"}

    def test_a_missing_app_is_shown_to_the_user_once_per_session(self):
        env = self.missing_app()
        first = self.invoke("UserPromptSubmit", payload=self.prompt(SID), env=env, stdout=None)
        message = json.loads(first.stdout)["systemMessage"]
        self.assertIn("is not installed", message)
        self.assertIn("releases/latest/download/setup.sh | bash", message)
        self.assertIn("native runtime missing", first.stderr)
        self.invoke("UserPromptSubmit", payload=self.prompt(SID), env=env)
        other = self.invoke("UserPromptSubmit", payload=self.prompt("abcdef-0001"), env=env, stdout=None)
        self.assertIn("systemMessage", json.loads(other.stdout))
        # Only Claude's prompt speaks: a tool hook's stdout is a decision, and
        # Codex reads its hooks' output differently.
        for event in ("PreToolUse", "Stop", "Notification"):
            self.invoke(event, payload={"session_id": "abcdef-0002", "hook_event_name": event}, env=env)
        self.invoke("UserPromptSubmit", source="codex", payload=self.prompt("abcdef-0003"), env=env)
        # Inside tmux the app would skip the session anyway: nothing to install for.
        tmux = {**env, "TMUX": "/private/tmp/tmux-501/default,4242,0"}
        self.invoke("UserPromptSubmit", payload=self.prompt("abcdef-0004"), env=tmux)
        self.assertFalse(self.state().exists())

    def test_an_app_too_old_for_the_plugin_says_so(self):
        installed = self.root / "Library/Application Support/claude-ghostty-notify/ClaudeGhosttyNotify.app"
        (installed / "Contents/MacOS").mkdir(parents=True)
        result = self.invoke("UserPromptSubmit", payload=self.prompt(SID), env=self.missing_app(), stdout=None)
        self.assertIn("is too old for this plugin", json.loads(result.stdout)["systemMessage"])

    def test_a_reinstall_in_progress_is_not_reported_as_missing(self):
        directory = self.root / "Library/Application Support/claude-ghostty-notify"
        directory.mkdir(parents=True)
        (directory / ".admission-closed").touch()
        result = self.invoke("UserPromptSubmit", payload=self.prompt(SID), env=self.missing_app())
        self.assertIn("being reinstalled", result.stderr)

    def test_pretool_is_synchronous_and_repeated_tools_keep_the_start(self):
        self.invoke("UserPromptSubmit")
        self.assertFalse((self.state() / (SID + ".start")).exists())
        self.invoke("PreToolUse")
        first = (self.state() / (SID + ".start")).read_text()
        self.invoke("PreToolUse")
        self.assertEqual((self.state() / (SID + ".start")).read_text(), first)
        self.invoke("UserPromptSubmit")
        self.assertFalse((self.state() / (SID + ".start")).exists())

    def test_codex_config_is_loaded_once_and_environment_wins_even_when_empty(self):
        (self.hooks / "config.json").write_text(json.dumps({
            "GHOSTTY_NOTIFY_AGENT_APP": "/must-not-launch.app", "GHOSTTY_NOTIFY_MIN_ELAPSED": 99999,
            "GHOSTTY_NOTIFY_APP_NAME": "must-not-override-identity"}))
        self.start("codex")
        self.invoke("Stop", source="codex")
        self.wait(lambda: len(self.notices()) == 1)
        self.assertIn("Codex", self.notices()[0])

    def test_unicode_title_and_metacharacters_are_literal_argv(self):
        self.start()
        title = '中文 " $(touch /never) `id` ; $HOME'
        self.invoke("Stop", payload={"session_id": SID, "hook_event_name": "Stop", "session_title": title, "cwd": "/work/project"})
        self.wait(lambda: len(self.notices()) == 1)
        self.assertIn(title + " — project", self.notices()[0])

    def test_empty_app_and_group_overrides_keep_defaults(self):
        self.start()
        self.invoke("Stop", env={"GHOSTTY_NOTIFY_APP_NAME": "", "GHOSTTY_NOTIFY_GROUP_PREFIX": ""})
        self.wait(lambda: len(self.notices()) == 1)
        self.assertIn("Claude", self.notices()[0])
        self.assertIn("ghostty-notify-" + SID, self.notices()[0])

    def test_empty_backend_still_selects_the_ready_native_resident(self):
        self.start()
        resident_executable = self.bin / "ghostty-notify-agent"
        shutil.copy2(self.host, resident_executable)
        resident = subprocess.Popen([str(resident_executable)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop_resident():
            if resident.poll() is None:
                resident.terminate()
            try:
                resident.wait(timeout=3)
            except subprocess.TimeoutExpired:
                resident.kill()
                resident.wait(timeout=3)

        self.addCleanup(stop_resident)
        root = self.root / ".claude/notifications/ghostty-agent"
        root.mkdir(parents=True, exist_ok=True)
        (root / "agent.pid").write_text(str(resident.pid))
        (root / "ready").write_text("authorized\n")
        (root / "capabilities").write_text(
            f"hook-event-v1:{resident.pid}\nclock-id-v1:{resident.pid}\n")
        (root / "native-hook-ready").write_text(f"native-hook-v1:{resident.pid}\n")
        self.invoke("Stop", env={"GHOSTTY_NOTIFY_BACKEND": "", "GHOSTTY_NOTIFY_AGENT_APP": str(self.app)})
        requests = list((root / "spool").glob("*.json"))
        self.assertEqual(len(requests), 1, "empty BACKEND must mean auto, not bypass the resident")
        event = json.loads(requests[0].read_text())
        self.assertEqual(event["type"], "hook_event")
        self.assertEqual(event["payload"]["session_id"], SID)
        self.assertEqual(event["settings"]["GHOSTTY_NOTIFY_BACKEND"], "")

    def test_duplicate_stop_does_not_deliver_twice(self):
        self.start()
        self.invoke("Stop")
        self.invoke("Stop")
        self.wait(lambda: len(self.notices()) == 1)
        time.sleep(0.2)
        self.assertEqual(len(self.notices()), 1)

    def test_claude_waiting_on_background_work_notifies_once_it_is_really_done(self):
        # No `source` on the prompt: the report that wakes the session is the
        # prompt text.
        hook = self.session()
        hook("UserPromptSubmit", self.recorded("UserPromptSubmit", "turn-1", prompt="go"))
        hook("PreToolUse", self.recorded("PreToolUse", "turn-1", tool_name="Bash"))
        (self.state() / (SID + ".start")).write_text(str(int(time.time()) - 700) + "\n")
        start = (self.state() / (SID + ".start")).read_text()
        hook("Stop", self.recorded_stop("turn-1", ["bq0o9rhwx"]))
        log = self.root / ".claude/notifications/ghostty-agent/agent.log"
        # Logged right before the hook returns: no worker and no app saw it.
        self.assertIn("kept paused Stop " + SID + " in the hook", log.read_text())
        time.sleep(0.3)
        self.assertEqual(self.notices(), [])
        hook("UserPromptSubmit", self.recorded(
            "UserPromptSubmit", "turn-2", prompt="<task-notification>\n<task-id>bq0o9rhwx</task-id>\n"
            "<status>completed</status>\n</task-notification>"))
        hook("PreToolUse", self.recorded("PreToolUse", "turn-2", tool_name="Bash"))
        self.assertEqual((self.state() / (SID + ".start")).read_text(), start)
        hook("Stop", self.recorded_stop("turn-2", []))
        self.wait(lambda: len(self.notices()) == 1)
        self.assertIn("Task Complete — 中文项目", self.notices()[0])
        self.assertFalse((self.state() / (SID + ".start")).exists())

    def test_a_report_in_another_claude_process_does_not_resume_the_round(self):
        hook = self.session()
        hook("UserPromptSubmit", self.recorded("UserPromptSubmit", "turn-1", prompt="go"))
        hook("PreToolUse", self.recorded("PreToolUse", "turn-1", tool_name="Bash"))
        hook("Stop", self.recorded_stop("turn-1", ["bq0o9rhwx"]))
        self.assertTrue((self.state() / (SID + ".paused")).exists())
        # A resumed session is a new process; its clock starts over.
        self.invoke("UserPromptSubmit", payload=self.recorded(
            "UserPromptSubmit", "turn-2", prompt="<task-notification>\n<task-id>bq0o9rhwx</task-id>"))
        self.assertFalse((self.state() / (SID + ".start")).exists())
        self.assertFalse((self.state() / (SID + ".paused")).exists())

    def ready_resident(self, capabilities):
        resident_executable = self.bin / "ghostty-notify-agent"
        shutil.copy2(self.host, resident_executable)
        resident = subprocess.Popen([str(resident_executable)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop_resident():
            if resident.poll() is None:
                resident.terminate()
            try:
                resident.wait(timeout=3)
            except subprocess.TimeoutExpired:
                resident.kill()
                resident.wait(timeout=3)

        self.addCleanup(stop_resident)
        root = self.root / ".claude/notifications/ghostty-agent"
        root.mkdir(parents=True, exist_ok=True)
        (root / "agent.pid").write_text(str(resident.pid))
        (root / "ready").write_text("authorized\n")
        (root / "capabilities").write_text(
            "".join(f"{name}:{resident.pid}\n" for name in capabilities))
        (root / "native-hook-ready").write_text(f"native-hook-v1:{resident.pid}\n")
        return root

    def spooled(self, root):
        return [json.loads(p.read_text()) for p in sorted((root / "spool").glob("*.json"))]

    def test_a_paused_stop_is_never_handed_to_a_ready_resident(self):
        # A resident older than the hook would not know a paused Stop for
        # what it is, so the hook must not hand it over at all.
        root = self.ready_resident(["hook-event-v1", "clock-id-v1"])
        hook = self.session(env={"GHOSTTY_NOTIFY_BACKEND": "",
                                 "GHOSTTY_NOTIFY_AGENT_APP": str(self.app)})
        hook("UserPromptSubmit", self.recorded("UserPromptSubmit", "turn-1", prompt="go"))
        hook("PreToolUse", self.recorded("PreToolUse", "turn-1", tool_name="Bash"))
        before = len(self.spooled(root))
        hook("Stop", self.recorded_stop("turn-1", ["b1"]))
        self.assertEqual(len(self.spooled(root)), before)
        self.assertTrue((self.state() / (SID + ".start")).exists())
        self.assertTrue((self.state() / (SID + ".paused")).exists())
        # The same Stop without background work does reach the resident.
        hook("Stop", self.recorded_stop("turn-1", []))
        stops = [r for r in self.spooled(root)
                 if r.get("type") == "hook_event" and r["payload"]["hook_event_name"] == "Stop"]
        self.assertEqual(len(stops), 1)
        self.assertNotIn("background_tasks", stops[0]["payload"])

    def test_a_claude_stop_skips_a_resident_that_does_not_know_clock_ids(self):
        # Its finish would clear whatever start the round has, perhaps that of
        # a turn the round went on with: a worker of this version takes it.
        root = self.ready_resident(["hook-event-v1"])
        self.start()
        self.invoke("Stop", env={"GHOSTTY_NOTIFY_BACKEND": "",
                                 "GHOSTTY_NOTIFY_AGENT_APP": str(self.app)})
        self.assertEqual([r for r in self.spooled(root) if r.get("type") == "hook_event"
                          and r["payload"]["hook_event_name"] == "Stop"], [])
        # The worker of this version delivers it, with the round's elapsed
        # time, and clears the clock it measured.
        self.wait(lambda: any(r.get("type") == "notify" for r in self.spooled(root)))
        notice = next(r for r in self.spooled(root) if r.get("type") == "notify")
        self.assertEqual(notice["session_id"], SID)
        self.assertEqual(notice["subtitle"], "Task Complete — 中文项目")
        self.assertRegex(notice["body"], r"^Finished after 11m ")
        self.wait(lambda: not (self.state() / (SID + ".start")).exists())

    def test_new_prompt_cancels_detached_codex_settle(self):
        self.start("codex")
        self.invoke("Stop", source="codex", env={"GHOSTTY_NOTIFY_CODEX_SETTLE": "0.3"})
        old = (self.state("codex") / (SID + ".round")).read_text()
        self.invoke("UserPromptSubmit", source="codex")
        self.assertNotEqual((self.state("codex") / (SID + ".round")).read_text(), old)
        time.sleep(0.6)
        self.assertEqual(self.notices(), [])
        self.assertTrue((self.state("codex") / (SID + ".start")).exists())

    def test_native_prompt_removes_external_notice_without_shell_clear_helper(self):
        self.start()
        self.invoke("Stop")
        self.wait(lambda: len(self.notices()) == 1)
        self.invoke("UserPromptSubmit", env={"GHOSTTY_NOTIFY_CLEAR_ON_FOCUS": "1"})
        self.wait(lambda: any("-remove" in args for args in self.calls()))
        self.wait(lambda: not (self.state() / (SID + ".native-notice.json")).exists())

    def test_direct_clear_with_empty_session_override_uses_default_directory(self):
        self.start()
        self.invoke("Stop")
        record = self.state() / (SID + ".native-notice.json")
        self.wait(lambda: record.exists())
        result = subprocess.run(["/bin/bash", str(self.hooks / "ghostty-notify-clear.sh"), SID],
                                stdin=subprocess.DEVNULL, capture_output=True,
                                env={**self.env, "GHOSTTY_NOTIFY_SESSION_DIR": ""}, timeout=5)
        self.assertEqual(result.returncode, 0)
        self.assertFalse(record.exists())
        self.assertTrue(any("-remove" in args for args in self.calls()))

    def test_retired_alerter_setting_uses_display_only_fallback(self):
        self.start()
        self.invoke("Stop", env={"GHOSTTY_NOTIFY_BACKEND": "alerter", "TEST_ACTION": "Dismiss"})
        self.wait(lambda: len(self.notices()) == 1)
        args = self.notices()[0]
        self.assertIn("-title", args)
        self.assertNotIn("--close-label", args)
        self.assertNotIn("Go to tab", args)
        self.assertNotIn("-execute", args)

    def stuck_hook(self, deadline, stderr=subprocess.PIPE):
        # stdin is never closed, so the hook cannot even finish reading its
        # payload. That stands in for every wait nothing in-process can end: on
        # 2026-09-17 it was an Apple Event whose reply was never serviced, and
        # Claude Code sat on "Running PreToolUse hook" for its 600-second limit.
        hook = subprocess.Popen([str(self.binary), "--hook", "claude", "PreToolUse"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                                env={**self.env, "GHOSTTY_NOTIFY_HOOK_DEADLINE": str(deadline)})

        def cleanup():
            if hook.poll() is None:
                hook.kill()
            hook.wait(timeout=5)
            for stream in (hook.stdin, hook.stdout, hook.stderr):
                if stream is not None:
                    stream.close()

        self.addCleanup(cleanup)
        return hook

    def assert_report_if_any(self, stream, expected):
        # The exit never waits for its own report, so under load a process may
        # rightly leave without one. Whatever it did write has to be the report.
        report = stream.read()
        if report:
            self.assertIn(expected, report)

    def test_hook_that_cannot_finish_exits_successfully_at_its_deadline(self):
        started = time.monotonic()
        hook = self.stuck_hook(deadline=1)
        self.assertEqual(hook.wait(timeout=8), 0)
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.9, "the deadline fired before its budget")
        self.assertLess(elapsed, 5)
        self.assertEqual(hook.stdout.read(), b"", "a hook's stdout is a decision the CLI parses")
        self.assert_report_if_any(hook.stderr, b"outlived its budget")

    def test_a_deadline_exit_reports_itself_when_the_report_can_be_delivered(self):
        # Delivery is best effort, so one attempt proves nothing either way. A
        # runtime that still reports gets through at least once in five.
        for _ in range(5):
            hook = self.stuck_hook(deadline=1)
            self.assertEqual(hook.wait(timeout=8), 0)
            if b"outlived its budget" in hook.stderr.read():
                return
        self.fail("five deadline exits in a row said nothing on stderr")

    def test_deadline_exit_does_not_wait_for_anyone_to_read_stderr(self):
        # A full pipe nobody drains: the next write to it blocks for good. The
        # deadline reports on stderr, and must not end up waiting on its report.
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        flags = fcntl.fcntl(writer, fcntl.F_GETFL)
        fcntl.fcntl(writer, fcntl.F_SETFL, flags | os.O_NONBLOCK)
        try:
            while True:
                os.write(writer, b"x" * 4096)
        except BlockingIOError:
            pass
        # The flag lives on the open file description the child will share;
        # left set, the child's write would fail fast instead of blocking.
        fcntl.fcntl(writer, fcntl.F_SETFL, flags)
        try:
            hook = self.stuck_hook(deadline=1, stderr=writer)
        finally:
            os.close(writer)
        self.assertEqual(hook.wait(timeout=8), 0)

    def test_sigterm_ends_a_hook_whose_work_cannot_be_cancelled(self):
        hook = self.stuck_hook(deadline=60)
        # Readiness without a sleep: more than a pipe buffer can hold returns
        # from write only once the hook is draining stdin, and it installs its
        # SIGTERM handling before it reads. A signal that arrives earlier meets
        # the default action, which is not the subject here.
        hook.stdin.write(b" " * (1 << 18))
        hook.stdin.flush()
        started = time.monotonic()
        hook.terminate()
        self.assertEqual(hook.wait(timeout=8), 0)
        self.assertLess(time.monotonic() - started, 5)
        self.assert_report_if_any(hook.stderr, b"cleanup outlived SIGTERM")

    def test_repeated_sigterm_cannot_postpone_the_exit(self):
        hook = self.stuck_hook(deadline=60)
        hook.stdin.write(b" " * (1 << 18))
        hook.stdin.flush()
        started = time.monotonic()
        # A supervisor that keeps asking. If every signal renewed the four-second
        # grace, this hook would still be running when the loop gives up.
        while hook.poll() is None and time.monotonic() - started < 10:
            hook.terminate()
            time.sleep(0.5)
        self.assertEqual(hook.poll(), 0, "the hook outlived ten seconds of repeated SIGTERM")
        self.assertLess(time.monotonic() - started, 8)

    def detached_fixture_process(self):
        # The recording host idles for ever under this name. Its lifetime is the
        # test's to end, unlike a real worker's, which is over within seconds.
        idler = self.bin / "ghostty-notify-agent"
        shutil.copy2(self.host, idler)
        process = subprocess.Popen([str(idler)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)

        def cleanup():
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)

        self.addCleanup(cleanup)
        # exec() has happened once the listing shows it running from the fixture.
        self.wait(lambda: process.pid in self.fixture_processes())
        return process

    def test_cleanup_reaps_a_process_that_left_the_tests_process_group(self):
        process = self.detached_fixture_process()
        self.assertNotEqual(os.getpgid(process.pid), os.getpgid(0), "still in this group: proves nothing")
        self.drain()
        self.assertIsNotNone(process.poll(), "cleanup left a fixture process running")
        self.assertEqual(self.fixture_processes(), [])

    def test_cleanup_leaves_a_process_that_only_names_a_fixture_file(self):
        self.log.touch()
        bystander = subprocess.Popen(["/usr/bin/tail", "-f", str(self.log)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def cleanup():
            if bystander.poll() is None:
                bystander.kill()
            bystander.wait(timeout=5)

        self.addCleanup(cleanup)

        def named_in_a_command_line():
            listing = subprocess.check_output(["/bin/ps", "-axww", "-o", "pid=,args="], text=True)
            return any(fields[0] == str(bystander.pid) and str(self.root) in fields[1]
                       for line in listing.splitlines() if len(fields := line.split(None, 1)) == 2)

        # It does mention the fixture, which is what a looser rule would match.
        self.wait(named_in_a_command_line)
        self.detached_fixture_process()
        self.assertNotIn(bystander.pid, self.fixture_processes())
        self.drain()
        self.assertIsNone(bystander.poll(), "cleanup signalled a process the fixture never started")

    def test_worker_sigterm_reaps_its_backend_and_removes_its_notice(self):
        self.check_worker_shutdown(clear_on_focus=False)

    def test_worker_sigterm_with_clear_enabled_reaps_backend(self):
        self.check_worker_shutdown(clear_on_focus=True)

    def check_worker_shutdown(self, clear_on_focus):
        self.start()
        settings = {key: value for key, value in self.env.items() if key.startswith("GHOSTTY_NOTIFY_")}
        settings.update({"GHOSTTY_NOTIFY_BACKEND": "terminal-notifier", "GHOSTTY_NOTIFY_TIMEOUT": "0",
                         "GHOSTTY_NOTIFY_CLEAR_ON_FOCUS": "1" if clear_on_focus else "0"})
        now = time.time()
        context = {
            "version": 1, "source": "claude",
            "round_id": (self.state() / (SID + ".round")).read_text().strip(),
            "occurred_at": now, "started_at": now - 700,
            "session_dir": str(self.state()), "rate_dir": str(self.root / "worker-rates"),
            "hooks_dir": str(self.hooks), "settings": settings,
            "home_dir": str(self.root), "search_path": str(self.bin),
            "tty": "/not-a-live-terminal-fixture",
            "payload": {"session_id": SID, "hook_event_name": "Stop", "cwd": "/work/fixture"},
        }
        worker = subprocess.Popen([str(self.binary), "--worker"], stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
                                  env={**self.env, "TEST_DELAY_MS": "30000"})
        backend_pid = None

        def alive(pid):
            # Existence is not identity: a pid can be reused, and a zombie still
            # answers a signal. Only a live process running from this fixture is
            # the backend this record names.
            return pid in self.fixture_processes()

        def cleanup():
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=5)
            # The backend is left to drain(), which runs after this and stops
            # what the fixture owns. Signalling a recorded pid could hit whoever
            # holds that number by now.

        self.addCleanup(cleanup)
        worker.stdin.write(json.dumps(context))
        worker.stdin.close()
        record = self.state() / (SID + ".native-notice.json")
        self.wait(lambda: record.exists())
        backend_pid = json.loads(record.read_text())["childPID"]
        self.assertTrue(alive(backend_pid))
        # The parent publishes childPID as soon as spawn succeeds, before the
        # child necessarily reaches main(). Test shutdown during an established
        # delivery, not a race that kills the recorder before it logs anything.
        self.wait(lambda: len(self.notices()) == 1)
        # Foundation ignores TMPDIR, so ask the backend where its output went
        # instead of scanning a directory every other process also writes to.
        listing = subprocess.check_output(
            ["/usr/sbin/lsof", "-a", "-p", str(backend_pid), "-d", "1", "-Fn"], text=True)
        output_dir = Path(next(line[1:] for line in listing.splitlines() if line.startswith("n"))).parent
        self.assertTrue(output_dir.name.startswith("ghostty-command-") and output_dir.is_dir(), output_dir)
        worker.terminate()
        worker.wait(timeout=5)
        self.assertFalse(alive(backend_pid), "worker left its notification process running")
        self.assertEqual(worker.returncode, 0)
        self.assertFalse(record.exists())
        self.assertEqual(len(self.notices()), 1, "cancellation must not start a fallback notification")
        # A signalled worker never runs deinit; the directory must already be gone.
        self.assertFalse(output_dir.exists(), "worker left its backend output directory behind")


if __name__ == "__main__":
    unittest.main()
