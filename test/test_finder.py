import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest

from test_reader import MOD

sys.path.insert(0, MOD)
import finder  # noqa: E402

A, B, C = (f"mcp:{digit * 8}-aaaa-4aaa-8aaa-aaaaaaaaaaaa" for digit in "123")
START = 't3 thread start . "Fix it"'


def is_start(command):
    return [words[:2] for words in finder.t3_commands(command)].count(["thread", "start"])


class Command(unittest.TestCase):
    def test_a_start_at_the_place_of_a_command_counts(self):
        for command in (START, "/home/me/.t3/runtime/versions/0.1.15/t3 thread start --json . hi", f"cd /work && {START}",
                        f'id="$({START})"\necho "$id"', f"id=$({START}); echo $id", f"id=`{START}`", f"({START})",
                        "T3=~/bin/t3; $T3 thread start . hi", '"${T3_BIN}" thread start . hi', "npx -y t3@latest thread start . hi",
                        f"T3CODE_HOME=/x timeout 60 {START}", f"for each in a b; do {START}; done", f"if true; then {START}; fi",
                        f"bash -lc '{START}'", "t3 thread start . - <<'EOF'\nDon't stop (yet\nEOF", "t3 thread \\\n  start . hi",
                        f"cat <<-X\nhello\n\tX\n{START}", f"# Don't wait\n{START}", f"echo 'a b' | xargs -n 1 {START}", f"{START} 2>&1 | tail -1"):
            with self.subTest(command):
                self.assertEqual(is_start(command), 1)

    def test_the_words_in_a_text_or_in_another_command_do_not_count(self):
        for command in ("echo 't3 thread start . hi'", 'grep -r "t3 thread start" .', "t3 thread list # t3 thread start",
                        f"cat > notes.md <<EOF\n{START}\nEOF", f"cat <<-'X' <<Y\n{START}\n\tX\n{START}\nY", "t3 thread send start hi",
                        "t3 thread list", "mt3 thread start", "echo t3 thread start", f"git commit -m 'a\n{START}\n'", "'t3 thread start"):
            with self.subTest(command):
                self.assertEqual(is_start(command), 0)


class Output(unittest.TestCase):
    def test_a_command_that_only_starts_can_print_the_id_in_each_form(self):
        for output in (A, f"Started {A}.", f"id={A}", f"id:{A}", f"Thread {A}\nok", json.dumps({"threadId": A, "projectId": "p", "runId": "r"})):
            with self.subTest(output):
                self.assertIn(A, finder.started_in(START, output)[0])
        self.assertNotIn(A, finder.started_in(START, f"{A}-2 run:{A.replace(':', '%3A')}")[0])

    def test_a_command_that_also_lists_gives_only_the_ids_in_the_forms_of_start(self):
        command = f"{START}; t3 thread list; t3 thread list --json"
        output = "\n".join([A, f"{B}  idle  Another thread", json.dumps([{"threadId": C, "projectId": "p", "title": "x"}])])
        self.assertEqual(finder.started_in(command, output), ({A}, 1))
        both = json.dumps({"threadId": A, "projectId": "p", "runId": "r"}) + "\n" + json.dumps({"threadId": B, "runId": "r"}, indent=1)
        self.assertEqual(finder.started_in(command, both), ({A, B}, 1))


class Agents:
    """One made-up agent. `new` has the calls that its logs get before the next read."""

    def __init__(self):
        self.new, self.error = [], None

    def calls(self, sessions, memory, until):
        if self.error:
            raise self.error
        new, self.new = self.new, []
        yield from (each for each in new if each[0] in sessions)


