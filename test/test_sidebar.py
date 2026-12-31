import configparser
import fcntl
import json
import os
import re
import resource
import shlex
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

from fake_core import Core
from t3_data import at
from test_reader import MOD, ReaderTest

sys.path.insert(0, MOD)
import sidebar  # noqa: E402
from record import write  # noqa: E402

NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
# The real program, with short times.
PROGRAM = f"import sys; sys.path.insert(0, {MOD!r}); import sidebar; sidebar.POLL, sidebar.LOOK, sidebar.OLD, sidebar.PAUSE = 0.05, 0.05, 0.4, 0.2; sys.exit(sidebar.main())"


def thread(title="Title", project="shop", **more):
    return {"id": "a", "title": title, "project": project, "status": "done", "since": None, "agent": None, "asked": [], **more}


class Name(unittest.TestCase):
    def name(self, title, project="shop", taken=()):
        return sidebar.name_of(thread(title, project), set(taken))

    def test_the_name_has_the_words_of_the_title(self):
        for title, name in (("Fix the total in the cart", "fix-the-total-in-the-cart"), ("Don't  retry: v2.1!", "dont-retry-v2-1"),
                            ("Größe für Café", "grosse-fur-cafe"), ("修复 login bug", "login-bug"), ("404", "404")):
            self.assertEqual(self.name(title), name)

    def test_a_long_name_ends_after_a_full_word(self):
        self.assertEqual(self.name("Move the price rules to the server and test them"), "move-the-price-rules-to-the")
        self.assertEqual(self.name("abcdefghij" * 4), "abcdefghij" * 3 + "ab")

    def test_a_title_without_usable_letters_gets_the_name_of_its_project(self):
        self.assertEqual(self.name("カートの合計を直す"), "shop-thread")
        self.assertEqual(self.name("カートの合計を直す v2"), "shop-thread")
        self.assertEqual(self.name("🎉 !!!", project=None), "thread")
        self.assertEqual(self.name("Исправить корзину", project="店"), "thread")

    def test_a_name_never_has_the_form_of_an_address(self):
        self.assertEqual([self.name(title) for title in ("T3", "t1b", "t3 code", "tab")], ["thread-t3", "thread-t1b", "t3-code", "tab"])

    def test_a_name_that_is_taken_gets_a_number_and_keeps_its_length(self):
        self.assertEqual(self.name("Fix it", taken=["fix-it"]), "fix-it-2")
        self.assertEqual(self.name("Fix it", taken=["fix-it", "fix-it-2", "fix-it-3"]), "fix-it-4")
        full = "abcdefghij" * 3 + "ab"
        self.assertEqual(self.name(full, taken=[full]), full[:30] + "-2")


class Preview(unittest.TestCase):
    def test_the_age_has_one_unit(self):
        for minutes, text in ((0, "less than a minute"), (12, "12 min"), (59, "59 min"), (60, "1 h"), (1439, "23 h"), (1440, "1 day"), (5000, "3 days")):
            self.assertEqual(sidebar.age_of((NOW - timedelta(minutes=minutes)).isoformat(), NOW), text)
        self.assertIsNone(sidebar.age_of(None, NOW))

    def links(self, url=None, **document):
        document = {"environment": "env/1", "app": False, "origin": "http://127.0.0.1:3773/", **document}
        return [address for _, address in sidebar.links_of(thread(id="thread:a b"), document, url)]

    def test_the_links_open_the_thread_in_the_app_or_in_a_browser(self):
        path = "env%2F1/thread%3Aa%20b"
        self.assertEqual(self.links(), [f"t3code://threads/{path}", f"http://127.0.0.1:3773/{path}"])
        self.assertEqual(self.links(app=True), [f"t3code://threads/{path}"])
        self.assertEqual(self.links(origin=None), [f"t3code://threads/{path}"])
        self.assertEqual(self.links(url="https://t3.example.com/", app=True), [f"https://t3.example.com/{path}"])

    def test_the_reader_and_the_sidebar_have_the_same_statuses(self):
        """Each status of reader.py has its word. Only three of them are more than idle in Herdr."""
        statuses = {sidebar.reader.status_of(run, asked, waits) for asked in (True, False) for waits in (True, False)
                    for run in ("running", "completed", "failed", "cancelled", None)}
        self.assertEqual({status: (sidebar.WORDS[status], sidebar.STATES.get(status, "idle")) for status in statuses}, {
            "needs_you": ("Needs you", "blocked"), "working": ("Working", "working"), "failed": ("Failed", "error"),
            "waiting": ("Waiting", "idle"), "done": ("Done", "idle"), "stopped": ("Stopped", "idle"), "unknown": ("Unknown", "idle")})


