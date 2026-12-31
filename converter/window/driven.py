"""Starts an installed browser with a folder of its own, and lets the app read the pages in it.

A Driven has start(address, hidden), go_to(address), run(script), is_open() and close(). All of them wait, so they are called from a thread.
The browser tells sites that a program controls it. That is left as it is.
"""

import base64
import json
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"
SIZE = (900, 720)       # always, whatever the window was the last time
CHROMIUM = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable",
            "brave-browser", "vivaldi"]
FIREFOX = ["firefox", "firefox-esr", "librewolf"]
# The names of their programs on Windows, where others are built from Chromium and keep its name.
CHROMIUM_PROGRAMS = ("chrome", "msedge", "chromium", "brave", "vivaldi")
FIREFOX_PROGRAMS = ("firefox", "librewolf", "waterfox")


class Pipe:
    """Talks to a browser through two pipes that nobody else can use. Chromium has this on Linux."""

    def __init__(self):
        self.commands, self.write = os.pipe()
        self.answers, self.replies = os.pipe()
        self.rest = b""

    def give(self):
        """In the new process: the browser reads from 3 and writes to 4. Move them away first, they may be in the way."""
        first, second = os.dup(self.commands), os.dup(self.replies)
        high = max(first, second, 5) + 1
        os.dup2(first, high)
        os.dup2(second, high + 1)
        os.dup2(high, 3)
        os.dup2(high + 1, 4)

    def given(self):
        os.close(self.commands)
        os.close(self.replies)

    def send(self, data):
        os.write(self.write, data + b"\0")

    def receive(self, seconds):
        end = time.monotonic() + seconds
        while b"\0" not in self.rest:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.answers], [], [], left)[0]:
                raise OSError("no answer")
            more = os.read(self.answers, 65536)
            if not more:
                raise OSError("closed")
            self.rest += more
        line, _, self.rest = self.rest.partition(b"\0")
        return line

    def close(self):
        for end in (self.write, self.answers):
            os.close(end)


