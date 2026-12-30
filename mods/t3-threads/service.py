"""Make a service of systemd for sidebar.py. systemd starts it after each login, and again after each end.

It is a service of the person and not of the computer. Thus it needs no other user, and it is one file.
"""
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys

import reader

PROGRAM = "~/.local/share/herdr-t3-threads"  # install.py puts the program here.
NAME = "herdr-t3-threads.service"
LINKS = ("current", "current.new", "current.old")
MARK = ".installed"  # install.py writes the name of each of its folders in this file of the folder.
SAVED, NEW = ".saved-by-t3-threads", ".new-by-t3-threads"  # A person can have a copy of the unit file as `.old` or `.new`.
ANSWER = 60  # Seconds to wait for systemctl during a step that changes something.
# What the environment of `setup` can have, and what a service does not have by itself.
KEPT = ("HC_SESSION", "HC_TERMINAL_SOCKET", "HERMES_HOME", "CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "XDG_STATE_HOME")


def socket_of_core():
    """Give the socket of herdr-core. Each terminal of Herdr has its path. In another place, it is where `hc` looks for it."""
    folder = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.environ.get("HC_TERMINAL_SOCKET") or f"{folder}/herdr-core/{os.environ.get('HC_SESSION') or 'default'}.sock"


def unit_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user", NAME)


def quoted(text):
    """Give a text as one word of a unit file. systemd knows the escapes of JSON, and gives `%` its own meaning."""
    return json.dumps(text, ensure_ascii=False).replace("%", "%%")


def start_line(command):
    """Give the line of the unit file that starts a program."""
    # systemd takes no quote and no backslash in the path of a program, but the path of Python can have them.
    words = [quoted(word).replace("$", "$$") for word in ("-c", 'exec "$@"', "sh", *command)]
    return f"ExecStart=/bin/sh {' '.join(words)}"


def unit(command, environment):
    """Give the text of the unit file."""
    lines = [f"Environment={quoted(f'{name}={environment[name]}')}\n" for name in KEPT if environment.get(name)]
    return f"""[Unit]
Description=T3 Code threads in the sidebar of Herdr

[Service]
{start_line(command)}
{''.join(lines)}Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def unit_text():
    """Give the text of the unit file that is there, or None."""
    try:
        with open(unit_path(), encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        return None


def command_in(text):
    """Give the command in a unit file that `unit` made: Python, sidebar.py, `run` and the options. For another file, give None."""
    lines, start = re.findall(r"^ExecStart=.*$", text, re.MULTILINE), start_line([])
    if len(lines) != 1 or not lines[0].startswith(start + " "):
        return None
    try:
        words = [json.loads(word).replace("$$", "$").replace("%%", "%") for word in re.findall(r'"(?:[^"\\]|\\.)*"', lines[0][len(start):])]
    except ValueError:
        return None
    is_ours = len(words) > 2 and os.path.basename(words[1]) == "sidebar.py" and words[2] == "run"
    return words if is_ours and start_line(words) == lines[0] else None


def with_command(text, command):
    """Give a unit file another command. All other lines stay, because the person can have a line of their own."""
    return re.sub(r"^ExecStart=.*$", lambda _: start_line(command), text, flags=re.MULTILINE)


def use_environment():
    """If there is a service, take the environment that it has."""
    text = unit_text()
    if text is None:
        return
    for name in KEPT:
        os.environ.pop(name, None)
    for value in re.findall(r"^Environment=(.*)$", text, re.MULTILINE):
        try:
            value = json.loads(value.replace("%%", "%"))
        except ValueError:
            pass  # A person wrote this line without quotes.
        name, is_pair, value = value.partition("=")
        if is_pair and name:
            os.environ[name] = value


def systemctl(*words, answer=ANSWER):
    try:
        result = subprocess.run(["systemctl", "--user", *words], capture_output=True, text=True, timeout=answer)
    except subprocess.TimeoutExpired:
        sys.exit(f"`systemctl --user {' '.join(words)}` gave no answer in {answer} seconds.")
    if result.returncode:
        sys.exit(f"`systemctl --user {' '.join(words)}` failed: {result.stderr.strip()}")


def write(path, text):
    """Write a file in one step. After an error, for example a full disk, the old file is still there."""
    new = path + NEW
    try:
        with open(new, "w", encoding="utf-8") as file:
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


def check(answer=ANSWER):
    """End with a message if systemd cannot start a program for this person."""
    if not shutil.which("systemctl"):
        sys.exit("This computer has no systemd, so nothing can start the program for you. Use `run` in place of `setup`,"
                 " and leave that terminal open.")
    systemctl("list-units", NAME, answer=answer)


def tried(step, *given):
    """Do one step of the way back. If it fails, the next one must still run, and the person must see the first error."""
    with contextlib.suppress(OSError, SystemExit):
        step(*given)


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
        systemctl("daemon-reload")
        # systemd can look in another folder, for example because only this shell has XDG_CONFIG_HOME.
        systemctl("enable", NAME)
        is_restarted = True
        systemctl("restart", NAME)
        confirm()
    except BaseException:
        tried(undo)
        if old is None:
            if is_restarted:
                tried(systemctl, "disable", "--now", NAME)
            tried(os.unlink, path)
        elif is_saved:
            tried(os.replace, path + SAVED, path)
        tried(systemctl, "daemon-reload")
        if old is not None and is_restarted:
            tried(systemctl, "restart", NAME)
        raise
    finally:
        tried(os.unlink, path + SAVED)


def setup(command):
    """Make the service for a command. A second time, this replaces the file and the program."""
    check()  # Without a systemd that answers, this is an error, and there is no file to remove.
    with alone():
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
        if not os.path.exists(path) and not installed() and not parts(file):
            return False
        try:
            if os.path.exists(path):
                systemctl("disable", "--now", NAME)
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(path)
                systemctl("daemon-reload")
        finally:
            if not os.path.exists(path):
                delete(parts(file) + installed())
    return True
