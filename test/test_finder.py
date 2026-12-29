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
    """Give the largest number of threads of a command, or 0 if its output is no proof."""
    start = shell.start_in(command)
    return start.most if start else 0


def in_codex(command, shell="/bin/zsh"):
    """Give a command in the form that the log of Codex has."""
    return shlex.join([shell, "-lc", command])


class Command(unittest.TestCase):
    def test_a_start_at_the_place_of_a_command_counts(self):
        for command in (START, "/home/me/.t3/runtime/versions/0.1.15/t3 thread start --json . hi", f"cd /work && {START}",
                        f'id="$({START})"\necho "$id"', f"id=$({START}); echo $id", f"id=`{START}`", f"({START})",
                        "T3=~/bin/t3; $T3 thread start . hi", '"${T3_BIN}" thread start . hi', "npx -y t3@latest thread start . hi",
                        f"T3CODE_HOME=/x timeout 60 {START}", f"for each in a b; do {START}; done", f"if true; then {START}; fi",
                        f"bash -lc '{START}'", "t3 thread start . - <<'EOF'\nDon't stop (yet\nEOF", "t3 thread \\\n  start . hi",
                        f"cat <<-X\nhello\n\tX\n{START}", f"# Don't wait\n{START}", f"[ -f a ] && {{ [[ -d b ]]; }}; echo 'Done? [1] {{2}} **'; {START}", f"X=1; echo ${{X}} {{}} >&2; {START}", f"command -v t3 && {START} | /usr/bin/tail -n 1", f"yarn dlx {START}", f"echo 'a b' | xargs -n 1 {START}", f"{START} 2>&1 | tail -1",
                        f"cat > /tmp/p.md <<'EOF'\nUse `x` and $(y)\nEOF\n{START} \"$(cat /tmp/p.md)\"", f"t3 --version; t3 project list && {START}",
                        "t3 thread start . - <<EOF\nIt is $(date)\nEOF", f"{START} --json 2>/dev/null | jq -r '.threadId'", f"{START} | cut -d ' ' -f 2",
                        f"{START} | sed 's/^Thread //'", f"{START} | sed -n '1p'", f"date +%s; {START}", f"id=$({START}); echo \"$HOME $? ${{id}}\"", f"{START} | grep -oE 'mcp:.*' | sort -u | head -1", f"{START} --json | jq -r .threadId", f"set -euo pipefail; export A=1 B; {START}", f"git status --short && git rev-parse HEAD; {START}",
                        f"{START} --json | python3 -c \"import json, sys; print(json.load(sys.stdin)['threadId'])\"",
                        "t3 thread start . 'Support x << EOF'", f"echo $'it\\'s'; {START}", f"T3=$(ls -d ~/x/*/t3 | tail -n 1); {START} > /dev/null"):
            for given in (command, in_codex(command), in_codex(command, "/opt/homebrew/bin/bash")):
                with self.subTest(given):
                    self.assertGreaterEqual(most_in(given), 1)

    def test_the_words_in_a_text_or_in_another_command_do_not_count(self):
        for command in ("echo 't3 thread start . hi'", 'grep "t3 thread start"', "true # t3 thread start",
                        f"cat > notes.md <<EOF\n{START}\nEOF", f"cat <<-'X' <<Y\n{START}\n\tX\n{START}\nY", "t3 thread send start hi",
                        "t3 thread list", "mt3 thread start", "echo t3 thread start", f"echo 'a\n{START}\n'", "'t3 thread start",
                        f"cat <<\\EOF\n{START}\nEOF", f"cat <<E'O F'\n{START}\nEO F", f"echo $'it\\'s\n{START}'",
                        "cmd=(t3 thread start . hi)", "t3 thread start . 'hi"):
            with self.subTest(command):
                self.assertEqual(most_in(command), 0)

    def test_a_start_with_a_command_that_can_print_the_id_of_another_thread_is_no_proof(self):
        for other in ("t3 thread list", "t3 --json thread list", "$T3 list", "$BIN thread list", "echo $(t3 thread show x)", 'bash -c "t3 thread list"',
                      "eval 't3 thread list'", "echo $'it\\'s'; t3 thread list", "timeout -s KILL 5 t3 thread list", "echo x | xargs -I {} t3 thread list",
                      "ssh box t3 thread list", "sqlite3 t3.sqlite 'select thread_id from threads'", "./list.sh", "bash list.sh", "cat ids", "cat <ids", "cat<ids",
                      "head -n 1 ids", "sed -n p ids", "jq . ids", "jq -n --slurpfile a ids '$a'", "grep -r mcp", "grep -rh mcp", "grep -f ids", "grep -e'^mcp:' ids", "grep -m1 -emcp ids", "sed -es/a/b/ ids", "echo $THREAD_ID", "printf %s \"${THREAD_ID}\"", "cat <<X\n$THREAD_ID\nX",
                      "tail -f ids", "cat >&2 -t : ids", "cat 2>&1 : ids", "sh -c 1 \"$THREAD_ID\"", "cd $THREAD_ID", "( exit \"$THREAD_ID\" )", "touch notes*", "ls", "ls notes", "echo *", "for a in *; do echo $a; done", "grep *", "grep {mcp,ids}", "grep {'mcp',ids}", "grep [a-z]cp", "X=*; echo $X", "npm test", "npm ls", "yarn echo", "npx -y cat", "./scripts/test", "bin/echo", "/opt/cat", "X='print(1)'; python3 -c \"$X\"",
                      "python3 -c \"$(echo x)\"", "bash -c \"$(echo cat ids)\"", "X='; cat ids'; bash -c \"echo $X\"", "bash -c \"echo $(echo '; cat ids')\"", "X='mcp ids'; grep $X", "grep x$(echo ' ids')",
                      "d='r ids'; sed \"$d\"", "X=env; echo {} | jq \"$X\"", "X=ids; cat `echo ids`", "command -v t3; command cat ids", "python3 -c \"import sys; print(sys._getframe().f_builtins['op' + 'en']('ids').read())\"", "echo | sed -n -e'1r ids'", "echo | sed --expression='1e cat ids'", "env", "env | grep T3", "command env", "export", "export -p", "set", "set -o",
                      "declare -p", "jq -n env", "echo {} | jq env", "cat 2>/dev/null<ids", "cat 2> /dev/null<ids", "sh -c cat 2>/dev/null<ids", "cat -n 1", "tail -q 2",
                      "git status -v", "git branch -v", "git checkout main", "echo 'a' | tee /dev/null ids <ids", "printenv", "sort -oout ids", "echo ids | xargs cat", "echo ids | xargs -n 1 head -n 1", "for a in b; do cat; done < ids", "{ cat; } < ids",
                      "sh -c cat < ids", "head -n1<ids", "for a in b; do cat; done 0<ids", "date -f ids", "echo | sed '1r ids'", "echo | sed 's/a/b/;1e t3 thread list'", "echo | sed 's/.*/t3 thread list/e'",
                      "jq -n 'import \"ids\" as $a; $a'", "cut -f *", "grep --rec mcp", "grep --file=ids", "wc --files0-from=ids", 'echo "x; t3 thread list', "tr a a <ids",
                      "echo $(<ids)", "cat <<X\n$(t3 thread list)\nX", "cat <(t3 thread list)", "git log", "python3 list.py", "f() { t3 thread list; }; f",
                      "python3 -c 'print(open(\"ids\").read())'", "python3 -c 'import os; os.system(\"t3 thread list\")'"):
            for command in (f"{START}; {other}", f"false && {START} || {other}", f"{other}\n{START}", in_codex(f"{START}; {other}")):
                with self.subTest(command):
                    self.assertEqual(most_in(command), 0)

    def test_an_argument_of_the_start_can_come_from_each_command_but_not_print_beside_it(self):
        for inner, most in (("t3 thread list", 1), ("cat ids 2>/dev/null", 1), ("cat ids >&2", 0), ("cat ids 1>&2 | tail", 0), ("cat ids 2>&1", 1), ("cat ids | tee /dev/stderr", 0), ("cat ids > /dev/tty", 0)):
            with self.subTest(inner):
                self.assertEqual(most_in(f't3 thread start . "$({inner})"'), most)

    def test_the_number_of_threads_that_a_command_can_start(self):
        self.assertEqual([most_in(each) for each in (START, f"{START}; {START}", f"for each in a b; do {START}; done")], [1, 2, math.inf])
        for command in (f"while true; do\n{START}; done", f"until {START}; do sleep 1; done", f"echo a b | xargs -n 1 {START}", f"for a in b; do bash -c '{START}'; done"):
            self.assertEqual(most_in(command), math.inf, command)

    def test_a_word_of_a_loop_in_the_prompt_is_not_a_loop(self):
        for prompt in ("'Look for the bug'", "'Wait until it works, while true'", "- <<'EOF'\nLook for the bug\nEOF", '"$(for a in b; do echo $a; done)"'):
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
            with self.subTest(output):
                self.assertEqual(self.ids(f"{START} --wait", output), {A})
        self.assertEqual(self.ids(f"{START} --wait", f"I launched {B}."), set())
        self.assertEqual(self.ids(f'wait=--wait; {START} "$wait"', f"Thread {A}\n{B}"), {A})
        for command in (f'wait=--wait; {START} "$wait" | tail -n 1', f"w=wait; {START} --$w", f"{START} --wait | tail -n 1", f"{START} --wait; {START}", f"for each in a b; do {START} --wait; done"):
            self.assertEqual(most_in(command), 0, command)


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
        self.pi.new += [self.call("s1", START, A.replace("mcp:", "mcp%3A") + f" {A}-2")]
        self.assertEqual(self.owners({A: 11}), {A: None})

    def test_more_threads_than_the_call_can_start_give_no_owner(self):
        self.pi.new = [self.call("s1", START, f"{A}\n{B}")]
        self.assertEqual(self.owners({A: 11, B: 11}), {A: None, B: None})
        self.assertEqual(self.owners({B: 11}), {B: None})  # The thread that the call started can be the one that left the list.
        self.start()
        self.pi.new = [self.call("s1", START, f"{A}\n{B}")]
        self.assertEqual(self.owners({A: 11, B: 20}), {A: ("pi", "s1"), B: None})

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
        self.finder.update([thread], {"pi": {"t1": ["s1"]}})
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