class SidebarTest(ReaderTest):
    """Run the real program in a small herdr-core, with real T3 data."""

    def setUp(self):
        super().setUp()
        self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid(), "origin": "http://127.0.0.1:3773"}))
        self.t3.project("shop", "Storefront")
        self.folder = os.path.join(self.home, ".local/state/herdr-t3-threads/sidebar-test")
        self.core = Core(self.home)
        self.addCleanup(self.core.close)

    def run_as_on(self, platform):
        """Let each program of the test see the name of another system. Python reads this file at its start, but not with `-I`."""
        folder = os.path.join(self.home, "platform")
        os.mkdir(folder)
        with open(os.path.join(folder, "sitecustomize.py"), "w", encoding="utf-8") as file:
            file.write(f"import sys\nsys.platform = {platform!r}\n")
        self.core.env.update(PYTHONPATH=folder)

    def record(self, thread_id, terminal):
        folder = os.path.join(self.home, ".local/state/herdr-t3-threads")
        created = next(each["created_ms"] for each in self.terminals() if each["address"] == terminal)
        write(folder, thread_id, {"terminal": terminal, "created": created})

    def command(self, *words, code=PROGRAM, **more):
        """Start a command outside Herdr, as a service or an SSH session does."""
        env = {**self.core.env, "HOME": self.home, **more}
        return subprocess.Popen([sys.executable, "-c", code, *words], env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def said(self, *words, **more):
        """Give the exit code and the output of a command."""
        with self.command(*words, **more) as process:
            try:
                said = process.communicate(timeout=10)[0]
            finally:
                process.kill()  # If it did not end, this is an error, and the test must not wait.
        return process.returncode, said

    def end_later(self, process):
        """End a program after the test."""
        for step in (process.stdout.close, process.wait, process.kill):  # The last one runs first.
            self.addCleanup(step)
        return process

    def start_program(self, *options, code=PROGRAM):
        """Start only the program, without a tab."""
        self.program = self.end_later(self.command("run", *options, code=code))

    def open_tab(self):
        self.tab = self.core.run([sys.executable, "-c", PROGRAM, "tab"], labels={"herdr.tab": "x"}).facts["address"]
        return self.tab

    def start(self, *options, code=PROGRAM):
        """Start the program, and open the tab for the threads without an agent."""
        self.start_program(*options, code=code)
        return self.open_tab()

    def terminals(self):
        return self.core.listed()

    def rows(self):
        """Give {thread id: (name, parent, state)} for the rows."""
        rows = [(each["labels"]["t3-threads"], (each["name"], each["parent"], each["status"] and each["status"]["state"]))
                for each in self.terminals() if "t3-threads" in each["labels"]]
        self.assertEqual(len(rows), len(dict(rows)), f"a thread has two rows: {rows}")
        return dict(rows)

    def title(self):
        return next((each["title"], each["status"] and each["status"]["state"]) for each in self.terminals() if each["address"] == self.tab)

    def row(self, thread_id):
        return next(each for each in self.core.live.values() if each.facts["labels"].get("t3-threads") == thread_id)

    def until(self, expected, give, seconds=5):
        end = time.monotonic() + seconds
        while (found := give()) != expected and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(found, expected)

    def reads(self, count=3, fail=False):
        """Wait for some more reads of the program. A read that fails asks for the terminals one time, and a good one two times."""
        lists = lambda: sum(method == "terminal.list" for method, _ in self.core.calls)
        wanted = lists() + (count if fail else 2 * count)
        self.until(True, lambda: lists() >= wanted)

    def started(self, *thread_ids):
        """Wait until the program knows that the rows run. No person can close a row before that."""
        self.until(dict.fromkeys(thread_ids, True), lambda: {each: bool(row[2]) for each, row in self.rows().items()})
        self.reads()

    def one_row(self):
        """Give a Sidebar without herdr-core, with one row that has no terminal."""
        own = sidebar.Sidebar(None, self.home)
        row = own.rows["a"] = sidebar.Row(sidebar.Pipe(self.home, 1), sidebar.Pipe(self.home, 2), 1)
        self.addCleanup(row.close)
        return own, row

    def set_run(self, thread_id, status, minute=30):
        self.t3.con.execute("update orchestration_v2_projection_runs set status = ?, completed_at = ? where thread_id = ?",
                            (status, at(minute), thread_id))
        self.t3.con.commit()


class Rows(SidebarTest):
    def test_each_thread_has_one_row_below_its_agent_or_below_the_tab(self):
        first, second = self.core.agent("claude"), self.core.agent("codex")
        for thread_id, run, agent in (("a", "running", first), ("b", "completed", first), ("c", "failed", second), ("d", "completed", None)):
            self.t3.thread(thread_id, run, title="Fix the cart")
            if agent:
                self.record(thread_id, agent)
        self.t3.request("b")
        tab = self.start()
        self.until({"b": ("fix-the-cart", first, "blocked"), "c": ("fix-the-cart-2", second, "error"),
                    "a": ("fix-the-cart-3", first, "working"), "d": ("fix-the-cart-4", tab, "idle")}, self.rows)

    def test_a_row_follows_the_status_and_leaves_with_its_thread(self):
        self.t3.thread("a", "running", title="First title", project="shop")
        tab = self.start()
        self.until({"a": ("first-title", tab, "working")}, self.rows)
        address = self.row("a").facts["address"]
        self.t3.con.execute("update orchestration_v2_projection_threads set title = 'Second title'")
        self.set_run("a", "failed")
        self.until({"a": ("first-title", tab, "error")}, self.rows)
        self.until(True, lambda: "Second title" in self.row("a").page() and "Failed" in self.row("a").page())
        self.assertEqual(self.row("a").facts["address"], address, "the row is the same terminal")
        self.t3.con.execute("update orchestration_v2_projection_threads set archived_at = 'x'")
        self.t3.con.commit()
        self.until({}, self.rows)
        self.assertEqual(self.core.finished, [], "herdr-core does not keep a row that ended")

    def test_the_preview_has_the_title_the_status_the_age_the_project_and_the_link(self):
        self.t3.thread("a:1", "failed", title="Fix \x1b]0;owned\x07the 合計", project="shop")
        self.start("--url", "https://t3.example.com")
        self.until(True, lambda: "a:1" in self.rows() and "Open in T3 Code" in self.row("a:1").page())
        lines = self.row("a:1").page().splitlines()
        self.assertEqual(lines[0], "Fix the 合計")
        self.assertRegex("\n".join(lines[2:5]), r"^Status   Failed\nFor      1 h\nProject  Storefront$")
        self.assertIn(b"\x1b]8;;https://t3.example.com/env-1/a%3A1\x1b\\", self.row("a:1").output)
        self.assertNotIn(b"owned", self.row("a:1").output)

    def test_the_preview_has_the_full_title_also_when_it_is_long(self):
        title = "🎉 Long title " * 300
        self.t3.thread("a", "running", title=title)
        self.start()
        self.until(True, lambda: "a" in self.rows() and "Open in" in self.row("a").page())
        self.assertEqual(self.row("a").page().splitlines()[0], title.strip())

    def test_the_program_can_have_more_rows_than_the_first_limit_of_open_files_allows(self):
        agent, names = self.core.agent(), [f"t{number}" for number in range(20)]
        for each in names:
            self.t3.thread(each, "running")
            self.record(each, agent)
        low = "import resource; resource.setrlimit(resource.RLIMIT_NOFILE, (40, resource.getrlimit(resource.RLIMIT_NOFILE)[1])); "
        self.start_program(code=low + PROGRAM)
        self.until(sorted(names), lambda: sorted(self.rows()))
        self.reads()
        self.assertEqual((self.said("status")[1].splitlines()[1], len(self.rows())), ("20 active threads.", 20))

    def test_a_row_works_when_its_files_have_numbers_that_select_does_not_take(self):
        limits = resource.getrlimit(resource.RLIMIT_NOFILE)
        most = 4096 if limits[1] < 0 else min(4096, limits[1])  # A negative number means that there is no limit.
        if most < 1026:
            self.skipTest("this computer does not let a program have the files 1024 and 1025")
        own, row = self.one_row()
        resource.setrlimit(resource.RLIMIT_NOFILE, (most, limits[1]))
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, limits)
        for pipe in (row.pipe, row.keys):
            low, pipe.end = pipe.end, fcntl.fcntl(pipe.end, fcntl.F_DUPFD_CLOEXEC, 1024)
            os.close(low)
        row.show("working", "text")
        os.read(row.pipe.end, 4096)
        os.write(row.keys.end, b"\x1b[I")
        own.wait(0.01)
        self.assertEqual((row.is_open, os.read(row.pipe.end, 4096)), (True, b"text"))

    def test_a_long_text_arrives_completely_through_a_small_pipe(self):
        own, row = self.one_row()
        room = fcntl.fcntl(row.pipe.end, 1031, 8192) if sys.platform == "linux" else 65536  # 1031 is F_SETPIPE_SZ.
        first, second, last = ("🎉" * room + end for end in ("first", "second", "last"))
        row.show("working", first)
        row.show("blocked", second)
        row.show("blocked", last)  # The person sees only the newest text, but its state must arrive too.
        expected, got = (sidebar.report("working") + first + sidebar.report("blocked") + last).encode(), b""
        end = time.monotonic() + 5
        while len(got) < len(expected) and time.monotonic() < end:
            got += os.read(row.pipe.end, 1 << 20)
            own.wait(0.001)
        self.assertEqual(got, expected)
        self.assertRaises(BlockingIOError, os.read, row.pipe.end, 1)

    def test_a_text_that_waits_for_room_makes_no_busy_loop(self):
        own, row = self.one_row()
        row.show("working", "x" * 200000)  # Nobody reads.
        used = time.process_time()
        own.wait(0.5)
        self.assertLess(time.process_time() - used, 0.1)

    def test_keys_that_the_person_holds_in_a_preview_do_not_stop_the_updates(self):
        own, row = self.one_row()
        with open("/dev/zero", "rb") as keys:  # There is always one more key to read.
            os.dup2(keys.fileno(), row.keys.end)
        waiting = threading.Thread(target=own.wait, args=(0.1,), daemon=True)
        waiting.start()
        waiting.join(2)
        self.assertFalse(waiting.is_alive())

    def test_a_row_prints_its_page_again_when_the_person_opens_it(self):
        self.t3.thread("a", "running")
        self.start()
        self.until({"a": "working"}, lambda: {each: row[2] for each, row in self.rows().items()})
        self.reads()
        before = self.row("a").output
        self.assertIn(b"\x1b[?1004h", before, "the terminal must send focus reports")
        self.reads()
        self.assertEqual(self.row("a").output, before, "without a change, a row prints nothing")
        self.row("a").type(b"\x1b[I")
        self.until(2, lambda: self.row("a").output.count(b"t3code://threads/env-1/a"))

    def test_a_focus_report_counts_one_time_also_if_it_comes_in_two_reads(self):
        own, row = self.one_row()
        row.show("working", "text")
        os.read(row.pipe.end, 4096)
        for before in range(4092, 4098):  # One read takes 4096 bytes. The report comes before, on and after its end.
            with self.subTest(before):
                os.write(row.keys.end, b"x" * before + b"\x1b[I")
                own.wait(0.05)
                os.write(row.keys.end, b"x")
                own.wait(0.05)
                self.assertEqual(os.read(row.pipe.end, 4096), b"text")

    def test_ctrl_z_does_not_stop_the_text_of_the_tab(self):
        self.t3.thread("a", "running")
        self.start_program()
        # A shell with job control, as in a tab of Herdr. Without it, the system ignores Ctrl+Z for each program.
        shell = self.core.run(["sh", "-mc", f"{shlex.join([sys.executable, '-c', PROGRAM, 'tab'])}; true"], labels={"herdr.tab": "x"})
        self.tab = shell.facts["address"]
        self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
        shell.type(b"\x1a")
        time.sleep(0.2)
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.until(("T3 Code is not running", "done"), self.title)

    def test_a_row_that_herdr_refuses_is_a_message_and_comes_later(self):
        self.t3.thread("a", "running")
        self.core.refused = "spawn_failed"
        tab = self.start()
        shown = lambda: next((each["title"], each["status"] and each["status"]["state"]) for each in self.terminals() if each["address"] == tab)
        self.until(("T3 threads", "idle"), shown)
        self.until(("A thread has no row", "error"), shown)
        self.assertIn("spawn_failed", self.core.live[tab].page())
        self.core.refused = None
        self.until((["a"], ("T3 threads", "idle")), lambda: (list(self.rows()), shown()))

    def test_a_terminal_of_another_machine_is_not_an_agent_here(self):
        """herdr-core also lists the terminals of the machines that it shows."""
        agent = self.core.agent()
        self.core.remote = [{**self.core.live[agent].shown(), "address": "box/t9", "name": "fix-it"}]
        self.t3.thread("a", "running", title="Fix it")
        self.record("a", "box/t9")
        tab = self.start()
        self.until({"a": ("fix-it", tab, "working")}, self.rows)

    def test_an_agent_gets_no_notes_about_a_row(self):
        self.t3.thread("a", "running")
        self.start()
        self.until(["a"], lambda: list(self.rows()))
        self.assertIs(self.row("a").facts["no_notify"], True)


    def test_a_row_uses_the_small_cat_where_it_exists(self):
        small = os.path.join(self.home, "gnucat")
        self.t3.thread("a", "running")
        self.open_tab()
        for exists, program in ((False, "cat"), (True, small)):
            with self.subTest(exists):
                if exists:
                    with open(small, "w", encoding="utf-8") as file:
                        file.write('#!/bin/sh\necho used >> "$HOME/used"\nexec cat "$@"\n')
                    os.chmod(small, 0o755)
                self.program = self.end_later(self.command("run", PATH=f"{self.home}:{self.tools('sh', 'cat', 'ps')}"))
                self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
                self.assertEqual(self.row("a").facts["argv"][-1], program)
                if exists:  # The row has two of them.
                    self.until("used\nused\n", lambda: open(os.path.join(self.home, "used"), encoding="utf-8").read())
                self.program.kill()
                self.until({}, self.rows)

    def tools(self, *names):
        """Make a folder that has only these programs."""
        folder = os.path.join(self.home, "tools")
        os.makedirs(folder, exist_ok=True)
        for name in names:
            if not os.path.exists(os.path.join(folder, name)):
                os.symlink(shutil.which(name), os.path.join(folder, name))
        return folder


