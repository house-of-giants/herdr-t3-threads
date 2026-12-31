"""A small herdr-core for tests. It runs real programs in real terminal devices, as herdr-core does.

It has the calls that sidebar.py makes, and the rules that sidebar.py depends on: a name belongs to
one live terminal, a terminal ends with its parent, and `rm` removes a terminal that ended.
"""
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import termios
import threading
import time


class Refused(Exception):
    pass


class Terminal:
    def __init__(self, address, argv, env, **facts):
        self.facts = {"address": address, "argv": argv, "created_ms": int(time.time() * 1000), "state": "live",
                      "name": None, "parent": None, "labels": {}, "no_notify": False, "rm": False, "keep": False, "cols": 200, "rows": 120, **facts}
        self.is_shown = False  # True while a Herdr window shows this terminal. Such a window answers a question about images.
        self.output = b""
        self.lock = threading.Lock()  # The reader closes the master while another thread can use it.
        self.master, slave = os.openpty()
        self.program = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True,
                                        preexec_fn=self.prepare)
        os.close(slave)

    @staticmethod
    def prepare():
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        for number in (signal.SIGINT, signal.SIGHUP):  # The program that runs the tests can ignore them.
            signal.signal(number, signal.SIG_DFL)

    def type(self, keys):
        with self.lock:
            os.write(self.master, keys)

    def modes(self):
        with self.lock:
            return termios.tcgetattr(self.master)

    def close(self):
        with self.lock:
            os.close(self.master)
            self.master = -1  # A later use is an error, and never uses a new file with the old number.

    def shown(self):
        """Give the facts in the form of herdr-core. The status comes from the output (OSC 7501)."""
        reports = re.findall(rb"\x1b\]7501;state=(\w+):app=([\w-]+)\x1b\\", self.output)
        titles = re.findall(rb"\x1b\]0;(.*?)\x07", self.output)
        return {**self.facts, "pid": self.program.pid, "title": titles[-1].decode() if titles else "",
                "status": {"state": reports[-1][0].decode(), "app": reports[-1][1].decode()} if reports else None,
                "foreground": {"pid": self.program.pid, "argv": self.facts["argv"]}}

    def page(self):
        """Give the text that the terminal shows now, without control sequences."""
        last = self.output.rpartition(b"\x1b[3J")[2]
        text = re.sub(rb"\x1b\][^\x1b\x07]*(\x1b\\|\x07)|\x1b\[[0-9;?]*[A-Za-z]", b"", last)
        return text.decode(errors="replace")  # The output can end in the middle of a character.


