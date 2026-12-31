import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from t3_data import T3, at

MOD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "t3-threads")
sys.path.insert(0, MOD)
import reader  # noqa: E402

LONG_AGO, FAR_AHEAD = "2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z"


class RecordTest(unittest.TestCase):
    def test_a_record_that_is_not_json_or_that_is_too_deep_is_no_record(self):
        with tempfile.TemporaryDirectory() as folder:
            for text, wanted in (('{"terminal": "t1"}', "t1"), ("[" * 200_000, None), ("{", None), ("[]", None)):
                with open(os.path.join(folder, "one.json"), "w") as file:
                    file.write(text)
                record = reader.record_of(folder, "one")
                self.assertEqual(record and record["terminal"], wanted, text[:20])


class ReaderTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = os.path.realpath(folder.name)  # On macOS, the path of a temporary folder has a link.
        self.t3 = T3(os.path.join(self.home, ".t3"))
        self.addCleanup(self.t3.con.close)

    def run_reader(self, **options):
        """Run the program that gives the threads."""
        env = {"HOME": self.home, "PATH": os.environ["PATH"], **options.pop("env", {})}
        return subprocess.run([sys.executable, os.path.join(MOD, "threads.py"), json.dumps(options)],
                              capture_output=True, text=True, env=env)

    def read(self, **options):
        result = self.run_reader(**options)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def statuses(self):
        document = self.read()
        self.assertEqual(document["state"], "ok", document)
        return {thread["id"]: thread["status"] for thread in document["threads"]}


class Status(ReaderTest):
    def test_the_newest_run_gives_the_status(self):
        for status in ("queued", "preparing", "starting", "running", "waiting", "completed", "failed",
                       "interrupted", "cancelled", "rolled_back"):
            self.t3.thread(status, "failed", status)
        self.assertEqual(self.statuses(), {
            "queued": "working", "preparing": "working", "starting": "working", "running": "working",
            "waiting": "working", "completed": "done", "failed": "failed", "interrupted": "stopped",
            "cancelled": "stopped", "rolled_back": "stopped"})

    def test_a_new_run_status_is_unknown_and_not_done(self):
        self.t3.thread("new", "completed", "teleported")
        self.assertEqual(self.statuses(), {"new": "unknown"})

    def test_a_thread_without_a_run_is_unknown(self):
        self.t3.thread("empty")
        self.assertEqual(self.statuses(), {"empty": "unknown"})

    def test_a_queued_message_that_the_person_removed_is_not_the_newest_run(self):
        self.t3.thread("a", "completed", "never started")
        self.t3.thread("b", "never started")
        self.assertEqual(self.statuses(), {"a": "done", "b": "stopped"})

    def test_a_database_that_only_macos_cannot_open_is_read_as_a_file_that_does_not_change(self):
        """With a -wal file, a program can still write, so the error stays."""
        self.t3.con.close()
        for path in (self.t3.database + "-wal", self.t3.database + "-shm"):  # The SQLite of macOS leaves them there. The one of T3 Code does not.
            if os.path.exists(path):
                os.unlink(path)
        connect = sqlite3.connect

        def as_on_macos(database, **more):
            if "immutable" not in database:
                raise sqlite3.OperationalError("unable to open database file")
            return connect(database, **more)

        with mock.patch.object(sqlite3, "connect", as_on_macos):
            con = reader.connect(self.t3.database)
            self.addCleanup(con.close)
            self.assertGreater(con.execute("select count(*) from sqlite_master").fetchone()[0], 0)
            with open(self.t3.database + "-wal", "w", encoding="utf-8"):
                self.assertRaises(sqlite3.OperationalError, reader.connect, self.t3.database)

    def test_each_open_request_needs_you_before_each_run_status(self):
        for kind in ("user_input_request", "approval_request", "secret_request"):
            for run in ("running", "completed", "failed", "interrupted"):
                self.t3.thread(f"{kind} {run}", run)
                self.t3.request(f"{kind} {run}", kind)
        statuses = self.statuses()
        self.assertEqual(len(statuses), 12)
        self.assertEqual(set(statuses.values()), {"needs_you"})

    def test_an_ended_request_does_not_need_you(self):
        self.t3.thread("a", "completed")
        for status in ("completed", "failed", "cancelled", "interrupted", "rolled_back"):
            self.t3.request("a", status=status)
        self.assertEqual(self.statuses(), {"a": "done"})

    def test_a_request_in_a_subagent_of_a_subagent_goes_to_the_top_thread(self):
        self.t3.thread("top", "running")
        self.t3.subagent("child", "top", "running")
        self.t3.subagent("grandchild", "child", "running")
        self.t3.request("grandchild", "approval_request")
        self.assertEqual(self.statuses(), {"top": "needs_you"})

    def test_a_request_in_a_side_chat_or_a_workflow_step_goes_to_the_top_thread(self):
        for kind in ("sideChat", "workflowStep"):
            self.t3.thread(f"top of {kind}", "running")
            self.t3.thread(kind, "running", parent=f"top of {kind}", lineage={kind: True})
            self.t3.request(kind)
        self.assertEqual(self.statuses(), {"top of sideChat": "needs_you", "top of workflowStep": "needs_you"})

    def test_a_request_in_a_fork_stays_in_the_fork(self):
        self.t3.thread("top", "completed")
        self.t3.thread("fork", "running", parent="top", relation="fork")
        self.t3.request("fork")
        self.assertEqual(self.statuses(), {"top": "done", "fork": "needs_you"})

    def test_a_completed_thread_is_waiting_while_a_subagent_is_open(self):
        self.t3.thread("open", "completed")
        self.t3.subagent("child that has no run yet", "open", status="queued")
        self.t3.thread("again", "completed")
        self.t3.subagent("child that got a new message", "again", "completed", "running", status="completed")
        self.t3.thread("ended", "completed")
        self.t3.subagent("ended child", "ended", "completed", status="completed")
        self.assertEqual(self.statuses(), {"open": "waiting", "again": "waiting", "ended": "done"})

    def test_a_completed_thread_is_waiting_while_it_watches_a_pull_request(self):
        self.t3.thread("watches", "completed", pullRequests=[{"source": "manual", "watch": {"since": at(1)}}])
        self.t3.thread("link only", "completed", pullRequests=[{"source": "manual"}])
        self.t3.thread("removed", "completed", pullRequests=[{"source": "stack-dismissed", "watch": {}}])
        self.assertEqual(self.statuses(), {"watches": "waiting", "link only": "done", "removed": "done"})

    def test_an_open_subagent_does_not_change_a_failed_or_working_thread(self):
        for run in ("failed", "running"):
            self.t3.thread(run, run)
            self.t3.subagent(f"child of {run}", run, "running")
        self.assertEqual(self.statuses(), {"failed": "failed", "running": "working"})