class Detection(SidebarTest):
    """Nobody ran record.py. The agents are Claude Code sessions with a log in the home of the test."""

    THREAD = "mcp:11111111-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

    def setUp(self):
        super().setUp()
        self.t3.thread(self.THREAD, "running", title="Fix it")
        self.found = os.path.join(self.home, ".local/state/herdr-t3-threads/found")

    def write(self, path, *rows):
        path = os.path.join(self.home, ".claude", path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".new", "w", encoding="utf-8") as file:
            file.writelines(json.dumps(row) + "\n" for row in rows)
        os.replace(path + ".new", path)

    def claude(self, session, command="t3 thread start . hi", output=THREAD):
        """Start an agent with a session, and with one call in its log at the time when T3 made the thread."""
        address = self.core.agent("claude-code")
        pid = self.core.live[address].program.pid
        self.until("claude-code", lambda: (self.terminal(address)["status"] or {}).get("app"))
        row = lambda kind, block: {"type": kind, "sessionId": session, "timestamp": at(0), "message": {"content": [block]}}
        self.write(f"projects/-work/{session}.jsonl",
                   row("assistant", {"type": "tool_use", "id": "c1", "name": "Bash", "input": {"command": command}}),
                   row("user", {"type": "tool_result", "tool_use_id": "c1", "content": output}))
        self.write(f"sessions/{pid}.json", {"pid": pid, "sessionId": session, "updatedAt": (time.time() + 1) * 1000})
        return address

    def terminal(self, address):
        return next(each for each in self.terminals() if each["address"] == address)

    def parents(self):
        return [row[1] for row in self.rows().values()]

    def test_a_thread_shows_below_the_agent_that_started_it_and_not_below_one_that_listed_it(self):
        self.claude("s1", "t3 thread list")
        agent = self.claude("s2")
        self.start_program()
        self.until([agent], self.parents)

    def test_the_thread_moves_with_a_resume_and_leaves_when_another_agent_takes_the_terminal(self):
        first = self.claude("s1")
        self.start_program()
        self.until([first], self.parents)
        self.core.replace(first, self.core.agent_argv("claude-code"))
        self.until([], self.parents)
        second = self.claude("s1", "true", "")  # The log of the session is not important any more.
        self.until([second], self.parents)

    def test_a_list_after_the_start_also_prints_old_threads_that_the_program_hides(self):
        old = {f"mcp:2222222{number}-aaaa-4aaa-8aaa-aaaaaaaaaaaa": more for number, more in enumerate(({"archived": at(-50)}, {"settledOverride": "settled"}, {"deleted": at(-50)}))}
        for thread_id, more in old.items():
            self.t3.thread(thread_id, "completed", minute=-60, **more)
        agent = self.claude("s1", "t3 thread start . hi; t3 thread list", "\n".join([self.THREAD, self.THREAD, *old]))
        self.start_program()
        self.until([agent], self.parents)

    def slow_read(self, part="read"):
        """Give a program with a read that is complete, but that takes 2.5 seconds more after the file `mark` is there. `part` is a function of threads.py."""
        mark = os.path.join(self.home, "slow")
        slow = (f"import os, time; read = sidebar.threads.{part}; sidebar.threads.{part} = lambda *given, **more: "
                f"(read(*given, **more), os.path.exists({mark!r}) and (os.rename({mark!r}, {mark + '-2'!r}), time.sleep(2.5)))[0]; ")
        return mark, PROGRAM.replace("sys.exit(", f"sidebar.OLD = 30; {slow}sys.exit(")

    def never(self, seconds):
        """No thread has a row in this time."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.assertEqual(self.parents(), [])
            time.sleep(0.01)

    def test_a_slow_read_does_not_put_the_row_below_the_agent_that_took_the_terminal(self):
        for part in ("read", "place"):  # Both read files of the agents.
            with self.subTest(part):
                agent, (mark, code) = self.claude("s1"), self.slow_read(part)
                self.start_program(code=code)
                self.until([agent], self.parents)
                open(mark, "w").close()
                self.until(True, lambda: os.path.exists(mark + "-2"))
                self.core.live[agent].output += b"\x1b]7501;state=idle:app=codex\x1b\\"
                self.until([], self.parents, seconds=2)
                self.never(2.5)
                self.program.terminate()
                self.program.wait()
                os.unlink(mark + "-2")

    def test_a_slow_read_does_not_put_the_row_below_the_next_session_of_the_same_agent(self):
        agent, (mark, code) = self.claude("s1"), self.slow_read()
        open(mark, "w").close()
        self.start_program(code=code)
        self.until(True, lambda: os.path.exists(mark + "-2"))
        pid = self.core.live[agent].program.pid  # Claude Code does this after /clear.
        self.write(f"sessions/{pid}.json", {"pid": pid, "sessionId": "s2", "updatedAt": (time.time() + 1) * 1000})
        self.never(4)

    def test_a_strange_state_of_an_agent_or_of_herdr_changes_nothing_for_the_other_agents(self):
        good, bad = self.claude("s1"), self.claude("s2", "t3 thread list")
        self.write(f"sessions/{self.core.live[bad].program.pid}.json", {"pid": self.core.live[bad].program.pid, "sessionId": "s2", "updatedAt": 10 ** 400})
        strange = self.core.agent("hermes"), self.core.agent("pi")
        words = {str(self.core.live[each].program.pid): {"record": {"owner": {"start": 1}, "argv": 7}} for each in strange}
        for name, text in ("one", json.dumps({"terminals": {"1": {"resume": {"words": words}}}})), ("two", "[" * 200_000), ("three", "\0"):
            os.makedirs(os.path.join(self.home, ".local/state/herdr-core", name))
            with open(os.path.join(self.home, ".local/state/herdr-core", name, "terminals.json"), "w", encoding="utf-8") as file:
                file.write(text)
        self.start_program()
        self.until([good], self.parents)
        self.reads(6)
        self.assertIsNone(self.program.poll())

    def test_a_record_comes_before_the_log(self):
        self.claude("s1")
        other = self.core.agent()
        self.record(self.THREAD, other)
        self.start_program()
        self.until([other], self.parents)

    def test_with_no_detect_the_program_reads_no_log_and_removes_what_it_found(self):
        agent = self.claude("s1")
        self.start_program()
        self.until([agent], self.parents)
        self.assertEqual(len(os.listdir(self.found)), 1)
        self.program.terminate()
        self.program.wait()
        log = os.path.join(self.home, ".claude/projects/-work/s1.jsonl")
        os.utime(log, (1, 2))  # Linux writes the time of the next read of this file.
        self.program = self.end_later(self.command("run", "--no-detect"))
        self.until("1 active thread.", lambda: self.said("status")[1].split("\n")[1])
        self.reads(3)
        self.assertEqual((self.parents(), os.path.exists(self.found)), ([], False))
        # The program of another Herdr session has the same folder, and can find agents.
        os.makedirs(self.found)
        with open(os.path.join(self.found, self.THREAD.replace(":", "%3A") + ".json"), "w", encoding="utf-8") as file:
            json.dump({"agent": "claude-code", "session": "s1"}, file)
        self.reads(3)
        self.assertEqual(self.parents(), [])
        self.assertEqual(os.stat(log).st_atime, 1)
        with open(log, "rb") as file:
            file.read()
        if os.stat(log).st_atime == 1:
            self.skipTest("this file system does not keep the time of a read")


class Moves(SidebarTest):
    def test_the_threads_of_a_closed_agent_move_to_t3_and_back(self):
        agent = self.core.agent()
        for thread_id in ("a", "b"):
            self.t3.thread(thread_id, "running", title=f"Task {thread_id}")
            self.record(thread_id, agent)
        tab = self.start()
        self.until({"a": ("task-a", agent, "working"), "b": ("task-b", agent, "working")}, self.rows)
        self.core.kill(agent)
        self.until({"a": ("task-a", tab, "working"), "b": ("task-b", tab, "working")}, self.rows)
        again = self.core.agent()
        self.record("b", again)
        self.until({"a": ("task-a", tab, "working"), "b": ("task-b", again, "working")}, self.rows)

    def test_a_row_that_the_person_closed_comes_back_when_its_thread_changes(self):
        agent = self.core.agent()
        for thread_id in ("a", "b", "c"):
            self.t3.thread(thread_id, "running")
        self.record("a", agent)
        self.start()
        self.started("a", "b", "c")
        for thread_id in ("a", "b"):
            self.core.kill(self.row(thread_id).facts["address"], signal.SIGINT)
        self.until(["c"], lambda: list(self.rows()))
        self.reads(6)
        self.assertEqual(list(self.rows()), ["c"])
        self.set_run("a", "failed")
        self.until((agent, "error"), lambda: self.rows().get("a", ())[1:])
        self.assertEqual(sorted(self.rows()), ["a", "c"])

    def test_a_row_that_needs_time_to_end_keeps_its_name_and_never_shows_twice(self):
        agent = self.core.agent()
        self.t3.thread("a", "running", title="Fix it")
        self.t3.thread("b", "running", title="Other")
        self.record("a", agent)
        tab = self.start()
        self.until({"a": ("fix-it", agent, "working"), "b": ("other", tab, "working")}, self.rows)
        for slow in (0.6, 1.6):  # The second one is longer than the wait of the program.
            with self.subTest(slow):
                self.core.slow = slow
                again = self.core.agent()
                self.record("a", again)
                self.until({"a": ("fix-it", again, "working"), "b": ("other", tab, "working")}, self.rows)

    def test_a_closed_row_comes_back_for_a_second_question(self):
        self.t3.thread("a", "running")
        self.t3.request("a", minute=1)
        self.start()
        self.until("blocked", lambda: self.rows().get("a", (None,) * 3)[2])
        self.started("a")
        self.core.kill(self.row("a").facts["address"], signal.SIGINT)
        self.until({}, self.rows)
        self.reads(6)
        self.assertEqual(self.rows(), {})
        # The person answers the question in T3. At the same time, a subagent asks another one.
        self.t3.con.execute("update orchestration_v2_projection_turn_items set status = 'completed'")
        self.t3.subagent("child", "a", "running")
        self.t3.request("child", "approval_request", minute=1)
        self.until("blocked", lambda: self.rows().get("a", (None,) * 3)[2])

    def test_a_row_that_never_ran_is_a_failed_start_and_not_a_closed_row(self):
        self.t3.thread("a", "running")
        starts = lambda: sum(method == "terminal.run" for method, _ in self.core.calls)
        for name, row_argv, is_late in (("the program of the row ends at once", ["false"], False),
                                        ("herdr-core lists the row, but it ends before its first state", ["sleep", "0.1"], False),
                                        ("herdr-core gives no process", None, True)):
            with self.subTest(name):
                self.core.row_argv, self.core.is_late = row_argv, is_late
                self.core.calls.clear()
                tab = self.start()
                self.until(("A thread has no row", "error"), self.title)
                before, begin = starts(), time.monotonic()
                self.assertGreater(before, 1, "the program tries again")
                time.sleep(0.5)
                self.assertLessEqual(starts() - before, (time.monotonic() - begin) / 0.05 + 1, "one try for each read")
                self.core.row_argv, self.core.is_late = None, False
                # The name can be `a-2` while the last failed start still ends.
                self.until({"a": (tab, "working")}, lambda: {thread_id: row[1:] for thread_id, row in self.rows().items()})
                self.until(("T3 threads", "idle"), self.title)
                self.program.kill()
                self.core.kill(tab)
                self.until([], self.terminals)

    def test_a_row_that_ends_with_its_agent_is_not_a_row_that_the_person_closed(self):
        """Herdr can put another program in a terminal and keep its address, for example after a crash."""
        agent = self.core.agent()
        self.t3.thread("a", "running")
        self.record("a", agent)
        self.start()
        self.started("a")
        with self.core.lock:
            self.core.replace(agent, ["sh", "-c", "printf '\\033]7501;state=idle:app=claude\\033\\\\'; exec sleep 60"])
            self.core.kill(self.row("a").facts["address"])
        self.until(1, lambda: sum(method == "terminal.run" for method, _ in self.core.calls) - 1)
        self.until(["a"], lambda: list(self.rows()))

    def test_another_program_with_the_name_of_a_row_does_not_stop_a_move(self):
        agent = self.core.agent()
        self.t3.thread("a", "running", title="Fix it")
        self.record("a", agent)
        tab = self.start()
        self.until({"a": ("fix-it", agent, "working")}, self.rows)
        with self.core.lock:  # The name is free only for a moment.
            self.core.live[self.row("a").facts["address"]].facts["name"] = "old"
            self.core.run(["sleep", "60"], name="fix-it")
        self.core.kill(agent)
        self.until({"a": ("fix-it-2", tab, "working")}, self.rows)


    def test_an_agent_can_close_while_the_program_waits_for_the_end_of_a_row(self):
        tab, agent, title = self.core.agent("t3"), self.core.agent(), lambda each: each["title"]
        own = sidebar.Sidebar(sidebar.Core(self.core.path), self.home)
        own.tab = tab
        self.addCleanup(own.core.close)
        self.addCleanup(own.clear)
        below, other = thread("Fix it", id="a", agent=agent), thread("Look at it", id="b")
        terminals = own.core.terminals
        def update(active, terminals):
            own.update(active, active, terminals, title)
            own.add(active, terminals, title)

        update([below, other], terminals())
        self.assertEqual({each: row[1] for each, row in self.rows().items()}, {"a": agent, "b": tab})
        # herdr-core removes an agent from the list a moment before the rows below it.
        own.core.terminals = lambda: {each: facts for each, facts in terminals().items() if each != agent}
        update([below], terminals())
        update([{**below, "agent": None}], own.core.terminals())
        self.assertEqual({each: row[1] for each, row in self.rows().items()}, {"a": tab})


class ShortList(SidebarTest):
    """Finished threads leave the sidebar after some time, or when there are newer ones. The other threads stay."""

    def shown(self, *threads):
        return [each["id"] for each in sidebar.short_list([thread(**{"id": str(number), **each}) for number, each in enumerate(threads)], NOW)]

    def ago(self, **time):
        return (NOW - timedelta(**time)).isoformat()

    def test_a_finished_thread_has_a_row_for_24_hours(self):
        for status in ("done", "stopped", "unknown"):
            with self.subTest(status):
                old, recent = {"status": status, "since": self.ago(hours=24, minutes=1)}, {"status": status, "since": self.ago(hours=23, minutes=59)}
                self.assertEqual(self.shown(old, recent), ["1"])

    def test_only_the_five_newest_finished_threads_of_each_agent_have_a_row(self):
        done = lambda agent, *hours: [{"id": f"{agent} {each}", "agent": agent, "status": "done", "since": self.ago(hours=each)} for each in hours]
        mixed = [{"id": "stopped", "agent": "t1", "status": "stopped", "since": self.ago(minutes=30)}, {"id": "unknown", "agent": "t1", "status": "unknown", "since": self.ago(hours=6)}]
        self.assertEqual(sorted(self.shown(*done("t1", 7, 1, 5, 2, 4, 3), *mixed, *done("t2", 9, 8), *done(None, 6, 5, 4, 3, 2, 1))),
                         ["None 1", "None 2", "None 3", "None 4", "None 5", "stopped", "t1 1", "t1 2", "t1 3", "t1 4", "t2 8", "t2 9"])

    def test_a_thread_that_is_not_finished_never_leaves_by_its_age_or_by_the_number(self):
        for status in ("needs_you", "working", "waiting", "failed"):
            for since in (self.ago(days=400), None, "no time", (NOW + timedelta(days=400)).isoformat()):
                with self.subTest(status=status, since=since):
                    self.assertEqual(len(self.shown(*[{"status": status, "since": since}] * 9)), 9)

    def test_a_finished_thread_with_an_unknown_time_does_not_push_out_a_newer_one(self):
        done = [{"status": "done", "since": self.ago(hours=each)} for each in range(5)]
        self.assertEqual(self.shown({"status": "done"}, *done), ["1", "2", "3", "4", "5"])
        self.assertEqual(self.shown({"status": "done"}, *done[:4]), ["0", "1", "2", "3", "4"])
        self.assertEqual(self.shown({"status": "done", "since": (NOW + timedelta(days=9)).isoformat()}, *done), ["0", "1", "2", "3", "4"])

    def test_old_threads_have_no_row_but_an_old_failure_has_one_and_the_status_counts_all(self):
        agent = self.core.agent()
        for number in range(7):
            self.t3.thread(f"done {number}", ("completed", 0, number))
        self.t3.thread("old", ("completed", 0, -1500))
        self.t3.thread("old failure", ("failed", 0, -3000))
        self.t3.thread("old work", ("running", -3000, None))
        for each in ("old", "old failure", "old work", *(f"done {number}" for number in range(7))):
            self.record(each, agent)
        self.start_program()
        self.until(["done 2", "done 3", "done 4", "done 5", "done 6", "old failure", "old work"], lambda: sorted(self.rows()))
        self.until("10 active threads. 3 older finished ones are only in the panel.", lambda: self.said("status")[1].splitlines()[1])

    def test_an_old_thread_gets_its_row_back_with_its_name_when_it_starts_again(self):
        agent = self.core.agent()
        self.t3.thread("a", "running", title="Fix the cart")
        self.record("a", agent)
        self.start_program()
        self.until({"a": ("fix-the-cart", agent, "working")}, self.rows)
        self.set_run("a", "completed", -1500)
        self.until({}, self.rows)
        self.t3.thread("b", "running", title="Fix the cart")
        self.record("b", agent)
        self.until({"b": ("fix-the-cart-2", agent, "working")}, self.rows)
        self.set_run("a", "running")
        self.until({"a": ("fix-the-cart", agent, "working"), "b": ("fix-the-cart-2", agent, "working")}, self.rows)


class Hint(unittest.TestCase):
    def test_only_a_thread_that_the_tab_can_show_counts(self):
        old, other = thread(id="old", since=(NOW - timedelta(days=2)).isoformat()), thread(id="new", since=NOW.isoformat())
        self.assertEqual(sidebar.hint_of([old], sidebar.short_list([old], NOW), None), "")
        self.assertRegex(sidebar.hint_of([old, other], sidebar.short_list([old, other], NOW), None), "^1 of the others has no agent in Herdr. To see it, run")
        self.assertRegex(sidebar.hint_of([other], [other], None), "^1 of them has no agent in Herdr. To see it, run")


class Order(SidebarTest):
    """Herdr shows the rows below an agent in the order of herdr-core's list, and that is the order of their starts."""

    def setUp(self):
        super().setUp()
        self.agent = self.core.agent()

    def order(self, parent=None):
        return [each["labels"]["t3-threads"] for each in self.terminals() if "t3-threads" in each["labels"] and each["parent"] == (parent or self.agent)]

    def starts(self):
        return [params["labels"]["t3-threads"] for method, params in self.core.calls if method == "terminal.run"]

    def addresses(self):
        return {thread_id: self.row(thread_id).facts["address"] for thread_id in self.rows()}

    def begin(self, *threads, others=()):
        """Start the program with these threads, as (thread id, status of the run, minute of its end). `others` are there already."""
        for thread_id, *run in threads:
            self.t3.thread(thread_id, (run[0], 0, (run[1:] or [0])[0]))
            self.record(thread_id, self.agent)
        self.start_program()
        self.started(*others, *(each[0] for each in threads))

    def test_the_rows_have_the_order_of_what_they_need(self):
        self.t3.thread("asks", "running")
        self.t3.request("asks")
        self.record("asks", self.agent)
        self.t3.thread("waits", "completed", pullRequests=[{"source": "manual", "watch": {}}])
        self.record("waits", self.agent)
        self.begin(("done early", "completed", 1), ("works", "running"), ("stopped late", "cancelled", 9), ("done late", "completed", 5), ("fails", "failed"), others=("asks", "waits"))
        order = self.order()
        self.assertEqual((set(order[:2]), order[2:]), ({"asks", "fails"}, ["works", "waits", "stopped late", "done late", "done early"]))

    def test_a_thread_that_starts_again_moves_up_and_only_the_rows_below_it_start_again(self):
        self.begin(("w", "running"), ("d1", "completed", 9), ("d2", "completed", 8), ("d3", "completed", 7), ("d4", "completed", 6))
        self.assertEqual(self.order(), ["w", "d1", "d2", "d3", "d4"])
        before, rows = self.addresses(), self.rows()
        self.core.calls.clear()
        self.set_run("d3", "running")
        self.until(["w", "d3", "d1", "d2", "d4"], self.order)
        self.reads(8)
        self.assertEqual(self.starts(), ["d1", "d2", "d4"], "each row that must move starts one time")
        self.assertEqual({each for each, address in self.addresses().items() if address == before[each]}, {"w", "d3"})
        self.assertEqual({each: row[0] for each, row in self.rows().items()}, {each: row[0] for each, row in rows.items()}, "the names stay")
        self.assertEqual(self.rows()["d1"], rows["d1"])

    def test_a_thread_that_ends_is_the_first_finished_one_and_a_question_goes_to_the_top(self):
        self.begin(("w1", "running"), ("w2", "running"), ("d1", "completed", 9))
        first, second = self.order()[:2]
        self.set_run(first, "completed", 10)
        self.until([second, first, "d1"], self.order)
        self.t3.request("d1")
        self.until(["d1", second, first], self.order)

    def test_a_new_thread_that_works_goes_above_the_finished_ones(self):
        self.begin(("d1", "completed", 9), ("d2", "completed", 8))
        self.t3.thread("new", "running")
        self.record("new", self.agent)
        self.until(["new", "d1", "d2"], self.order)

    def test_only_the_time_of_a_thread_moves_no_row(self):
        self.begin(("d1", "completed", 9), ("d2", "completed", 8))
        self.core.calls.clear()
        self.set_run("d2", "completed", 20)
        self.reads(10)
        self.assertEqual((self.starts(), self.order()), ([], ["d1", "d2"]))

    def test_a_move_uses_the_newest_time_of_each_finished_thread(self):
        self.begin(("d1", "completed", 9), ("d2", "completed", 8))
        self.set_run("d2", "completed", 20)
        self.reads(4)
        self.t3.thread("d3", ("completed", 0, 10))
        self.record("d3", self.agent)
        self.until(True, lambda: "d3" in self.rows())
        self.reads(12)  # This is longer than PAUSE. The rows also have this order for a moment during a wrong move.
        self.assertEqual(self.order(), ["d2", "d3", "d1"])

    def test_an_old_thread_that_ends_again_is_the_first_finished_one(self):
        self.begin(*((f"d{each}", "completed", 20 - each) for each in range(5)))
        self.t3.thread("old", ("completed", 0, 1))
        self.record("old", self.agent)
        self.reads(4)
        self.assertEqual(self.order(), ["d0", "d1", "d2", "d3", "d4"])
        self.set_run("old", "completed", 30)
        self.until(["old", "d0", "d1", "d2", "d3"], self.order)

    def test_a_change_below_one_agent_moves_no_row_of_another_agent(self):
        other = self.core.agent()
        self.t3.thread("x1", ("completed", 0, 9))
        self.t3.thread("x2", ("completed", 0, 8))
        self.record("x1", other)
        self.record("x2", other)
        self.begin(("d1", "completed", 9), ("d2", "completed", 8), others=("x1", "x2"))
        self.core.calls.clear()
        self.set_run("d2", "running")
        self.until(["d2", "d1"], self.order)
        self.reads(4)
        self.assertEqual((self.starts(), self.order(other)), (["d1"], ["x1", "x2"]))

    def moves_only_after(self, release, *opened):
        """Let d3 work. d1 is open, so it stays and only d2 moves. After `release`, d1 moves too."""
        address = self.addresses()["d1"]
        self.set_run("d3", "running")
        self.until(["d1", "d3", "d2"], self.order)
        self.core.calls.clear()
        self.reads(12)  # This is longer than PAUSE.
        self.assertEqual((self.addresses()["d1"], self.order(), self.starts()), (address, ["d1", "d3", "d2"], []))
        release()
        self.until(["d3", "d1", "d2"], self.order)

    def begin_with_three(self):
        self.begin(("d1", "completed", 9), ("d2", "completed", 8), ("d3", "completed", 7))
        return self.row("d1")

    def test_a_row_that_the_person_has_open_moves_after_the_person_closed_it(self):
        row = self.begin_with_three()
        row.type(b"\x1b[I")
        self.reads()
        self.moves_only_after(lambda: row.type(b"\x1b[O"))

    def test_a_row_that_a_window_shows_without_the_focus_does_not_move(self):
        row = self.begin_with_three()
        row.is_shown = True
        def close():
            row.is_shown = False
        self.moves_only_after(close)

    def test_a_row_that_a_simple_terminal_shows_does_not_move(self):
        """`hc attach` gives no focus report and no answer there, but the row has the size of that terminal."""
        row = self.begin_with_three()
        row.facts.update(cols=80, rows=24)
        self.reads()
        self.moves_only_after(lambda: row.type(b"\x1b[O"))

    def test_a_row_that_the_person_keeps_in_a_pane_does_not_move(self):
        row = self.begin_with_three()
        row.facts.update(keep=True, labels={**row.facts["labels"], "herdr.tab": "x"})
        self.reads()
        self.moves_only_after(lambda: row.facts.update(keep=False, labels={"t3-threads": "d1"}))

    def test_the_other_rows_move_below_a_kept_row_whose_thread_works(self):
        self.begin_with_three()
        row = self.row("d3")
        row.facts.update(keep=True, labels={**row.facts["labels"], "herdr.tab": "x"})
        self.reads()
        self.set_run("d3", "running")
        self.until(["d3", "d1", "d2"], self.order)
        self.assertIs(self.row("d3"), row)

    def test_ctrl_c_closes_a_row_that_moved_and_a_move_closes_no_row(self):
        self.begin(("d1", "completed", 9), ("d2", "completed", 8), ("d3", "completed", 7))
        self.set_run("d3", "running")
        self.until(["d3", "d1", "d2"], self.order)
        self.started("d1", "d2", "d3")
        self.row("d1").type(b"\x03")
        self.until(["d3", "d2"], self.order)
        self.reads(8)
        self.assertEqual(self.order(), ["d3", "d2"])
        self.set_run("d1", "failed")
        self.until(["d1", "d3", "d2"], self.order)


