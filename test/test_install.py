import fcntl
import hashlib
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
import unittest

from program_json import FILES, digests
from test_reader import MOD
from test_sidebar import SidebarTest

TEST = os.path.dirname(os.path.abspath(__file__))


def text_of(*path):
    with open(os.path.join(*path), encoding="utf-8") as file:
        return file.read()


PROGRAM = json.loads(text_of(MOD, "program.json"))
SOURCES = {name: text_of(MOD, name) for name in PROGRAM["files"]}
# The program that the panel gives to `python3 -c`.
LOAD = re.search(r"const LOAD = `(.*?)`;", text_of(MOD, "run.js"), re.DOTALL)[1]
SET_UP = LOAD + re.search(r"const SET_UP = `\$\{LOAD\}(.*?)`;", text_of(MOD, "run.js"), re.DOTALL)[1]


def version(number, **changes):
    """Give the mod in another version, as (program, files). `changes` has the text to add to a file."""
    files = {name: text + changes.get(name[:-3], "") for name, text in SOURCES.items()}
    return {"version": number, "files": {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()}}, files


# A program that ends at its start, but only as a file. The panel uses the same source. SHORT waits less for it.
BROKEN = version("9.0.0", reader="\nif '__file__' in globals():\n    raise SystemExit('broken')\n")
CRASHING = version("9.0.0", threads="\nif '__file__' in globals():\n    read = None\n")  # It ends at its first read.
# Its first read is slow, and then the program ends. The panel waited only 5 seconds for it before.
SLOW = version("9.0.0", threads="\nif '__file__' in globals():\n    import time\n    def read(*_, **__):\n        time.sleep(6)\n        raise TypeError('broken')\n")
# It takes the lock, and ends before it writes a status.
SILENT = version("9.0.0", reader="\nif '__file__' in globals():\n    import tempfile, time\n    def mkdtemp(**_):\n        time.sleep(0.5)\n        raise SystemExit('broken')\n    tempfile.mkdtemp = mkdtemp\n")
# Its status names a failed read after 1 second, and not after 12.
IMPATIENT = """
if '__file__' in globals():
    import sys
    good = read
    def read(*given, **more):
        sys.modules['__main__'].OLD = 1
        return good(*given, **more)
"""
SHORT = SET_UP.replace("sys.exit(module.main", "module.STARTS = 1; sys.exit(module.main")
# With `--no-detect`, it needs half a second between its lock and its first status, and then its first read ends it.
NEEDS_LOGS = version("9.0.0", threads="""
if '__file__' in globals():
    import sys, tempfile, time
    if '--no-detect' in sys.argv:
        read, make = None, tempfile.mkdtemp
        tempfile.mkdtemp = lambda **given: time.sleep(0.5) or make(**given)
""")
# While the file `bad` is there, its reads have an error.
MOODY = """
if '__file__' in globals():
    import os
    good = read
    def read(*given, **more):
        found = good(*given, **more)
        return {**found, 'state': 'unsupported', 'reason': 'broken'} if os.path.exists(os.path.expanduser('~/bad')) else found
"""
# The status of a program from before it had these two keys.
BEFORE = """
if '__file__' in globals():
    dump = json.dump
    json.dump = lambda what, file, **more: dump({key: each for key, each in what.items() if key not in ('process', 'worked')}, file, **more)
"""
KILLED = SET_UP.replace("sys.exit(module.main", "import os\nmodule.clear_old = lambda: os.kill(os.getpid(), 9)\nsys.exit(module.main")  # After a good update.
LATE = SET_UP.replace("sys.exit(module.main", "module.time.time = lambda: 0; sys.exit(module.main")  # Each earlier status counts as a late one.


class Systemd:
    """Run a test as on Linux, with a false systemctl that starts the real program."""

    KIND, PLATFORM, TOOL, UNITS, UNIT = "systemd", "linux", "systemctl", ".config/systemd/user", "herdr-t3-threads.service"
    FIRST = [f"list-units {UNIT}"]  # The calls of a look.
    VERBS = {"check": "list-units", "reload": "daemon-reload", "enable": "enable", "restart": "restart", "stop": "disable"}
    STRANGE = ["[Service]\nExecStart=/usr/bin/something else\n", "[Service]\n",
               "[Service]\nExecStart=/bin/sh \"-c\" \"exec \\\"$$@\\\"\" \"sh\" \"python3\" \"/a/other.py\" \"run\"\n"]

    def words(self):
        """Give the command in the unit file."""
        line = re.search("^ExecStart=(.*)$", text_of(self.unit), re.MULTILINE)[1]
        return shlex.split(line)[4:]

    def add_own_value(self):
        with open(self.unit, "a", encoding="utf-8") as file:
            file.write("# A line of the person\nEnvironment=MINE=1\n")

    def restart_by_hand(self):
        self.tool("--user", "restart", self.UNIT)

    def end_service(self):
        self.tool("--user", "disable", "--now", self.UNIT)


class Launchd:
    """Run a test as on a Mac, with a false launchctl that starts the real program. Nobody is at the screen."""

    KIND, PLATFORM, TOOL, UNITS, UNIT = "launchd", "darwin", "launchctl", "Library/LaunchAgents", "herdr-t3-threads.plist"
    USER, GUI = f"user/{os.getuid()}", f"gui/{os.getuid()}"
    # It asks for the domains, and then for a job without its file. Each `print` only reads.
    FIRST = [f"print {USER}", f"print {GUI}"] * 2 + [f"print {USER}/herdr-t3-threads"]
    VERBS = {"check": "check", "enable": "print-disabled", "restart": "bootstrap", "stop": "bootout"}
    OURS = {"Label": "herdr-t3-threads", "ProgramArguments": ["python3", "/a/sidebar.py", "run"], "KeepAlive": True}
    STRANGE = [plistlib.dumps(values).decode() for values in (
        {**OURS, "ProgramArguments": ["/usr/bin/something", "else", "run"]}, {**OURS, "ProgramArguments": ["python3", "/a/other.py", "run"]},
        {**OURS, "Label": "com.example.other"}, {**OURS, "Program": "/usr/bin/something"}, {**OURS, "ProgramArguments": "python3"}, {}, [1])]
    STRANGE += ["", "not a property list", STRANGE[0][:200]]

    def words(self):
        with open(self.unit, "rb") as file:
            return plistlib.load(file)["ProgramArguments"]

    def add_own_value(self):
        with open(self.unit, "rb") as file:
            values = plistlib.load(file)
        with open(self.unit, "wb") as file:
            plistlib.dump({**values, "Nice": 5, "EnvironmentVariables": {**values["EnvironmentVariables"], "MINE": "1"}}, file, sort_keys=False)

    def restart_by_hand(self):
        self.end_service()
        self.tool("bootstrap", self.USER, self.unit)

    def end_service(self):
        for domain in (self.USER, self.GUI):
            while self.tool("print", f"{domain}/herdr-t3-threads") == 0:
                self.tool("bootout", f"{domain}/herdr-t3-threads")
                time.sleep(0.02)


class InstallTest(SidebarTest):
    """Run install.py as the panel does."""

    def setUp(self):
        super().setUp()
        self.agent = self.core.agent()
        self.t3.thread("a", "running")
        self.record("a", self.agent)
        self.units = os.path.join(self.home, self.UNITS)
        self.unit, self.root = os.path.join(self.units, self.UNIT), os.path.join(self.home, ".local/share/herdr-t3-threads")
        self.manager, self.bin, self.proc = (os.path.join(self.home, each) for each in ("manager", "bin", "proc"))
        for folder in (self.manager, self.bin, self.proc):
            os.mkdir(folder)
        self.put_tool(f'exec "{sys.executable}" "{TEST}/false_{self.TOOL}.py" "$@"')
        self.run_as_on(self.PLATFORM)
        self.env = {**self.core.env, "HOME": self.home, "FALSE_MANAGER": self.manager, "PATH": f"{self.bin}:{os.environ['PATH']}"}
        self.addCleanup(self.end_service)

    def put_tool(self, script):
        with open(os.path.join(self.bin, self.TOOL), "w", encoding="utf-8") as file:
            file.write(f"#!/bin/sh\n{script}\n")
        os.chmod(file.name, 0o755)

    def tool(self, *words):
        self.fail_at()
        return subprocess.run([os.path.join(self.bin, self.TOOL), *words], env=self.env, capture_output=True).returncode

    def fail_at(self, *steps):
        """Let steps of the service manager fail: a name of VERBS, `once` or `then-all`."""
        with open(os.path.join(self.manager, "fail"), "w", encoding="utf-8") as file:
            file.write(" ".join(self.VERBS.get(each, each) for each in steps))

    def no(self, step):
        """Give the error of a step that fails."""
        return f"no {self.VERBS[step]} today"

    def assertInCharge(self, before):
        """The files are the ones of before, and the service manager read the unit file again."""
        self.assertEqual(self.files(), before)
        self.assertEqual(text_of(self.manager, self.UNIT), text_of(self.unit))

    def click(self, step, mod=(PROGRAM, SOURCES), code=SET_UP, **options):
        """Start one step of the panel."""
        # The computer that runs the tests can have a T3 Code. A folder of the test takes the place of /proc.
        code = code.replace("sys.exit(module.main", f"sys.modules['reader'].PROC = {self.proc!r}; sys.exit(module.main")
        code = f"import sys; sys.platform = {self.PLATFORM!r}\n{code}"
        program, files = mod
        given = json.dumps({"sources": list(files.items()), "input": {"do": step, "program": program, **options}})
        return subprocess.Popen([sys.executable, "-I", "-c", code, *(given[at:at + 100000] for at in range(0, len(given), 100000))],
                                env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def answer(self, process):
        said, errors = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, errors)
        return json.loads(said.splitlines()[-1])

    def do(self, step, *mod, **options):
        return self.answer(self.click(step, *mod, **options))

    def install(self, **options):
        answer = self.do("install", **{"data": "~/.t3", "url": None, "detect": True, **options})
        self.assertEqual(answer["state"], "ok", answer)
        return answer["service"]

    def calls(self):
        path = os.path.join(self.manager, "calls")
        return text_of(path).splitlines() if os.path.exists(path) else []

    def starts(self):
        """Tell how many times the service manager started the service."""
        return sum(line.split()[0] == self.VERBS["restart"] for line in self.calls())

    def killed_after(self, name):
        """Give the program of the panel, which ends with `kill -9` after it deletes a file or a link with this name. It deletes by the alphabet."""
        return SET_UP.replace("sys.exit(module.main", f"""import os
names, entries, unlink = os.listdir, os.scandir, os.unlink
class Sorted(list):
    __enter__, __exit__ = lambda self: self, lambda *_: None
os.listdir = lambda *given: sorted(names(*given))
os.scandir = lambda *given: Sorted(sorted(entries(*given), key=lambda each: each.name))
def kill_after(path, **more):
    unlink(path, **more)
    if os.path.basename(path) == {name!r}:
        os.kill(os.getpid(), 9)
os.unlink = kill_after
sys.exit(module.main""")

    def files(self):
        """Give each file and link of this home that the set-up can change, with its content."""
        found = {}
        for top in (self.units, self.root):
            for folder, folders, names in os.walk(top):
                folders[:] = [each for each in folders if each != "__pycache__"]
                for name in names + [each for each in folders if os.path.islink(os.path.join(folder, each))]:
                    path = os.path.join(folder, name)
                    found[os.path.relpath(path, self.home)] = os.readlink(path) if os.path.islink(path) else text_of(path)
        return found

    def programs(self):
        """Give the folder of each program that runs for this home."""
        lines = subprocess.run(["ps", "-ww", "-eo", "args="], capture_output=True, text=True).stdout.splitlines()
        return [line.split("/sidebar.py")[0].split()[-1] for line in lines if "/sidebar.py run" in line and self.home in line and "exec \"$@\"" not in line]

    def assertRows(self, *thread_ids):
        self.until(set(thread_ids), lambda: set(self.rows()))


