"""The files that read the sessions and the logs of agents. The forms are those of real sessions with made-up content."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

from test_reader import MOD

sys.path.insert(0, MOD)
import claude  # noqa: E402
import codex  # noqa: E402
import hermes  # noqa: E402
import logs  # noqa: E402
import pi  # noqa: E402

ONE, TWO = "11111111-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "22222222-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
START = "t3 thread start . hi"
ZERO = 1767225600  # 2026-01-01T00:00:00Z


def at(second):
    return f"2026-01-01T00:00:{second:02}.000Z"


class AgentTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.memory = folder.name, {}
        environment = {"CLAUDE_CONFIG_DIR": self.home, "PI_CODING_AGENT_DIR": self.home, "HERMES_HOME": self.home,
                       "XDG_STATE_HOME": os.path.join(self.home, "state")}
        patch = unittest.mock.patch.dict(os.environ, environment)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, path, *rows, mode="w"):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode, encoding="utf-8") as file:
            file.writelines(each if isinstance(each, str) else json.dumps(each) + "\n" for each in rows)
        return path

    def process(self, code, *arguments, **options):
        """Start a Python program that prints one line when it is ready. Give its number."""
        process = subprocess.Popen([sys.executable, "-c", code, *arguments], stdout=subprocess.PIPE, stdin=subprocess.PIPE, **options)
        for each in (process.wait, process.kill, process.stdin.close, process.stdout.close):
            self.addCleanup(each)
        process.stdout.readline()
        return process.pid

    def resume(self, pid, argv, start=None):
        """Write the state of herdr-core for one terminal."""
        record = argv and {"owner": {"pid": pid, "start": start or logs.start_of(pid)}, "argv": argv}
        self.write("state/herdr-core/default/terminals.json", {"terminals": {
            "1": {"resume": None}, "2": {"resume": {"words": {str(pid): {"record": record}}}}, "3": {"resume": {"words": {"x": 1}}}}})

    def calls(self, module, *sessions):
        """Give each new call, with the times as seconds of the test."""
        return [(session, command, begin - ZERO, end - ZERO, output)
                for session, command, begin, end, output in module.calls(sessions, self.memory, time.monotonic() + 60)]


def terminal(pid, address="t1"):
    return {"address": address, "pid": pid, "argv": []}


class Pi(AgentTest):
    def message(self, second, **message):
        return {"type": "message", "timestamp": at(second), "message": message}

    def log(self, session, *rows, begin=0):
        return self.write(f"sessions/--work--/2026_{session}.jsonl", {"type": "session", "id": session, "timestamp": at(begin)}, *rows)

    def call(self, second, name="c1", command=START):
        return self.message(second, role="assistant", content=[{"type": "text", "text": "x"}, {
            "type": "toolCall", "id": name, "name": "bash", "arguments": {"command": command}}])

    def result(self, second, name="c1", text="done"):
        return self.message(second, role="toolResult", toolCallId=name, content=[{"type": "text", "text": text}])

    def test_the_command_that_herdr_keeps_gives_the_session(self):
        self.resume(os.getpid(), ["pi", "--session", ONE])
        self.assertEqual(pi.sessions([terminal(os.getpid())]), {"t1": [ONE]})
        self.resume(os.getpid(), None)  # After /new, and before the first message.
        self.assertEqual(pi.sessions([terminal(os.getpid())]), {})

    def test_the_command_of_an_earlier_process_with_the_same_number_gives_nothing(self):
        self.resume(os.getpid(), ["pi", "--session", ONE], start=1)
        self.assertEqual(pi.sessions([terminal(os.getpid())]), {})

    # A program that starts a command with a session each time that it gets a line.
    PI = """if True:
        import os, subprocess, sys
        print(flush=True)
        for line in sys.stdin:
            child = subprocess.Popen(["sleep", "60"], env={**os.environ, **({"PI_SESSION_ID": line.strip()} if line.strip() else {})})
            print(flush=True)
            sys.stdin.readline()
            child.kill()
            child.wait()
            print(flush=True)"""

    def test_with_an_older_herdr_a_command_of_pi_gives_the_session(self):
        outer = {**os.environ, "PI_SESSION_ID": "outer"}  # This Pi runs in a command of another Pi.
        process = subprocess.Popen([sys.executable, "-c", self.PI], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=outer)
        for each in (process.wait, process.kill, process.stdin.close, process.stdout.close):
            self.addCleanup(each)

        def say(line):
            process.stdin.write(line.encode() + b"\n")
            process.stdin.flush()
            process.stdout.readline()

        process.stdout.readline()
        self.assertEqual(pi.sessions([terminal(process.pid)]), {})
        say("")  # A command that Pi started without its session, for example a tool of an extension.
        self.assertEqual(pi.sessions([terminal(process.pid)]), {})
        say("")
        say(ONE)
        self.assertTrue(pi.look())
        say("")
        self.assertEqual(pi.sessions([terminal(process.pid)]), {"t1": [ONE]})  # The command ended, and the session stays.
        pi.seen[process.pid] = 1, ONE  # Now the number is of another process.
        self.assertEqual(pi.sessions([terminal(process.pid)]), {})

    def test_a_call_and_its_result_come_from_the_log(self):
        self.log(ONE, self.call(5), self.call(5, "c2", "ls"), self.result(6, "c2", "no"), self.result(7))
        self.assertEqual(self.calls(pi, ONE, TWO), [(ONE, START, 5, 7, "done")])

    def test_two_calls_in_one_message_each_have_their_own_result(self):
        both = self.call(5)
        both["message"]["content"] += [{**both["message"]["content"][1], "id": "c2"}, {**both["message"]["content"][1], "id": "c3", "arguments": {"command": "ls"}}]
        self.log(ONE, both, self.result(6, "c3", "no"), self.result(7, "c2", "two"), self.result(8, "c1", "one"))
        self.assertEqual(self.calls(pi, ONE), [(ONE, START, 5, 7, "two"), (ONE, START, 5, 8, "one")])

    def test_a_fork_does_not_have_the_calls_that_it_copied(self):
        self.log(ONE, self.call(5), self.result(7), self.call(20, "c2"), self.result(21, "c2"), begin=10)
        self.assertEqual(self.calls(pi, ONE), [(ONE, START, 20, 21, "done")])

    def test_each_read_goes_on_after_the_last_complete_line(self):
        path = self.log(ONE, self.call(5))
        self.assertEqual(self.calls(pi, ONE), [])
        line = json.dumps(self.result(7)) + "\n"
        self.write(path, line[:30], mode="a")
        self.assertEqual(self.calls(pi, ONE), [])
        self.write(path, line[30:], mode="a")
        self.assertEqual(self.calls(pi, ONE), [(ONE, START, 5, 7, "done")])
        self.write(path, self.call(8, "c2"), self.result(9, "c2"), mode="a")
        self.assertEqual(self.calls(pi, ONE), [(ONE, START, 8, 9, "done")])

    def test_a_log_with_an_unknown_form_gives_no_call_and_no_error(self):
        call, result = self.call(5), self.result(7)
        for rows in ([{"type": START}], ["[]\n", f'"{START}"\n', f"{START}\n", "\x00\xff\n"], [{**call, "timestamp": None}, result],
                     [call, {**result, "message": {"role": "toolResult", "toolCallId": "c1", "content": [None]}}],
                     [{**call, "message": {"role": "assistant", "content": [{"type": "toolCall", "id": 1, "name": "bash", "arguments": START}]}}, result]):
            with self.subTest(rows=rows):
                self.memory = {}
                self.log(ONE, *rows, self.call(8, "c2"), self.result(9, "c2"))
                self.assertEqual(self.calls(pi, ONE), [(ONE, START, 8, 9, "done")])  # The good lines still count.

    def test_a_long_log_does_not_take_all_the_time_of_a_read(self):
        self.log(ONE, *[self.call(5, f"c{each}") for each in range(50)], *[self.result(7, f"c{each}") for each in range(50)])
        self.assertEqual(list(pi.calls([ONE], self.memory, time.monotonic())), [])
        self.assertEqual(len(self.calls(pi, ONE)), 50)  # The next read goes on, and misses nothing.


class Claude(AgentTest):
    def register(self, pid, session, updated=None):
        self.write(f"sessions/{pid}.json", {"pid": pid, "sessionId": session, "updatedAt": (updated or time.time()) * 1000})

    def row(self, kind, second, block, session=ONE, **more):
        return {"type": kind, "sessionId": session, "timestamp": at(second), "message": {"content": [block]}, **more}

    def call(self, second, name="c1", **more):
        return self.row("assistant", second, {"type": "tool_use", "id": name, "name": "Bash", "input": {"command": START}}, **more)

    def result(self, second, name="c1", **more):
        return self.row("user", second, {"type": "tool_result", "tool_use_id": name, "content": "done"}, **more)

    def test_the_file_of_the_process_gives_the_session(self):
        self.register(os.getpid(), ONE)
        self.assertEqual(claude.sessions([terminal(os.getpid()), terminal(1, "t2")]), {"t1": [ONE]})
        self.register(os.getpid(), TWO)  # After /clear.
        self.assertEqual(claude.sessions([terminal(os.getpid())]), {"t1": [TWO]})

    def test_the_file_of_an_earlier_process_with_the_same_number_gives_nothing(self):
        self.register(os.getpid(), ONE, updated=1000)
        self.assertEqual(claude.sessions([terminal(os.getpid())]), {})
        self.write(f"sessions/{os.getpid()}.json", "[]")
        self.assertEqual(claude.sessions([terminal(os.getpid())]), {})

    def test_a_call_comes_from_the_log_of_the_session_and_of_its_subagents(self):
        self.write(f"projects/-work/{ONE}.jsonl", {"type": "user", "message": {"content": START}}, self.call(5), self.result(7))
        self.write(f"projects/-work/{ONE}/subagents/agent-a.jsonl", self.call(8, "c2"), self.result(9, "c2"))
        self.assertEqual(self.calls(claude, ONE, TWO), [(ONE, START, 5, 7, "done"), (ONE, START, 8, 9, "done")])

    def test_a_fork_does_not_have_the_calls_that_it_copied(self):
        # `claude --resume ONE --fork-session` marks only the call. `/branch` marks both lines.
        self.write(f"projects/-work/{TWO}.jsonl", self.call(5, session=TWO, requestSessionId=ONE), self.result(7, session=TWO),
                   self.call(5, "c2", session=TWO, forkedFrom={"sessionId": ONE}), self.result(7, "c2", session=TWO, forkedFrom={"sessionId": ONE}),
                   self.call(8, "c3", session=TWO), self.result(9, "c3", session=TWO))
        self.assertEqual(self.calls(claude, TWO), [(TWO, START, 8, 9, "done")])


class Codex(AgentTest):
    def log(self, session, *rows):
        return self.write(f"sessions/2026/01/01/rollout-2026-01-01T00-00-00-{session}.jsonl", *rows)

    def command(self, begin, end, session=ONE, name="c1"):
        return {"type": "event_msg", "payload": {"type": "item_completed", "thread_id": session, "started_at_ms": (ZERO + begin) * 1000,
                "completed_at_ms": (ZERO + end) * 1000, "item": {"type": "CommandExecution", "id": name, "command": ["/bin/zsh", "-lc", START],
                                                                 "aggregated_output": "done"}}}

    OPEN = "import sys, time; files = [open(path, mode) for mode, path in zip(sys.argv[1::2], sys.argv[2::2])]; print(flush=True); time.sleep(60)"

    def test_the_log_that_codex_writes_gives_the_session(self):
        one, two, other = self.log(ONE), self.log(TWO), self.write("rollout-notes.jsonl")
        pid = self.process(self.OPEN, "a", one, "r", two, "a", other)
        self.assertEqual(codex.sessions([terminal(pid), terminal(os.getpid(), "t2")]), {"t1": [ONE], "t2": [ONE]})
        # t2 is the parent of that process, as the program of an npm package is.

    def test_a_codex_that_uses_the_shared_server_has_no_session(self):
        server = self.process(self.OPEN, "a", self.log(ONE), "a", self.log(TWO))
        tab = self.process("print(flush=True); input()")
        self.assertEqual(codex.sessions([terminal(tab)]), {})
        self.assertEqual(codex.sessions([terminal(server)]), {"t1": [ONE, TWO]})

    def test_without_proc_lsof_gives_the_session(self):
        pid = self.process(self.OPEN, "a", self.log(ONE), "r", self.log(TWO))
        with unittest.mock.patch.object(codex.reader, "PROC", "/no-proc"):
            self.assertEqual(codex.sessions([terminal(pid)]), {"t1": [ONE]})

    def test_a_command_comes_from_its_line_in_the_log(self):
        codex.paths[ONE] = self.log(ONE, {"type": "response_item", "payload": {"type": "function_call", "arguments": START}}, self.command(5, 30))
        (session, command, *rest), = self.calls(codex, ONE)
        self.assertEqual((session, command, rest), (ONE, "/bin/zsh -lc 't3 thread start . hi'", [5, 30, "done"]))

    def test_a_fork_does_not_have_the_commands_that_it_copied(self):
        codex.paths[TWO] = self.log(TWO, self.command(5, 7, ONE), self.command(8, 9, TWO, "c2"))
        self.assertEqual([each[2:4] for each in self.calls(codex, TWO)], [(8, 9)])


class Hermes(AgentTest):
    def setUp(self):
        super().setUp()
        self.con = sqlite3.connect(os.path.join(self.home, "state.db"))
        self.addCleanup(self.con.close)
        self.con.executescript("""create table sessions (id text, started_at real);
          create table messages (id integer primary key, session_id text, role text, content text, tool_calls text, tool_call_id text, timestamp real)""")
        self.con.execute("insert into sessions values ('s1', ?), ('s2', ?)", (ZERO, ZERO + 10))

    def call(self, second, name="c1", session="s1", tool="terminal", arguments=None):
        calls = [{"id": name, "function": {"name": tool, "arguments": arguments or json.dumps({"command": START})}}]
        self.add(second, session, "assistant", "", json.dumps(calls), None)

    def result(self, second, name="c1", session="s1", content='{"output": "done", "exit_code": 0}'):
        self.add(second, session, "tool", content, None, name)

    def add(self, second, session, *values):
        self.con.execute("insert into messages (session_id, timestamp, role, content, tool_calls, tool_call_id) values (?, ?, ?, ?, ?, ?)",
                         (session, ZERO + second, *values))
        self.con.commit()

    def test_a_call_and_its_result_come_from_the_database(self):
        self.call(5)
        self.assertEqual(self.calls(hermes, "s1"), [])
        self.result(7)
        self.assertEqual(self.calls(hermes, "s1"), [("s1", START, 5, 7, "done")])
        self.assertEqual(self.calls(hermes, "s1"), [])

    def test_a_branch_does_not_have_the_calls_that_it_copied(self):
        for second, name in (5, "c1"), (12, "c2"):
            self.call(second, name, "s2")
            self.result(second + 1, name, "s2")
        self.assertEqual(self.calls(hermes, "s2"), [("s2", START, 12, 13, "done")])

    def test_a_message_with_an_unknown_form_gives_no_call_and_no_error(self):
        self.call(5, "c1", arguments='"t3 thread start"')
        self.call(5, "c2", tool="write_file")
        self.call(5, "c3")
        self.call(5, "c4")
        for name, content in ("c1", None), ("c2", None), ("c3", "[]"), ("c4", None):
            self.result(6, name, content=content or '{"output": "done"}')
        self.assertEqual(self.calls(hermes, "s1"), [("s1", START, 5, 6, "done")])

    def test_the_command_that_herdr_keeps_comes_first(self):
        self.resume(os.getpid(), ["/opt/hermes", "-p", "default", "--cli", "--resume", "s2"])
        given = {**terminal(os.getpid()), "argv": ["hermes", "--resume", "s1"]}
        self.assertEqual(hermes.sessions([given]), {"t1": ["s2"]})


if __name__ == "__main__":
    unittest.main()