class Pace(SidebarTest):
    """Make each read by hand, so that the test knows what changed between two reads."""

    def setUp(self):
        super().setUp()
        self.agent = self.core.agent()
        self.own = sidebar.Sidebar(sidebar.Core(self.core.path), self.home)
        self.since = {}  # {thread id: time of its last change}
        self.addCleanup(self.own.core.close)
        self.addCleanup(self.own.clear)

    def read(self, **statuses):
        """Make one read with these threads. Give the rows that started again or for the first time."""
        self.core.calls.clear()
        active, terminals = [thread(id=each, title=each, agent=self.agent, status=status, since=self.since.get(each)) for each, status in statuses.items()], self.own.core.terminals()
        self.own.notice_ends(terminals)
        show = lambda each: f"<{each['title']}>"
        self.own.update(active, active, terminals, show)
        self.own.add(active, terminals, show)
        self.own.reorder(active, terminals, show)
        return [params["name"] for method, params in self.core.calls if method == "terminal.run"]

    def test_a_status_that_changes_at_each_read_moves_no_row(self):
        self.read(a="working", b="waiting")
        for _ in range(5):
            self.assertEqual(self.read(a="waiting", b="working"), [])
            self.assertEqual(self.read(a="working", b="waiting"), [])

    def test_one_move_puts_all_rows_in_order(self):
        self.read(a="working", b="working", c="done")
        self.assertEqual([self.read(a="waiting", b="working", c="done") for _ in range(2)], [[], ["a", "c"]])

    def test_a_time_that_changes_between_the_two_reads_of_a_move_counts(self):
        self.since = {"a": at(9), "b": at(8), "c": at(7)}
        self.read(a="done", b="done", c="done")
        self.assertEqual(self.read(a="done", b="done", c="working"), [])
        self.since["b"] = at(20)
        self.assertEqual([self.read(a="done", b="done", c="working") for _ in range(2)], [[], ["b", "a"]])

    def test_the_rows_of_an_agent_move_again_only_after_the_pause(self):
        self.read(a="working", b="waiting")
        self.assertEqual([self.read(a="waiting", b="working") for _ in range(3)], [[], ["a"], []])
        for _ in range(5):
            self.assertEqual(self.read(a="working", b="waiting"), [])
        self.own.moved[self.agent] -= sidebar.PAUSE
        self.assertEqual([self.read(a="working", b="waiting") for _ in range(3)], [[], ["b"], []])
        self.assertEqual(sidebar.PAUSE, 60)

    def test_a_row_that_the_person_opens_directly_before_the_move_stays(self):
        self.read(a="working", b="waiting")
        self.read(a="waiting", b="working")
        row, printed = self.own.rows["a"], lambda: self.row("a").output.count(b"<a>")
        self.until(2, printed)  # One time for each status.
        os.write(row.keys.end, b"\x1b[I")  # The program did not hear it yet.
        self.assertEqual(self.read(a="waiting", b="working"), [])
        self.assertIs(self.own.rows["a"], row)
        self.until(3, printed)  # Herdr has the link only if the row prints it again.

    def test_a_row_that_got_and_lost_the_focus_after_the_question_moves_only_after_a_new_question(self):
        self.read(a="working", b="waiting")
        self.read(a="waiting", b="working")
        row = self.own.rows["a"]
        os.write(row.keys.end, b"\x1b[I\x1b[O")  # A dialog of Herdr has the focus now, and the window still shows the row.
        row.hear()
        self.assertEqual(self.read(a="waiting", b="working"), [])
        os.write(row.keys.end, b"\x1b_Gi=1;OK\x1b\\")
        row.hear()
        self.assertEqual(self.read(a="waiting", b="working"), [])
        self.assertIs(self.own.rows["a"], row)
        self.assertEqual([self.read(a="waiting", b="working") for _ in range(2)], [[], ["a"]], "the window does not answer now")

    def test_a_row_that_ends_directly_after_its_move_stops_the_move(self):
        self.read(a="working", b="working", c="working")
        self.read(a="working", b="working", c="needs_you")
        with mock.patch.object(sidebar, "CAT", "false"):
            self.assertEqual(self.read(a="working", b="working", c="needs_you"), ["a"])
            self.assertEqual(sorted(self.own.rows), ["b", "c"])
        self.assertEqual(self.read(a="working", b="working", c="needs_you"), ["a"])
        self.assertEqual(sorted(self.own.rows), ["a", "b", "c"])

    def test_no_row_moves_while_herdr_refuses_the_row_of_another_thread(self):
        self.read(a="working", b="working", c="working")
        self.read(a="working", b="working", c="needs_you")
        self.core.refused = "spawn_failed"
        for _ in range(5):
            self.read(a="working", b="working", c="needs_you")
            self.own.moved.clear()  # The pause is over.
        self.assertEqual(sorted(self.own.rows), ["b", "c"])

    def test_a_row_that_herdr_refuses_during_a_move_comes_back_at_the_next_read(self):
        self.read(a="working", b="working", c="working")
        self.read(a="waiting", b="waiting", c="working")
        self.core.refused = "spawn_failed"
        self.assertEqual(self.read(a="waiting", b="waiting", c="working"), ["a"])
        self.assertEqual(sorted(self.own.rows), ["b", "c"], "the next row does not move before this one is back")
        self.assertIn("spawn_failed", self.own.missing)
        self.core.refused = None
        self.assertEqual(self.read(a="waiting", b="waiting", c="working"), ["a"])


