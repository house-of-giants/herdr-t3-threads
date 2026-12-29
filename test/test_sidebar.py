import fcntl
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone

from fake_core import Core
from test_reader import MOD, ReaderTest

sys.path.insert(0, MOD)
import sidebar  # noqa: E402
from record import write  # noqa: E402

NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
# The real program, with short times.
PROGRAM = f"import sys; sys.path.insert(0, {MOD!r}); import sidebar; sidebar.POLL, sidebar.OLD = 0.05, 0.4; sidebar.main()"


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
        self.core = Core(self.home)
        self.addCleanup(self.core.close)

    def record(self, thread_id, terminal):
        folder = os.path.join(self.home, ".local/state/herdr-t3-threads")
        created = next(each["created_ms"] for each in self.terminals() if each["address"] == terminal)
        write(folder, thread_id, {"terminal": terminal, "created": created})

    def start(self, *options, labels=None):
        self.tab = self.core.run([sys.executable, "-c", PROGRAM, *options], labels=labels or {"herdr.tab": "x"}).facts["address"]
        return self.tab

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

    def reads(self, count=3):
        """Wait until the program asked for the terminals some more times."""
        lists = lambda: sum(method == "terminal.list" for method, _ in self.core.calls)
        wanted = lists() + count
        self.until(True, lambda: lists() >= wanted)

    def started(self, *thread_ids):
        """Wait until the program knows that the rows run. No person can close a row before that."""
        self.until(dict.fromkeys(thread_ids, True), lambda: {each: bool(row[2]) for each, row in self.rows().items()})
        self.reads()

    def set_run(self, thread_id, status, minute=30):
        from t3_data import at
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
        self.until({"a": ("fix-the-cart", first, "working"), "b": ("fix-the-cart-2", first, "blocked"),
                    "c": ("fix-the-cart-3", second, "error"), "d": ("fix-the-cart-4", tab, "idle")}, self.rows)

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
        self.assertRegex("\n".join(lines[2:5]), r"^Status   Failed\nFor      \d+ days\nProject  Storefront$")
        self.assertIn(b"\x1b]8;;https://t3.example.com/env-1/a%3A1\x1b\\", self.row("a:1").output)
        self.assertNotIn(b"owned", self.row("a:1").output)

    def test_the_preview_has_the_full_title_also_when_it_is_long(self):
        title = "🎉 Long title " * 300
        self.t3.thread("a", "running", title=title)
        self.start()
        self.until(True, lambda: "a" in self.rows() and "Open in" in self.row("a").page())
        self.assertEqual(self.row("a").page().splitlines()[0], title.strip())

    def test_a_long_text_arrives_completely_through_a_small_pipe(self):
        own = sidebar.Sidebar(None, "t1", self.home)
        self.addCleanup(own.focus.close)
        row = own.rows["a"] = sidebar.Row(sidebar.Pipe(self.home, 1))
        self.addCleanup(row.pipe.close)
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
        own = sidebar.Sidebar(None, "t1", self.home)
        self.addCleanup(own.focus.close)
        row = own.rows["a"] = sidebar.Row(sidebar.Pipe(self.home, 1))
        self.addCleanup(row.pipe.close)
        row.show("working", "x" * 200000)  # Nobody reads.
        used = time.process_time()
        own.wait(0.5)
        self.assertLess(time.process_time() - used, 0.1)

    def test_keys_that_the_person_holds_in_a_preview_do_not_stop_the_updates(self):
        own = sidebar.Sidebar(None, "t1", self.home)
        self.addCleanup(own.focus.close)
        with open("/dev/zero", "rb") as keys:  # There is always one more key to read.
            os.dup2(keys.fileno(), own.focus.end)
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
        own = sidebar.Sidebar(None, "t1", self.home)
        self.addCleanup(own.focus.close)
        row = own.rows["a"] = sidebar.Row(sidebar.Pipe(self.home, 1))
        self.addCleanup(row.pipe.close)
        row.show("working", "text")
        os.read(row.pipe.end, 4096)
        for before in range(4092, 4098):  # One read takes 4096 bytes. The report comes before, on and after its end.
            with self.subTest(before):
                os.write(own.focus.end, b"x" * before + b"\x1b[I")
                own.wait(0.05)
                os.write(own.focus.end, b"x")
                own.wait(0.05)
                self.assertEqual(os.read(row.pipe.end, 4096), b"text")

    def test_ctrl_z_does_not_stop_the_updates(self):
        self.t3.thread("a", "running")
        # A shell with job control, as in a tab of Herdr. Without it, the system ignores Ctrl+Z for each program.
        command = shlex.join([sys.executable, "-c", PROGRAM])
        tab = self.core.run(["sh", "-mc", f"{command}; true"], labels={"herdr.tab": "x"})
        self.until("working", lambda: self.rows().get("a", (None,) * 3)[2])
        tab.type(b"\x1a")
        time.sleep(0.2)
        self.set_run("a", "failed")
        self.until("error", lambda: self.rows()["a"][2])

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
                self.until({"a": ("a", tab, "working")}, self.rows)
                self.until(("T3 threads", "idle"), self.title)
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
        own = sidebar.Sidebar(sidebar.Core(self.core.path), tab, self.home)
        self.addCleanup(own.focus.close)
        self.addCleanup(own.clear)
        below, other = thread("Fix it", id="a", agent=agent), thread("Look at it", id="b")
        terminals = own.core.terminals
        own.update([below, other], terminals(), title)
        self.assertEqual({each: row[1] for each, row in self.rows().items()}, {"a": agent, "b": tab})
        # herdr-core removes an agent from the list a moment before the rows below it.
        own.core.terminals = lambda: {each: facts for each, facts in terminals().items() if each != agent}
        own.update([below], terminals(), title)
        own.update([{**below, "agent": None}], own.core.terminals(), title)
        self.assertEqual({each: row[1] for each, row in self.rows().items()}, {"a": tab})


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
                first, second = [self.row(each).program for each in ("a", "b")]
                os.kill(self.core.live[self.tab].program.pid, number)
                self.until({}, self.rows)
                self.assertEqual(first.wait(5), 0, "the row of an agent that runs ends by itself")
                second.wait(5)
                self.assertIn(self.agent, self.core.live)
                self.start()  # The lock is free, and the names too.
                self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working")}, self.rows)
                names = os.listdir(os.path.join(self.home, ".local/state/herdr-t3-threads/sidebar-test"))
                self.assertEqual(sorted(name.partition("-")[0] for name in names), ["lock", "pipes"], "old pipes stay")

    def test_a_row_ends_if_the_program_ended_before_the_row_opened_its_pipe(self):
        folder = os.path.join(self.home, "pipes")
        os.mkdir(folder)
        pipes = [sidebar.Pipe(folder, 0), sidebar.Pipe(folder, 1)]
        for pipe in pipes:
            os.close(pipe.end)
        late = self.core.run(["sh", "-c", sidebar.ROW, "T3 thread", pipes[1].path, pipes[0].path])
        self.assertEqual(late.program.wait(5), 0)

    def test_a_second_program_does_not_start(self):
        second = self.core.run([sys.executable, "-c", PROGRAM], labels={"herdr.tab": "y"})
        self.assertEqual(second.program.wait(5), 1)
        self.until(True, lambda: f"terminal {self.tab}." in second.output.decode())
        self.reads()
        self.assertEqual(sorted(self.rows()), ["a", "b"])

    def test_without_t3_code_there_are_no_rows_and_the_tab_says_why(self):
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.until(({}, ("T3 Code is not running", "done")), lambda: (self.rows(), self.title()))
        self.assertRegex(self.core.live[self.tab].output, rb"state=working:app=t3\x1b\\\x1b\]7501;state=done")
        self.t3.write("server-runtime.json", json.dumps({"pid": os.getpid()}))
        self.until((["a", "b"], ("T3 threads", "idle")), lambda: (sorted(self.rows()), self.title()))

    def test_after_a_schema_change_there_are_no_rows_and_the_tab_says_why(self):
        self.t3.con.executescript("alter table orchestration_v2_projection_threads rename column title to name")
        self.until(({}, ("T3 Code version not supported", "error")), lambda: (self.rows(), self.title()))

    def test_one_failed_read_changes_nothing_but_old_rows_go_away(self):
        path = os.path.join(self.t3.state, "environment-id")
        os.rename(path, path + ".away")
        self.reads()
        self.assertEqual(sorted(self.rows()), ["a", "b"])
        self.until(({}, ("Cannot read T3 Code", "error")), lambda: (self.rows(), self.title()))
        self.assertIn("environment-id", self.core.live[self.tab].page())
        os.rename(path + ".away", path)
        self.until((["a", "b"], ("T3 threads", "idle")), lambda: (sorted(self.rows()), self.title()))


    def test_a_removed_folder_ends_the_program_because_a_second_one_can_start(self):
        old = self.core.live[self.tab]
        shutil.rmtree(os.path.join(self.home, ".local/state/herdr-t3-threads"))
        self.assertEqual(old.program.wait(5), 1)
        self.until({}, self.rows)
        self.assertIn(b"Start it again", old.output)
        self.assertNotIn(b"Traceback", old.output)

    def test_a_second_program_after_a_removed_folder_waits_and_keeps_its_own_pipes(self):
        old, folder = self.core.live[self.tab].program, os.path.join(self.home, ".local/state/herdr-t3-threads")
        os.kill(old.pid, signal.SIGSTOP)  # The old program notices the loss only after the start of the new one.
        shutil.rmtree(folder)
        self.start()
        self.record("a", self.agent)
        self.until(1, lambda: sum(names != [] for path, _, names in os.walk(folder) if "pipes-" in path))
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
        old, tab = self.core.live[self.tab], self.tab
        os.kill(old.program.pid, signal.SIGKILL)
        old.program.wait(5)
        lists = []

        def first_fails(method):
            lists.append(method)
            return len(lists) in (3, 4)  # The first list is the check of the tab.

        self.core.broken = first_fails
        fast = PROGRAM.replace("sidebar.main()", "sidebar.ENDING = 0.1; sidebar.main()")
        self.tab = self.core.run([sys.executable, "-c", fast], labels={"herdr.tab": "x"}).facts["address"]
        self.until(("Waiting for old rows", "idle"), self.title)
        self.assertEqual(sorted(self.rows()), ["a", "b"], "the old rows")
        self.t3.thread("c", "running")  # It has no old row, but it waits also.
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            rows = self.rows()  # This fails if a thread has two rows.
            self.assertFalse("c" in rows and tab in [row[1] for row in rows.values()], "a new row came before the end of the old rows")
        self.assertNotIn(tab, self.core.live)
        self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working"), "c": ("c", self.tab, "working")}, self.rows)
        self.assertEqual(self.title(), ("T3 threads", "idle"))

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
        old = self.core.live[self.tab].program
        os.kill(old.pid, signal.SIGKILL)
        old.wait(5)
        self.start()
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            self.rows()
        self.until({"a": ("a", self.agent, "working"), "b": ("b", self.tab, "working")}, self.rows)

    def test_after_the_end_the_tab_does_not_look_like_a_list_that_runs(self):
        self.core.kill(self.tab, signal.SIGINT)
        self.until({}, self.rows)
        command = shlex.join([sys.executable, "-c", PROGRAM])
        self.tab = self.core.run(["sh", "-c", f"trap : INT; {command}; sleep 60"], labels={"herdr.tab": "z"}).facts["address"]
        self.t3.write("server-runtime.json", "{}")  # The tab shows an error.
        self.until("error", lambda: self.title()[1])
        self.core.live[self.tab].type(b"\x03")
        self.until((("", "idle"), ""), lambda: (self.title(), self.core.live[self.tab].page()))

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
                self.reads()
                self.assertEqual({each: row[1] for each, row in self.rows().items()}, parents)
                change()
                self.until(["b"], lambda: list(self.rows()), seconds=0.3)

    def test_a_damaged_state_file_of_t3_does_not_leave_old_rows(self):
        self.t3.write("server-runtime.json", "{")
        self.reads()
        self.assertEqual(sorted(self.rows()), ["a", "b"], "T3 can be in the middle of a write")
        self.until(({}, ("Cannot read T3 Code", "error")), lambda: (self.rows(), self.title()))

    def test_ctrl_s_does_not_leave_an_old_row(self):
        for address in (self.tab, self.row("a").facts["address"], self.row("b").facts["address"]):
            self.core.live[address].type(b"\x13")
        time.sleep(0.2)
        self.set_run("b", "failed")
        self.until("error", lambda: self.rows()["b"][2])
        os.unlink(os.path.join(self.t3.state, "server-runtime.json"))
        self.until(({}, ("T3 Code is not running", "done")), lambda: (self.rows(), self.title()))

    def test_ctrl_s_works_again_in_the_tab_after_the_end(self):
        self.core.kill(self.tab, signal.SIGINT)
        self.until({}, self.rows)
        command = shlex.join([sys.executable, "-c", PROGRAM])
        shell = self.core.run(["sh", "-c", f"trap : INT; {command}; sleep 60"], labels={"herdr.tab": "z"})
        stops_output = lambda: bool(shell.modes()[0] & termios.IXON)
        self.until((["a", "b"], False), lambda: (sorted(self.rows()), stops_output()))
        shell.type(b"\x03")
        self.until(({}, True), lambda: (self.rows(), stops_output()))