class InstallRules(InstallTest):
    def test_one_click_shows_the_rows_and_puts_the_complete_program_there(self):
        service = self.install(url="https://t3.example.com")
        self.assertRows("a")
        self.assertEqual((service["kind"], service["version"], service["runs"], service["now"]["title"], service["is_old"]),
                         ("own", PROGRAM["version"], True, "T3 threads", False))
        self.assertEqual((service["data"], service["url"], service["detect"]), ("~/.t3", "https://t3.example.com", True))
        self.assertEqual({name: text_of(self.root, "current", name) for name in SOURCES}, SOURCES)
        self.assertEqual(self.programs(), [os.path.join(self.root, "current")])
        self.assertEqual(sorted(os.listdir(self.root)), sorted(["current", os.readlink(os.path.join(self.root, "current"))]))

    def test_a_second_click_changes_nothing_and_does_not_stop_the_program(self):
        self.install()
        before = self.files()
        self.install()
        self.assertEqual((self.files(), self.starts()), (before, 1))

    def test_two_windows_at_the_same_time_give_one_program(self):
        clicks = [self.click("install", data="~/.t3", url=None, detect=True) for _ in range(4)]
        for each in clicks:
            self.assertEqual(self.answer(each)["service"]["runs"], True)
        self.assertRows("a")
        self.assertEqual((self.starts(), len(self.programs()), len(os.listdir(self.root))), (1, 1, 2))

    def test_files_of_two_versions_are_never_installed(self):
        """This happens while somebody copies the folder of the mod."""
        _, newer = version("2.0.0", claude="# new\n")
        for files in (newer, {**SOURCES, "pi.py": SOURCES["pi.py"] + "\n"}):
            answer = self.do("install", (PROGRAM, files), data="~/.t3")
            self.assertEqual((answer["state"], answer["title"]), ("failed", "The files of the mod do not fit together"))
        self.assertEqual((self.files(), self.programs()), ({}, []))

    def full_at(self, number, comparison="=="):
        """Give the program of the panel for a disk that is full at one of the files. With `>=`, it stays full."""
        return SET_UP.replace("sys.exit(module.main", f"""
real, count = module.os.fsync, []
def fsync(file):
    count.append(file)
    if len(count) {comparison} {number}:
        raise OSError(28, "No space left on device")
    real(file)
module.os.fsync = fsync
link = module.os.symlink
def symlink(*given, **more):
    if "{comparison}" == ">=" and len(count) + 1 >= {number}:  # The next file has no space.
        raise OSError(28, "No space left on device")
    link(*given, **more)
module.os.symlink = symlink
sys.exit(module.main""")

    def test_a_full_disk_leaves_nothing_and_the_next_click_works(self):
        for number in (5, len(SOURCES) + 3):  # A file of the program, and the unit file.
            with self.subTest(number):
                answer = self.answer(self.click("install", code=self.full_at(number), data="~/.t3"))
                self.assertEqual((answer["state"], "No space left on device" in answer["reason"]), ("failed", True))
                self.assertEqual((self.files(), os.path.exists(self.root)), ({}, False))
        self.install()
        self.assertRows("a")

    def test_a_full_disk_keeps_the_old_unit_file(self):
        self.install()
        before = self.files()
        for number in (1, 2):  # The copy of the unit file, and the new one.
            with self.subTest(number):
                answer = self.answer(self.click("change", code=self.full_at(number), detect=False))
                self.assertEqual((answer["state"], "No space left" in answer["reason"], len(self.programs())), ("failed", True, 1))
                self.assertInCharge(before)

    def test_the_way_back_needs_no_space_on_the_disk(self):
        """Without this rule, a disk that is full now hides the first error, and the new options stay."""
        self.install()
        before = self.files()
        for step, mod, writes in (("change", (PROGRAM, SOURCES), 2), ("update", version("1.9.0", pi="# new\n"), len(SOURCES) + 4)):
            with self.subTest(step):
                self.fail_at("restart", "once")
                answer = self.answer(self.click(step, mod, code=self.full_at(writes + 1, ">="), **{"detect": False} if step == "change" else {}))
                self.assertIn(self.no("restart"), answer["reason"])
                self.assertInCharge(before)
                self.assertEqual(len(self.programs()), 1)

    @unittest.skipIf(os.getuid() == 0, "root can write everywhere")
    def test_the_way_back_does_not_touch_files_that_did_not_change(self):
        self.install()
        before = self.files()
        self.fail_at("restart", "once")
        os.chmod(self.root, 0o500)
        self.addCleanup(os.chmod, self.root, 0o700)
        answer = self.do("change", detect=False)
        os.chmod(self.root, 0o700)
        self.assertIn(self.no("restart"), answer["reason"])
        self.assertInCharge(before)
        self.assertEqual(len(self.programs()), 1)

    def kill_at(self, number):
        """Give the program of the panel, which ends with `kill -9` at one of the files."""
        return self.full_at(number).replace("raise OSError", "__import__('os').kill(__import__('os').getpid(), 9)\n        raise OSError")

    def test_a_kill_during_the_write_keeps_the_old_unit_file(self):
        self.install()
        before = text_of(self.unit)
        for number in (1, 2):
            with self.subTest(number):
                with self.click("change", code=self.kill_at(number), detect=False) as process:
                    process.communicate(timeout=20)
                self.assertEqual((process.returncode, text_of(self.unit)), (-9, before))
        self.assertEqual((self.do("look")["is_left"], self.do("remove")["is_left"], self.files()), (False, False, {}), "Remove takes the parts too")

    def test_remove_takes_each_part_of_a_step_that_was_killed(self):
        """The unit file can be a link. Then the parts are beside its target, and `systemctl disable` removes the link itself."""
        for number, is_link in ((1, False), (2, False), (1, True), (2, True)):
            with self.subTest(number, is_link=is_link):
                self.install()
                folder = os.path.join(self.home, "kept")
                if is_link:
                    os.mkdir(folder)
                    os.rename(self.unit, os.path.join(folder, self.UNIT))
                    os.symlink(os.path.join(folder, self.UNIT), self.unit)
                with self.click("change", code=self.kill_at(number), detect=False) as process:
                    process.communicate(timeout=20)
                answer = self.do("remove")
                self.assertEqual((process.returncode, answer["state"], self.files(), self.programs()), (-9, "ok", {}, []), answer)
                if is_link:
                    self.assertEqual(os.listdir(folder), [self.UNIT], "only the file of the person")
                    shutil.rmtree(folder)

    def test_a_copy_of_the_unit_file_that_the_person_made_stays(self):
        for step, options in (("change", {"detect": False}), ("remove", {})):
            for is_link in (False, True):
                with self.subTest(step, is_link=is_link):
                    self.install()
                    unit = self.unit
                    if is_link:
                        unit = os.path.join(self.home, self.UNIT)
                        os.rename(self.unit, unit)
                        os.symlink(unit, self.unit)
                    copies = [unit + end for end in (".old", ".new", ".old.new")]
                    for path in copies:
                        shutil.copyfile(unit, path)
                    self.assertEqual(self.do(step, **options)["state"], "ok")
                    self.assertEqual([path for path in copies if not os.path.exists(path)], [])
                    self.do("remove")
                    for path in copies:
                        os.unlink(path)

    def test_a_full_disk_does_not_bring_an_older_copy_back(self):
        """A step that was killed can leave its copy of the unit file. The next step must not use that copy."""
        self.install()
        killed = SET_UP.replace("sys.exit(module.main", "import os\nmodule.service.manager.reload = lambda: os.kill(os.getpid(), 9)\nsys.exit(module.main")
        with self.click("change", code=killed, detect=False) as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, "--no-detect" in text_of(self.unit)), (-9, True))
        answer = self.answer(self.click("change", code=self.full_at(1), url="https://t3.example.com"))
        self.assertEqual((answer["state"], "--no-detect" in text_of(self.unit)), ("failed", True))

    @unittest.skipIf(os.getuid() == 0, "root can read everywhere")
    def test_a_clean_up_that_fails_does_not_hide_the_result(self):
        self.install()
        os.chmod(self.root, 0o111)
        self.addCleanup(os.chmod, self.root, 0o700)
        self.assertEqual(self.do("change", detect=False).get("service", {}).get("detect"), False)
        self.fail_at("restart", "once")
        self.assertIn(self.no("restart"), self.do("change", detect=True)["reason"])

    def test_the_files_of_a_step_that_was_killed_can_go_away_without_an_install(self):
        with self.click("install", code=self.kill_at(len(SOURCES) + 3), data="~/.t3") as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, os.path.exists(self.unit), self.do("look")["is_left"]), (-9, False, True))
        self.assertEqual((self.do("clear")["is_left"], self.files(), os.path.exists(self.root)), (False, {}, False))

    def test_the_files_of_a_program_that_runs_in_a_terminal_stay(self):
        """A person can run the installed program without the service."""
        with self.click("install", code=self.kill_at(len(SOURCES) + 3), data="~/.t3") as process:
            process.communicate(timeout=20)
        before = self.files()
        self.start_program()
        self.assertRows("a")
        self.assertEqual((self.do("look")["is_left"], self.do("clear")["state"], self.files()), (False, "ok", before))

    def test_a_late_click_does_not_clear_the_files_of_a_new_install(self):
        self.install()
        before = self.files()
        self.do("clear")
        self.assertEqual((self.files(), len(self.programs())), (before, 1))

    def test_a_late_window_does_not_change_the_options_of_another_one(self):
        self.install(url="https://t3.example.com", detect=False)
        before = self.files()
        service = self.install(url=None, detect=True)
        self.assertEqual((service["url"], service["detect"], self.files(), self.starts()), ("https://t3.example.com", False, before, 1))

    def test_a_program_that_does_not_start_leaves_nothing(self):
        answer = self.answer(self.click("install", BROKEN, code=SHORT, data="~/.t3", detect=True))
        self.assertEqual((answer["title"], self.files(), os.path.exists(self.root)), ("The new program did not start", {}, False))

    def test_a_link_in_place_of_the_unit_file_stays_a_link(self):
        """Some people keep the files of their home in another folder, for example in a repository."""
        self.install()
        kept = os.path.join(self.home, self.UNIT)
        os.rename(self.unit, kept)
        os.symlink(kept, self.unit)
        self.assertEqual(self.do("change", detect=False)["service"]["detect"], False)
        self.assertEqual((os.readlink(self.unit), "--no-detect" in text_of(kept)), (kept, True))

    def test_an_install_that_was_killed_leaves_no_folder_after_the_next_click(self):
        killed = SET_UP.replace("sys.exit(module.main", "import os\nmodule.point_to = lambda folder: os.kill(os.getpid(), 9)\nsys.exit(module.main")
        with self.click("install", code=killed, data="~/.t3") as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, len(os.listdir(self.root)), os.path.exists(self.unit)), (-9, 1, False))
        self.install()
        self.assertEqual(len(os.listdir(self.root)), 2)
        self.assertRows("a")

    @unittest.skipIf(os.getuid() == 0, "root can write everywhere")
    def test_without_permission_the_answer_names_the_folder(self):
        for folder in (".local/share", self.UNITS.split("/")[0]):
            with self.subTest(folder):
                path = os.path.join(self.home, folder)
                os.makedirs(path, exist_ok=True)
                os.chmod(path, 0o500)
                try:
                    answer = self.do("install", data="~/.t3")
                finally:
                    os.chmod(path, 0o700)
                self.assertEqual((answer["state"], answer["title"], f"~/{folder}" in answer["reason"]), ("failed", "No permission to write", True))
                self.assertEqual((self.files(), os.path.exists(self.root)), ({}, False))

    def test_an_error_of_systemd_leaves_nothing(self):
        for verb in [each for each in ("check", "reload", "enable", "restart") if each in self.VERBS]:
            with self.subTest(verb):
                self.fail_at(verb)
                answer = self.do("install", data="~/.t3")
                self.assertEqual((answer["state"], self.no(verb) in answer["reason"]), ("failed", True))
                self.assertEqual((self.files(), self.programs(), os.path.exists(self.root)), ({}, [], False))

    def test_a_program_in_a_terminal_must_end_first(self):
        self.start_program()
        self.assertRows("a")
        answer = self.do("install", data="~/.t3")
        self.assertEqual((answer["title"], self.files()), ("The program already runs", {}))

    def test_a_service_that_another_person_wrote_stays(self):
        os.makedirs(self.units)
        for text in self.STRANGE:
            with open(self.unit, "w", encoding="utf-8") as file:
                file.write(text)
            self.assertEqual(self.do("look")["service"]["kind"], "unknown")
            for step in ("install", "remove"):
                self.assertEqual(self.do(step, data="~/.t3")["title"], "Another service has this name")
            self.assertEqual(self.files(), {f"{self.UNITS}/{self.UNIT}": text})

    def test_a_directory_without_t3_code_is_refused(self):
        self.assertEqual(self.do("install", data="~/nothing")["title"], "T3 Code not found")
        self.install()
        before = self.files()
        self.assertEqual(self.do("change", data="~/nothing")["title"], "T3 Code not found")
        self.assertEqual(self.files(), before)


