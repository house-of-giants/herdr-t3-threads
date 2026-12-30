import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest

from program_json import FILES, digests
from test_reader import MOD
from test_sidebar import SidebarTest

TEST = os.path.dirname(os.path.abspath(__file__))
UNIT = "herdr-t3-threads.service"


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


class InstallTest(SidebarTest):
    """Run install.py as the panel does, with a false systemctl that starts the real program."""

    def setUp(self):
        super().setUp()
        self.agent = self.core.agent()
        self.t3.thread("a", "running")
        self.record("a", self.agent)
        self.units = os.path.join(self.home, ".config/systemd/user")
        self.unit, self.root = os.path.join(self.units, UNIT), os.path.join(self.home, ".local/share/herdr-t3-threads")
        self.systemd, self.bin, self.proc = (os.path.join(self.home, each) for each in ("systemd", "bin", "proc"))
        for folder in (self.systemd, self.bin, self.proc):
            os.mkdir(folder)
        with open(os.path.join(self.bin, "systemctl"), "w", encoding="utf-8") as file:
            file.write(f'#!/bin/sh\nexec "{sys.executable}" "{TEST}/false_systemctl.py" "$@"\n')
        os.chmod(file.name, 0o755)
        self.env = {**self.core.env, "HOME": self.home, "FALSE_SYSTEMD": self.systemd, "PATH": f"{self.bin}:{os.environ['PATH']}"}
        self.addCleanup(self.systemctl, "disable", "--now", UNIT)

    def systemctl(self, *words):
        self.fail_at()
        subprocess.run([os.path.join(self.bin, "systemctl"), "--user", *words], env=self.env, check=True)

    def fail_at(self, *verbs):
        with open(os.path.join(self.systemd, "fail"), "w", encoding="utf-8") as file:
            file.write(" ".join(verbs))

    def assertInCharge(self, before):
        """The files are the ones of before, and systemd read the unit file again."""
        self.assertEqual(self.files(), before)
        self.assertEqual(text_of(self.systemd, UNIT), text_of(self.unit))

    def click(self, step, mod=(PROGRAM, SOURCES), code=SET_UP, **options):
        """Start one step of the panel."""
        # The computer that runs the tests can have a T3 Code. A folder of the test takes the place of /proc.
        code = code.replace("sys.exit(module.main", f"sys.modules['reader'].PROC = {self.proc!r}; sys.exit(module.main")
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

    def calls(self, verb=""):
        path = os.path.join(self.systemd, "calls")
        return [line for line in text_of(path).splitlines() if line.startswith(verb)] if os.path.exists(path) else []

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


