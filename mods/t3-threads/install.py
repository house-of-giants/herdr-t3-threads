"""Install, change and remove the program of the sidebar, for the panel.

The panel sends this file, the other files of the program, and one object with these keys:

  do       look    say what is on this machine, and change nothing
           install  turn the rows on. This also takes over a service that runs from another folder
           update   replace the files if they are older than the ones of the panel. This installs nothing new
           change   use other options, with the files that are there
           remove   remove the service and the files
  program  the content of program.json: the version, and the SHA-256 of each file
  data, url, detect  the options of `sidebar.py setup`. `look` uses `data` too

The files go to a new folder below PROGRAM of service.py. Then `current`, a link, changes to that folder
in one step. The service runs `current/sidebar.py`. Thus it never runs a part of a program.

The answer is one JSON line. `state` is `ok`, or `failed` with a `title`, a `text` and a `reason`.
"""
import contextlib
import glob
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time

import reader
import service
import sidebar

FAILED = "Could not change the sidebar rows"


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
    """Give the data directories that the programs of this person have open now. Only Linux can tell."""
    found = set()
    for path in glob.iglob(f"{reader.PROC}/[0-9]*/fd/*"):
        try:
            target = os.readlink(path)
        except OSError:
            continue  # The program ended, or it is of another person.
        if target.endswith("/userdata/statev2.sqlite"):
            found.add(os.path.dirname(os.path.dirname(target)))
    return found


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


def service_here(version):
    """Say what the service is and what its program does now, or give None if there is no service."""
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
    if owner and re.fullmatch(r"t[0-9][0-9a-z]*", owner):
        now = {"state": "error", "title": "An earlier version still runs",
               "text": f"It is in terminal {owner} of Herdr on this machine. Close that terminal. This version then starts by itself."}
    data = options_in(command)["data"]
    return {"kind": "own" if is_own else "other", "path": short(folder), "version": have, **options_in(command),
            "data": short(data) if data else None, "runs": bool(owner), "now": now, "problem": saved.get("problem"),
            "is_newer": number_of(have) > number_of(version),
            # The second case is an update that ended before the new program started.
            "is_old": is_own and (number_of(have) < number_of(version) or bool(owner) and saved.get("program") != os.path.realpath(folder))}


def look(given):
    try:
        service.check()
        systemd = None
    except SystemExit as error:
        systemd = str(error)
    # `service_here` changes the environment, so it is last.
    return {"state": "ok", "has_systemd": systemd is None, "systemd": systemd, "directories": directories(given.get("data")),
            "service": service_here(given["program"]["version"])}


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
    """Let `current` name a folder, in one step. With None, remove it."""
    if folder is None:
        if os.path.lexists(current()):
            os.unlink(current())
        return
    new = current() + ".new"
    if os.path.lexists(new):
        os.unlink(new)
    os.symlink(folder, new)
    os.replace(new, current())


def put(program, files):
    """Write the files to a new folder, and give its name. Nothing uses the folder before it is complete."""
    root = os.path.dirname(current())
    os.makedirs(root, exist_ok=True)
    folder = tempfile.mkdtemp(prefix=f"{program['version']}-", dir=root)
    try:
        for name, text in {**files, "program.json": json.dumps(program)}.items():
            with open(os.path.join(folder, name), "w", encoding="utf-8", newline="") as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return os.path.basename(folder)


def clear_old():
    """Remove each folder that `current` does not name: earlier versions, and folders of an install that did not end."""
    root = os.path.dirname(current())
    with contextlib.suppress(OSError):  # What stays goes away the next time.
        keep = os.readlink(current()) if os.path.lexists(current()) else None
        for name in os.listdir(root):
            if name not in ("current", keep):
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)
        if not keep:
            os.rmdir(root)


def wait_for_read(begin):
    """Wait a short time for the first read of the new program. `setup` does the same."""
    session, end = sidebar.folder_here(), time.monotonic() + sidebar.WAIT
    while time.monotonic() < end:
        now = sidebar.saved_status(session).get("now") or {}
        if sidebar.owner_of(os.path.join(session, "lock")) and now.get("since", 0) >= begin and now.get("title") != "Starting":
            break
        time.sleep(0.1)


def change(given, files):
    """Do `install`, `update` or `change`. Do nothing if all of it is already there and runs."""
    text = service.unit_text()
    command = service.command_in(text) if text is not None else None
    here = service_here(given["program"]["version"])
    if text is not None and not command:
        raise Failed("Another service has this name", "This panel did not make it, so it does not change it. Rename or remove the file first.", here["path"])
    if given["do"] != "install" and (not here or here["kind"] != "own"):
        return  # Only a click on the button installs something, or takes a service over.
    if given["do"] == "update" and not here["is_old"]:
        return  # Another window was faster.
    if not here and sidebar.owner_of(os.path.join(sidebar.folder_here(), "lock")):
        raise Failed("The program already runs", "Somebody started it in a terminal. End it there with Ctrl+C. Then turn the rows on here.", "")
    if here and here["kind"] == "other" and here["is_newer"]:
        raise Failed("The other copy is newer", "The program in that folder is newer than this mod. Update the mod first.", here["path"])
    if given.get("data") and not is_data(os.path.abspath(os.path.expanduser(given["data"]))):
        raise Failed("T3 Code not found", f"There is no T3 Code data in {reader.clean(given['data'])}.", "")
    has_files = given["do"] == "change" or bool(here and here["kind"] == "own" and here["is_newer"]) or is_there(given["program"], files)
    before = os.readlink(current()) if os.path.islink(current()) else None
    words = with_options(command[3:] if command else [], given)
    new = [sys.executable, os.path.join(current(), "sidebar.py"), "run", *words]
    unit = service.with_command(text, new) if text is not None else service.unit(new, os.environ)
    if has_files and unit == text and here["runs"] and not here["is_old"]:
        return
    begin = time.time()
    try:
        if not has_files:
            check_files(given["program"], files)
            point_to(put(given["program"], files))
        service.start(unit, undo=lambda: point_to(before))
    finally:
        clear_old()
    wait_for_read(begin)


def do(given, files):
    if given["do"] == "look":
        return look(given)
    if given["do"] == "remove":
        if service.unit_text() is not None and not service.command_in(service.unit_text()):
            raise Failed("Another service has this name", "This panel did not make it, so it does not remove it.", short(service.unit_path()))
        service.remove()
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
        answer = {"state": "failed", "title": FAILED, "text": "systemd on this machine gave an error.", "reason": reader.clean(str(error))}
    except PermissionError as error:
        answer = {"state": "failed", "title": "No permission to write", "text": "Your user on this machine cannot write here. Change that, then try again.",
                  "reason": reader.clean(short(str(error.filename or error)))}
    except OSError as error:
        answer = {"state": "failed", "title": FAILED, "text": "This machine could not write or read a file.", "reason": reader.clean(str(error))}
    print(json.dumps(answer))
    return 0