class LookRules(InstallTest):
    def test_a_look_changes_nothing(self):
        shutil.rmtree(os.path.join(self.home, ".local"))
        answer = self.do("look")
        self.assertEqual((answer["service"], answer["manager"], answer["trouble"]), (None, self.KIND, None))
        self.assertEqual((self.files(), os.path.exists(os.path.join(self.home, ".local")), self.calls()), ({}, False, self.FIRST))

    def test_without_an_answer_of_the_service_manager_the_look_says_so(self):
        self.fail_at("check")
        answer = self.do("look")
        command = f"{self.TOOL} --user {self.FIRST[0]}" if self.TOOL == "systemctl" else f"{self.TOOL} {self.FIRST[0]}"
        self.assertEqual(answer["trouble"], f"{command} failed: {self.no('check')}")
        self.env["PATH"] = os.path.join(self.home, "nothing")
        answer = self.do("look")
        self.assertEqual(answer["trouble"], "", "the panel must not name a command to type")

    def test_a_look_has_an_answer_in_time_if_the_service_manager_has_none(self):
        self.addCleanup(self.put_tool, "exit 1")  # Nothing runs, and the clean-up must not wait too.
        self.put_tool('case "$1 $2" in "print "*|*" list-units") exec sleep 60;; esac')
        limit, begin = int(re.search(r'=== "look" \? (\d+)', text_of(MOD, "run.js"))[1]) / 1000, time.monotonic()
        answer = self.do("look")
        self.assertLess(time.monotonic() - begin, limit / 2 + 1, "the rest of the time is for the way to another machine")
        self.assertEqual([each["path"] for each in answer["directories"]], ["~/.t3"])
        self.assertIn("gave no answer in", answer["trouble"])

    def open_in(self, *folders):
        """Let a program have the databases in these folders open."""
        os.makedirs(os.path.join(self.proc, "41/fd"))
        for number, folder in enumerate(folders):
            os.symlink(os.path.join(folder, "userdata/statev2.sqlite"), os.path.join(self.proc, "41/fd", str(number)))

    def test_it_finds_the_default_directory_and_each_one_that_a_program_has_open(self):
        other = os.path.join(self.home, "data", "my  t3")
        os.makedirs(os.path.join(other, "userdata"))
        shutil.copy(self.t3.database, os.path.join(other, "userdata"))
        self.assertEqual(self.do("look")["directories"], [{"path": "~/.t3", "runs": False}])
        self.open_in(other, other)
        self.assertEqual(self.do("look")["directories"], [{"path": "~/.t3", "runs": False}, {"path": "~/data/my  t3", "runs": True}])
        self.assertEqual(self.do("look", data="~/data/my  t3")["directories"], [{"path": "~/data/my  t3", "runs": True}])
        self.assertEqual(self.do("look", data="~/nothing")["directories"], [])

    def test_two_names_of_one_directory_are_one(self):
        os.symlink(self.t3.data, os.path.join(self.home, "link"))
        self.env["T3CODE_HOME"] = os.path.join(self.home, "link")
        self.open_in(self.t3.data)
        self.assertEqual(self.do("look")["directories"], [{"path": "~/link", "runs": True}])