class Ends(SidebarTest):
    def setUp(self):
        super().setUp()
        self.agent = self.core.agent()
        self.t3.thread("a", "running")
        self.record("a", self.agent)
        self.t3.thread("b", "running")
        self.start()
        self.until((["a", "b"], ("T3 threads", "idle")), lambda: (sorted(self.rows()), self.title()))

    def test_no_row_is_left_after_each_end_of_the_program(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGKILL):
            with self.subTest(number):
                # The shell of a row that opens its pipe after the end of the program finds no pipe, and ends with an error.
                self.until(True, lambda: all(self.row(each).output for each in ("a", "b")))
                first, second = [self.row(each).program for each in ("a", "b")]
                self.program.send_signal(number)
                self.until({}, self.rows)
                self.assertEqual((first.wait(5), second.wait(5)), (0, 0), "each row ends by itself")
                self.until(("The program does not run", "error"), self.title)
                self.assertEqual(sorted(self.core.live), sorted([self.agent, self.tab]))
                self.start_program()  # The lock is free, and the names too.
                self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working")}, self.rows)
                # Old pipes do not stay. A part of a new status can be there for a moment.
                names = lambda: sorted(name.partition("-")[0] for name in os.listdir(self.folder))
                self.until(["lock", "pipes", "status.json", "tab"], names)

    def test_a_row_ends_if_the_program_ended_before_the_row_opened_its_pipe(self):
        folder = os.path.join(self.home, "pipes")
        os.mkdir(folder)
        pipes = [sidebar.Pipe(folder, 0), sidebar.Pipe(folder, 1)]
        for pipe in pipes:
            os.close(pipe.end)
        late = self.core.run(["sh", "-c", sidebar.ROW, "T3 thread", pipes[1].path, pipes[0].path, "cat"])
        self.assertEqual(late.program.wait(5), 0)

    def test_a_second_program_does_not_start(self):
        code, said = self.said("run")
        self.assertEqual((code, "The program already runs" in said), (1, True))
        self.reads()
        self.assertEqual(sorted(self.rows()), ["a", "b"])

    def test_the_old_command_without_a_word_starts_nothing_and_names_the_new_one(self):
        old = self.core.run([sys.executable, "-c", PROGRAM, "--url", "https://t3.example.com"], labels={"herdr.tab": "y"})
        self.assertEqual(old.program.wait(5), 1)
        self.until(True, lambda: b"sidebar.py setup" in old.output)
        self.reads()
        self.assertEqual({each: row[1] for each, row in self.rows().items()}, {"a": self.agent, "b": self.tab})

    def test_a_second_tab_ends_and_names_the_first(self):
        second = self.core.run([sys.executable, "-c", PROGRAM, "tab"], labels={"herdr.tab": "y"})
        self.assertEqual(second.program.wait(5), 1)
        self.until(True, lambda: f"terminal {self.tab}." in second.output.decode())
        self.assertEqual(self.rows()["b"][1], self.tab)

    def test_without_t3_code_there_are_no_rows_and_the_tab_says_why(self):
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.until(({}, ("T3 Code is not running", "done")), lambda: (self.rows(), self.title()))
        self.assertRegex(self.core.live[self.tab].output, rb"state=working:app=t3\x1b\\\x1b\]7501;state=done")
        self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid()}))
        self.until((["a", "b"], ("T3 threads", "idle")), lambda: (sorted(self.rows()), self.title()))

    def test_a_program_that_starts_before_t3_code_waits_for_it(self):
        self.program.kill()
        self.program.wait(5)
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.start_program()
        self.until(({}, ("T3 Code is not running", "done")), lambda: (self.rows(), self.title()))
        self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid()}))
        self.until((["a", "b"], ("T3 threads", "idle")), lambda: (sorted(self.rows()), self.title()))

    def test_after_a_schema_change_there_are_no_rows_and_the_tab_says_why(self):
        self.t3.con.executescript("alter table orchestration_v2_projection_threads rename column title to name")
        self.until(({}, ("T3 Code version not supported", "error")), lambda: (self.rows(), self.title()))

    def test_one_failed_read_changes_nothing_but_old_rows_go_away(self):
        path = os.path.join(self.t3.state, "environment-id")
        os.rename(path, path + ".away")
        self.reads(2, fail=True)
        self.assertEqual(sorted(self.rows()), ["a", "b"])
        self.until(({}, ("Cannot read T3 Code", "error")), lambda: (self.rows(), self.title()))
        self.assertIn("environment-id", self.core.live[self.tab].page())
        os.rename(path + ".away", path)
        self.until((["a", "b"], ("T3 threads", "idle")), lambda: (sorted(self.rows()), self.title()))


    def test_a_removed_folder_ends_the_program_because_a_second_one_can_start(self):
        tab, folder = self.core.live[self.tab], os.path.dirname(self.folder)
        os.rename(folder, folder + ".gone")  # In one step, because the program can write there now.
        shutil.rmtree(folder + ".gone", ignore_errors=True)
        self.assertEqual((self.program.wait(5), tab.program.wait(5)), (1, 1))
        self.until({}, self.rows)
        for said in (self.program.stdout.read(), tab.output.decode()):
            self.assertIn("Start it again", said)
            self.assertNotIn("Traceback", said)

    def test_a_second_program_after_a_removed_folder_waits_and_keeps_its_own_pipes(self):
        old, folder = self.program, os.path.dirname(self.folder)
        os.kill(old.pid, signal.SIGSTOP)  # The old program notices the loss only after the start of the new one.
        shutil.rmtree(folder)
        self.start()
        self.record("a", self.agent)
        self.until(1, lambda: sum("pipes-" in path for path, _, _ in os.walk(folder)))
        os.kill(old.pid, signal.SIGCONT)
        end = time.monotonic() + 1
        while time.monotonic() < end:  # `rows` fails if a thread has two rows at any time.
            self.rows()
        self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working")}, self.rows)
        self.t3.thread("c", "running")
        self.until("working", lambda: self.rows().get("c", (None,) * 3)[2])
        self.row("c").type(b"\x1b[I")
        self.until(2, lambda: self.row("c").output.count(b"t3code://threads/env-1/c"))

    def test_a_new_program_waits_for_old_rows_and_never_gives_two_rows(self):
        self.core.slow = 1.5  # The program is patient for much longer than its normal time here.
        old = {self.row(each).facts["address"] for each in ("a", "b")}
        self.program.kill()
        self.program.wait(5)
        lists = []

        def second_fails(method):
            lists.append(method)
            return len(lists) in (2, 3)

        self.core.broken = second_fails
        self.start_program(code=PROGRAM.replace("sys.exit(", "sidebar.ENDING = 0.1; sys.exit("))
        self.until(("Waiting for old rows", "idle"), self.title)
        self.assertEqual(sorted(self.rows()), ["a", "b"], "the old rows")
        self.t3.thread("c", "running")  # It has no old row, but it waits also.
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            rows = self.rows()  # This fails if a thread has two rows.
            self.assertFalse("c" in rows and old & set(self.core.live), "a new row came before the end of the old rows")
        self.assertFalse(old & set(self.core.live))
        self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working"), "c": ("c", self.tab, "working")}, self.rows)
        self.until(("T3 threads", "idle"), self.title)

    def test_a_row_that_started_without_an_answer_does_not_get_a_second_one(self):
        self.core.is_late = True  # herdr-core started the row, but its answer is not complete.
        self.core.slow = 0.3
        self.t3.thread("c", "running")
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            self.rows()  # This fails if a thread has two rows.
        self.core.is_late = False
        self.until("working", lambda: self.rows().get("c", (None,) * 3)[2])

    def test_a_start_directly_after_kill_9_never_gives_two_rows(self):
        self.core.slow = 0.6
        self.program.kill()
        self.program.wait(5)
        self.start_program()
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            self.rows()
        self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working")}, self.rows)

    def test_after_the_end_the_tab_does_not_look_like_a_list_that_runs(self):
        self.core.kill(self.tab, signal.SIGINT)
        self.until(["a"], lambda: list(self.rows()))
        command = shlex.join([sys.executable, "-c", PROGRAM, "tab"])
        self.tab = self.core.run(["sh", "-c", f"trap : INT; {command}; sleep 60"], labels={"herdr.tab": "z"}).facts["address"]
        self.until(["a", "b"], lambda: sorted(self.rows()))
        self.core.live[self.tab].type(b"\x03")  # The terminal stays, and has a shell.
        self.until((["a"], ("", "idle"), ""), lambda: (list(self.rows()), self.title(), self.core.live[self.tab].page()))

    def test_a_pid_that_another_program_has_now_is_a_stop_of_t3(self):
        self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid(), "startedAt": "2026-06-01T10:00:00.000Z"}))
        self.reads()
        self.assertEqual(sorted(self.rows()), ["a", "b"], "this process has the database open, so it is T3")
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.t3.write("server-runtime.json", json.dumps({"pid": other.pid, "startedAt": "2026-06-01T10:00:00.000Z"}))
        self.until(({}, ("T3 Code is not running", "done")), lambda: (self.rows(), self.title()))

    def test_while_t3_cannot_be_read_a_row_does_not_stay_below_another_agent(self):
        self.core.slow = 0
        report = "\\033]7501;state=idle:app=codex\\033\\\\"

        def report_codex():
            self.core.live[self.agent].output += b"\x1b]7501;state=idle:app=codex\x1b\\"

        def start_codex_again():
            with self.core.lock:  # The program never sees this terminal without an agent.
                self.core.replace(self.agent, ["sh", "-c", f"printf '{report}'; exec sleep 60"])
                self.until(True, lambda: b"codex" in self.core.live[self.agent].output)

        changes = {
            "another agent in the same process": report_codex,
            "the same agent in a new process": start_codex_again,
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid()}))
                parents = {"a": self.agent, "b": self.tab}
                self.until(parents, lambda: {each: row[1] for each, row in self.rows().items()})
                self.t3.write("server-runtime.json", "{")
                self.reads(fail=True)
                self.assertEqual({each: row[1] for each, row in self.rows().items()}, parents)
                change()
                self.until(["b"], lambda: list(self.rows()), seconds=0.3)

    def test_a_damaged_state_file_of_t3_does_not_leave_old_rows(self):
        self.t3.write("server-runtime.json", "{")
        self.reads(fail=True)
        self.assertEqual(sorted(self.rows()), ["a", "b"], "T3 can be in the middle of a write")
        self.until(({}, ("Cannot read T3 Code", "error")), lambda: (self.rows(), self.title()))

    def test_ctrl_s_does_not_leave_an_old_row(self):
        # A row prints only after its shell switched Ctrl+S off.
        self.until(True, lambda: all(self.row(each).output for each in ("a", "b")))
        for address in (self.tab, self.row("a").facts["address"], self.row("b").facts["address"]):
            self.core.live[address].type(b"\x13")
        time.sleep(0.2)
        self.set_run("b", "failed")
        self.until("error", lambda: self.rows()["b"][2])
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.until(({}, ("T3 Code is not running", "done")), lambda: (self.rows(), self.title()))

    def test_ctrl_s_works_again_in_the_tab_after_the_end(self):
        self.core.kill(self.tab, signal.SIGINT)
        self.until(["a"], lambda: list(self.rows()))
        command = shlex.join([sys.executable, "-c", PROGRAM, "tab"])
        shell = self.core.run(["sh", "-c", f"trap : INT; {command}; sleep 60"], labels={"herdr.tab": "z"})
        stops_output = lambda: bool(shell.modes()[0] & termios.IXON)
        self.until((["a", "b"], False), lambda: (sorted(self.rows()), stops_output()))
        shell.type(b"\x03")
        self.until((["a"], True), lambda: (list(self.rows()), stops_output()))