class Install(InstallTest):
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
        self.assertEqual((self.files(), len(self.calls("restart"))), (before, 1))

    def test_two_windows_at_the_same_time_give_one_program(self):
        clicks = [self.click("install", data="~/.t3", url=None, detect=True) for _ in range(4)]
        for each in clicks:
            self.assertEqual(self.answer(each)["service"]["runs"], True)
        self.assertRows("a")
        self.assertEqual((len(self.calls("restart")), len(self.programs()), len(os.listdir(self.root))), (1, 1, 2))

    def test_files_of_two_versions_are_never_installed(self):
        """This happens while somebody copies the folder of the mod."""
        _, newer = version("2.0.0", claude="# new\n")
        for files in (newer, {**SOURCES, "pi.py": SOURCES["pi.py"] + "\n"}):
            answer = self.do("install", (PROGRAM, files), data="~/.t3")
            self.assertEqual((answer["state"], answer["title"]), ("failed", "The files of the mod do not fit together"))
        self.assertEqual((self.files(), self.programs()), ({}, []))

    def full_at(self, number):
        """Give the program of the panel for a disk that is full at one of the files."""
        return SET_UP.replace("sys.exit(module.main", f"""
real, count = module.os.fsync, []
def fsync(file):
    count.append(file)
    if len(count) == {number}:
        raise OSError(28, "No space left on device")
    real(file)
module.os.fsync = fsync
sys.exit(module.main""")

    def test_a_full_disk_leaves_nothing_and_the_next_click_works(self):
        for number in (5, len(SOURCES) + 2):  # A file of the program, and the unit file.
            with self.subTest(number):
                answer = self.answer(self.click("install", code=self.full_at(number), data="~/.t3"))
                self.assertEqual((answer["state"], "No space left on device" in answer["reason"]), ("failed", True))
                self.assertEqual((self.files(), os.path.exists(self.root)), ({}, False))
        self.install()
        self.assertRows("a")

    def test_a_full_disk_keeps_the_old_unit_file(self):
        self.install()
        before = self.files()
        answer = self.answer(self.click("change", code=self.full_at(1), detect=False))
        self.assertEqual((answer["state"], len(self.programs())), ("failed", 1))
        self.assertInCharge(before)

    def test_a_kill_during_the_write_keeps_the_old_unit_file(self):
        self.install()
        before = text_of(self.unit)
        with self.click("change", code=self.full_at(1).replace("raise OSError", "__import__('os').kill(__import__('os').getpid(), 9)\n        raise OSError"), detect=False) as process:
            process.communicate(timeout=20)
        self.assertEqual((process.returncode, text_of(self.unit)), (-9, before))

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
        for folder in (".local/share", ".config"):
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
        for verb in ("list-units", "daemon-reload", "enable", "restart"):
            with self.subTest(verb):
                self.fail_at(verb)
                answer = self.do("install", data="~/.t3")
                self.assertEqual((answer["state"], f"no {verb} today" in answer["reason"]), ("failed", True))
                self.assertEqual((self.files(), self.programs(), os.path.exists(self.root)), ({}, [], False))

    def test_a_program_in_a_terminal_must_end_first(self):
        self.start_program()
        self.assertRows("a")
        answer = self.do("install", data="~/.t3")
        self.assertEqual((answer["title"], self.files()), ("The program already runs", {}))

    def test_a_service_that_another_person_wrote_stays(self):
        os.makedirs(self.units)
        for text in ("[Service]\nExecStart=/usr/bin/something else\n", "[Service]\n", "[Service]\nExecStart=/bin/sh \"-c\" \"exec \\\"$$@\\\"\" \"sh\" \"python3\" \"/a/other.py\" \"run\"\n"):
            with open(self.unit, "w", encoding="utf-8") as file:
                file.write(text)
            self.assertEqual(self.do("look")["service"]["kind"], "unknown")
            for step in ("install", "remove"):
                self.assertEqual(self.do(step, data="~/.t3")["title"], "Another service has this name")
            self.assertEqual(self.files(), {f".config/systemd/user/{UNIT}": text})

    def test_a_directory_without_t3_code_is_refused(self):
        self.assertEqual(self.do("install", data="~/nothing")["title"], "T3 Code not found")
        self.install()
        before = self.files()
        self.assertEqual(self.do("change", data="~/nothing")["title"], "T3 Code not found")
        self.assertEqual(self.files(), before)


class Look(InstallTest):
    def test_a_look_changes_nothing(self):
        shutil.rmtree(os.path.join(self.home, ".local"))
        answer = self.do("look")
        self.assertEqual((answer["service"], answer["has_systemd"]), (None, True))
        self.assertEqual((self.files(), os.path.exists(os.path.join(self.home, ".local")), self.calls()), ({}, False, [f"list-units {UNIT}"]))

    def test_without_systemd_the_answer_says_so(self):
        self.env["PATH"] = os.path.join(self.home, "nothing")
        self.assertEqual(self.do("look")["has_systemd"], False)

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


