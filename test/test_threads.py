import json
import os
import subprocess
import sys
import unittest

from test_reader import MOD, ReaderTest

sys.path.insert(0, MOD)
import threads  # noqa: E402


def terminal(address, listed=False, created=500, parent=None):
    return {"address": address, "created": created, "parent": parent, "listed": listed}


class Agent(unittest.TestCase):
    """The rule that puts a thread below an agent."""

    def agent(self, *terminals, sessions=None, **record):
        known = {each["address"]: each for each in terminals or (terminal("t1", True), terminal("t2", True))}
        return threads.agent_of({"terminal": None, "agent": None, "session": None, "created": 500, **record},
                                known, sessions or {})

    def test_a_terminal_record_gives_the_agent_in_that_terminal(self):
        self.assertEqual(self.agent(terminal="t2"), "t2")
        self.assertIsNone(self.agent(terminal="t9"))

    def test_a_thread_without_a_record_has_no_agent(self):
        self.assertIsNone(threads.agent_of(None, {"t1": terminal("t1", True)}, {}))

    def test_a_session_stays_with_its_agent_after_a_resume_in_another_tab(self):
        for sessions, expected in (({"t1": ["s0", "s1"]}, "t1"), ({"t1": ["s5"], "t2": ["s1", "s2"]}, "t2")):
            self.assertEqual(self.agent(agent="hermes", session="s1", sessions={"hermes": sessions}), expected)

    def test_a_session_that_is_closed_or_in_two_tabs_or_of_another_agent_has_no_agent(self):
        for sessions in ({}, {"hermes": {}}, {"hermes": {"t1": ["s1"], "t2": ["s1"]}}, {"other": {"t1": ["s1"]}}):
            self.assertIsNone(self.agent(agent="hermes", session="s1", sessions=sessions))

    def test_another_terminal_with_the_same_address_does_not_get_the_thread(self):
        """An address can come back, and two Herdr sessions can have the same address."""
        for created in (499, 501, None):
            self.assertIsNone(self.agent(terminal="t1", created=created))

    def test_a_thread_from_a_helper_goes_to_the_agent_that_started_the_helper(self):
        terminals = (terminal("t1", True), terminal("t5", parent="t1"), terminal("t6", parent="t5"), terminal("t7"),
                     terminal("t8", parent="t8"), terminal("t9", parent="t99"))
        self.assertEqual([self.agent(*terminals, terminal=each) for each in ("t6", "t7", "t8", "t9")], ["t1", None, None, None])


class Program(ReaderTest):
    def record(self, thread_id, record):
        folder = os.path.join(self.home, ".local/state/herdr-t3-threads")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, thread_id + ".json"), "w") as file:
            json.dump(record, file)

    def test_the_program_joins_the_threads_the_records_and_the_sessions(self):
        for thread_id in ("none", "terminal", "session", "wrong"):
            self.t3.thread(thread_id, "running")
        self.record("terminal", {"terminal": "t2", "created": 500})
        self.record("session", {"agent": "hermes", "session": "s1"})
        self.record("wrong", {"terminal": ["t2"], "created": "500", "agent": {}, "session": 5})
        process = subprocess.Popen(["sleep", "60"])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        hermes = {"agent": "hermes", "pid": process.pid}
        terminals = [{**terminal("t1", True), **hermes, "argv": ["hermes", "--resume", "s1"]},
                     {**terminal("t2", True), "agent": "claude", "pid": process.pid, "argv": ["claude", "--resume", "s1"]},
                     {**terminal("t3", True), "agent": "hermes", "pid": None, "argv": []}]
        rows = {row["id"]: row["agent"] for row in self.read(terminals=terminals)["threads"]}
        self.assertEqual(rows, {"none": None, "terminal": "t2", "session": "t1", "wrong": None})


if __name__ == "__main__":
    unittest.main()
