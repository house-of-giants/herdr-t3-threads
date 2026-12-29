import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from test_reader import MOD

HERMES = os.path.join(MOD, "agents", "hermes.py")
sys.path.insert(0, os.path.dirname(HERMES))
import hermes  # noqa: E402


class Hermes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        os.makedirs(os.path.join(self.home, "terminal-sessions"))

    def sessions(self, **terminals):
        """Run the program. Each terminal has the arguments of its process, or a process number with them."""
        given = {address: {"pid": value[0], "argv": value[1]} if isinstance(value, tuple)
                 else {"pid": os.getpid(), "argv": value} for address, value in terminals.items()}
        result = subprocess.run([sys.executable, "-I", HERMES, json.dumps(given)], capture_output=True, text=True,
                                env={"PATH": os.environ["PATH"], "HOME": self.home, "HERMES_HOME": self.home})
        self.assertEqual(result.returncode, 0, result.stderr)
        return {address: sorted(ids) for address, ids in json.loads(result.stdout).items()}

    def database(self, *rows):
        con = sqlite3.connect(os.path.join(self.home, "state.db"))
        con.execute("create table sessions (id text primary key, source text, parent_session_id text, model_config text)")
        con.executemany("insert into sessions values (?, ?, ?, ?)", rows)
        con.commit()
        con.close()

    def process_with_a_terminal(self):
        """Start a process that has its own terminal device. Give its number and the name of its file."""
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        name = "tty-" + os.ttyname(slave).strip("/").replace("/", "-")
        code = "import fcntl, sys, termios, time; fcntl.ioctl(0, termios.TIOCSCTTY, 0); print(flush=True); time.sleep(60)"
        process = subprocess.Popen([sys.executable, "-c", code], stdin=slave, stdout=subprocess.PIPE,
                                   start_new_session=True)
        os.close(slave)
        process.stdout.readline()
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process.pid, os.path.join(self.home, "terminal-sessions", name)

    def test_the_resume_option_gives_the_session(self):
        relaunch = "import sys; sys.argv = ['/opt/hermes', '--yolo', '--resume', '20260101_c3']; main()"
        self.assertEqual(self.sessions(
            t1=["hermes", "--resume", "20260101_a1"], t2=["hermes", "--resume=20260101_b2", "--yolo"],
            t3=["python3", "-I", "-c", relaunch], t4=["hermes", "-r", "20260101_d4"],
            t5=["hermes", "--yolo"], t6=["hermes", "--resume", "--yolo"], t7=["hermes", "--resume"]),
            {"t1": ["20260101_a1"], "t2": ["20260101_b2"], "t3": ["20260101_c3"], "t4": ["20260101_d4"]})

    def test_the_text_of_a_prompt_is_not_an_option(self):
        relaunch = "import sys; sys.argv = ['/opt/hermes', '-z', 'use --resume later']; main()"
        self.assertEqual(self.sessions(
            t1=["hermes", "-z", "run ls -r docs"], t2=["hermes", "chat", "-q", "use --resume later"],
            t3=["python3", "-I", "-c", relaunch], t4=["python3", "-c", "print('--resume later')"]), {})

    def test_the_file_of_the_terminal_comes_before_the_resume_option(self):
        pid, path = self.process_with_a_terminal()
        with open(path, "w") as file:
            # Hermes writes the file more than one second after its start.
            json.dump({"session_id": "after-new", "cwd": "/", "ts": time.time() + 1}, file)
        self.assertEqual(self.sessions(t1=(pid, ["hermes", "--resume", "before-new"]), t2=(pid, ["hermes"])),
                         {"t1": ["after-new"], "t2": ["after-new"]})

    def test_a_file_from_an_earlier_program_is_not_used(self):
        pid, path = self.process_with_a_terminal()
        with open(path, "w") as file:
            json.dump({"session_id": "earlier", "cwd": "/", "ts": time.time() - 3600}, file)
        self.assertEqual(self.sessions(t1=(pid, ["hermes"]), t2=(pid, ["hermes", "--resume", "now"])), {"t2": ["now"]})

    def test_a_file_from_just_before_the_start_is_not_used(self):
        before = time.time()
        pid, path = self.process_with_a_terminal()
        with open(path, "w") as file:
            json.dump({"session_id": "previous", "cwd": "/", "ts": before - 0.1}, file)
        self.assertEqual(self.sessions(t1=(pid, ["hermes", "--resume", "now"]), t2=(pid, ["hermes"])), {"t1": ["now"]})

    def test_the_latest_start_is_never_before_the_real_start(self):
        """Linux gives the start in ticks of 10 ms. A file from the same tick can be from the program before."""
        for _ in range(40):
            before = time.time()
            process = subprocess.Popen(["sleep", "9"])
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            self.assertGreaterEqual(hermes.latest_start(process.pid, ""), before)

    def test_without_a_process_directory_the_start_is_the_end_of_the_second_that_ps_gives(self):
        """macOS has no /proc. A process can start at any time in the second that `ps` gives."""
        begin = time.mktime((2026, 6, 1, 10, 0, 7, 0, 0, -1))
        self.assertEqual(hermes.latest_start("no process", "Mon Jun  1 10:00:07 2026"), begin + 1)

    def test_a_compressed_session_and_its_subagents_belong_to_one_agent(self):
        self.database(("first", "cli", None, None), ("second", "cli", "first", "{}"),
                      ("third", "cli", "second", None),
                      ("helper", "cli", "second", '{"_delegate_from": "second"}'),
                      ("branch", "cli", "second", '{"_branched_from": "second"}'),
                      ("after branch", "cli", "branch", None),
                      ("reset", "cli", "third", '{"_reset_from": "third"}'),
                      ("tool", "tool", "third", None), ("other", "cli", None, None))
        whole = ["first", "helper", "second", "third"]
        self.assertEqual(self.sessions(t1=["hermes", "--resume", "first"], t2=["hermes", "--resume", "third"],
                                       t3=["hermes", "--resume", "branch"], t4=["hermes", "--resume", "other"]),
                         {"t1": whole, "t2": whole, "t3": ["after branch", "branch"], "t4": ["other"]})

    def test_a_session_works_when_the_database_has_another_form(self):
        with open(os.path.join(self.home, "state.db"), "w") as file:
            file.write("not a database")
        self.assertEqual(self.sessions(t1=["hermes", "--resume", "a"]), {"t1": ["a"]})

    def test_no_terminals_and_an_ended_process(self):
        ended = subprocess.Popen(["true"])
        ended.wait()
        self.assertEqual(self.sessions(), {})
        self.assertEqual(self.sessions(t1=(ended.pid, ["hermes", "--resume", "a"])), {})


if __name__ == "__main__":
    unittest.main()