class Owner(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.join(folder.name, "found")
        self.start()

    def start(self):
        self.pi, self.codex = Agents(), Agents()
        self.finder = finder.Finder({"pi": self.pi, "codex": self.codex}, self.folder)

    def owners(self, created, pi=("s1",), codex=("s2",)):
        """Give the owner of each thread. `created` has the second of the start of each thread."""
        threads = [{"id": each, "created": f"2026-01-01T00:00:{second:02}Z", "found": self.saved(each)} for each, second in created.items()]
        self.finder.update(threads, {"pi": {"t1": list(pi)}, "codex": {"t2": list(codex)}})
        return {each["id"]: each["found"] and (each["found"]["agent"], each["found"]["session"]) for each in threads}

    def saved(self, thread_id):
        return finder.reader.record_of(self.folder, thread_id)

    def call(self, session, command, output, begin=10, end=12):
        zero = 1767225600  # 2026-01-01T00:00:00Z
        return session, command, zero + begin, zero + end, output

    def test_the_session_with_the_start_and_the_id_is_the_owner(self):
        self.pi.new = [self.call("s1", START, A)]
        self.assertEqual(self.owners({A: 11, B: 11}), {A: ("pi", "s1"), B: None})
        with open(os.path.join(self.folder, os.listdir(self.folder)[0]), encoding="utf-8") as file:
            self.assertEqual(json.load(file), {"agent": "pi", "session": "s1"})  # And nothing else of the log.

    def test_an_id_that_an_agent_read_listed_or_wrote_to_is_no_proof(self):
        self.pi.new = [self.call("s1", f"t3 thread {words}", f"{A}  idle  Fix it") for words in ("list", f"show {A}", f"send {A} start")]
        self.pi.new += [self.call("s1", f"{START}; t3 thread list | cut -d' ' -f1", f"{B}\n{A}", 20, 22)]
        self.assertEqual(self.owners({A: 11, B: 21}), {A: None, B: ("pi", "s1")})

    def test_a_list_of_a_thread_that_another_program_started_in_the_same_second_is_no_proof(self):
        self.pi.new = [self.call("s1", f"{START}; t3 thread list | cut -d' ' -f1", f"{A}\n{B}")]
        self.assertEqual(self.owners({A: 11, B: 11}), {A: None, B: None})

    def test_a_thread_that_t3_made_before_or_after_the_call_is_no_proof(self):
        self.pi.new = [self.call("s1", START, f"{A} {B} {C}")]
        self.assertEqual(self.owners({A: 8, B: 11, C: 14}), {A: None, B: ("pi", "s1"), C: None})

    def test_two_possible_owners_give_no_owner_also_when_the_second_one_comes_later(self):
        self.pi.new = [self.call("s1", START, A)]
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})
        self.codex.new = [self.call("s2", START, A)]
        for _ in range(2):
            self.assertEqual(self.owners({A: 11}), {A: finder.NOBODY})
        self.start()
        self.codex.new = [self.call("s2", START, A)]  # The first agent does not run now, so only this log is read.
        self.assertEqual(self.owners({A: 11}, pi=()), {A: finder.NOBODY})

    def test_a_thread_of_another_program_is_no_proof_when_the_started_one_left_the_list(self):
        self.pi.new = [self.call("s1", f"{START}; t3 thread list | cut -d' ' -f1", f"{A}\n{B}")]
        self.assertEqual(self.owners({B: 11}), {B: None})

    def test_a_thread_without_a_known_time_has_no_owner(self):
        self.pi.new = [self.call("s1", START, A)]
        thread = {"id": A, "created": "yesterday", "found": None}
        self.finder.update([thread], {"pi": {"t1": ["s1"]}})
        self.assertIsNone(thread["found"])

    def test_a_thread_that_t3_shows_later_than_the_log_has_its_owner(self):
        self.pi.new = [self.call("s1", START, A)]
        self.owners({})
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})

    def test_a_new_start_of_the_program_keeps_the_owner_and_a_thread_that_left_leaves_no_file(self):
        self.pi.new = [self.call("s1", START, f"{A} {B}")]
        self.owners({A: 11, B: 11})
        self.start()
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})
        self.assertEqual([self.saved(A)["session"], self.saved(B)], ["s1", None])

    def test_an_error_in_the_log_of_one_agent_ends_nothing_and_prints_nothing(self):
        self.codex.error = KeyError("private text")
        self.pi.new = [self.call("s1", START, A)]
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})
        self.assertEqual(said.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