class MovesRules(InstallTest):
    def clone(self, *options, place="clone", **environment):
        """Set the service up from a clone, as an earlier version did."""
        clone = os.path.join(self.home, place)
        shutil.copytree(MOD, clone, ignore=shutil.ignore_patterns("program.json", "install.py", "__pycache__"))
        result = subprocess.run([sys.executable, os.path.join(clone, "sidebar.py"), "setup", *options], env={**self.env, **environment}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.programs(), [clone])
        return clone

    def test_the_mod_takes_over_a_service_from_a_clone_with_all_its_options(self):
        given = {"CLAUDE_CONFIG_DIR": "/a  $b 100% \"c\"", "HERMES_HOME": "/h"}
        clone = self.clone("--data", self.t3.data, "--url", "https://t3.example.com/a%20b$c", "--no-detect", **given)
        self.add_own_value()
        before, code = text_of(self.unit), {name: text_of(clone, name) for name in os.listdir(clone) if name.endswith(".py")}
        service = self.do("look")["service"]
        self.assertEqual((service["kind"], service["path"], service["runs"], service["version"], service["is_old"]), ("other", "~/clone", True, None, False))
        self.assertEqual((service["data"], service["url"], service["detect"]), ("~/.t3", "https://t3.example.com/a%20b$c", False))
        for step in ("update", "change"):
            self.do(step, detect=True)
            self.assertEqual(text_of(self.unit), before, "only the button takes a service over")
        service = self.do("install")["service"]
        self.assertEqual((service["kind"], service["runs"], service["url"], service["detect"]), ("own", True, "https://t3.example.com/a%20b$c", False))
        self.assertEqual(text_of(self.unit), before.replace(clone, os.path.join(self.root, "current")))
        self.assertEqual(self.programs(), [os.path.join(self.root, "current")])
        self.assertRows("a")
        self.assertEqual({name: text_of(clone, name) for name in code}, code)

    def test_two_clicks_take_a_service_over_one_time(self):
        self.clone()
        for each in [self.click("install") for _ in range(3)]:
            self.assertEqual(self.answer(each)["service"]["kind"], "own")
        self.assertEqual((self.starts(), self.programs()), (2, [os.path.join(self.root, "current")]))

    def test_a_clone_and_other_files_in_the_folder_of_the_program_stay(self):
        """A person can have made the clone in the same folder. The set-up must delete only what it made."""
        clone = self.clone(place=".local/share/herdr-t3-threads/mods/t3-threads")
        mine = [os.path.join(self.root, name) for name in ("README.md", "1.0-notes", "1.0.0-original")]
        for path in mine:
            with open(path, "w", encoding="utf-8") as file:
                file.write("mine")
        code = {name: text_of(clone, name) for name in os.listdir(clone) if name.endswith(".py")}
        def assert_mine():
            self.assertEqual(({name: text_of(clone, name) for name in code}, [text_of(path) for path in mine]), (code, ["mine"] * 3))
        self.fail_at("restart", "once")
        self.do("install")
        assert_mine()
        self.assertEqual(self.do("install")["service"]["kind"], "own")
        assert_mine()
        self.assertEqual(self.do("remove")["service"], None)
        assert_mine()
        self.assertEqual(sorted(os.listdir(self.root)), sorted(["mods", *map(os.path.basename, mine)]))

    def test_a_folder_of_the_person_with_a_name_like_ours_stays(self):
        """The person can also copy a folder that the panel made."""
        self.install()
        made = os.path.join(self.root, os.readlink(os.path.join(self.root, "current")))
        shutil.copytree(made, os.path.join(self.root, "1.1.0-20261230"))
        os.makedirs(os.path.join(self.root, "1.0.0-original"))
        with open(os.path.join(self.root, "1.0.0-original", "README"), "w", encoding="utf-8") as file:
            file.write("mine")
        os.mkdir(os.path.join(self.root, "1.1.0-abcdefgh"))  # Something killed a step before its first file.
        self.do("change", detect=False)
        self.assertEqual(self.do("remove")["state"], "ok")
        self.assertEqual(sorted(os.listdir(self.root)), ["1.0.0-original", "1.1.0-20261230"])

    def test_a_link_to_a_folder_of_the_person_is_not_ours(self):
        """If it were, a failed update would go back to that folder and delete the program that worked."""
        self.install()
        os.makedirs(os.path.join(self.root, "1.0.0-original"))
        with open(os.path.join(self.root, "1.0.0-original", "README"), "w", encoding="utf-8") as file:
            file.write("mine")
        os.symlink("1.0.0-original", os.path.join(self.root, "current.old"))
        before = self.files()
        self.assertEqual(self.do("update", CRASHING).get("title"), "Another file has this name")
        self.assertInCharge(before)
        self.assertRows("a")

    def test_a_link_of_the_person_to_an_empty_or_a_missing_folder_stays(self):
        os.makedirs(os.path.join(self.root, "1.0.0-original"))
        for name, target in (("current", "1.0.0-original"), ("current.old", "1.0.0-original"), ("current.new", "1.0.0-personal")):
            with self.subTest(name):
                path = os.path.join(self.root, name)
                os.symlink(target, path)
                self.assertEqual(self.do("install", data="~/.t3").get("title"), "Another file has this name")
                self.assertEqual((os.readlink(path), os.path.exists(self.unit)), (target, False))
                os.unlink(path)

    @unittest.skipIf(os.getuid() == 0, "root can read everywhere")
    def test_a_folder_whose_mark_nobody_can_read_is_not_ours(self):
        """An error here would stop each step, although the folder is not a part of the program."""
        paths = [os.path.join(self.root, f"1.0.0-person{number:02}") for number in range(5)]
        for path in paths:
            os.makedirs(path)
        mark = [os.path.join(path, ".installed") for path in paths]
        with open(mark[0], "wb") as file:
            file.write(b"\xff\xfe")
        os.mkdir(mark[1])
        with open(mark[2], "w", encoding="utf-8") as file:
            file.write("1.0.0-person02")
        for path, mode in ((mark[2], 0), (paths[3], 0), (paths[4], 0o300)):
            os.chmod(path, mode)
            self.addCleanup(os.chmod, path, 0o700)
        self.install()
        self.assertRows("a")
        for step, options in (("change", {"detect": False}), ("remove", {})):
            self.assertEqual(self.do(step, **options)["state"], "ok", step)
        self.assertEqual(sorted(os.listdir(self.root)), sorted(map(os.path.basename, paths)))

    def test_remove_ends_the_work_of_a_remove_that_was_killed(self):
        for name in ("current", "claude.py", "threads.py", ".installed"):
            with self.subTest(name):
                self.install()
                with self.click("remove", code=self.killed_after(name)) as process:
                    process.communicate(timeout=20)
                self.assertEqual((process.returncode, os.path.exists(self.root)), (-9, True))
                self.assertEqual((self.do("look")["is_left"], self.do("clear")["state"], os.path.exists(self.root)), (True, "ok", False))

    def test_a_file_of_the_person_in_the_place_of_a_link_stops_the_install(self):
        os.makedirs(self.root)
        for name in ("current", "current.new", "current.old"):
            path = os.path.join(self.root, name)
            for make in (lambda: open(path, "w").close(), lambda: os.symlink("/etc", path)):
                with self.subTest(name):
                    make()
                    answer = self.do("install", data="~/.t3")
                    self.assertEqual((answer["state"], f"~/.local/share/herdr-t3-threads/{name}" in answer.get("reason", "")), ("failed", True))
                    self.assertEqual((os.listdir(self.root), os.path.exists(self.unit)), ([name], False))
                    os.unlink(path)

    def test_a_take_over_that_fails_keeps_a_program_that_runs_from_its_real_folder(self):
        """`python3 sidebar.py setup` in the folder `current` gives the service the real folder and not the link."""
        self.install()
        real = os.path.realpath(os.path.join(self.root, "current"))
        subprocess.run([sys.executable, os.path.join(real, "sidebar.py"), "setup"], env=self.env, capture_output=True, check=True)
        for number, verb in enumerate(("restart", "check")):
            self.fail_at(verb, "once")
            self.assertEqual(self.do("install", version(f"1.9.{number}"))["state"], "failed")
            self.assertEqual((self.programs(), os.path.exists(os.path.join(real, "sidebar.py"))), ([real], True))
        self.assertEqual(self.answer(self.click("install", BROKEN, code=SHORT))["state"], "failed")
        self.assertEqual((self.programs(), os.path.exists(os.path.join(real, "sidebar.py"))), ([real], True))

    def test_a_take_over_that_fails_keeps_a_program_with_a_second_path(self):
        """If the home folder is a link, `python3 current/sidebar.py setup` gives the service the path without that link."""
        home = os.path.join(self.home, "linked-home")
        os.symlink(self.home, home)
        self.env["HOME"] = home
        self.install()
        subprocess.run([sys.executable, "current/sidebar.py", "setup"], cwd=self.root, env=self.env, capture_output=True, check=True)
        program = os.path.join(os.path.realpath(self.root), "current")
        self.assertEqual(self.programs(), [program])
        self.fail_at("restart", "once")
        self.assertEqual(self.do("install", version("1.9.0"))["state"], "failed")
        self.assertEqual((self.programs(), os.path.exists(os.path.join(program, "sidebar.py"))), ([program], True))

    def test_a_take_over_that_fails_keeps_the_link_that_a_link_of_the_person_names(self):
        self.install()
        mine = os.path.join(self.home, "mine")
        os.symlink(os.path.join(self.root, "current"), mine)
        subprocess.run([sys.executable, os.path.join(mine, "sidebar.py"), "setup"], env=self.env, capture_output=True, check=True)
        self.fail_at("restart", "once")
        self.assertEqual(self.do("install", version("1.9.0"))["state"], "failed")
        self.assertEqual((self.programs(), os.path.exists(os.path.join(mine, "sidebar.py"))), ([mine], True))

    def test_a_take_over_that_fails_keeps_the_program_that_a_link_to_its_file_names(self):
        for folder in ("the version", "current"):
            with self.subTest(folder):
                self.install()
                path, mine = os.path.join(self.root, "current"), os.path.join(self.home, "sidebar.py")
                os.symlink(os.path.join(path if folder == "current" else os.path.realpath(path), "sidebar.py"), mine)
                subprocess.run([sys.executable, mine, "setup"], env=self.env, capture_output=True, check=True)
                self.fail_at("restart", "once")
                self.assertEqual(self.do("install", version("1.9.0"))["state"], "failed")
                self.assertTrue(os.path.exists(mine), "the link of the person still leads to a program")
                self.assertRows("a")
                self.do("remove")
                os.unlink(mine)

    def test_remove_works_if_the_folder_of_the_program_is_a_link(self):
        os.makedirs(os.path.join(self.home, "big-disk"))
        os.makedirs(os.path.dirname(self.root), exist_ok=True)
        os.symlink(os.path.join(self.home, "big-disk"), self.root)
        self.install()
        self.assertEqual((self.do("remove")["state"], os.listdir(os.path.join(self.home, "big-disk")), self.programs()), ("ok", [], []))

    def test_a_take_over_that_fails_leaves_the_clone_in_charge(self):
        clone = self.clone()
        before = self.files()
        for verb in [each for each in ("reload", "enable", "restart") if each in self.VERBS]:
            with self.subTest(verb):
                self.fail_at(verb, "once")
                self.assertEqual(self.do("install")["state"], "failed")
                self.assertEqual(self.programs(), [clone])
                self.assertEqual(os.path.exists(self.root), False)
                if verb != "reload":  # systemd did not read a new file.
                    self.assertInCharge(before)
        self.assertEqual(self.files(), before)

    def test_a_take_over_that_fails_leaves_nothing_if_the_clone_has_the_name_current(self):
        clone = self.clone(place="current")
        self.fail_at("restart", "once")
        self.assertEqual(self.do("install")["state"], "failed")
        self.assertEqual((self.programs(), os.path.lexists(self.root)), ([clone], False))
        self.assertEqual(self.do("install")["state"], "ok")

    def test_a_newer_clone_is_not_replaced(self):
        clone = self.clone()
        with open(os.path.join(clone, "program.json"), "w", encoding="utf-8") as file:
            json.dump(version("99.0.0")[0], file)
        before = self.files()
        self.assertEqual(self.do("look")["service"]["is_newer"], True)
        self.assertEqual((self.do("install")["title"], self.files()), ("The other copy is newer", before))


