"""Take the place of `launchctl` in a test. It never talks to launchd.

The exit codes and the texts are the ones of macOS 15.7.9. As launchd does, `bootout` gives its answer before the end
of the program, and `bootstrap` refuses a job that is still there. But nothing starts a program again after its end.

The folder FALSE_MANAGER has its state, the calls, and the real path of each program that it started. Its file `fail`
has the verbs that must fail, as in false_systemctl.py. `check` is a `print` without a job. The file `gui` is there while
a person is logged in at the screen. The verbs `login` and `reboot` are only for the tests.
"""
import json
import os
import plistlib
import signal
import subprocess
import sys
import time

from false_systemctl import STATE, has_ended, put, text_of

AGENTS = os.path.join(os.environ["HOME"], "Library/LaunchAgents")
GUI, USER = f"gui/{os.getuid()}", f"user/{os.getuid()}"


REFUSED = "Bootstrap failed: 5: Input/output error\nTry re-running the command as root for richer errors."


def fail(code, text):
    print(text, file=sys.stderr)
    sys.exit(code)


def file_of(job):
    return f"{STATE}/{job.replace('/', '_')}.json"


def job_of(job):
    """Give the facts of a loaded job, or None. A job that ends stays until its program ended."""
    facts = json.loads(text_of(file_of(job)) or "null")
    if facts and "ends" in facts:
        if facts["pid"] and not has_ended(facts["pid"]):
            if time.time() - facts["ends"] > 5:
                os.kill(facts["pid"], signal.SIGKILL)
            return facts
        os.unlink(file_of(job))
        return None
    return facts


def bootstrap(domain, path):
    if domain == GUI and not os.path.exists(f"{STATE}/gui"):
        fail(125, "Bootstrap failed: 125: Domain does not support specified action")
    try:
        with open(path, "rb") as file:
            values = plistlib.load(file)
        label, command = values["Label"], values["ProgramArguments"]
        kinds = values.get("LimitLoadToSessionType", ["Aqua"])
    except Exception:
        fail(5, REFUSED)
    job = f"{domain}/{label}"
    if job_of(job) or ("Aqua" if domain == GUI else "Background") not in kinds or label in (text_of(f"{STATE}/disabled") or ""):
        fail(5, REFUSED)
    facts = {"path": os.path.realpath(path), "pid": 0, "code": "(never exited)"}
    if values.get("RunAtLoad") or values.get("KeepAlive"):
        with open(f"{STATE}/started", "a", encoding="utf-8") as started:
            started.write("".join(os.path.realpath(word) + "\n" for word in command if word.endswith("/sidebar.py")))
        own = os.path.dirname(os.path.abspath(sys.argv[0]))
        env = {"PATH": f"{STATE}/../bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": os.environ["HOME"], "FALSE_MANAGER": STATE,
               "PYTHONPATH": os.environ.get("PYTHONPATH", own), "XPC_SERVICE_NAME": label, **values.get("EnvironmentVariables", {})}
        errors = values.get("StandardErrorPath", os.devnull)
        os.makedirs(os.path.dirname(errors), exist_ok=True)
        with open(errors, "a", encoding="utf-8") as errors:
            try:
                facts["pid"] = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True).pid
            except OSError:
                facts["code"] = "78: EX_CONFIG"
    put(file_of(job), json.dumps(facts))
    with open(path, "rb") as file:
        put(f"{STATE}/{os.path.basename(path)}", file.read().decode("utf-8", "surrogateescape"))


def bootout(job):
    facts = job_of(job)
    if not facts:
        fail(3, "Boot-out failed: 3: No such process")
    if facts["pid"] and not has_ended(facts["pid"]):
        os.kill(facts["pid"], signal.SIGTERM)
    put(file_of(job), json.dumps({"ends": time.time(), **facts}))


def show(target):
    if target.count("/") == 1:
        if target == GUI and not os.path.exists(f"{STATE}/gui"):
            fail(125, "Could not print domain: 125: Domain does not support specified action")
        return print(f"{target} = {{\n\ttype = user\n}}")
    facts = job_of(target)
    if not facts:
        fail(113, f'Bad request.\nCould not find service "{target.split("/")[2]}" in domain for {"uid" if target.startswith(USER) else "user gui"}: {os.getuid()}')
    is_live = facts["pid"] and not has_ended(facts["pid"])
    print(f"{target} = {{\n\tactive count = 1\n\tpath = {facts['path']}\n\ttype = LaunchAgent\n\tstate = {'running' if is_live else 'spawn scheduled'}\n"
          + (f"\tpid = {facts['pid']}\n" if is_live else "") + f"\tlast exit code = {facts['code']}\n}}")


def main(verb, *rest):
    with open(f"{STATE}/calls", "a", encoding="utf-8") as calls:
        calls.write(" ".join((verb, *rest)) + "\n")
    kind = "check" if verb == "print" and rest[0].count("/") == 1 else verb
    failing = (text_of(f"{STATE}/fail") or "").split()
    if kind in failing or "all" in failing:
        if "then-all" in failing:
            put(f"{STATE}/fail", "all")
        if "once" in failing:
            put(f"{STATE}/fail", "")
        fail(1, f"no {kind} today")
    if verb == "print":
        show(*rest)
    elif verb == "bootstrap":
        bootstrap(*rest)
    elif verb == "bootout":
        bootout(*rest)
    elif verb == "print-disabled":
        disabled = (text_of(f"{STATE}/disabled") or "").split()
        print("\tdisabled services = {\n" + "".join(f'\t\t"{each}" => disabled\n' for each in disabled) + '\t\t"com.example.other" => enabled\n\t}')
    elif verb == "enable":
        put(f"{STATE}/disabled", "")
    elif verb == "login":  # launchd loads each file of the folder.
        put(f"{STATE}/gui", "")
        for name in sorted(os.listdir(AGENTS)):
            if name.endswith(".plist"):
                bootstrap(GUI, os.path.join(AGENTS, name))
    elif verb == "reboot":
        for name in os.listdir(STATE):
            if name.startswith(("gui_", "user_")):
                pid = json.loads(text_of(f"{STATE}/{name}"))["pid"]
                if pid and not has_ended(pid):
                    os.kill(pid, signal.SIGKILL)
                os.unlink(f"{STATE}/{name}")


if __name__ == "__main__":
    main(*sys.argv[1:])
