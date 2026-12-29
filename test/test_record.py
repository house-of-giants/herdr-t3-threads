import json
import os
import subprocess
import sys
import unittest

from test_reader import MOD, ReaderTest

sys.path.insert(0, MOD)
import reader  # noqa: E402

RECORD = os.path.join(MOD, "record.py")
CLEAN = {"PATH": os.environ["PATH"]}
# A small `hc`. The session "other" has a different t7. t99 does not exist.
HC = """#!/bin/sh
[ "$1 $3" = "get --json" ] || exit 2
[ "$2" != t99 ] || { echo '{"error": {"kind": "not_found"}}'; exit 1; }
[ "$HC_SESSION" = other ] && start=900 || start=500
echo "{\\"address\\": \\"${2#name-of-}\\", \\"created_ms\\": $start}"
"""


class Record(ReaderTest):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.home, "bin")
        os.mkdir(self.path)
        with open(os.path.join(self.path, "hc"), "w") as file:
            file.write(HC)
        os.chmod(file.name, 0o700)
        self.path += os.pathsep + CLEAN["PATH"]

    def record(self, *arguments, **env):
        return subprocess.run([sys.executable, RECORD, *arguments], capture_output=True, text=True,
                              env={"PATH": self.path, "HOME": self.home, **env})

    def recorded(self, thread_id):
        """Give the record as the reader sees it."""
        return reader.record_of(os.path.join(self.home, ".local/state/herdr-t3-threads"), thread_id)

    def test_the_reader_gives_the_record_of_each_form(self):
        cases = {
            "terminal": ([], {"HC_TERMINAL_ID": "t7"}, ("t7", 500, None, None)),
            "terminal of another Herdr session": ([], {"HC_TERMINAL_ID": "t7", "HC_SESSION": "other"}, ("t7", 900, None, None)),
            "session before terminal": ([], {"HC_TERMINAL_ID": "t7", "HERMES_SESSION_ID": "s1"}, (None, None, "hermes", "s1")),
            "terminal name": (["--terminal", "name-of-t9"], {}, ("t9", 500, None, None)),
            "terminal option": (["--terminal", "t9"], {"HERMES_SESSION_ID": "s1"}, ("t9", 500, None, None)),
            "session option": (["--agent", "other", "--session", "s2"], {"HC_TERMINAL_ID": "t7"}, (None, None, "other", "s2")),
        }
        for thread_id, (options, env, expected) in cases.items():
            self.t3.thread(thread_id.replace(" ", ":/"), "running")
            result = self.record(thread_id.replace(" ", ":/") + "\n", *options, **env)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = self.recorded(thread_id.replace(" ", ":/"))
            self.assertEqual((record["terminal"], record["created"], record["agent"], record["session"]), expected, thread_id)

    def test_a_terminal_that_herdr_does_not_know_is_not_recorded(self):
        for address, path in (("t99", self.path), ("t7", "/a/path/without/hc")):
            result = self.record("a", "--terminal", address, PATH=path)
            self.assertEqual((result.returncode, "nothing is recorded" in result.stderr), (1, True))
        self.assertIsNone(self.recorded("a"))

    def test_a_thread_without_a_good_record_has_none(self):
        for thread_id in ("missing", "damaged", "list"):
            self.t3.thread(thread_id, "running")
        self.record("damaged", HC_TERMINAL_ID="t7")
        folder = os.path.join(self.home, ".local/state/herdr-t3-threads")
        for name, text in (("damaged", '{"terminal": "t'), ("list", '["t7"]')):
            with open(os.path.join(folder, name + ".json"), "w") as file:
                file.write(text)
        self.assertEqual([self.recorded(name) for name in ("missing", "damaged", "list")], [None, None, None])

    def test_a_wrong_command_writes_nothing_and_says_why(self):
        for arguments, env in ((["a"], {}), ([""], {"HC_TERMINAL_ID": "t7"}), (["not an id"], {"HC_TERMINAL_ID": "t7"}),
                               (["a", "--session", "s"], {}), (["a", "--agent", "hermes"], {}),
                               (["a", "--terminal", ""], {"HC_TERMINAL_ID": "t7"}), (["a", "--terminal", " "], {}),
                               (["a", "--agent", "", "--session", ""], {"HC_TERMINAL_ID": "t7"}),
                               (["a", "--terminal", "t1", "--agent", "hermes", "--session", "s"], {})):
            result = self.record(*arguments, **env)
            self.assertEqual(result.returncode, 2, arguments)
            self.assertIn("error:", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local")))

    def test_a_reader_that_has_the_old_record_open_reads_all_of_it(self):
        self.record("a", "--terminal", "t1")
        with open(os.path.join(self.home, ".local/state/herdr-t3-threads/a.json")) as old:
            self.record("a", "--agent", "hermes", "--session", "s1")
            self.assertEqual(json.load(old), {"terminal": "t1", "created": 500})
        self.t3.thread("a", "running")
        self.assertEqual(self.recorded("a")["session"], "s1")

    def test_commands_at_the_same_time_keep_each_record_complete(self):
        for number in range(12):
            self.t3.thread(f"thread-{number}", "running")
        commands = [subprocess.Popen([sys.executable, RECORD, f"thread-{number}", "--terminal", f"t{number}"],
                                     env={"PATH": self.path, "HOME": self.home}) for number in range(12) for _ in range(2)]
        self.assertEqual({command.wait() for command in commands}, {0})
        self.assertEqual([self.recorded(f"thread-{number}")["terminal"] for number in range(12)],
                         [f"t{number}" for number in range(12)])
        folder = os.path.join(self.home, ".local/state/herdr-t3-threads")
        self.assertEqual(len(os.listdir(folder)), 12, "a temporary file stays")


if __name__ == "__main__":
    unittest.main()
