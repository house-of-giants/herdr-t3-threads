"""Install, change and remove the program of the sidebar, for the panel.

The panel sends this file, the other files of the program, and one object with these keys:

  do       look    say what is on this machine, and change nothing
           install  turn the rows on. This also takes over a service that runs from another folder
           update   replace the files if they are older than the ones of the panel. This installs nothing new
           change   use other options, with the files that are there
           remove   remove the service and the files
           clear    remove the files that stay after a step that something killed. A service keeps its files
  program  the content of program.json: the version, and the SHA-256 of each file
  data, url, detect  the options of `sidebar.py setup`. `look` uses `data` too

The files go to a new folder below PROGRAM of service.py. Then `current`, a link, changes to that folder
in one step. The service runs `current/sidebar.py`. Thus it never runs a part of a program.

The answer is one JSON line. `state` is `ok`, or `failed` with a `title`, a `text` and a `reason`.
The panel puts the name of the machine in the place of "this machine".
"""
import contextlib
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import reader
import service
import sidebar

FAILED = "Could not change the sidebar rows"
STARTS = 20  # Seconds for the first read of a new program, which gives an answer or an error in 12. After that, the earlier one comes back.
LOOK = 8  # Seconds to wait for systemd or launchd during a look. The panel waits 20 for the full look, also on another machine.


class Failed(Exception):
    """A step failed, or the program refuses it. The arguments are the title, the text and the reason."""


def current():
    return os.path.join(os.path.expanduser(service.PROGRAM), "current")