class Listing(ReaderTest):
    def test_only_top_level_threads_have_a_row(self):
        self.t3.thread("top", "running")
        self.t3.subagent("subagent", "top", "running")
        self.t3.thread("side chat", "running", parent="top", lineage={"sideChat": True})
        self.t3.thread("workflow step", "running", parent="top", lineage={"workflowStep": True})
        self.t3.thread("delegated", "running", delegatedFrom={"environmentId": "env-2"})
        self.t3.thread("moved", "running", handoff={"state": "departed"})
        self.t3.thread("fork", "running", parent="top", relation="fork")
        self.assertEqual(self.statuses(), {"top": "working", "fork": "working"})

    def test_archived_deleted_and_settled_threads_are_hidden(self):
        self.t3.thread("archived", "running", archived=at(1))
        self.t3.thread("deleted", "running", deleted=at(1))
        self.t3.thread("settled", "completed", settledOverride="settled")
        self.t3.thread("active again", "completed", settledOverride="active")
        self.assertEqual(self.statuses(), {"active again": "done"})

    def test_a_snoozed_thread_is_hidden_until_its_time_comes(self):
        self.t3.thread("sleeps", "completed", snoozedUntil=FAR_AHEAD, snoozedAt=at(9))
        self.t3.thread("woke", "completed", snoozedUntil=LONG_AGO, snoozedAt=LONG_AGO)
        self.assertEqual(self.statuses(), {"woke": "done"})

    def test_new_attention_wakes_a_snoozed_thread_as_in_t3(self):
        snooze = {"snoozedUntil": FAR_AHEAD, "snoozedAt": at(30)}
        self.t3.thread("old question", "running", **snooze)
        self.t3.request("old question", minute=20)
        self.t3.thread("new question", "running", **snooze)
        self.t3.request("new question", minute=40)
        self.t3.thread("approval", "running", **snooze)
        self.t3.request("approval", "approval_request", minute=20)
        self.t3.thread("old failure", ("failed", 10, 20), **snooze)
        self.t3.thread("new failure", ("failed", 10, 40), **snooze)
        self.assertEqual(self.statuses(), {
            "new question": "needs_you", "approval": "needs_you", "new failure": "failed"})

    def test_an_ended_thread_leaves_after_the_person_opened_it(self):
        for run in ("completed", "failed", "interrupted", "cancelled", "rolled_back"):
            self.t3.thread(f"{run} seen", (run, 0, 10), lastVisitedAt=at(10))
            self.t3.thread(f"{run} unseen", (run, 0, 10), lastVisitedAt=at(9))
        self.t3.thread("never opened", "completed")
        self.assertEqual(self.statuses(), {
            "completed unseen": "done", "failed unseen": "failed", "interrupted unseen": "stopped",
            "cancelled unseen": "stopped", "rolled_back unseen": "stopped", "never opened": "done"})

    def test_an_open_thread_stays_after_the_person_opened_it(self):
        seen = {"lastVisitedAt": FAR_AHEAD}
        self.t3.thread("working", "running", **seen)
        self.t3.thread("asks", "completed", **seen)
        self.t3.request("asks")
        self.t3.thread("reviews", "completed", **seen)
        self.t3.subagent("child", "reviews", "running")
        self.t3.thread("unknown", "teleported", **seen)
        self.assertEqual(self.statuses(), {
            "working": "working", "asks": "needs_you", "reviews": "waiting", "unknown": "unknown"})

    def test_the_thread_with_the_newest_run_is_first(self):
        self.t3.thread("old thread, new run", ("completed", 1, 2), ("running", 50, 0), minute=0)
        self.t3.thread("middle", ("running", 30, 0), minute=30)
        self.t3.thread("no run yet", minute=40)
        self.assertEqual(list(self.statuses()), ["old thread, new run", "no run yet", "middle"])

    def test_a_row_has_a_clean_title_and_its_project(self):
        self.t3.project("shop", "Storefront")
        self.t3.thread("a", "running", title="  Fix the\n checkout ", project="shop")
        self.t3.thread("b", "completed", title=" ", project="gone")
        rows = {row["id"]: (row["title"], row["project"]) for row in self.read()["threads"]}
        self.assertEqual(rows, {"a": ("Fix the checkout", "Storefront"), "b": ("Untitled", None)})

    def test_a_title_cannot_control_a_terminal(self):
        titles = {
            "color": ("Fix \x1b[1;31mred\x1b[0m text", "Fix red text"),
            "window title": ("One\x1b]0;owned\x07 two\x1b]0;owned\x1b\\ three", "One two three"),
            "link": ("\x1b]8;;https://bad.example.com\x1b\\Click\x1b]8;;\x1b\\", "Click"),
            "8-bit": ("a\x9b2Jb\x9d0;owned\x9cc", "abc"),
            "cut": ("Start\x1b]0;never ends", "Start"),
            "reset": ("a\x1bcb\x1b(0c\x1b", "abc"),
            "single": ("a\x00b\x07c\x08d\x7fe\x85f", "abcde f"),
            "direction": ("abc\u202egnp.exe\u2066", "abcgnp.exe"),
            "other languages": ("修复 Größe می\u200cخواهم 👩\u200d💻", "修复 Größe می\u200cخواهم 👩\u200d💻"),
        }
        for name, (title, _) in titles.items():
            self.t3.project(name, title)
            self.t3.thread(name, "running", title=title, project=name)
        rows = {row["id"]: (row["title"], row["project"]) for row in self.read()["threads"]}
        self.assertEqual(rows, {name: (safe, safe) for name, (_, safe) in titles.items()})

    def test_the_time_of_a_status_is_the_start_of_the_wait_for_the_person_or_the_end_or_the_start_of_the_run(self):
        self.t3.thread("asks", ("running", 1, 0))
        self.t3.request("asks", minute=8)
        self.t3.request("asks", "approval_request", minute=6)
        self.t3.thread("works", ("completed", 1, 2), ("running", 3, 0))
        self.t3.thread("failed", ("failed", 4, 9))
        self.t3.thread("no run")
        times = {row["id"]: row["since"] for row in self.read()["threads"]}
        self.assertEqual(times, {"asks": at(6), "works": at(3), "failed": at(9), "no run": at(0)})


