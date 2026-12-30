"""Make a service for sidebar.py. The computer starts it after each login, and again after each end.

It is a service of the person and not of the computer. Thus it needs no other user, and it is one file.
The rules are here. The parts that only one system has are in systemd.py for Linux and in launchd.py for macOS.
"""
import contextlib
import fcntl
import os
import re
import shutil
import sys

import launchd
import reader
import systemd

manager = launchd if sys.platform == "darwin" else systemd

PROGRAM = "~/.local/share/herdr-t3-threads"  # install.py puts the program here.
LINKS = ("current", "current.new", "current.old")
MARK = ".installed"  # install.py writes the name of each of its folders in this file of the folder.
SAVED, NEW = ".saved-by-t3-threads", ".new-by-t3-threads"  # A person can have a copy of the unit file as `.old` or `.new`.
# What the environment of `setup` can have, and what a service does not have by itself.
KEPT = ("HC_SESSION", "HC_TERMINAL_SOCKET", "HERMES_HOME", "CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "XDG_STATE_HOME",
        *manager.KEPT)


def socket_of_core():
    """Give the socket of herdr-core. Each terminal of Herdr has its path. In another place, it is where `hc` looks for it."""
    session, folder = os.environ.get("HC_SESSION") or "default", os.environ.get("XDG_RUNTIME_DIR")
    if not folder and sys.platform == "darwin":  # macOS has no /run.
        folder = os.path.join(os.path.expanduser(os.environ.get("XDG_STATE_HOME") or "~/.local/state"), "herdr-core", session)
    else:
        folder = f"{folder or f'/run/user/{os.getuid()}'}/herdr-core"
    return os.environ.get("HC_TERMINAL_SOCKET") or f"{folder}/{session}.sock"


def unit_path():
    return manager.path()


def unit(command, environment):
    """Give the text of the unit file. On a Mac, this is a property list."""
    return manager.text(command, {name: environment[name] for name in KEPT if environment.get(name)})


def unit_text():
    """Give the text of the unit file that is there, or None."""
    try:
        with open(unit_path(), encoding="utf-8", errors="surrogateescape", newline=manager.NEWLINE) as file:
            return file.read()
    except FileNotFoundError:
        return None


def command_in(text):
    """Give the command in a unit file that `unit` made: Python, sidebar.py, `run` and the options. For another file, give None."""
    words = manager.command_in(text)
    return words if words and len(words) > 2 and os.path.basename(words[1]) == "sidebar.py" and words[2] == "run" else None


def use_environment():
    """If there is a service, take the environment that it has."""
    text = unit_text()
    if text is None:
        return
    for name in KEPT:
        os.environ.pop(name, None)
    os.environ.update(manager.environment_in(text))