class UpdateRules(InstallTest):
    def test_only_a_newer_mod_replaces_the_program(self):
        self.install(url="https://t3.example.com", detect=False)
        unit = text_of(self.unit)
        for number, step, has in (("1.9.0", "update", "1.9.0"), ("1.10.0", "update", "1.10.0"), ("1.9.1", "update", "1.10.0"), ("1.9.1", "install", "1.10.0")):
            with self.subTest(number, step=step):
                service = self.do(step, version(number, sidebar=f"\n# {number}\n"))["service"]
                self.assertEqual((service["version"], service["runs"], service["is_old"]), (has, True, False))
                self.assertIn(f"# {has}\n", text_of(self.root, "current", "sidebar.py"))
                self.assertEqual((len(self.programs()), len(os.listdir(self.root)), text_of(self.unit)), (1, 2, unit))
        self.assertRows("a")
        self.assertEqual(self.starts(), 3, "the older mod did not stop the program")

    def test_other_files_with_the_same_version_wait_for_a_click(self):
        """Without this rule, two apps with different files replace the program of each other."""
        self.install()
        before, mod = self.files(), version(PROGRAM["version"], pi="# mine\n")
        self.do("update", mod)
        self.assertEqual(self.files(), before)
        self.do("install", mod)
        self.assertIn("# mine\n", text_of(self.root, "current", "pi.py"))

    def test_an_update_never_installs(self):
        self.assertEqual((self.do("update", version("9.0.0"), data="~/.t3")["service"], self.files()), (None, {}))

    def test_two_windows_with_a_newer_mod_update_one_time(self):
        self.install()
        for each in [self.click("update", version("1.9.0", pi="# new\n")) for _ in range(3)]:
            self.assertEqual(self.answer(each)["service"]["version"], "1.9.0")
        self.assertEqual((self.starts(), len(self.programs())), (2, 1))

    def test_an_update_that_fails_goes_back_to_the_program_that_worked(self):
        self.install()
        before = self.files()
        for verb in [each for each in ("reload", "enable") if each in self.VERBS]:
            with self.subTest(verb):
                self.fail_at(verb)
                self.assertEqual(self.do("update", version("1.9.0", pi="# new\n"))["state"], "failed")
                self.assertEqual(len(self.programs()), 1)
                self.assertInCharge(before)
        self.assertRows("a")

    def test_a_new_program_that_ends_at_once_gives_way_to_the_one_that_worked(self):
        self.install()
        before = self.files()
        for mod, code in ((BROKEN, SHORT), (CRASHING, SET_UP)):
            answer = self.answer(self.click("update", mod, code=code))
            self.assertEqual((answer["state"], answer.get("title")), ("failed", "The new program did not start"))
            self.assertInCharge(before)
            self.assertRows("a")
        self.assertEqual(self.do("look")["service"]["version"], PROGRAM["version"])
        first, *others = text_of(self.manager, "started").splitlines()
        self.assertEqual(others[1::2], [first] * 2, "the link goes back before the service starts the program again")

    def test_a_slow_first_read_that_fails_is_not_a_good_update(self):
        self.install()
        before = self.files()
        self.assertEqual(self.do("update", SLOW).get("title"), "The new program did not start")
        self.assertInCharge(before)
        self.assertRows("a")

    def test_a_wait_for_herdr_is_not_the_first_read(self):
        """If Herdr ends the old rows late, the new program did not read T3 Code yet."""
        self.install()
        self.assertRows("a")
        before, self.core.slow = self.files(), 3
        self.assertEqual(self.do("update", CRASHING).get("title"), "The new program did not start")
        self.assertInCharge(before)
        self.assertEqual(len(self.programs()), 1)

    def test_a_wait_for_herdr_that_is_too_long_goes_back(self):
        """Nobody knows then if the new program works, so the one that worked must stay."""
        self.install()
        self.assertRows("a")
        before = self.files()
        for seconds, limit in ((4, 2.5), (4, 5)):  # At the limit, the program waits, or its first read is not complete.
            with self.subTest(limit):
                self.core.slow = seconds
                answer = self.answer(self.click("update", SLOW, code=SET_UP.replace("sys.exit(module.main", f"module.STARTS = {limit}; sys.exit(module.main")))
                self.assertEqual((answer["state"], "Waiting for old rows" in answer["reason"]), ("failed", limit < seconds), answer)
                self.assertInCharge(before)
                self.core.slow = 0
                # The program that worked starts again. It has no status before it has its lock.
                self.until("T3 threads", lambda: (self.do("look")["service"]["now"] or {}).get("title"))

    def test_an_earlier_version_in_a_tab_does_not_end_the_wait_for_the_first_read(self):
        self.install()
        before = self.files()
        tab = self.core.run(["sh", "-c", "sleep 60", "sidebar.py"], labels={"herdr.tab": "x"}).facts["address"]
        folder = os.path.join(self.home, ".local/state/herdr-t3-threads/sidebar-other")
        os.mkdir(folder)
        with open(os.path.join(folder, "lock"), "w", encoding="utf-8") as lock:
            lock.write(tab)
            lock.flush()
            fcntl.flock(lock, fcntl.LOCK_EX)
            answer = self.answer(self.click("update", CRASHING, code=SET_UP.replace("sys.exit(module.main", "module.STARTS = 4; sys.exit(module.main")))
        self.assertEqual((answer["state"], "An earlier version still runs" in answer.get("reason", "")), ("failed", True), answer)
        self.assertInCharge(before)

    def test_a_new_program_that_cannot_read_t3_code_gives_way_to_the_one_that_can(self):
        self.install()
        before = self.files()
        for reason, change in (("Cannot read T3 Code: ValueError: broken", "raise ValueError('broken')"),
                               ("T3 Code version not supported", "return {**good(*given, **more), 'state': 'unsupported', 'reason': 'broken'}")):
            with self.subTest(reason):
                mod = version("9.0.0", threads=IMPATIENT.replace("return good(*given, **more)", change))
                answer = self.answer(self.click("update", mod, code=SET_UP.replace("sys.exit(module.main", "module.STARTS = 3; sys.exit(module.main")))
                self.assertEqual((answer["state"], reason in answer.get("reason", "")), ("failed", True), answer)
                self.assertInCharge(before)
                self.assertRows("a")

    @unittest.skipIf(os.getuid() == 0, "root can read everywhere")
    def test_a_directory_that_the_program_cannot_read_is_not_kept(self):
        mod = version(PROGRAM["version"], threads=IMPATIENT)
        self.assertEqual(self.do("install", mod, data="~/.t3", url=None, detect=True)["state"], "ok")
        self.assertRows("a")
        before, other = self.files(), os.path.join(self.home, "other")
        shutil.copytree(self.t3.data, other)
        os.chmod(os.path.join(other, "userdata", "statev2.sqlite"), 0)
        answer = self.answer(self.click("change", mod, data="~/other", code=SET_UP.replace("sys.exit(module.main", "module.STARTS = 3; sys.exit(module.main")))
        self.assertEqual((answer["state"], "Cannot read T3 Code" in answer.get("reason", "")), ("failed", True), answer)
        self.assertInCharge(before)
        self.assertRows("a")

    def test_a_first_install_does_not_wait_for_herdr(self):
        """There is no program to go back to, and the panel shows why the new one waits."""
        self.core.broken = lambda method: True
        service = self.install()
        self.assertEqual((service["runs"], service["now"]["title"]), (True, "No answer from Herdr"))

    def test_an_update_that_was_killed_does_not_lose_the_program_that_worked(self):
        self.install()
        before = self.files()
        killed = SET_UP.replace("sys.exit(module.main", "import os\nmodule.service.start = lambda *given, **more: os.kill(os.getpid(), 9)\nsys.exit(module.main")
        for again, code in ((CRASHING, SET_UP), (version("9.1.0", threads="\nif '__file__' in globals():\n    read = None\n"), SET_UP), ((version("9.2.0", pi="# new\n")[0], SOURCES), SET_UP)):
            with self.subTest(again[0]["version"]):
                with self.click("update", CRASHING, code=killed) as process:
                    process.communicate(timeout=20)
                self.assertEqual((process.returncode, self.answer(self.click("update", again, code=code))["state"]), (-9, "failed"))
                self.assertInCharge(before)
                self.assertEqual(len(self.programs()), 1)
        with self.click("update", CRASHING, code=killed) as process:
            process.communicate(timeout=20)
        self.assertEqual((self.do("update", version("9.3.0"))["service"]["version"], len(os.listdir(self.root))), ("9.3.0", 2))

    def test_after_a_good_update_that_was_killed_the_way_back_is_to_the_new_program(self):
        """The link to the version before it is still there."""
        for step, mod, options in (("update", CRASHING, {}), ("change", (PROGRAM, SOURCES), {"detect": False})):
            with self.subTest(step):
                self.install()
                with self.click("update", version("1.9.0"), code=KILLED) as process:
                    process.communicate(timeout=20)
                self.assertEqual((process.returncode, os.path.lexists(os.path.join(self.root, "current.old"))), (-9, True))
                self.fail_at(*["restart", "once"] if step == "change" else [])
                self.assertEqual(self.do(step, mod, **options)["state"], "failed")
                self.assertEqual((self.do("look")["service"]["version"], len(self.programs()), len(os.listdir(self.root))), ("1.9.0", 1, 2))
                self.assertRows("a")
                self.do("remove")

    def test_a_later_error_does_not_change_which_program_worked_last(self):
        """An update worked and was killed, and then its program had an error. The way back is to that program."""
        self.install()
        with self.click("update", version("1.9.0", threads=MOODY), code=KILLED) as process:
            process.communicate(timeout=20)
        with open(os.path.join(self.home, "bad"), "w", encoding="utf-8"):
            # The program reads every 5 seconds.
            self.until("T3 Code version not supported", lambda: self.do("look")["service"]["now"]["title"], seconds=10)
        self.restart_by_hand()  # Also a new process of that program does not forget it.
        # It has no status before it has its lock.
        self.until("T3 Code version not supported", lambda: (self.do("look")["service"]["now"] or {}).get("title"))
        self.assertEqual(self.do("update", CRASHING)["state"], "failed")
        self.assertEqual((self.do("look")["service"]["version"], len(self.programs()), len(os.listdir(self.root))), ("1.9.0", 1, 2))
        os.unlink(os.path.join(self.home, "bad"))
        self.assertRows("a")

    def test_a_program_that_only_had_errors_is_not_the_one_that_worked_last(self):
        """Something killed its update while it had an error. The way back is to the version before it."""
        self.install()
        before = self.files()
        with open(os.path.join(self.home, "bad"), "w", encoding="utf-8"):
            pass
        with self.click("update", version("1.9.0", threads=MOODY), code=SET_UP.replace("sys.exit(module.main", """import os
def confirm(*_):
    while module.sidebar.saved_status(module.sidebar.folder_here())["now"]["title"] != "T3 Code version not supported":
        module.time.sleep(0.05)
    os.kill(os.getpid(), 9)
module.confirm = confirm
sys.exit(module.main""")) as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, self.do("look")["service"]["version"]), (-9, "1.9.0"))
        self.assertEqual(self.do("update", CRASHING)["state"], "failed")
        self.assertInCharge(before)
        self.assertRows("a")

    def test_the_clean_up_deletes_the_link_to_the_earlier_version_before_its_folder(self):
        """If not, a kill between the two leaves a link to nothing, and a later way back can use it."""
        self.install()
        with self.click("update", version("1.9.0"), code=self.killed_after("claude.py")) as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, os.path.lexists(os.path.join(self.root, "current.old"))), (-9, False))

    def test_a_program_that_ends_without_a_status_is_not_the_earlier_one(self):
        self.install()
        before = self.files()
        code = SET_UP.replace("sys.exit(module.main", "module.time.time = lambda: 0; module.STARTS = 2; sys.exit(module.main")
        self.assertEqual(self.answer(self.click("update", SILENT, code=code))["state"], "failed")
        self.assertInCharge(before)

    def test_a_late_status_of_the_earlier_program_says_nothing_about_the_new_one(self):
        """The earlier program can write its status after the step began, and just before systemd ends it."""
        self.install()
        self.assertEqual(self.answer(self.click("update", CRASHING, code=LATE))["state"], "failed")
        for number in range(1, 6):
            mod = version(f"1.9.{number}", pi="# new\n")
            self.assertEqual(self.answer(self.click("update", mod, code=LATE))["state"], "ok")

    def test_a_status_of_the_earlier_process_says_nothing_about_the_new_options(self):
        """The folder is the same, so only the process is different."""
        self.do("install", NEEDS_LOGS, data="~/.t3", url=None, detect=True)
        self.assertRows("a")
        before = self.files()
        self.assertEqual(self.answer(self.click("change", NEEDS_LOGS, code=LATE, detect=False))["state"], "failed")
        self.assertInCharge(before)
        self.assertRows("a")
        self.assertEqual(self.answer(self.click("change", NEEDS_LOGS, code=LATE, url="https://t3.example.com"))["state"], "ok")

    def test_the_lock_can_have_the_name_of_the_earlier_process_for_a_moment(self):
        """The new process has the lock before it writes its name there."""
        self.do("install", NEEDS_LOGS, data="~/.t3", url=None, detect=True)
        self.assertRows("a")
        before = self.files()
        code = LATE.replace("sys.exit(module.main", """
sidebar, confirm = module.sidebar, module.confirm
def with_old_name(*given):
    names, owner_of = [sidebar.saved_status(sidebar.folder_here())["process"]], sidebar.owner_of
    sidebar.owner_of = lambda path: names.pop() if names else owner_of(path)
    confirm(*given)
module.confirm = with_old_name
sys.exit(module.main""")
        self.assertEqual(self.answer(self.click("change", NEEDS_LOGS, code=code, detect=False))["state"], "failed")
        self.assertInCharge(before)

    def test_a_program_whose_status_does_not_name_its_process_still_works(self):
        mod = version("1.0.5", reader=BEFORE)
        self.do("install", mod, data="~/.t3", url=None, detect=True)
        self.assertRows("a")
        self.assertNotIn("process", json.loads(text_of(self.folder, "status.json")))
        answer = self.do("change", mod, url="https://t3.example.com")
        self.assertEqual((answer["state"], answer["service"]["version"]), ("ok", "1.0.5"))
        with self.click("update", version("1.0.6", reader=BEFORE), code=KILLED) as process:
            process.communicate(timeout=20)
        self.assertEqual(self.do("update", CRASHING)["state"], "failed")
        self.assertEqual(self.do("look")["service"]["version"], "1.0.6")
        self.assertEqual(self.do("update", version("1.1.5"))["service"]["version"], "1.1.5")
        self.assertRows("a")

    def test_the_person_sees_the_first_error_and_not_one_of_the_way_back(self):
        self.install()
        before = self.files()
        self.fail_at("enable", "then-all")
        self.assertIn(self.no("enable"), self.do("change", detect=False)["reason"])
        self.assertEqual(self.files(), before)

    def test_an_update_that_was_killed_before_the_restart_ends_the_next_time(self):
        self.install()
        killed = SET_UP.replace("sys.exit(module.main", "import os\nmodule.service.start = lambda *given, **more: os.kill(os.getpid(), 9)\nsys.exit(module.main")
        with self.click("update", version("1.9.0", pi="# new\n"), code=killed) as process:
            process.communicate(timeout=20)
        service = self.do("look", version("1.9.0", pi="# new\n"))["service"]
        self.assertEqual((service["version"], service["is_old"]), ("1.9.0", True))
        service = self.do("update", version("1.9.0", pi="# new\n"))["service"]
        self.assertEqual((service["is_old"], len(self.programs()), len(os.listdir(self.root))), (False, 1, 2))
        self.assertRows("a")

    def test_a_change_of_one_option_keeps_the_others_and_the_files(self):
        self.install(url="https://t3.example.com")
        for options, words in (({"detect": False}, ["--url", "https://t3.example.com", "--no-detect"]), ({"url": None}, ["--no-detect"]), ({"detect": True}, [])):
            with self.subTest(options):
                # An older mod can change the options of a newer program, but not its files.
                self.assertEqual(self.do("change", version("0.1.0", pi="# old\n"), **options)["service"]["version"], PROGRAM["version"])
                self.assertEqual(self.words()[3:], ["--data", self.t3.data, *words])
        self.assertRows("a")