class Source(ReaderTest):
    def test_the_data_directory_comes_from_the_setting_then_the_variable_then_the_default(self):
        for name in ("setting", "variable"):
            other = T3(os.path.join(self.home, name))
            other.thread(name, "running")
            other.con.close()
        self.t3.thread("default", "running")
        env = {"T3CODE_HOME": os.path.join(self.home, "variable")}
        ids = [[row["id"] for row in self.read(**options)["threads"]]
               for options in ({"data": "~/setting", "env": env}, {"env": env}, {"data": None})]
        self.assertEqual(ids, [["setting"], ["variable"], ["default"]])

    def test_no_database_is_not_found_and_not_an_empty_list(self):
        for data, shown in (("~/nothing", "~/nothing"), (self.home + "/nothing", "~/nothing"), ("/nothing", "/nothing")):
            self.assertEqual(self.read(data=data), {"state": "not_found", "data": shown})

    @unittest.skipIf(os.geteuid() == 0, "root can read each directory")
    def test_a_file_that_the_reader_cannot_read_is_an_error_with_its_name(self):
        self.t3.thread("a", "running")
        os.chmod(self.t3.state, 0)
        self.addCleanup(os.chmod, self.t3.state, 0o700)
        closed = self.run_reader()
        os.chmod(self.t3.state, 0o700)
        os.unlink(os.path.join(self.t3.state, "environment-id"))
        missing = self.run_reader()
        self.assertEqual([closed.returncode, missing.returncode], [1, 1])
        self.assertIn("statev2.sqlite", closed.stderr)
        self.assertIn("environment-id", missing.stderr)

    def test_the_old_database_is_unsupported(self):
        os.makedirs(os.path.join(self.home, "old", "userdata"))
        with open(os.path.join(self.home, "old", "userdata", "state.sqlite"), "w"):
            pass
        self.assertEqual(self.read(data="~/old")["state"], "unsupported")

    def test_each_schema_change_is_unsupported(self):
        threads = "orchestration_v2_projection_threads"
        changes = {
            "column": f"alter table {threads} rename column title to name",
            "table": "drop table orchestration_v2_projection_subagents",
            "index": "drop index orchestration_v2_projection_turn_items_thread_type_idx",
            "index of the runs": "drop index orchestration_v2_projection_runs_thread_ordinal_idx",
            "payload": f"update {threads} set payload_json = '{{\"parent\": null}}'",
        }
        for name, change in changes.items():
            with self.subTest(name):
                t3 = T3(os.path.join(self.home, name))
                t3.thread("a", "running")
                t3.write("server-runtime.json", json.dumps({"pid": os.getpid(), "serverVersion": "9.9.9"}))
                self.assertEqual(self.read(data=t3.data)["state"], "ok")
                t3.con.executescript(change)
                t3.con.close()
                document = self.read(data=t3.data)
                self.assertEqual((document["state"], document["version"]), ("unsupported", "9.9.9"))
                self.assertTrue(document["reason"])

    def test_a_locked_database_is_an_error_and_not_an_unsupported_version(self):
        self.t3.con.executescript("pragma journal_mode = delete; begin exclusive;")
        result = self.run_reader()
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("locked", result.stderr)

    def test_the_database_is_readable_after_t3_stopped_and_stays_the_same(self):
        self.t3.thread("a", "running")
        self.t3.con.close()  # SQLite removes the -wal and -shm files here. The one of macOS keeps them, but T3 Code has its own.
        for name in ("-wal", "-shm") if sys.platform == "darwin" else ():
            os.unlink(self.t3.database + name)
        self.assertFalse(os.path.exists(self.t3.database + "-wal"))
        with open(self.t3.database, "rb") as file:
            before = file.read()
        self.assertEqual(self.statuses(), {"a": "working"})
        with open(self.t3.database, "rb") as file:
            self.assertEqual(file.read(), before)

    def test_a_read_after_a_crash_of_t3_leaves_the_database_and_its_log_as_they_are(self):
        self.t3.thread("a", "running")
        crashed = os.path.join(self.home, "crashed", "userdata")
        shutil.copytree(self.t3.state, crashed)  # The log still has rows that are not in the database file.
        names = ("statev2.sqlite", "statev2.sqlite-wal")
        def content():
            files = {}
            for name in names:
                with open(os.path.join(crashed, name), "rb") as file:
                    files[name] = file.read()
            return files
        before = content()
        self.assertGreater(len(before["statev2.sqlite-wal"]), 0)
        self.assertEqual([row["id"] for row in self.read(data="~/crashed")["threads"]], ["a"])
        self.assertEqual(content(), before)

    def test_t3_does_not_run_when_it_removed_its_state_file(self):
        """T3 removes server-runtime.json when it stops in the usual way."""
        self.assertIs(self.read()["running"], False)

    def test_the_document_tells_how_to_open_a_thread_and_if_t3_runs(self):
        ended = subprocess.Popen(["true"])
        ended.wait()
        now = datetime.now(timezone.utc).isoformat()
        for pid, is_running in ((os.getpid(), True), (ended.pid, False), (2 ** 32, False)):
            self.t3.write("server-runtime.json", json.dumps({"pid": pid, "startedAt": now, "origin": "http://127.0.0.1:3773"}))
            document = self.read()
            self.assertEqual((document["environment"], document["origin"], document["app"], document["running"]),
                             ("env-1", "http://127.0.0.1:3773", False, is_running))

    def test_only_a_process_that_is_surely_t3_counts_as_a_t3_that_runs(self):
        database = os.path.join(self.t3.state, "statev2.sqlite")
        stamp = lambda seconds: (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
        ended, other = subprocess.Popen(["true"]), subprocess.Popen(["sleep", "60"])
        code = f"import time; file = open({database!r}); print(flush=True); time.sleep(60)"
        t3 = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
        for process in (ended, other, t3):
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
        self.addCleanup(t3.stdout.close)
        t3.stdout.readline()
        can_wait = hasattr(os, "waitid")  # Python on macOS has it since version 3.13.
        if can_wait:
            os.waitid(os.P_PID, ended.pid, os.WEXITED | os.WNOWAIT)  # It ended, but its parent did not collect it.
        cases = {
            "T3 wrote the file after its start": (other, stamp(5), True),
            "the process ended, but its parent did not collect it": (ended, stamp(5), False),
            "the start of T3 is not known": (other, None, False),
            "the start of T3 is a second before the start of the process": (other, stamp(-1), False),
            "the clock jumped, but the process has the database open": (t3, stamp(-3600), True),
        }
        no_proc = mock.patch.object(reader, "PROC", "/no/such/folder")  # As on macOS.
        for system in (contextlib.nullcontext(), no_proc):
            for name, (process, started, is_running) in cases.items():
                with self.subTest(name, system=type(system).__name__), system:
                    if system is no_proc and process is t3 and not shutil.which("lsof"):
                        self.skipTest("needs lsof")
                    if process is ended and not can_wait:
                        self.skipTest("needs os.waitid")
                    self.assertIs(reader.is_running({"pid": process.pid, "startedAt": started}, database), is_running)

    def test_a_state_file_that_does_not_say_if_t3_runs_never_gives_a_list(self):
        self.t3.thread("a", "running")
        for text in ("{", "[]", ""):
            self.t3.write("server-runtime.json", text)
            result = self.run_reader()
            self.assertEqual((result.returncode, "server-runtime.json is damaged" in result.stderr), (1, True), text)
        for pid in (None, True, "5", 0):
            self.t3.write("server-runtime.json", json.dumps({"pid": pid}))
            self.assertEqual(self.read()["state"], "unsupported", pid)

    def test_the_file_that_each_desktop_version_writes_tells_that_the_app_is_there(self):
        """T3 Code 0.1.17 does not write desktop-last-started-version, but an update can leave an old one."""
        self.t3.write("desktop-host-scope", "0" * 32)
        self.assertTrue(self.read()["app"])


if __name__ == "__main__":
    unittest.main()