class Ownership(SidebarTest):
    def test_the_program_only_lists_terminals_and_starts_its_own(self):
        agent = self.core.agent()
        self.t3.thread("a", "running", title="Fix it")
        self.record("a", agent)
        # A terminal of the person can have the label and the name that a row would have.
        other = self.core.run(["cat"], name="fix-it", parent=agent, labels={"t3-threads": "a"}).facts["address"]
        before = {each: self.core.live[each].shown() for each in (agent, other)}
        self.start()
        self.until(["fix-it", "fix-it-2"], lambda: sorted(each["name"] for each in self.terminals() if each["name"]))
        os.kill(self.core.live[self.tab].program.pid, signal.SIGTERM)
        self.until([agent, other], lambda: sorted(self.core.live))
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


class Start(SidebarTest):
    def test_the_tab_has_a_command_that_a_shell_can_run_again(self):
        path = os.path.join(self.home, "my files", "sidebar.py")
        command = sidebar.command_of(path, None, "https://t3.example.com/a&b", self.home)
        self.assertEqual(command, "python3 ~/'my files/sidebar.py' --url 'https://t3.example.com/a&b'")
        self.assertEqual(sidebar.command_of("/opt/sidebar.py", None, None, self.home), "python3 /opt/sidebar.py")

    def test_the_command_in_the_tab_finds_the_same_data_from_another_shell(self):
        data = os.path.dirname(self.t3.state)
        os.symlink(data, os.path.join(self.home, "my  t3"))
        shell = "import os; os.chdir(os.environ['HOME']); "
        for given, options in (("", ["--data", "my  t3"]), ("os.environ['T3CODE_HOME'] = 'my  t3'; ", [])):
            with self.subTest(options):
                tab = self.core.run([sys.executable, "-c", shell + given + PROGRAM, *options], labels={"herdr.tab": "x"})
                self.until(True, lambda: b"start it again" in tab.output)
                command = tab.page().splitlines()[-1]
                self.assertIn(" --data ~/'my  t3'", command)
                self.core.kill(tab.facts["address"])
                self.until(False, lambda: tab.facts["address"] in self.core.live)

    def test_the_command_needs_a_tab_of_herdr(self):
        result = subprocess.run([sys.executable, os.path.join(MOD, "sidebar.py")], capture_output=True, text=True,
                                env={"PATH": os.environ["PATH"], "HOME": self.home})
        self.assertEqual((result.returncode, "in a tab of Herdr" in result.stderr), (1, True))
        hidden = self.core.run([sys.executable, "-c", PROGRAM])
        self.assertEqual(hidden.program.wait(5), 1)
        self.until(True, lambda: b"Open a new tab" in hidden.output)

    def test_an_address_that_is_not_a_web_address_is_an_error(self):
        for address in ("t3.example.com", "https://t3.example.com/?a=1", "https://t3.example.com/#a", "https://a\x1b]0;x"):
            result = subprocess.run([sys.executable, os.path.join(MOD, "sidebar.py"), "--url", address], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, address)


if __name__ == "__main__":
    unittest.main()