class Moves(InstallTest):
    def clone(self, *options, **environment):
        """Set the service up from a clone, as an earlier version did."""
        clone = os.path.join(self.home, "clone")
        shutil.copytree(MOD, clone, ignore=shutil.ignore_patterns("program.json", "install.py", "__pycache__"))
        result = subprocess.run([sys.executable, os.path.join(clone, "sidebar.py"), "setup", *options], env={**self.env, **environment}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.programs(), [clone])
        return clone

    def test_the_mod_takes_over_a_service_from_a_clone_with_all_its_options(self):
        given = {"CLAUDE_CONFIG_DIR": "/a  $b 100% \"c\"", "HERMES_HOME": "/h"}
        clone = self.clone("--data", self.t3.data, "--url", "https://t3.example.com/a%20b$c", "--no-detect", **given)
        with open(self.unit, "a", encoding="utf-8") as file:
            file.write("# A line of the person\nEnvironment=MINE=1\n")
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

    def test_a_take_over_that_fails_leaves_the_clone_in_charge(self):
        clone = self.clone()
        before = self.files()
        for verb in ("daemon-reload", "enable", "restart"):
            with self.subTest(verb):
                self.fail_at(verb, "once")
                self.assertEqual(self.do("install")["state"], "failed")
                self.assertEqual(self.programs(), [clone])
                self.assertEqual(os.path.exists(self.root), False)
                if verb != "daemon-reload":  # systemd did not read a new file.
                    self.assertInCharge(before)
        self.assertEqual(self.files(), before)

    def test_a_newer_clone_is_not_replaced(self):
        clone = self.clone()
        with open(os.path.join(clone, "program.json"), "w", encoding="utf-8") as file:
            json.dump(version("99.0.0")[0], file)
        before = self.files()
        self.assertEqual(self.do("look")["service"]["is_newer"], True)
        self.assertEqual((self.do("install")["title"], self.files()), ("The other copy is newer", before))


class Update(InstallTest):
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
        self.assertEqual(len(self.calls("restart")), 3, "the older mod did not stop the program")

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
        self.assertEqual((len(self.calls("restart")), len(self.programs())), (2, 1))

    def test_an_update_that_fails_goes_back_to_the_program_that_worked(self):
        self.install()
        before = self.files()
        for verb in ("daemon-reload", "enable"):
            with self.subTest(verb):
                self.fail_at(verb)
                self.assertEqual(self.do("update", version("1.9.0", pi="# new\n"))["state"], "failed")
                self.assertEqual(len(self.programs()), 1)
                self.assertInCharge(before)
        self.assertRows("a")

    def test_the_person_sees_the_first_error_and_not_one_of_the_way_back(self):
        self.install()
        before = self.files()
        self.fail_at("enable", "then-all")
        self.assertIn("no enable today", self.do("change", detect=False)["reason"])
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
        for options, words in (({"detect": False}, '"--url" "https://t3.example.com" "--no-detect"\n'), ({"url": None}, '"--no-detect"\n'), ({"detect": True}, f'"{self.t3.data}"\n')):
            with self.subTest(options):
                # An older mod can change the options of a newer program, but not its files.
                self.assertEqual(self.do("change", version("0.1.0", pi="# old\n"), **options)["service"]["version"], PROGRAM["version"])
                self.assertIn(words, text_of(self.unit))
        self.assertRows("a")


class Remove(InstallTest):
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
        self.fail_at("disable")
        self.assertEqual((self.do("remove")["state"], self.files(), len(self.programs())), ("failed", before, 1))
        # Now the service ends, but systemd does not read the folder again. The files must not stay.
        self.fail_at("daemon-reload")
        self.assertEqual((self.do("remove")["state"], self.files(), self.programs()), ("failed", {}, []))
        self.fail_at()
        self.assertEqual(self.do("remove")["state"], "ok")

    def test_the_command_also_removes_the_files(self):
        self.install()
        result = subprocess.run([sys.executable, os.path.join(self.root, "current/sidebar.py"), "remove"], env=self.env, capture_output=True, text=True)
        self.assertEqual((result.returncode, self.files(), os.path.exists(self.root)), (0, {}, False), result.stderr)


class Files(unittest.TestCase):
    def test_program_json_fits_the_files(self):
        """If this fails, run `python3 test/program_json.py VERSION` with a higher version."""
        self.assertEqual(PROGRAM["files"], digests())
        self.assertEqual({name[:-3] for name in os.listdir(MOD) if name.endswith(".py")}, set(FILES))

    def test_an_old_python_says_its_version(self):
        result = subprocess.run([sys.executable, "-c", LOAD.replace("(3, 9)", "(99, 0)")], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr), (1, "Python %d.%d is too old\n" % sys.version_info[:2]))


del SidebarTest, InstallTest  # They have no tests.


if __name__ == "__main__":
    unittest.main()