class Ownership(SidebarTest):
    def test_the_program_only_lists_terminals_and_starts_its_own(self):
        agent = self.core.agent()
        self.until("idle", lambda: (self.core.live[agent].shown()["status"] or {}).get("state"))
        self.t3.thread("a", "running", title="Fix it")
        self.record("a", agent)
        # A terminal of the person can have the label and the name that a row would have.
        other = self.core.run(["cat"], name="fix-it", parent=agent, labels={"t3-threads": "a"}).facts["address"]
        before = {each: self.core.live[each].shown() for each in (agent, other)}
        self.start()
        self.until(["fix-it", "fix-it-2"], lambda: sorted(each["name"] for each in self.terminals() if each["name"]))
        self.program.terminate()
        self.until([agent, other, self.tab], lambda: sorted(self.core.live))
        self.assertEqual({each: self.core.live[each].shown() for each in (agent, other)}, before)
        self.assertEqual({method for method, _ in self.core.calls}, {"terminal.list", "terminal.run"})

    def test_a_row_that_became_a_shell_belongs_to_the_person(self):
        """Herdr can put a shell in the place of a row that the person kept."""
        self.t3.thread("a", "running", title="Fix it")
        self.start()
        self.started("a")
        shell = self.core.replace(self.row("a").facts["address"], ["cat"])
        self.reads(6)
        self.assertEqual([each["labels"].get("t3-threads") for each in self.terminals()], [None, "a"], "the thread has no new row")
        self.set_run("a", "failed")
        state = lambda: [each["status"] and each["status"]["state"] for each in self.terminals()]
        self.until(["idle", None, "error"], state)
        self.t3.con.execute("update orchestration_v2_projection_threads set archived_at = 'x'")
        self.t3.con.commit()
        self.until(["idle", None], state)
        self.assertIsNone(shell.program.poll())
        self.assertEqual(shell.output, b"")


class BackgroundTest(SidebarTest):
    """The program has no tab. A tab is only for the threads without an agent."""

    def setUp(self):
        super().setUp()
        self.agent = self.core.agent()
        self.t3.thread("a", "running")
        self.record("a", self.agent)
        self.t3.thread("b", "running")

    def times(self, more="", **times):
        """Give the code of the program with other times."""
        times = "".join(f"sidebar.{name} = {value}; " for name, value in times.items())
        return PROGRAM.replace("sys.exit(", f"{times}{more}sys.exit(")