def write(path, text):
    """Write a file in one step. After an error, for example a full disk, the old file is still there."""
    new = path + NEW
    try:
        with open(new, "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(new, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(new)
        raise


@contextlib.contextmanager
def alone():
    """Let only one program change the service at a time. The others wait."""
    folder = os.path.expanduser(reader.RECORDS)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    with open(os.path.join(folder, "setup.lock"), "w", encoding="utf-8") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def check(*limit):
    """End with a message if nothing can start a program for this person."""
    if not manager.is_here():
        sys.exit(f"This computer has no {manager.KIND}, so nothing can start the program for you. Use `run` in place of `setup`,"
                 " and leave that terminal open.")
    manager.check(*limit)


def tried(step, *given):
    """Do one step of the way back. If it fails, the next one must still run, and the person must see the first error."""
    with contextlib.suppress(OSError, SystemExit):
        step(*given)


def refuse_foreign():
    """End with a message if the commands must not change the file that is there."""
    text = unit_text()
    if text is not None and manager.is_foreign(command_in(text)):
        sys.exit(f"This program did not make {unit_path()}, so it does not change it. Rename or remove the file first.")


def start(text, undo=lambda: None, confirm=lambda: None):
    """Write the unit file, and start the service. `confirm` gives an error if the program did not start.

    After an error, `undo` runs, and the earlier service continues.
    """
    # The unit file can be a link to a file that the person keeps in another place. The link must stay.
    path, old = os.path.realpath(unit_path()), unit_text()
    is_saved = is_restarted = False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if old is not None:
            write(path + SAVED, old)  # The way back must not need space on the disk.
            is_saved = True  # An earlier copy can be there too, from a set-up that something killed.
        write(path, text)
        manager.reload()
        manager.enable()
        is_restarted = True
        manager.restart()
        confirm()
    except BaseException:
        tried(undo)
        if old is None:
            if is_restarted:
                tried(manager.stop)
            tried(os.unlink, path)
        elif is_saved:
            tried(os.replace, path + SAVED, path)
        tried(manager.reload)
        if old is not None and is_restarted:
            tried(manager.restart)
        raise
    finally:
        tried(os.unlink, path + SAVED)


def setup(command):
    """Make the service for a command. A second time, this replaces the file and the program."""
    check()  # Without an answer of the system, this is an error, and there is no file to remove.
    with alone():
        refuse_foreign()
        start(unit(command, os.environ))
    print(f"Wrote {unit_path()}")


def installed():
    """Give the paths in PROGRAM that install.py made. The folder can also have files of the person, for example a clone.

    A name is not enough. A folder of ours has its name in MARK, so a copy of it is not ours.
    MARK is the first file that comes and the last one that goes. Thus a folder of ours without MARK is empty.
    """
    folder = os.path.expanduser(PROGRAM)
    try:
        paths = [os.path.join(folder, name) for name in os.listdir(folder)]
    except (FileNotFoundError, NotADirectoryError):
        return []
    # The links are first. A link without its folder is not ours, so it must not stay if something kills the clean-up.
    return sorted(filter(is_ours, paths), key=os.path.islink, reverse=True)


def has_mark(folder):
    try:
        with open(os.path.join(folder, MARK), encoding="utf-8") as file:
            return file.read() == os.path.basename(folder)
    except (OSError, ValueError):
        return False  # There is no MARK, or it is not a file that install.py wrote.


def is_ours(path):
    name, form = os.path.basename(path), r"[0-9.]+-[a-z0-9_]{8}"
    if os.path.islink(path):
        target = os.readlink(path)
        return name in LINKS and bool(re.fullmatch(form, target)) and has_mark(os.path.join(os.path.dirname(path), target))
    if not os.path.isdir(path) or not re.fullmatch(form, name):
        return False
    try:
        return has_mark(path) or not os.listdir(path)
    except OSError:
        return False  # Nobody can list the folder.


def parts(path):
    """Give the files beside the unit file that a set-up leaves if something kills it."""
    return [each for each in (path + NEW, path + SAVED, path + SAVED + NEW) if os.path.lexists(each)]


def delete_folder(path):
    """Delete a folder of ours. MARK goes last, so that the rest is still known as ours if something kills this."""
    mark = os.path.join(path, MARK)
    for each in os.scandir(path):
        if each.is_dir(follow_symlinks=False):
            shutil.rmtree(each.path)
        elif each.path != mark:
            os.unlink(each.path)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(mark)
    os.rmdir(path)


def delete(paths):
    """Delete files, links and folders of the set-up. If PROGRAM is empty then, delete it too."""
    for path in paths:
        if os.path.isdir(path) and not os.path.islink(path):
            delete_folder(path)
        else:
            os.unlink(path)
    tried(os.rmdir, os.path.expanduser(PROGRAM))


def remove():
    """Stop the program. Remove its service, and the files that install.py put on this machine. The rows end with the program.

    A second call removes what a failed first call left. Tell if something was there.
    """
    path = unit_path()
    file = os.path.realpath(path)  # systemd removes the unit file if it is a link. The parts are beside the target.
    with alone():
        refuse_foreign()
        has_job = not os.path.exists(path) and manager.is_loaded()
        if has_job:
            manager.stop()  # After an error here, the program still runs, so its files must stay.
        elif not os.path.exists(path) and not installed() and not parts(file):
            return False
        try:
            if os.path.exists(path):
                manager.stop()
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(path)
                manager.reload()
        finally:
            if not os.path.exists(path):
                delete(parts(file) + installed())
    return True