class Socket:
    """Talks to a browser through a WebSocket on this computer."""

    def __init__(self, port, path):
        self.rest = b""
        self.line = socket.create_connection(("127.0.0.1", port), 5)
        try:
            key = base64.b64encode(os.urandom(16)).decode()
            self.line.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            while b"\r\n\r\n" not in self.rest:
                self._more()
            head, _, self.rest = self.rest.partition(b"\r\n\r\n")
            if b" 101" not in head.split(b"\r\n")[0]:
                raise OSError("refused")
        except OSError:
            self.line.close()
            raise

    def _more(self):
        more = self.line.recv(65536)
        if not more:
            raise OSError("closed")
        self.rest += more

    def _take(self, count):
        while len(self.rest) < count:
            self._more()
        taken, self.rest = self.rest[:count], self.rest[count:]
        return taken

    def send(self, data, kind=1):
        size, mask = len(data), os.urandom(4)
        head = (bytes([128 | size]) if size < 126 else b"\xfe" + struct.pack("!H", size) if size < 65536 else
                b"\xff" + struct.pack("!Q", size))
        long = (mask * (size // 4 + 1))[:size]
        hidden = (int.from_bytes(data, "big") ^ int.from_bytes(long, "big")).to_bytes(size, "big")
        self.line.sendall(bytes([128 | kind]) + head + mask + hidden)

    def receive(self, seconds):
        self.line.settimeout(max(seconds, 0.1))
        whole = b""
        while True:
            first, size = self._take(2)
            size &= 127
            if size > 125:
                size, = struct.unpack(*(("!H", self._take(2)) if size == 126 else ("!Q", self._take(8))))
            data, kind = self._take(size), first & 15
            if kind == 8:
                raise OSError("closed")
            if kind == 9:
                self.send(data, 10)
            elif kind < 3:
                whole += data
                if first & 128:
                    return whole

    def close(self):
        self.line.close()


class Driven:
    """What the two kinds of browsers have in common."""
    leave = ""              # what tells it to end

    def __init__(self, browser, folder):
        self.browser, self.folder = browser, Path(folder)
        self.process = self.talk = None
        self.number, self.talking = 0, threading.RLock()        # one question at a time

    def is_open(self):
        return self.process is not None and self.process.poll() is None

    def call(self, method, seconds=10, **params):
        with self.talking:
            if self.talk is None:
                raise OSError("closed")
            self.number += 1
            self.talk.send(json.dumps(self._message({"id": self.number, "method": method, "params": params})).encode())
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                answer = json.loads(self.talk.receive(end - time.monotonic()))
                if answer.get("id") == self.number:
                    if "error" in answer:
                        raise ValueError(answer["error"])
                    return answer["result"]
            raise OSError("no answer")

    def _message(self, message):
        return message

    def _launch(self, *options, **more):
        self.process = subprocess.Popen([self.browser, *options], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, **more)

    def _connect(self, find):
        """find() gives the port and the path as soon as the browser listens there."""
        end = time.monotonic() + 30
        while time.monotonic() < end and self.is_open():
            try:
                port, path = find()
                self.talk = Socket(port, path)
                return
            except (OSError, ValueError):
                time.sleep(0.1)
        raise OSError("the browser did not answer")

    def close(self):
        """End the browser. A folder can only be used by one at a time, so this waits for it."""
        if self.process is None:
            return
        try:
            self._forget()
            self.call(self.leave, 3)
            self.process.wait(5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self.talk:
            self.talk.close()
        self.process = self.talk = None

    def _forget(self):
        pass


class Chromium(Driven):
    leave = "Browser.close"
    session = None

    def _message(self, message):
        return message | {"sessionId": self.session} if self.session else message

    def _forget(self):
        self.session = None

    def start(self, address, hidden=False):
        width, height = SIZE
        # With --app, it is a window without tabs and an address bar.
        # Some sites wait for as long as nobody sees their page, also if another window is just in front of this one.
        options = [f"--user-data-dir={self.folder}", "--no-first-run", "--no-default-browser-check",
                   "--disable-backgrounding-occluded-windows", f"--window-size={width},{height}", *(["--headless=new", address] if hidden else [f"--app={address}"])]
        self.session = None
        if WINDOWS:
            port = self.folder / "DevToolsActivePort"
            port.unlink(missing_ok=True)
            state = self.folder / "Local State"
            if not state.exists():
                # In a new folder, Chromium tries whether the Windows account has an empty password. Windows counts that as a
                # failed sign-in, and locks the account after a few of them. This says that it was tried already.
                self.folder.mkdir(parents=True, exist_ok=True)
                since_1601 = str(int((time.time() + 11644473600) * 1000000))
                state.write_text(json.dumps({"password_manager": {"os_password_blank": False,
                                                                  "os_password_last_changed": since_1601}}))

            def find():
                number, path = port.read_text().split()
                return int(number), path
            self._launch("--remote-debugging-port=0", *options)
            self._connect(find)
        else:
            self.talk = pipe = Pipe()
            try:
                self._launch("--remote-debugging-pipe", *options, preexec_fn=pipe.give, close_fds=False)
            except OSError:
                pipe.close()
                self.talk = None
                raise
            finally:
                pipe.given()
        for _ in range(50):
            pages = [one for one in self.call("Target.getTargets", 8)["targetInfos"] if one["type"] == "page"]
            if pages:
                self.session = self.call("Target.attachToTarget", 8, flatten=True, targetId=pages[0]["targetId"])["sessionId"]
                return
            time.sleep(0.1)
        raise OSError("no page")

    def go_to(self, address):
        self.call("Page.navigate", url=address)

    def run(self, script):
        return self.call("Runtime.evaluate", expression=script, returnByValue=True).get("result", {}).get("value")


class Firefox(Driven):
    """Through WebDriver BiDi, which Firefox has without another program."""
    leave = "browser.close"
    page = None

    def start(self, address, hidden=False):
        with socket.socket() as free:       # Firefox only says to its console which port it chose itself
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.folder.mkdir(parents=True, exist_ok=True)
        width, height = SIZE
        # LibreWolf opens every window as large as this allows, and only takes the size below after that.
        (self.folder / "user.js").write_text(f'user_pref("privacy.window.maxInnerWidth", {width});\n'
                                             f'user_pref("privacy.window.maxInnerHeight", {height - 100});\n'
                                             # It also deletes its cookies at the end, unless this says no.
                                             'user_pref("privacy.sanitize.sanitizeOnShutdown", false);\n')
        self._launch("-no-remote", "-profile", str(self.folder), "--remote-debugging-port", str(port),
                     *(["--headless"] if hidden else []), "-width", str(width), "-height", str(height), "about:blank")
        self._connect(lambda: (port, "/session"))
        self.call("session.new", 20, capabilities={})
        self.page = self.call("browsingContext.getTree")["contexts"][0]["context"]
        if not hidden:
            try:
                window = self.call("browser.getClientWindows")["clientWindows"][0]["clientWindow"]
                self.call("browser.setClientWindowState", clientWindow=window, state="normal", width=width, height=height)
            except (ValueError, LookupError):
                pass        # an older one, which then opens as it likes
        self.go_to(address)

    def go_to(self, address):
        self.call("browsingContext.navigate", 30, context=self.page, url=address, wait="none")

    def run(self, script):
        return self.call("script.evaluate", expression=script, target={"context": self.page},
                         awaitPromise=False).get("result", {}).get("value")


def _on_windows():
    """The programs of the browsers that Windows knows, also those that were not installed in the usual folder."""
    import winreg
    place, found = r"Software\Clients\StartMenuInternet", []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, place) as names:
                for number in range(winreg.QueryInfoKey(names)[0]):
                    try:
                        command = winreg.QueryValue(names, winreg.EnumKey(names, number) + r"\shell\open\command")
                    except OSError:
                        continue
                    if (program := program_in(command)) and os.path.isfile(program):
                        found.append(program)
        except OSError:
            continue
    return found


def program_in(command):
    """The program of a command, with or without quotes around it."""
    match = re.match(r'\s*"([^"]+)"|\s*(.+?\.exe)', command or "", re.IGNORECASE)
    return (match[1] or match[2]) if match else ""


def _kind(program):
    name = re.split(r"[\\/]", program)[-1].lower().removesuffix(".exe")
    if name in FIREFOX or name in FIREFOX_PROGRAMS:
        return Firefox
    return Chromium if name in CHROMIUM or name in CHROMIUM_PROGRAMS else None


def any_installed(wanted=""):
    if WINDOWS:
        return any(map(_kind, _on_windows()))
    return any(map(shutil.which, [wanted] if wanted else CHROMIUM + FIREFOX))


def installed(wanted=""):
    """(kind, program) of the browsers that can be driven, the best one first: the usual one of the user, and those built from
    Chromium before Firefox."""
    if WINDOWS:
        programs = _on_windows()
    elif wanted:
        programs = [shutil.which(wanted)]
    else:
        try:
            usual = subprocess.run(["xdg-settings", "get", "default-web-browser"], timeout=5, capture_output=True,
                                   text=True).stdout.strip().removesuffix(".desktop")
        except (OSError, subprocess.SubprocessError):
            usual = ""
        names = CHROMIUM + FIREFOX
        programs = map(shutil.which, ([usual] if usual in names else []) + names)
    programs = list(dict.fromkeys(filter(None, programs)))
    kinds = [(_kind(program) or (Chromium if wanted else None), program) for program in programs]
    return sorted((one for one in kinds if one[0]), key=lambda one: one[0] is Firefox)


def start_any(browsers, folder, address, hidden, log=print):
    """The first of installed() that works, with the page open. Those that do not are taken out of the list."""
    while browsers:
        kind, program = browsers[0]
        browser = kind(program, Path(folder) / kind.__name__.lower())
        try:
            browser.start(address, hidden)
            log(f"{'A hidden page' if hidden else 'The window for a page'} uses {program}")
            return browser
        except (OSError, ValueError, LookupError) as error:
            log(f"{program} cannot be used for a page: {error}")
            browser.close()
            browsers.pop(0)
    raise OSError("no browser")