class Background(BackgroundTest):
    def test_a_thread_shows_below_its_agent_without_a_tab_of_this_program(self):
        self.start_program()
        self.until({"a": ("a", self.agent, "working")}, self.rows)
        time.sleep(0.6)  # After 0.4 seconds, a missing row is an error. A thread without an agent is not one.
        self.assertEqual(len(self.terminals()), 2, "only the agent and the row")
        code, said = self.said("status")
        self.assertEqual(code, 0)
        self.assertRegex(said, r"^T3 threads\n2 active threads.\n1 of them has no agent in Herdr. To see it, .* python3 .*/sidebar.py tab\nSince ")

    def test_the_tab_adds_the_other_threads_and_takes_only_these_away(self):
        self.start_program()
        self.until(["a"], lambda: list(self.rows()))
        row = self.row("a").facts["address"]
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGKILL):
            with self.subTest(number):
                tab = self.open_tab()
                self.until({"a": ("a", self.agent, "working"), "b": ("b", tab, "working")}, self.rows)
                self.until(("T3 threads", "idle"), self.title)
                page = self.core.live[tab].page()
                self.assertEqual(page.splitlines()[:2], ["T3 threads", "2 active threads."])
                self.assertRegex(self.said("status")[1], r"^T3 threads\n2 active threads.\n1 of them has no agent in Herdr. The tab for it is open.\nSince ")
                self.reads()
                self.core.kill(tab, number)
                self.until(["a"], lambda: list(self.rows()))
                self.reads()
                self.assertEqual((self.row("a").facts["address"], self.program.poll()), (row, None), "the other row stays the same")
        self.assertNotIn("b", self.rows())

    def test_a_row_that_the_person_closed_stays_away_in_a_new_tab(self):
        self.t3.thread("c", "running")
        self.start()
        self.started("a", "b", "c")
        self.core.kill(self.row("b").facts["address"], signal.SIGINT)
        self.until(["a", "c"], lambda: sorted(self.rows()))
        self.reads()
        self.core.kill(self.tab)
        self.until(["a"], lambda: list(self.rows()))
        self.reads()
        self.open_tab()
        self.until(["a", "c"], lambda: sorted(self.rows()))
        self.reads()
        self.assertEqual(sorted(self.rows()), ["a", "c"])

    def test_the_program_starts_before_herdr_and_finds_it_again_after_a_restart(self):
        away = self.core.path + ".away"
        os.rename(self.core.path, away)
        self.start_program()
        self.until(True, lambda: "No answer from Herdr" in self.said("status")[1])
        self.assertEqual(self.rows(), {})
        os.rename(away, self.core.path)
        self.until(["a"], lambda: list(self.rows()))
        for _ in range(2):
            self.core.restart()  # The rows stay, because the holder of herdr-core has them.
            self.set_run("a", "failed")
            self.until("error", lambda: self.rows()["a"][2])
            self.set_run("a", "running")
            self.until("working", lambda: self.rows()["a"][2])
        self.assertIsNone(self.program.poll())

    def test_the_program_waits_while_an_earlier_version_has_its_tab(self):
        """The first version ran in a tab. It has the same lock, and wrote the address of its terminal in it."""
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "lock"), "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            lock.write("t9")
            lock.flush()
            self.assertEqual(self.said("run")[0], 1)
            code, said = self.said("status")
            self.assertEqual((code, "An earlier version still runs" in said, "hc kill t9" in said), (1, True, True))
            self.assertEqual(self.core.calls, [], "the program does not start a row")
        self.start_program()
        self.until(["a"], lambda: list(self.rows()))

    def test_the_program_also_finds_an_earlier_version_with_another_lock(self):
        """The first version named its folder after HC_SESSION, which can be different from the name of the socket."""
        old = self.core.run(["sh", "-c", "sleep 60", "sidebar.py"], labels={"herdr.tab": "x"}).facts["address"]
        folder = os.path.join(os.path.dirname(self.folder), "sidebar-custom")
        os.makedirs(folder)
        with open(os.path.join(folder, "lock"), "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            lock.write(old)
            lock.flush()
            self.start_program(code=self.times(ENDING=0.1))
            self.until(True, lambda: self.said("status")[1].startswith("An earlier version still runs"))
            self.assertIn(f"hc kill {old}", self.said("status")[1])
            self.assertEqual(self.rows(), {})
        self.until(["a"], lambda: list(self.rows()))

    def test_an_earlier_version_for_another_herdr_does_not_name_a_terminal_here(self):
        """Two Herdr sessions can have the same address: there for a first version, and here for an agent or for the optional tab."""
        tab, program = (self.core.run(["sh", "-c", "sleep 60", "sidebar.py", *words], labels={"herdr.tab": "x"}).facts["address"]
                        for words in (["tab"], ["run", "--data", "x"]))
        folder = os.path.join(os.path.dirname(self.folder), "sidebar-custom")
        os.makedirs(folder)
        for address in (self.agent, tab, program):
            with self.subTest(address), open(os.path.join(folder, "lock"), "w", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                lock.write(address)
                lock.flush()
                self.start_program(code=self.times(ENDING=0.1))
                self.until(["a"], lambda: list(self.rows()))
                self.program.kill()
                self.until({}, self.rows)

    def test_an_error_that_ends_the_program_is_in_the_status(self):
        self.start_program(code=PROGRAM.replace("sys.exit(", "sidebar.preview = None; sys.exit("))
        self.assertEqual(self.program.wait(5), 1)
        self.assertRegex(self.said("status")[1], r"The last problem, .*: The program had an error and ended\. TypeError: ")

    def test_the_status_keeps_the_last_problem_also_after_a_new_start(self):
        state = os.path.join(self.t3.state, "server-runtime.json")
        self.start_program()
        self.until(["a"], lambda: list(self.rows()))
        self.assertNotIn("last problem", self.said("status")[1])
        os.rename(state, state + ".away")
        self.until(True, lambda: self.said("status")[1].startswith("T3 Code is not running\n"))
        os.rename(state + ".away", state)
        self.until(True, lambda: self.said("status")[1].startswith("T3 threads\n"))
        self.program.kill()
        self.program.wait(5)
        code, said = self.said("status")
        self.assertEqual((code, said.splitlines()[0]), (1, "The program does not run"))
        self.start_program()
        self.until(True, lambda: self.said("status")[1].startswith("T3 threads\n"))
        self.assertRegex(self.said("status")[1], r"\n\nThe last problem, [-0-9]+ [:0-9]+: T3 Code is not running\. ")

    def test_the_rows_of_a_tab_go_away_with_it_also_while_t3_cannot_be_read(self):
        self.start_program(code=self.times(OLD=30))
        command = shlex.join([sys.executable, "-c", PROGRAM, "tab"])
        tab = self.core.run(["sh", "-c", f"trap : INT; {command}; sleep 60"], labels={"herdr.tab": "z"})
        self.started("a", "b")
        self.t3.write("server-runtime.json", "{")
        self.reads(fail=True)
        self.assertEqual(sorted(self.rows()), ["a", "b"])
        tab.type(b"\x03")  # The terminal stays, and has a shell.
        self.until(["a"], lambda: list(self.rows()))

    def test_the_status_makes_no_folder(self):
        self.assertEqual(self.said("status")[0], 1)
        self.assertFalse(os.path.exists(self.folder))

    def test_no_key_stops_the_program_in_a_terminal(self):
        """Without systemd, a person runs the program in a tab. The shell there has job control."""
        shell = self.core.run(["sh", "-mc", f"{shlex.join([sys.executable, '-c', PROGRAM, 'run'])}; sleep 60"], labels={"herdr.tab": "x"})
        self.started("a")
        for number, key in enumerate((b"\x13", b"\x1a")):  # Ctrl+S and Ctrl+Z.
            with self.subTest(key):
                shell.type(key)
                time.sleep(0.2)
                self.t3.thread(f"new{number}", "running")
                time.sleep(0.3)  # The program prints a new status. The next change must also arrive.
                self.set_run("a", ("failed", "running")[number])
                self.until(("error", "working")[number], lambda: self.rows()["a"][2])
        shell.type(b"\x03")
        self.until({}, self.rows)

    def test_a_second_program_for_the_same_herdr_does_not_start_with_another_environment(self):
        self.start_program()
        self.until(["a"], lambda: list(self.rows()))
        for session in ("", "other"):
            code, said = self.said("run", HC_SESSION=session)
            self.assertEqual((code, "The program already runs" in said), (1, True))

    def test_a_tab_that_herdr_does_not_list_gets_no_rows(self):
        self.start()
        self.until(["a", "b"], lambda: sorted(self.rows()))
        del self.core.live[self.tab].facts["labels"]["herdr.tab"]  # The terminal still runs, but it has no tab.
        self.until(["a"], lambda: list(self.rows()))
        self.until(True, lambda: "run this in a new tab" in self.said("status")[1])


class Limits(BackgroundTest):
    """How long an old state can show. The times are far apart, because the computer can be busy."""

    def test_old_rows_go_away_at_the_limit_and_not_at_the_next_read(self):
        """The reads are at 1.0 and 2.0 seconds, and the limit is at 1.5 seconds."""
        slow = self.times(POLL=1, OLD=1.5, ANSWER=0.9)
        def no_t3(): self.t3.write("server-runtime.json", "{")
        def no_answer(): self.core.silent = ("terminal.list",)
        for name, change in (("T3 Code", no_t3), ("herdr-core", no_answer)):
            with self.subTest(name):
                self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid()}))
                self.start_program(code=slow)
                self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
                last = lambda: self.core.answered
                begin = last()
                self.until(True, lambda: last() > begin + 0.5)  # The second good read.
                time.sleep(0.1)
                good = last()
                change()
                self.until({}, self.rows)
                self.assertGreater(time.monotonic() - good, 1.2)
                self.assertLess(time.monotonic() - good, 1.9)
                self.core.silent = ()
                self.program.kill()
                self.program.wait(5)

    def test_a_read_that_waits_does_not_keep_old_rows(self):
        """The limit is at 1.6 seconds or a moment earlier. The slow read would end after 4 seconds.

        It starts before the limit. With 1 second between two reads, it starts at the limit.
        """
        mark = os.path.join(self.home, "slow")
        slow = ("import os, time; read = sidebar.threads.read; "
                f"sidebar.threads.read = lambda *given, **more: (os.path.exists({mark!r}) and time.sleep(4)) or read(*given, **more); ")
        def damage_t3(): self.t3.write("server-runtime.json", "{")
        def silence_core(): self.core.silent = ("terminal.list",)
        def silence_t3(): open(mark, "w").close()
        def slow_core(): self.core.crumbs = True
        for name, second, poll in (("herdr-core", silence_core, 0.5), ("T3 Code", silence_t3, 0.5), ("herdr-core", silence_core, 1),
                                   ("herdr-core, in small parts", slow_core, 0.5)):
            with self.subTest(name, poll=poll):
                self.start_program(code=self.times(slow, POLL=poll, OLD=1.6, ANSWER=4))
                self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
                self.reads(2)
                begin = time.monotonic()
                damage_t3()
                self.reads(1)  # This read fails at once.
                time.sleep(0.1)
                second()
                self.until({}, self.rows)
                self.assertGreater(time.monotonic() - begin, 1.5 - poll)
                self.assertLess(time.monotonic() - begin, 2.5)
                self.program.kill()
                self.program.wait(5)
                self.core.silent, self.core.crumbs = (), False
                if os.path.exists(mark):
                    os.unlink(mark)
                self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid()}))

    def test_a_missing_row_gives_an_old_row_no_more_time(self):
        """The limit for the missing row is over long before. The reads are at each full second, and the limit for old rows is at 1.6 seconds."""
        self.start_program(code=self.times(POLL=1, OLD=1.6, ANSWER=4))
        self.started("a")
        self.core.refused = "spawn_failed"
        self.t3.thread("c", "running")
        self.record("c", self.agent)
        self.until(True, lambda: self.said("status")[1].startswith("A thread has no row"))
        self.reads(1)
        begin = time.monotonic()
        self.t3.write("server-runtime.json", "{")
        self.reads(1)
        time.sleep(0.1)
        self.core.silent = ("terminal.list",)
        self.until({}, self.rows)
        self.assertLess(time.monotonic() - begin, 2.5)

    def test_a_row_does_not_stay_below_another_agent_while_t3_gives_no_answer(self):
        mark = os.path.join(self.home, "slow")
        slow = ("import os, time; read = sidebar.threads.read; "
                f"sidebar.threads.read = lambda *given, **more: (os.path.exists({mark!r}) and time.sleep(6)) or read(*given, **more); ")
        for name, delay in (("before the read", 0), ("during the read", 1.5)):
            with self.subTest(name):
                self.start_program(code=self.times(slow, OLD=30))
                self.started("a")
                open(mark, "w").close()
                time.sleep(delay)
                self.assertEqual(list(self.rows()), ["a"])
                self.core.live[self.agent].output += b"\x1b]7501;state=idle:app=codex\x1b\\"
                self.until({}, self.rows, seconds=2.5)
                self.program.kill()
                os.unlink(mark)
                self.core.live[self.agent].output += b"\x1b]7501;state=idle:app=claude\x1b\\"

    def test_new_rows_without_an_answer_do_not_keep_an_old_row(self):
        self.start_program(code=self.times(POLL=0.2, OLD=30, ANSWER=0.4))
        self.started("a")
        self.core.silent = ("terminal.run",)
        for number in range(8):  # Together, these wait for 3.2 seconds.
            self.t3.thread(f"new{number}", "running")
            self.record(f"new{number}", self.agent)
        self.until(True, lambda: "terminal.run" in self.core.ignored)
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.until({}, self.rows, seconds=2.2)

    def test_new_rows_that_never_get_an_answer_are_a_problem(self):
        self.core.silent = ("terminal.run",)
        self.start_program(code=self.times(ANSWER=0.1))
        self.until(True, lambda: self.said("status")[1].startswith("No answer from Herdr\n"))

    def test_a_missing_row_is_a_problem_at_the_limit_and_not_at_the_next_read(self):
        """The reads are at 0, 1.6 and 3.2 seconds, and the limit is at 2 seconds."""
        self.core.refused = "spawn_failed"
        self.start_program(code=self.times(POLL=1.6, OLD=2))
        now = lambda: sidebar.saved_status(self.folder).get("now", {})
        self.until("T3 threads", lambda: now().get("title"))
        begin = now()["since"]
        self.until("A thread has no row", lambda: now().get("title"))
        self.assertIn("1 of them has no agent in Herdr.", self.said("status")[1])
        self.assertGreater(now()["since"] - begin, 1.7)
        self.assertLess(now()["since"] - begin, 2.8)