class RemoveRules(InstallTest):
    def test_remove_leaves_no_unit_no_files_and_no_rows_but_keeps_the_records(self):
        self.install()
        self.assertRows("a")
        records = os.path.join(self.home, ".local/state/herdr-t3-threads")
        self.assertEqual(self.do("remove")["service"], None)
        self.assertRows()
        self.assertEqual((self.files(), os.path.exists(self.root), self.programs()), ({}, False, []))
        self.assertEqual(json.loads(text_of(records, "a.json"))["terminal"], self.agent)
        self.assertEqual(self.do("remove")["service"], None, "a second click is not an error")

    def test_a_remove_that_fails_keeps_the_program(self):
        self.install()
        before = self.files()
        self.fail_at("stop")
        self.assertEqual((self.do("remove")["state"], self.files(), len(self.programs())), ("failed", before, 1))
        if "reload" in self.VERBS:  # Now the service ends, but systemd does not read the folder again. The files must not stay.
            self.fail_at("reload")
            self.assertEqual((self.do("remove")["state"], self.files(), self.programs()), ("failed", {}, []))
        self.fail_at()
        self.assertEqual(self.do("remove")["state"], "ok")

    def test_the_command_also_removes_the_files(self):
        self.install()
        result = subprocess.run([sys.executable, os.path.join(self.root, "current/sidebar.py"), "remove"], env=self.env, capture_output=True, text=True)
        self.assertEqual((result.returncode, self.files(), os.path.exists(self.root)), (0, {}, False), result.stderr)