def short(path):
    """Give a path as the person writes it."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def number_of(version):
    """Give a version as numbers, so that 1.10.0 is newer than 1.9.0. A program without a version is the oldest."""
    return [int(part) for part in re.findall(r"\d+", version or "")]


def version_in(folder):
    try:
        with open(os.path.join(folder, "program.json"), encoding="utf-8") as file:
            version = json.load(file)["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return version if isinstance(version, str) else None


def options_in(words):
    """Give the options in the command of a service."""
    after = lambda name: next((value for each, value in zip(words, words[1:]) if each == name), None)
    return {"data": after("--data"), "url": after("--url"), "detect": "--no-detect" not in words}


def with_options(words, given):
    """Give the words after `run` with the options that are in `given`. An option that this file does not know stays."""
    rest, values = [], iter(words)
    for word in values:
        if word in ("--data", "--url") and word[2:] in given:
            next(values, None)
        elif word != "--no-detect" or "detect" not in given:
            rest.append(word)
    for name in ("data", "url"):
        if given.get(name):
            value = os.path.abspath(os.path.expanduser(given[name])) if name == "data" else given[name]
            rest += [f"--{name}", value]
    return rest + (["--no-detect"] if given.get("detect") is False else [])


def is_data(folder):
    """Tell if a folder is the data directory of T3 Code. An old version has only the old database."""
    return any(os.path.exists(os.path.join(folder, "userdata", name)) for name in ("statev2.sqlite", "state.sqlite"))


def open_data():
    """Give the data directories that the programs of this person have open now."""
    paths = []
    if os.path.exists(reader.PROC):
        for path in glob.iglob(f"{reader.PROC}/[0-9]*/fd/*"):
            with contextlib.suppress(OSError):  # The program ended, or it is of another person.
                paths.append(os.readlink(path))
    else:
        with contextlib.suppress(OSError, subprocess.SubprocessError):  # The person can still type the directory.
            paths = [line[1:] for line in reader.ask("lsof", "-w", "-n", "-P", "-u", str(os.getuid()), "-Fn").splitlines() if line[:1] == "n"]
    return {os.path.dirname(os.path.dirname(path)) for path in paths if path.endswith("/userdata/statev2.sqlite")}


def directories(data):
    """Give each data directory of T3 Code that is certain, as (path, does T3 Code have it open). `data` is the choice of the person."""
    live = {os.path.realpath(each) for each in open_data()}
    places = [data] if data else [os.environ.get("T3CODE_HOME"), "~/.t3", *sorted(live)]
    found = {}
    for place in filter(None, places):
        path = os.path.abspath(os.path.expanduser(place))
        if is_data(path):
            found.setdefault(os.path.realpath(path), path)
    return [{"path": short(path), "runs": real in live} for real, path in found.items()]


def is_earlier(owner):
    """Tell if the first version of the program has the lock. It ran in a tab, and wrote the address of its terminal."""
    return bool(owner and re.fullmatch(r"t[0-9][0-9a-z]*", owner))


def service_here(version, answer=0):
    """Say what the service is and what its program does now, or give None if there is no service.

    `answer` is the number of seconds to wait for systemd or launchd. With 0, do not ask if the service waits for a login.
    """
    text = service.unit_text()
    if text is None:
        return None
    command = service.command_in(text)
    if not command:
        return {"kind": "unknown", "path": short(service.unit_path())}
    folder = os.path.dirname(command[1])
    is_own, have = folder == current(), version_in(folder)
    service.use_environment()
    session = sidebar.folder_here()
    saved, owner = sidebar.saved_status(session), sidebar.owner_of(os.path.join(session, "lock"))
    now = saved.get("now") if owner else None
    if is_earlier(owner):
        now = {"state": "error", "title": "An earlier version still runs",
               "text": f"It is in terminal {owner} of Herdr on this machine. Close that terminal. This version then starts by itself."}
    data = options_in(command)["data"]
    return {"kind": "own" if is_own else "other", "path": short(folder), "version": have, **options_in(command),
            "data": short(data) if data else None, "runs": bool(owner),
            "waits": bool(answer) and not owner and service.manager.is_waiting(answer), "now": now, "problem": saved.get("problem"),
            "is_newer": number_of(have) > number_of(version),
            # The second case is an update that ended before the new program started.
            "is_old": is_own and (number_of(have) < number_of(version) or bool(owner) and saved.get("program") != os.path.realpath(folder))}


def said(error):
    """Give an error as one line for the panel, which shows no Markdown."""
    return reader.clean(str(error)).replace("`", "")


def is_left(answer=0):
    """Tell if files of a set-up are there that nothing uses. A person can run them in a terminal, without a service.

    On a Mac, a job whose file somebody deleted is such a thing too, also while its program runs. `answer` is the number
    of seconds to wait for launchd. With 0, do not ask for that job.
    """
    try:
        if answer and service.unit_text() is None and service.manager.is_loaded(answer):
            return True
        return (service.unit_text() is None and not sidebar.owner_of(os.path.join(sidebar.folder_here(), "lock"))
                and bool(service.installed() or service.parts(os.path.realpath(service.unit_path()))))
    except (OSError, SystemExit):
        return False  # Nobody can list the folder, or launchd gives no answer.


def stop_left():
    """End a job that launchd still has although its file is gone. It starts a program that is not there again and again."""
    if service.manager.is_loaded():
        service.manager.stop()


def look(given):
    begin, rest = time.monotonic(), 0
    try:
        service.check(LOOK)
        trouble, rest = None, max(LOOK - (time.monotonic() - begin), 0.1)  # LOOK is the limit for all questions together.
    except SystemExit as error:
        # Without systemd, the message is about the command line, and the panel has its own text.
        trouble = said(error) if service.manager.is_here() else ""
    # `service_here` changes the environment, so it is last.
    return {"state": "ok", "manager": service.manager.KIND, "trouble": trouble, "directories": directories(given.get("data")),
            "is_left": is_left(rest), "service": service_here(given["program"]["version"], rest)}


def check_files(program, files):
    """Refuse files of two versions. This happens while somebody copies the folder of the mod."""
    for name, digest in program["files"].items():
        if hashlib.sha256(files.get(name, "").encode()).hexdigest() != digest:
            raise Failed("The files of the mod do not fit together", "Copy the full folder of the mod again. Then try again.",
                         f"{name} is not the file of version {program['version']}.")


def is_there(program, files):
    """Tell if `current` has exactly these files."""
    try:
        for name, text in {**files, "program.json": json.dumps(program)}.items():
            with open(os.path.join(current(), name), encoding="utf-8", newline="") as file:
                if file.read() != text:
                    return False
    except (OSError, ValueError):
        return False
    return True


def point_to(folder):
    """Let `current` name a folder, in one step. `current.old` keeps the earlier name, because the way back must not need space on the disk.

    If `current.old` is there, something killed an earlier step, and `change` found no complete read of the program after it. Thus it stays.
    """
    if os.path.lexists(current()) and not os.path.lexists(current() + ".old"):
        os.symlink(os.readlink(current()), current() + ".old")
    if os.path.lexists(current() + ".new"):
        os.unlink(current() + ".new")
    os.symlink(folder, current() + ".new")
    os.replace(current() + ".new", current())


def has_worked():
    """Tell if the program in `current` is the last one that had a complete read. It can have an error now. The status stays after its end."""
    saved = sidebar.saved_status(sidebar.folder_here())
    # The status of an earlier version has no `worked`. Then only its last state can tell.
    worked = saved.get("worked") or saved and sidebar.has_read(saved["now"]) and saved.get("program")
    return worked == os.path.realpath(current())


def point_back():
    if os.path.lexists(current() + ".old"):
        os.replace(current() + ".old", current())


def put(program, files):
    """Write the files to a new folder, and give its name. Nothing uses the folder before it is complete."""
    root = os.path.dirname(current())
    os.makedirs(root, exist_ok=True)
    folder = tempfile.mkdtemp(prefix=f"{program['version']}-", dir=root)
    try:
        for name, text in {service.MARK: os.path.basename(folder), **files, "program.json": json.dumps(program)}.items():
            with open(os.path.join(folder, name), "w", encoding="utf-8", newline="") as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
    except BaseException:
        service.tried(service.delete_folder, folder)
        raise
    return os.path.basename(folder)


def clear_old():
    """Remove what the service does not use: earlier versions, and all files of an install that failed or did not end."""
    command = service.command_in(service.unit_text() or "")
    # The path in the service can also be the real folder, or go through a link of the person. Thus compare where the paths end.
    used = os.path.dirname(os.path.realpath(command[1])) if command else None
    for path in service.installed():
        if os.path.realpath(path) != used or os.path.basename(path) in service.LINKS[1:]:
            service.tried(service.delete, [path])  # What stays goes away the next time.
    service.delete([])


def confirm(begin, has_earlier):
    """Wait for the first read of the new program. If the program does not start, or if it ends, give an error.

    If there is an earlier program, only a complete read permits to delete it. An error or a wait for Herdr is not a read.
    """
    session, end, seen = sidebar.folder_here(), time.monotonic() + STARTS, False
    status, before = "", None
    while time.monotonic() < end:
        saved, owner = sidebar.saved_status(session), sidebar.owner_of(os.path.join(session, "lock"))
        now = saved.get("now") or {}
        # The earlier program can write a status just before systemd ends it. Thus also compare the folder and the process.
        # The status of an earlier version does not name its process. After a crash, no process has the lock.
        is_new = (now.get("since", 0) >= begin and saved.get("program") == os.path.realpath(current())
                  and (not owner or saved.get("process", owner) == owner))
        if is_new and now["title"] == sidebar.CRASHED or seen and not owner:
            break
        if owner and (is_new or is_earlier(owner)):  # The service waits for the end of the first version.
            seen = True
            if is_earlier(owner):
                now = dict(zip(("state", "title", "text"), sidebar.earlier_version(owner)))
            is_starting = now["title"] == sidebar.STARTING
            # For a moment, the lock of a new process still names the earlier one. Thus two looks must see the same process.
            if owner == before and (sidebar.has_read(now) or not is_starting and not has_earlier):
                return
            status = "" if is_starting else f"{now['title']}: {now['text']}"
        before = owner
        time.sleep(0.05)
    else:
        if status:
            raise Failed("The new program did not start", f"It did not read T3 Code in {STARTS} seconds, so this machine is as it was before.", said(status))
    raise Failed("The new program did not start", "It ended or gave no answer, so this machine is as it was before.", said(service.manager.reason()))


def change(given, files):
    """Do `install`, `update` or `change`. Do nothing if all of it is already there and runs."""
    text = service.unit_text()
    command = service.command_in(text) if text is not None else None
    here = service_here(given["program"]["version"])
    if text is not None and not command:
        raise Failed("Another service has this name", "This panel did not make it, so it does not change it. Rename or remove the file first.", here["path"])
    if given["do"] != "install" and (not here or here["kind"] != "own"):
        return  # Only a click on the button installs something, or takes a service over.
    if given["do"] == "install" and here and "detect" in given:
        return  # The panel saw no service, but another window was faster. Its options must stay.
    if given["do"] == "update" and not here["is_old"]:
        return  # Another window was faster.
    if not here and service.manager.is_loaded():
        raise Failed("The program runs without its service", "The file of its service is gone. Click Delete them below. Then turn the rows on again.", short(service.unit_path()))
    if not here and sidebar.owner_of(os.path.join(sidebar.folder_here(), "lock")):
        raise Failed("The program already runs", "Somebody started it in a terminal. End it there with Ctrl+C. Then turn the rows on here.", "")
    if here and here["kind"] == "other" and here["is_newer"]:
        raise Failed("The other copy is newer", "The program in that folder is newer than this mod. Update the mod first.", here["path"])
    if given.get("data") and not is_data(os.path.abspath(os.path.expanduser(given["data"]))):
        raise Failed("T3 Code not found", f"There is no T3 Code data in {reader.clean(given['data'])}.", "")
    has_files = given["do"] == "change" or bool(here and here["kind"] == "own" and here["is_newer"]) or is_there(given["program"], files)
    words = with_options(command[3:] if command else [], given)
    new = [service.manager.python(), os.path.join(current(), "sidebar.py"), "run", *words]
    unit = service.manager.with_command(text, new) if text is not None else service.unit(new, os.environ)
    if has_files and unit == text and here["runs"] and not here["is_old"]:
        return
    for path in (os.path.join(os.path.dirname(current()), name) for name in service.LINKS):
        if os.path.lexists(path) and not service.is_ours(path):
            raise Failed("Another file has this name", "This panel did not make it, so it does not change it. Rename or remove the file first.", short(path))
    if has_worked() and os.path.lexists(current() + ".old"):
        service.tried(os.unlink, current() + ".old")  # Something killed an earlier step after its new program worked.
    begin = time.time()
    try:
        if not has_files:
            check_files(given["program"], files)
            point_to(put(given["program"], files))
        service.start(unit, undo=point_back, confirm=lambda: confirm(begin, text is not None))
    except BaseException:
        service.tried(point_back)  # A step before `start` can fail too.
        raise
    finally:
        service.tried(clear_old)


def do(given, files):
    if given["do"] == "look":
        return look(given)
    if given["do"] == "remove":
        if service.unit_text() is not None and not service.command_in(service.unit_text()):
            raise Failed("Another service has this name", "This panel did not make it, so it does not remove it.", short(service.unit_path()))
        service.remove()
        return look(given)
    if given["do"] == "clear":
        with service.alone():
            if service.unit_text() is None:  # Another window can have installed the program in the meantime.
                stop_left()  # After an error here, the program can still run, so its files must stay.
            if is_left():
                service.delete(service.parts(os.path.realpath(service.unit_path())) + service.installed())
        return look(given)
    service.check()
    with service.alone():
        change(given, files)
    return look(given)


def main(given, sources):
    try:
        answer = do(given, dict(sources))
    except Failed as error:
        answer = dict(zip(("state", "title", "text", "reason"), ("failed", *error.args)))
    except SystemExit as error:
        answer = {"state": "failed", "title": FAILED, "text": f"{service.manager.KIND} on this machine gave an error.", "reason": said(error)}
    except PermissionError as error:
        answer = {"state": "failed", "title": "No permission to write", "text": "Your user cannot write this file or folder on this machine. Change its permissions, then try again.",
                  "reason": reader.clean(short(str(error.filename or error)))}
    except OSError as error:
        answer = {"state": "failed", "title": FAILED, "text": "This machine could not write or read a file.", "reason": reader.clean(str(error))}
    print(json.dumps(answer))
    return 0
