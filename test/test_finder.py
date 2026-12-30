import contextlib
import io
import json
import math
import os
import shlex
import sys
import tempfile
import time
import unittest

from test_reader import MOD

sys.path.insert(0, MOD)
import finder  # noqa: E402
import shell  # noqa: E402

A, B, C = (f"mcp:{digit * 8}-aaaa-4aaa-8aaa-aaaaaaaaaaaa" for digit in "123")
START = 't3 thread start . "Fix it"'


def most_in(command):
    """Give the largest number of threads of a command, or 0 if it has no start."""
    start = shell.start_in(command)
    return start.most if start else 0


def in_codex(command, program="/bin/zsh"):
    """Give a command in the form that the log of Codex has."""
    return shlex.join([program, "-lc", command])


class Command(unittest.TestCase):
    def test_a_start_at_the_place_of_a_command_counts(self):
        for command in (START, "/home/me/.t3/runtime/versions/0.1.15/t3 thread start --json . hi", f"cd /work && {START}",
                        f'id="$({START})"\necho "$id"', f"id=$({START}); echo $id", f"id=`{START}`", f"({START})", f"{{ {START}; }}",
                        "T3=~/bin/t3; $T3 thread start . hi", '"${T3_BIN}" thread start . hi', "npx -y t3@latest thread start . hi",
                        f"T3CODE_HOME=/x /usr/bin/timeout 60 {START}", f"if true; then {START}; fi", f"case x in\nx) {START};;\nesac",
                        f"bash -lc '{START}'", "t3 thread start . - <<'EOF'\nDon't stop (yet\nEOF", "t3 thread start . - < brief.md",
                        "t3 thread \\\n  start . hi", f"cat <<-X\nhello\n\tX\n{START}", f"# Don't wait\n{START}", f"{START} 2>&1 | tail -1",
                        f"cat > /tmp/p.md <<'EOF'\nUse `x` and $(y)\nEOF\n{START} \"$(cat /tmp/p.md)\"", f"{START} --json | jq -r .threadId",
                        f"{START}; ./deploy.sh", f"npm test && {START}", f"{START} || cat notes.txt", "cat brief.md | t3 thread start . -",
                        f"files=(a 'b c'); cat <(date) $((1 + 2)); {START}", "t3 thread start . 'Support x << EOF'", f"echo $'it\\'s'; {START}"):
            for given in (command, in_codex(command), in_codex(command, "/opt/homebrew/bin/bash")):
                with self.subTest(given):
                    self.assertEqual(most_in(given), 1)

    def test_the_words_in_a_text_or_in_another_command_do_not_count(self):
        for command in ("echo 't3 thread start . hi'", 'grep "t3 thread start"', "true # t3 thread start",
                        f"cat > notes.md <<EOF\n{START}\nEOF", f"cat <<-'X' <<Y\n{START}\n\tX\n{START}\nY", "t3 thread send start hi",
                        "t3 thread list", "mt3 thread start", "echo t3 thread start", f"echo 'a\n{START}\n'", "'t3 thread start",
                        f"cat <<\\EOF\n{START}\nEOF", f"cat <<E'O F'\n{START}\nEO F", f"echo $'it\\'s\n{START}'",
                        "cmd=(t3 thread start . hi)", "t3 thread start . 'hi", f"{START}; echo $(date", "bash start.sh"):
            for given in (command, in_codex(command)):
                with self.subTest(given):
                    self.assertEqual(most_in(given), 0)

    def test_the_number_of_threads_that_a_command_can_start(self):
        for command, most in ((f"{START}; {START}", 2), ('t3 thread start . - <<< "Fix one"\nt3 thread start . - <<< "Fix two"', 2),
                              (f'id=$(jq -r .a <<< "$text")\n{START}', 1), (f"{START}; bash -c '{START} && {START}'", 3), (f"for each in a b; do {START}; done", math.inf),
                              (f'ids=(); for p in a b; do ids+=("$({START})"); done; echo "${{ids[@]}}"', math.inf), (f"ids=($({START}) b)", 1),
                              (f"while true; do\n{START}; done", math.inf), (f"until {START}; do sleep 1; done", math.inf),
                              (f"echo a b | xargs -I {{}} {START} {{}}", math.inf),
                              (f"printf '%s\\n' a b | xargs -P 2 -I % {START} %", math.inf), (f"env -u T3_X timeout -k 5 -s INT 60 {START}", 1), (f"npx -s {START}", 1), (f"sudo -s {START}", 1), (f"for a in b; do bash -c '{START}'; done", math.inf)):
            with self.subTest(command):
                self.assertEqual(most_in(command), most)

    def test_a_word_of_a_loop_in_the_prompt_is_not_a_loop(self):
        for prompt in ("'Look for the bug'", "'Wait until it works, while true'", "- <<'EOF'\nfor the bug\nEOF", "Look for the bug"):
            for wait in ("", "--wait "):
                with self.subTest(wait + prompt):
                    self.assertEqual(most_in(f"t3 thread start {wait}. {prompt}"), 1)

    def test_a_long_command_takes_no_long_time(self):
        begin = time.process_time()
        for part in ("A=1 ", "# x\n", "\\x", "$(", "'x'", "<<A ", "x=$(y) ", "(", "a ", "$(echo ", ">x "):
            shell.start_in(part * (shell.LONGEST // len(part) - 10) + START)
        self.assertLess(time.process_time() - begin, 5)
        self.assertEqual(most_in("A=1 " * shell.LONGEST + START), 0)


class Output(unittest.TestCase):
    def ids(self, command, output):
        return shell.start_in(command).ids_in(output)

    def test_the_id_counts_in_each_form_that_a_start_can_have(self):
        for output in (A, f"Started {A}.", f"id={A}", f"id:{A}", f"Thread {A}\nok", json.dumps({"threadId": A, "projectId": B[4:], "runId": "r"})):
            with self.subTest(output):
                self.assertEqual(self.ids(START, output), {A})
        self.assertEqual(self.ids(START, f"{A}-2 run:{A.replace(':', '%3A')}"), set())

    def test_an_id_that_the_agent_wrote_in_its_command_does_not_count(self):
        self.assertEqual(self.ids(f"{START} 'Go on with {B}'; echo 'related: {B}'", f"{A}\nrelated: {B}"), {A})

    def test_with_wait_only_the_first_id_counts_and_not_one_in_the_reply(self):
        for output in (f"Thread {A}\nDone. I launched {B}.", json.dumps({"threadId": A, "runId": "r", "status": "completed", "reply": f"I launched {B}."})):
            for command in (f"{START} --wait", f"cat brief.md | t3 thread start --wait . -", f"cd /work; {START} --wait=60 || true"):
                with self.subTest(command + output):
                    self.assertEqual(self.ids(command, output), {A})
        self.assertEqual(self.ids(f"{START} 'Explain --wait'", f"{A} {B}"), {A, B})

    def test_with_wait_no_id_counts_if_the_output_can_be_only_the_reply(self):
        start = f"{START} --wait --json"
        for command in (f"{start} | jq -r .reply", f"({start}) | jq -r .reply", f"{{ {start}; }} |& jq -r .reply", f"bash -c '{start}' | jq -r .reply",
                        f'result=$({start})\njq -r .reply <<< "$result"', f'result=`{start}`; echo "$result" | jq -r .reply', f'echo "$({start} | jq -r .reply)"',
                        f"{start} > r.json; jq -r .reply r.json", f"{start} 1>>r.json; cat r.json", f"{start} &> r.json; cat r.json", f"{{ {start}; }} > r.json; cat r.json",
                        f"{start}>r.json; cat r.json", f'{START} --json --wait "Check it">>r.json; cat r.json', f'{start} > "$(date +%F).json"; cat *.json', f"{start} >& r.json; cat r.json",
                        f"exec 3> r.json; {start} >&3; cat r.json", f"exec 12> r.json; {start} >&12; cat r.json"):
            for given in (command, in_codex(command)):
                for reply in (json.dumps({"threadId": B}), f"Thread {B}"):
                    with self.subTest(given, reply=reply):
                        self.assertEqual(self.ids(given, reply), set())
        for command in (f'{START} --wait "$(head -5 brief.md | tail -1)"', f"{START} --wait 2>&1; echo $?", f"{START} --wait 2> errors || true", f"id=$(date); {START} --wait", f"({START} --wait)",
                        't3 thread start --wait . "> The button freezes.\nFind the cause."', f'{START} --wait && echo ">>> finished"', f"{START} --wait 2>>errors; echo done >&2; exec 3>&-", f"{START} --wait 'a>b' \\> c"):
            with self.subTest(command):
                self.assertEqual(self.ids(command, f"Thread {A}\nThread {B}"), {A})

    def test_with_wait_an_id_without_the_words_of_t3_does_not_count_because_it_can_come_from_the_reply(self):
        for command in (f"{START} --wait 2>/dev/null", f"{START} --wait | tail -n 1", in_codex(f"{START} --wait --json | jq -r .reply"),
                        f'result=$({START} --wait --json)\njq -r .reply <<< "$result"', f"{START} --wait --json > r.json; jq -r .reply r.json"):
            for output in (f"I launched {B}.", B, f"Thread {B} is open now.", f'Done: {{"threadId": "{B}"}}'):
                with self.subTest(command + output):
                    self.assertEqual(self.ids(command, output), set())
        self.assertEqual(self.ids(f"npm test; {START} --wait", f"3 tests pass\nThread {A}\nI launched this:\nThread {B}"), {A})


class Agents:
    """One made-up agent. `new` has the calls that its logs get before the next read."""

    def __init__(self):
        self.new, self.error = [], None

    def calls(self, session, memory, until):
        if self.error:
            raise self.error
        new = [each for each in self.new if each[0] == session]
        self.new = [each for each in self.new if each[0] != session]
        for _, command, *rest in new:
            if shell.start_in(command):
                yield (shell.start_in(command), *rest)


class Owner(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.join(folder.name, "found")
        self.start()

    def start(self):
        self.pi, self.codex, self.hidden = Agents(), Agents(), {}  # `hidden` has the threads of T3 that are not in the list.
        self.finder = finder.Finder({"pi": self.pi, "codex": self.codex}, self.folder)

    def owners(self, created, pi=("s1",), codex=("s2",)):
        """Give the owner of each thread. `created` has the second of the start of each thread."""
        threads = [{"id": each, "created": f"2026-01-01T00:00:{second:02}Z", "found": self.saved(each)} for each, second in created.items()]
        hidden = {each: f"2026-01-01T00:00:{second:02}Z" for each, second in self.hidden.items()}
        self.finder.update(threads, {"pi": {"t1": list(pi)}, "codex": {"t2": list(codex)}}, lambda ids: {each: hidden[each] for each in ids if each in hidden})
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
        self.pi.new += [self.call("s1", START, A.replace("mcp:", "mcp%3A") + f" {A}-2")]
        self.assertEqual(self.owners({A: 11}), {A: None})

    def test_more_threads_than_the_call_can_start_give_no_owner(self):
        self.pi.new = [self.call("s1", START, f"{A}\n{B}")]
        self.assertEqual(self.owners({A: 11, B: 11}), {A: None, B: None})
        self.assertEqual(self.owners({B: 11}), {B: None})  # Nothing knows the time of the other thread.
        self.hidden = {A: 11}
        self.assertEqual(self.owners({B: 11}), {B: None})  # The thread that the call started can be the one that left the list.
        self.start()
        self.pi.new = [self.call("s1", START, f"{A}\n{B}")]
        self.assertEqual(self.owners({A: 11, B: 20}), {A: ("pi", "s1"), B: None})

    def test_a_list_after_the_start_with_an_old_thread_that_is_hidden_gives_the_owner(self):
        self.pi.new = [self.call("s1", f"{START}; t3 thread list", f"Thread {A}\n{A}  Fix it\n{B}  An old one\n{C}  Another one")]
        self.hidden = {B: 2, C: 3}
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})

    def test_json_with_the_ids_of_other_things_gives_the_owner(self):
        self.pi.new = [self.call("s1", START, json.dumps({"threadId": A, "projectId": B[4:], "runId": f"run:{C[4:]}"}))]
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})

    def test_a_thread_that_t3_made_before_or_after_the_call_is_no_proof(self):
        self.pi.new = [self.call("s1", f"{START}; {START}", f"{A} {B} {C}")]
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

    def test_a_thread_without_a_known_time_has_no_owner(self):
        self.pi.new = [self.call("s1", START, A)]
        thread = {"id": A, "created": "yesterday", "found": None}
        self.finder.update([thread], {"pi": {"t1": ["s1"]}}, lambda ids: {})
        self.assertIsNone(thread["found"])

    def test_a_thread_that_t3_shows_later_than_the_log_has_its_owner(self):
        self.pi.new = [self.call("s1", START, A)]
        self.owners({})
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})

    def test_a_new_start_of_the_program_keeps_the_owner_and_a_thread_that_left_leaves_no_file(self):
        self.pi.new = [self.call("s1", f"{START}; {START}", f"{A} {B}")]
        self.owners({A: 11, B: 11})
        self.start()
        self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})
        self.assertEqual([self.saved(A)["session"], self.saved(B)], ["s1", None])

    def test_a_call_with_a_strange_time_or_output_gives_no_owner_and_the_next_one_counts(self):
        good = self.call("s1", START, A)
        self.pi.new = [(*good[:2], "bad", good[3], A), (*good[:3], None, A), (*good[:4], ["x"]), self.call("s1", START, B)]
        self.assertEqual(self.owners({A: 11, B: 11}), {A: None, B: ("pi", "s1")})

    def test_nothing_of_a_closed_session_stays_but_its_owner(self):
        self.pi.new = [self.call("s1", START, A)]
        self.owners({A: 11})
        self.assertEqual(self.owners({A: 11}, pi=(), codex=()), {A: ("pi", "s1")})
        self.assertEqual(self.finder.sessions, {})

    def test_an_error_in_the_log_of_one_agent_ends_nothing_and_prints_nothing(self):
        self.codex.error = KeyError("private text")
        self.pi.new = [self.call("s1", START, A)]
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            self.assertEqual(self.owners({A: 11}), {A: ("pi", "s1")})
        self.assertEqual(said.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