class OnMac(Launchd, InstallTest):
    """What only launchd does."""

    LABEL = "herdr-t3-threads"

    def values(self):
        with open(self.unit, "rb") as file:
            return plistlib.load(file)

    def job(self, domain):
        """Give what the false launchd says about the job, or None."""
        result = subprocess.run([os.path.join(self.bin, self.TOOL), "print", f"{domain}/{self.LABEL}"], env=self.env, capture_output=True, text=True)
        return result.stdout if result.returncode == 0 else None

    def command(self, word, folder=None):
        """Run a command of the installed program, or of the one in another folder."""
        result = subprocess.run([sys.executable, os.path.join(folder or os.path.join(self.root, "current"), "sidebar.py"), word], env=self.env, capture_output=True, text=True)
        return result.stdout + result.stderr

    def test_the_property_list_starts_the_program_after_each_login_and_each_end(self):
        self.env.update(HERMES_HOME="/a  <b> & \"c\" 'd' $e", XDG_RUNTIME_DIR="/run of mine", UNKNOWN="x")
        self.install()
        values = self.values()
        self.assertEqual((values["Label"], values["RunAtLoad"], values["KeepAlive"], values["LimitLoadToSessionType"]), (self.LABEL, True, True, ["Aqua", "Background"]))
        self.assertEqual(values["EnvironmentVariables"], {"HC_SESSION": "test", "HC_TERMINAL_SOCKET": self.core.path, "HERMES_HOME": self.env["HERMES_HOME"], "XDG_RUNTIME_DIR": "/run of mine"})
        self.assertEqual(values["ProgramArguments"][1:], [os.path.join(self.root, "current/sidebar.py"), "run", "--data", self.t3.data])
        self.assertIn("starts now and after each login at the screen.", self.command("setup"))

    def test_a_person_at_the_screen_gets_the_job_in_the_domain_of_the_screen(self):
        self.tool("login")
        self.install()
        self.assertRows("a")
        self.assertEqual((bool(self.job(self.GUI)), self.job(self.USER)), (True, None))
        self.assertEqual(self.do("change", detect=False)["service"]["runs"], True)
        self.assertEqual((len(self.programs()), self.do("remove")["service"], self.job(self.GUI), self.programs()), (1, None, None, []))

    def test_a_later_login_at_the_screen_leaves_one_job_and_one_program(self):
        """The set-up was over SSH. At the login, launchd loads the file a second time, in the other domain."""
        self.install()
        self.assertRows("a")
        self.tool("login")
        self.until(None, lambda: self.job(self.USER), seconds=10)
        self.until(True, lambda: self.do("look")["service"]["runs"])
        self.assertTrue(self.job(self.GUI))
        self.assertEqual(len(self.programs()), 1)
        self.assertRows("a")
        self.do("remove")
        self.assertEqual((self.job(self.GUI), self.programs(), self.files()), (None, [], {}))

    def test_after_a_restart_without_a_login_the_panel_says_so_and_can_start_it(self):
        self.install()
        self.assertEqual(self.do("look")["service"]["waits"], False)
        self.tool("reboot")
        self.until(False, lambda: self.do("look")["service"]["runs"])
        self.assertEqual(self.do("look")["service"]["waits"], True)
        said = self.command("status")
        start = re.search(r"To start it now: launchctl (bootstrap .*)", said)
        self.assertTrue(start, said)
        self.assertEqual(self.tool(*shlex.split(start[1])), 0, "the command in the text must work")
        self.assertRows("a")
        self.tool("reboot")
        self.assertEqual(self.do("install")["service"]["runs"], True)
        self.assertRows("a")

    def test_a_program_that_ended_is_not_a_job_that_waits_for_a_login(self):
        self.install()
        os.kill(int(json.loads(text_of(self.folder, "status.json"))["process"].split()[1]), 9)
        self.until(False, lambda: self.do("look")["service"]["runs"])
        self.assertEqual(self.do("look")["service"]["waits"], False)
        self.assertIn("It starts again in a few seconds", self.command("status"))

    def test_a_look_and_the_status_work_if_launchd_gives_no_answer(self):
        """The program does not run, because the Mac restarted."""
        self.install()
        self.tool("reboot")
        self.until(False, lambda: self.do("look")["service"]["runs"])
        launchctl = text_of(self.bin, self.TOOL).split("\n", 1)[1]
        self.addCleanup(self.put_tool, launchctl)  # The clean-up of the service needs it.
        # The third one never ends, and a look waits 1 second for it here.
        for script, trouble in ((launchctl, "no check today"), (None, ""), ("exec sleep 60", "gave no answer")):
            with self.subTest(trouble):
                self.fail_at("check")
                self.put_tool(script or "")
                env = self.env
                if script is None:
                    os.unlink(os.path.join(self.bin, self.TOOL))
                    self.env = {**env, "PATH": self.bin}
                answer = self.do("look", code=SET_UP.replace("sys.exit(module.main", "module.LOOK = 1; sys.exit(module.main"))
                self.assertEqual((answer["state"], answer["service"]["kind"], answer["service"]["waits"]), ("ok", "own", False), answer)
                self.assertIn(trouble, answer["trouble"])
                self.assertIn("The program does not run", self.command("status"))
                self.env = env

    def test_a_job_whose_file_somebody_deleted_must_go_away_before_an_install(self):
        """The running program can be newer, and without its file nothing can go back to it. Thus the panel first asks to delete it."""
        self.install()
        self.assertRows("a")
        os.unlink(self.unit)
        before = self.files(), self.programs(), self.job(self.USER)
        answer = self.do("install", version("0.9.0"), data="~/.t3")
        self.assertEqual((answer["state"], "Delete them" in answer["text"]), ("failed", True), answer)
        self.assertEqual((self.files(), self.programs(), self.job(self.USER)), before)
        self.assertEqual(self.do("look")["is_left"], True)
        self.assertEqual(self.do("clear")["is_left"], False)
        self.assertEqual((self.job(self.USER), self.programs(), self.files()), (None, [], {}))
        self.install()
        self.assertRows("a")

    def test_a_job_without_its_file_that_does_not_end_keeps_its_program(self):
        self.install()
        os.unlink(self.unit)
        before = self.files()
        self.fail_at("stop")
        self.assertIn(self.no("stop"), self.command("remove"))
        self.assertEqual((self.files(), len(self.programs())), (before, 1))
        answer = self.do("clear")
        self.assertEqual((answer["state"], self.no("stop") in answer["reason"], self.files()), ("failed", True, before), answer)
        self.fail_at()
        self.assertIn("The program stopped", self.command("remove"))
        self.assertEqual((self.job(self.USER), self.programs(), self.files()), (None, [], {}))

    def test_a_slow_launchd_does_not_make_a_look_or_the_status_fail(self):
        self.install()
        self.tool("reboot")
        self.until(False, lambda: self.do("look")["service"]["runs"])
        launchctl = text_of(self.bin, self.TOOL).split("\n", 1)[1]
        self.put_tool("sleep 0.9\n" + launchctl)
        begin = time.monotonic()
        answer = self.do("look", code=SET_UP.replace("sys.exit(module.main", "module.LOOK = sys.modules['launchd'].WAITS = 1; sys.exit(module.main"))
        self.assertEqual((answer["state"], answer["service"]["kind"]), ("ok", "own"))
        self.assertLess(time.monotonic() - begin, 3, "the limit is for all questions together")
        # launchd gives three answers, and then none.
        self.put_tool(f'echo >> "{self.home}/asked"; [ $(wc -l < "{self.home}/asked") -le 3 ] || exit 1\n{launchctl}')
        self.assertIn("The program does not run", self.command("status"))
        self.put_tool(launchctl)

    def test_a_first_look_has_one_limit_for_all_questions(self):
        """There is no service yet, so a look also asks for a job without its file. Here launchd never answers that question."""
        launchctl = text_of(self.bin, self.TOOL).split("\n", 1)[1]
        self.addCleanup(self.put_tool, launchctl)  # The clean-up of the service needs it.
        self.put_tool(f'[ "$2" != {self.USER}/{self.LABEL} ] || exec sleep 60\n[ -e "{self.home}/asked" ] || {{ touch "{self.home}/asked"; sleep 2.5; }}\n{launchctl}')
        begin = time.monotonic()
        answer = self.do("look", code=SET_UP.replace("sys.exit(module.main", "module.LOOK = sys.modules['launchd'].WAITS = 4.5; sys.exit(module.main"))
        self.assertEqual((answer["state"], answer["trouble"], answer["service"]), ("ok", None, None))
        self.assertLess(time.monotonic() - begin, 6.5, "two limits need 7 seconds")

    def test_an_install_waits_longer_for_launchd_than_a_look(self):
        launchctl = text_of(self.bin, self.TOOL).split("\n", 1)[1]
        self.put_tool(f'echo >> "{self.home}/asked"; [ $(wc -l < "{self.home}/asked") -gt 5 ] || sleep 0.5\n{launchctl}')
        self.install(code=SET_UP.replace("sys.exit(module.main", "module.LOOK = sys.modules['launchd'].WAITS = 1; sys.exit(module.main"))
        self.assertRows("a")
        self.put_tool(launchctl)

    def test_a_clean_up_says_that_launchd_gave_an_error(self):
        """Without an answer about the job, its program can still run. Thus the files stay for the next click."""
        code = SET_UP.replace("sys.exit(module.main", "import os\nmodule.service.start = lambda *_, **__: os.kill(os.getpid(), 9)\nsys.exit(module.main")
        with self.click("install", code=code, data="~/.t3") as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, self.do("look")["is_left"]), (-9, True))
        before, launchctl = self.files(), text_of(self.bin, self.TOOL).split("\n", 1)[1]
        self.put_tool(f'[ "$2" != {self.USER}/{self.LABEL} ] || {{ echo "no print today" >&2; exit 5; }}\n{launchctl}')
        answer = self.do("clear")
        self.assertEqual((answer["state"], "no print today" in answer.get("reason", ""), self.files()), ("failed", True, before), answer)
        self.put_tool(launchctl)
        self.assertEqual((self.do("clear")["is_left"], self.files()), (False, {}))

    def test_a_job_that_did_not_end_after_a_failed_install_goes_away_with_remove(self):
        self.fail_at("stop")
        answer = self.answer(self.click("install", BROKEN, code=SHORT, data="~/.t3"))
        self.assertEqual((answer["state"], self.files(), bool(self.job(self.USER))), ("failed", {}, True))
        self.fail_at()
        self.do("remove")
        self.assertEqual(self.job(self.USER), None)

    def test_the_commands_do_not_change_a_file_that_a_person_made(self):
        os.makedirs(self.units)
        for text in self.STRANGE:
            with open(self.unit, "w", encoding="utf-8") as file:
                file.write(text)
            for word in ("setup", "remove"):
                with self.subTest(word, text=text):
                    self.assertIn("did not make", self.command(word, MOD))
                    self.assertEqual((text_of(self.unit), self.starts()), (text, 0))

    def test_a_change_waits_for_a_program_that_ends_slowly(self):
        """launchd says at once that the job ends, and refuses the new job until it ended."""
        self.answer(self.click("install", version("1.9.0", reader="\nif '__file__' in globals():\n    import atexit, time\n    atexit.register(time.sleep, 1)\n"), data="~/.t3"))
        answer = self.do("change", detect=False)
        self.assertEqual((answer["state"], answer["service"]["detect"], len(self.programs())), ("ok", False, 1), answer)

    def test_a_job_of_another_file_with_our_label_stays(self):
        os.makedirs(self.units)
        mine = os.path.join(self.units, "mine.plist")
        with open(mine, "wb") as file:
            plistlib.dump({"Label": self.LABEL, "ProgramArguments": ["/bin/sleep", "60"], "KeepAlive": True, "LimitLoadToSessionType": "Background"}, file)
        self.assertEqual(self.tool("bootstrap", self.USER, mine), 0)
        before = self.files(), self.job(self.USER)
        answer = self.do("install", data="~/.t3")
        self.assertEqual((answer["state"], "mine.plist" in answer["reason"]), ("failed", True), answer)
        self.assertIn("nothing to remove", self.command("remove", MOD))
        self.assertEqual((self.files(), self.job(self.USER)), before)

    def test_a_job_that_somebody_switched_off_starts_after_a_click(self):
        with open(os.path.join(self.manager, "disabled"), "w", encoding="utf-8") as file:
            file.write(self.LABEL)
        self.install()
        self.assertRows("a")

    def test_a_binary_property_list_is_still_ours_and_keeps_the_values_of_the_person(self):
        """`defaults write` and `plutil` can write this form."""
        self.install()
        with open(self.unit, "wb") as file:
            plistlib.dump({**plistlib.loads(text_of(self.manager, self.UNIT).encode()), "Nice": 13, "Mine": "<&"}, file, fmt=plistlib.FMT_BINARY)
        self.assertEqual(self.do("look")["service"]["kind"], "own")
        with open(self.unit, "rb") as file:
            before = file.read()
        self.fail_at("restart", "once")
        self.assertIn(self.no("restart"), self.do("change", detect=False)["reason"])
        with open(self.unit, "rb") as file:
            self.assertEqual(file.read(), before, "the way back changes no byte")
        self.assertEqual(self.do("change", detect=False)["service"]["detect"], False)
        self.assertEqual([self.values()[name] for name in ("Nice", "Mine")], [13, "<&"])
        self.assertEqual((self.do("remove")["service"], self.files()), (None, {}))

    def test_the_panel_shows_the_error_of_a_program_that_does_not_start(self):
        """macOS has no journal, so a file has the errors. It goes away with the program."""
        log = os.path.join(self.home, ".local/state/herdr-t3-threads/service.log")
        answer = self.answer(self.click("install", BROKEN, code=SHORT, data="~/.t3"))
        self.assertEqual((answer["title"], answer["reason"], os.path.exists(log)), ("The new program did not start", "broken", False))
        self.install()
        self.assertTrue(os.path.exists(log))
        self.do("remove")
        self.assertFalse(os.path.exists(log))

    def test_the_file_with_the_errors_does_not_grow_without_an_end(self):
        self.install()
        log = os.path.join(self.home, ".local/state/herdr-t3-threads/service.log")
        for size, stays in ((1000, True), (200000, False)):
            with self.subTest(size):
                with open(log, "w", encoding="utf-8") as file:
                    file.write("x" * size)
                self.restart_by_hand()
                self.until(True, lambda: self.do("look")["service"]["runs"])
                self.assertEqual(os.path.getsize(log) >= size, stays)

    def test_the_program_finds_the_socket_of_herdr_core_without_a_variable(self):
        """The places are the ones of herdr-core 0.1.23 on macOS."""
        for given, path in (({}, ".local/state/herdr-core/default/default.sock"), ({"HC_SESSION": "work"}, ".local/state/herdr-core/work/work.sock"),
                            ({"XDG_STATE_HOME": f"{self.home}/state"}, "state/herdr-core/default/default.sock"),
                            ({"XDG_RUNTIME_DIR": f"{self.home}/run", "HC_SESSION": "work"}, "run/herdr-core/work.sock")):
            with self.subTest(given):
                env = {**{name: each for name, each in self.env.items() if not name.startswith(("HC_", "XDG_"))}, **given}
                said = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {MOD!r}); import service; print(service.socket_of_core())"], env=env, capture_output=True, text=True)
                self.assertEqual(said.stdout.strip(), os.path.join(self.home, path), said.stderr)

    def test_the_service_uses_the_name_of_python_that_an_update_of_homebrew_keeps(self):
        real, link = os.path.join(self.home, "Cellar/python3.13"), os.path.join(self.home, "brew/python3")
        for path in (real, link):
            os.makedirs(os.path.dirname(path))
        os.symlink(sys.executable, real)
        os.symlink(real, link)
        code = "import sys; sys.path.insert(0, {!r}); import launchd; launchd.PYTHONS = {!r}; sys.executable = {!r}; print(launchd.python())"
        for own, expected in ((real, link), ("/bin/sh", "/bin/sh")):
            said = subprocess.run([sys.executable, "-c", code.format(MOD, ("/no/such/python3", link), own)], capture_output=True, text=True)
            self.assertEqual(said.stdout.strip(), expected, said.stderr)

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_without_proc_a_look_finds_a_directory_that_a_program_has_open(self):
        self.proc = os.path.join(self.home, "no-proc")
        other = os.path.join(self.home, "data", "my  t3 é 教")
        os.makedirs(os.path.join(other, "userdata"))
        shutil.copy(self.t3.database, os.path.join(other, "userdata"))
        code = "import sys, time; file = open(sys.argv[1]); print(flush=True); time.sleep(60)"
        process = subprocess.Popen([sys.executable, "-c", code, os.path.join(other, "userdata/statev2.sqlite")], stdout=subprocess.PIPE)
        for each in (process.stdout.close, process.wait, process.kill):
            self.addCleanup(each)
        process.stdout.readline()
        # lsof gives the path without links, and the folder for temporary files can have a link in its path.
        self.assertIn(os.path.realpath(other), [os.path.realpath(os.path.expanduser(each["path"].replace("~", self.home))) for each in self.do("look")["directories"] if each["runs"]])


class Files(unittest.TestCase):
    def test_program_json_fits_the_files(self):
        """If this fails, run `python3 test/program_json.py VERSION` with a higher version."""
        self.assertEqual(PROGRAM["files"], digests())
        self.assertEqual({name[:-3] for name in os.listdir(MOD) if name.endswith(".py")}, set(FILES))

    def test_an_old_python_says_its_version(self):
        result = subprocess.run([sys.executable, "-c", LOAD.replace("(3, 9)", "(99, 0)")], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr), (1, "Python %d.%d is too old\n" % sys.version_info[:2]))


# Each rule is good for both service managers.
for rules in (InstallRules, LookRules, MovesRules, UpdateRules, RemoveRules):
    for manager in (Systemd, Launchd):
        name = f"{rules.__name__[:-5]}With{manager.__name__}"
        globals()[name] = type(name, (manager, rules), {"__module__": __name__})
del rules, manager, name
# They have no tests, or not the ones of a service manager.
del SidebarTest, InstallTest, InstallRules, LookRules, MovesRules, UpdateRules, RemoveRules


if __name__ == "__main__":
    unittest.main()