class Core:
    def __init__(self, folder):
        # The path of a socket has a limit of about 100 characters. The folder of a test can be longer.
        self.folder = tempfile.mkdtemp(prefix="core-", dir="/tmp")
        self.path = os.path.join(self.folder, "test.sock")  # herdr-core names the socket after the session.
        self.env = {"PATH": os.environ["PATH"], "HOME": folder, "HC_SESSION": "test", "HC_TERMINAL_SOCKET": self.path}
        self.live, self.lock, self.count = {}, threading.RLock(), 0
        self.finished = []  # The addresses that stay in the list after the end, because they have no `rm`.
        self.slow = 0  # Seconds until a terminal goes away after its program ended.
        self.refused = None  # The kind of the error for each new row.
        self.row_argv = None  # The program for each new row, in place of the one in the call.
        self.broken = None  # A function that tells if a call fails, from its method.
        self.silent = ()  # The methods that herdr-core takes but does not answer.
        self.crumbs = False  # True if an answer comes in small parts and never ends.
        self.ignored = []  # The calls that got no answer.
        self.answered = 0  # The time of the last answer.
        self.connections = set()
        self.is_late = False  # The answer for a new row has no process number yet.
        self.calls = []  # The calls that came through the socket. The calls of a test are not here.
        self.remote = []  # Terminals of other machines, which herdr-core also lists.
        core = self

        class Connection(socketserver.StreamRequestHandler):
            def handle(self):
                core.connections.add(self.connection)
                for line in self.rfile:
                    request = json.loads(line)
                    if request["method"] in core.silent:
                        core.ignored.append(request["method"])
                        continue
                    if core.crumbs:
                        core.send_crumbs(self.wfile)
                        return
                    core.calls.append((request["method"], request["params"]))
                    try:
                        answer = {"result": core.answer(request["method"], request["params"])}
                    except Refused as error:
                        answer = {"error": {"code": -32000, "message": str(error), "data": {"kind": str(error)}}}
                    self.wfile.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], **answer}).encode() + b"\n")
                    core.answered = time.monotonic()

        class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                if not isinstance(sys.exc_info()[1], ConnectionError):  # A program can end during a call.
                    super().handle_error(request, client_address)

        self.serve = lambda: Server(self.path, Connection)
        self.listen()

    def listen(self):
        self.server = self.serve()
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def send_crumbs(self, file):
        try:
            while self.crumbs:
                file.write(b" ")
                time.sleep(0.05)
        except OSError:
            pass  # The program closed the connection.

    def restart(self):
        """End each connection and make a new socket. The terminals stay, as with the holder of herdr-core."""
        self.server.shutdown()
        self.server.server_close()
        os.unlink(self.path)
        for connection in self.connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The program closed it before.
        self.connections.clear()
        time.sleep(0.2)  # For this time, there is no herdr-core.
        self.listen()

    def answer(self, method, params):
        if self.broken and self.broken(method):
            raise Refused("internal")
        if method == "terminal.list":
            return {"terminals": self.listed()}
        assert method == "terminal.run", method
        if self.refused:
            raise Refused(self.refused)
        if self.row_argv:
            params = {**params, "argv": self.row_argv}
        facts = self.run(**params).shown()
        return {**facts, "pid": None} if self.is_late else facts

    def listed(self):
        with self.lock:
            return [terminal.shown() for terminal in self.live.values()] + self.remote

    def run(self, argv, name=None, parent=None, **facts):
        with self.lock:
            if name and not re.fullmatch(r"(?!t[0-9][0-9a-z]*$)[a-z0-9][a-z0-9._-]{0,31}", name):
                raise Refused("invalid_params")
            if name in [each.facts["name"] for each in self.live.values() if each.facts["name"]]:
                raise Refused("name_taken")
            if parent and parent not in self.live:
                raise Refused("not_found")
            self.count += 1
            return self.open(f"t{self.count}", argv, name=name, parent=parent, **facts)

    def open(self, address, argv, **facts):
        terminal = Terminal(address, argv, {**self.env, "HC_TERMINAL_ID": address}, **facts)
        self.live[address] = terminal
        threading.Thread(target=self.read, args=(address, terminal), daemon=True).start()
        return terminal

    def replace(self, address, argv):
        """Put another program in a terminal. herdr-core does this with a shell in a terminal that the person kept."""
        with self.lock:
            old = self.live[address]
            facts = {key: old.facts[key] for key in ("name", "parent", "labels")}
            old.program.kill()
            return self.open(address, argv, **facts)

    def read(self, address, terminal):
        while True:
            try:
                data = os.read(terminal.master, 65536)
            except OSError:
                break  # Linux gives an error when the last program closed the terminal.
            if not data:
                break
            terminal.output += data
            if terminal.is_shown and b"\x1b_Gi=1," in data:
                terminal.type(b"\x1b_Gi=1;OK\x1b\\")
        terminal.program.wait()
        terminal.close()
        time.sleep(self.slow)
        with self.lock:
            if self.live.get(address) is not terminal:
                return
            del self.live[address]
            if not terminal.facts["rm"]:
                self.finished.append(address)
            children = [each for each, other in self.live.items() if other.facts["parent"] == address]
        for child in children:
            self.kill(child)

    def kill(self, address, number=15):
        terminal = self.live.get(address)
        try:
            if terminal:
                os.killpg(terminal.program.pid, number)
        except (ProcessLookupError, PermissionError):
            pass  # It ended a moment ago. macOS gives the second error until its parent collects it.

    @staticmethod
    def agent_argv(app):
        """Give a program that reports a status, as an agent does."""
        return ["sh", "-c", f"printf '\\033]7501;state=idle:app={app}\\033\\\\'; exec sleep 60"]

    def agent(self, app="claude", **facts):
        """Start a program that reports a status in a tab, as an agent does."""
        return self.run(self.agent_argv(app), labels={"herdr.tab": app}, **facts).facts["address"]

    def close(self):
        for address in list(self.live):
            self.kill(address, 9)
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.folder)