class Service(SidebarTest):
    """The commands with systemd. test_install.py has the ones with launchd."""

    def setUp(self):
        super().setUp()
        self.run_as_on("linux")
        self.agent = self.core.agent()
        self.t3.thread("a", "running")
        self.record("a", self.agent)
        self.unit = os.path.join(self.home, "config/systemd/user/herdr-t3-threads.service")
        self.calls, self.units = os.path.join(self.home, "calls"), os.path.join(self.home, "bin")
        os.mkdir(self.units)
        # In place of systemd. The tests never touch the services of the person.
        with open(os.path.join(self.units, "systemctl"), "w", encoding="utf-8") as file:
            file.write(f"""#!/bin/sh
echo "$*" >> {shlex.quote(self.calls)}
[ ! -e {shlex.quote(self.calls)}.fail ] || {{ echo "no bus" >&2; exit 1; }}
""")
        os.chmod(file.name, 0o755)

    def tool(self, *words, **more):
        env = {"PATH": f"{self.units}:{os.environ['PATH']}", "XDG_CONFIG_HOME": os.path.join(self.home, "config"), **more}
        return self.said(*words, code=PROGRAM.replace("sys.exit(", "sidebar.WAIT = 0.1; sys.exit("), **env)

    def service(self):
        """Start the program as systemd does: only from the unit file, and without the environment of the person.

        systemd replaces `%h` and `$HOME` with other texts. Here they are gone. Give the command and the environment.
        """
        with open(self.unit, encoding="utf-8") as file:
            lines = [line.rstrip("\n").partition("=") for line in file]
        plain = lambda text, mark: re.sub(f"{re.escape(mark)}(.?)", lambda found: mark if found[1] == mark else "", text)
        words = lambda text: [plain(word, "%") for word in shlex.split(text)]
        command = [plain(word, "$") for word in words(next(value for name, _, value in lines if name == "ExecStart"))]
        self.assertNotRegex(command[0], r"""['"\\]""", "systemd refuses such a path of a program")
        env = dict(words(value)[0].split("=", 1) for name, _, value in lines if name == "Environment")
        self.program = self.end_later(subprocess.Popen(
            command, env={"PATH": os.environ["PATH"], "HOME": self.home, **env}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True))
        return command, env

    def test_setup_makes_a_service_that_needs_nothing_from_the_person(self):
        data = os.path.join(self.home, "my  $t3 100% \"x\" 'y' \\z")
        os.symlink(os.path.dirname(self.t3.state), data)
        folders = {each: os.path.join(self.home, each) for each in ("CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "XDG_STATE_HOME")}
        for given, more, last in ((["--data", data], {}, []), (["--no-detect"], {"T3CODE_HOME": data}, ["--no-detect"])):
            with self.subTest(given):
                url = "https://t3.example.com/a%20b$c"
                code, said = self.tool("setup", *given, "--url", url, HERMES_HOME="/a  $b 100% c", **folders, **more)
                self.assertIn(f"Wrote {self.unit}\n", said)
                with open(self.calls, encoding="utf-8") as file:
                    self.assertEqual(file.read().splitlines(), [
                        "--user list-units herdr-t3-threads.service", "--user daemon-reload", "--user enable herdr-t3-threads.service", "--user restart herdr-t3-threads.service"])
                os.unlink(self.calls)
                self.assertEqual(code, 1, "the false systemd started nothing, and the command says so")
                self.assertIn("The program does not run", said)
                command, env = self.service()
                self.assertEqual(command[4:], [sys.executable, os.path.join(MOD, "sidebar.py"), "run", "--data", data, "--url", url, *last])
                self.assertEqual(env, {"HC_SESSION": "test", "HC_TERMINAL_SOCKET": self.core.path, "HERMES_HOME": "/a  $b 100% c", **folders})
                self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
                self.assertIn(b"\x1b]8;;https://t3.example.com/a%20b$c/env-1/a\x1b\\", self.row("a").output)
                self.program.kill()
                self.until({}, self.rows)

    @unittest.skipIf(sys.platform == "darwin", "Python on macOS starts a second program, and its name shows")
    def test_the_service_runs_a_python_with_each_path(self):
        python = os.path.join(self.home, "my  $py 100% \"x\" 'y' \\z")
        os.symlink(sys.executable, python)
        code = PROGRAM.replace("sys.exit(", f"sys.executable = {python!r}; sidebar.WAIT = 0.1; sys.exit(")
        self.said("setup", code=code, PATH=f"{self.units}:{os.environ['PATH']}", XDG_CONFIG_HOME=os.path.join(self.home, "config"))
        self.service()
        self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
        shown = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(self.program.pid)], capture_output=True, text=True).stdout
        self.assertTrue(shown.startswith(python + " "), "systemd must send its signals to the program itself and not to a shell")

    def test_the_status_is_the_one_of_the_service_in_each_shell(self):
        """A shell outside Herdr does not have the variables that `setup` had."""
        self.tool("setup")
        self.service()
        self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
        for env in ({"HC_SESSION": "", "HC_TERMINAL_SOCKET": ""}, {"HC_SESSION": "other", "HC_TERMINAL_SOCKET": "/run/other.sock"}):
            code, said = self.tool("status", **env)
            self.assertEqual((code, said.splitlines()[0]), (0, "T3 threads"))

    def test_the_status_of_a_service_without_variables_does_not_use_those_of_the_shell(self):
        """This happens if the person ran `setup` over SSH, and `status` in a tab of another Herdr session."""
        self.tool("setup", HC_SESSION="", HC_TERMINAL_SOCKET="")
        folder = os.path.join(os.path.dirname(self.folder), "sidebar-default")
        os.makedirs(folder)
        with open(os.path.join(folder, "status.json"), "w", encoding="utf-8") as file:
            json.dump({"now": {"state": "idle", "title": "T3 threads", "text": "", "since": 0}}, file)
        with open(os.path.join(folder, "lock"), "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            code, said = self.tool("status")
        self.assertEqual((code, said.splitlines()[0]), (0, "T3 threads"))

    def test_a_second_setup_waits_for_the_status_of_the_new_program(self):
        os.makedirs(self.folder)
        def save(title, since):
            with open(os.path.join(self.folder, "status.json"), "w", encoding="utf-8") as file:
                json.dump({"now": {"state": "idle", "title": title, "text": "", "since": since}}, file)
        save("Old status", time.time() - 60)
        with open(os.path.join(self.folder, "lock"), "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            lock.write("process 1")
            lock.flush()
            setup = self.command("setup", PATH=f"{self.units}:{os.environ['PATH']}", XDG_CONFIG_HOME=os.path.join(self.home, "config"))
            self.until(True, lambda: os.path.exists(self.calls))
            time.sleep(0.4)
            save("New status", time.time())
            said = setup.communicate(timeout=10)[0]
        self.assertEqual(("Old status" in said, "New status" in said), (False, True))

    def test_a_second_setup_replaces_the_first(self):
        self.tool("setup", "--url", "https://old.example.com")
        self.tool("setup", "--url", "https://new.example.com")
        with open(self.unit, encoding="utf-8") as file:
            text = file.read()
        self.assertEqual((text.count("ExecStart="), "old.example" in text, "new.example" in text), (1, False, True))
        self.assertEqual(os.listdir(os.path.dirname(self.unit)), ["herdr-t3-threads.service"])

    def test_the_service_starts_again_after_each_end_and_after_a_login(self):
        self.tool("setup")
        unit = configparser.ConfigParser(strict=False, interpolation=None)  # One name can be there more than one time.
        unit.read(self.unit, encoding="utf-8")
        self.assertEqual((unit["Service"]["Restart"], unit["Install"]["WantedBy"]), ("always", "default.target"))

    def test_remove_stops_the_service_and_removes_its_file(self):
        self.tool("setup")
        os.unlink(self.calls)
        self.assertEqual(self.tool("remove")[0], 0)
        with open(self.calls, encoding="utf-8") as file:
            self.assertEqual(file.read().splitlines(), ["--user disable --now herdr-t3-threads.service", "--user daemon-reload"])
        self.assertFalse(os.path.exists(self.unit))
        self.assertEqual(self.tool("remove")[0], 1)

    def test_an_error_of_systemd_is_a_message(self):
        with open(self.calls + ".fail", "w", encoding="utf-8"):
            pass
        code, said = self.tool("setup")
        self.assertEqual((code, "` failed: no bus" in said, "Traceback" in said), (1, True, False))
        self.assertFalse(os.path.exists(self.unit), "`remove` could not remove it, because systemd does not answer")

    def test_a_file_that_systemd_does_not_find_goes_away_again(self):
        """This happens if only the shell has XDG_CONFIG_HOME."""
        with open(os.path.join(self.units, "systemctl"), "w", encoding="utf-8") as file:
            file.write('#!/bin/sh\n[ "$2" != enable ] || { echo "no such unit" >&2; exit 1; }\n')
        code, said = self.tool("setup")
        self.assertEqual((code, "failed: no such unit" in said, os.path.exists(self.unit)), (1, True, False))

    def test_a_second_setup_that_fails_keeps_the_first(self):
        self.tool("setup", "--url", "https://old.example.com")
        for word in ("daemon-reload", "enable"):
            with self.subTest(word):
                with open(os.path.join(self.units, "systemctl"), "w", encoding="utf-8") as file:
                    file.write(f'#!/bin/sh\n[ "$2" != {word} ] || exit 1\n')
                self.assertEqual(self.tool("setup", "--url", "https://new.example.com")[0], 1)
                with open(self.unit, encoding="utf-8") as file:
                    self.assertIn("https://old.example.com", file.read())
        os.unlink(self.unit)
        self.assertEqual(self.tool("setup")[0], 1)
        self.assertFalse(os.path.exists(self.unit))

    def test_a_computer_without_systemd_gets_no_file(self):
        code, said = self.tool("setup", PATH=os.path.join(self.home, "empty"))
        self.assertEqual((code, "Use `run` in place of `setup`" in said, os.path.exists(self.unit)), (1, True, False))


class Start(SidebarTest):
    def test_the_program_finds_the_socket_where_herdr_makes_it(self):
        find = "sys.platform = 'linux'; import service; print(service.socket_of_core())"
        code = PROGRAM.split("import sidebar")[0] + find
        for env, path in (({"HC_TERMINAL_SOCKET": "/a/b.sock"}, "/a/b.sock"), ({"XDG_RUNTIME_DIR": "/run/x"}, "/run/x/herdr-core/default.sock"),
                          ({"XDG_RUNTIME_DIR": "/run/x", "HC_SESSION": "two"}, "/run/x/herdr-core/two.sock"),
                          ({}, f"/run/user/{os.getuid()}/herdr-core/default.sock")):
            result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), path)

    def test_a_command_in_a_message_runs_in_each_shell(self):
        self.addCleanup(setattr, sidebar, "__file__", sidebar.__file__)
        home = os.path.expanduser("~")
        for path, command in ((f"{home}/my  files/sidebar.py", "python3 ~/'my  files/sidebar.py' tab"), ("/opt/sidebar.py", "python3 /opt/sidebar.py tab")):
            sidebar.__file__ = path
            self.assertEqual(sidebar.command_of("tab"), command)

    def test_the_tab_needs_a_tab_of_herdr(self):
        code, said = self.said("tab")
        self.assertEqual((code, "in a tab of Herdr" in said), (1, True))
        hidden = self.core.run([sys.executable, "-c", PROGRAM, "tab"])
        self.assertEqual(hidden.program.wait(5), 1)
        self.until(True, lambda: b"not in a tab of Herdr" in hidden.output)
        # Without an answer, the program cannot know if it is in a tab. If it takes the lock, a real tab cannot start.
        self.core.silent = ("terminal.list",)
        hidden = self.core.run([sys.executable, "-c", PROGRAM.replace("sys.exit(", "sidebar.ANSWER = 0.2; sys.exit("), "tab"])
        self.assertEqual(hidden.program.wait(5), 1)
        self.until(True, lambda: b"no answer from herdr-core" in hidden.output)

    def test_an_address_that_is_not_a_web_address_is_an_error(self):
        for address in ("t3.example.com", "https://t3.example.com/?a=1", "https://t3.example.com/#a", "https://a\x1b]0;x"):
            result = subprocess.run([sys.executable, os.path.join(MOD, "sidebar.py"), "run", "--url", address], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, address)


if __name__ == "__main__":
    unittest.main()
