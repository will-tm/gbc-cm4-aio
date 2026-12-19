#!/usr/bin/env python3
"""Web UI for the GBC CM4 AIO machine.

Serves ui/index.html, the board drawing and a small JSON API:

    GET  /api/events    server-sent events: "state" (switches, battery,
                        LEDs), "console-backlog" then "console" (serial)
    GET  /api/frame     the panel's latest frame (204 until there is one)
    POST /api/input     {"input": NAME, "pressed": BOOL}
    POST /api/battery   {"percent": N}
    POST /api/sound     {"on": BOOL}
    POST /api/gamepad   {"on": BOOL} switches the Bluetooth gamepad on or
                        off; {"input": N} sets its controls (buttons in bits
                        0-15, hat 16-19, X and Y as signed bytes 32-47)
    POST /console/input raw bytes for serial

With --serial PATH it connects to QEMU's serial on that Unix socket, shows
the console in the page and echoes it to this terminal. Standard library
only. Usage: python3 ui/server.py [--port 8079] [--serial PATH]
"""

import argparse
import base64
import collections
import codecs
import json
import mmap
import os
from pathlib import Path
import queue
import signal
import socket
import struct
import subprocess
import tempfile
import sys
import threading
import time
import zlib
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BACKLOG = 256 * 1024
# The machine's "leds" bits: D11, D10, D5, D6, then the MCP73871's D3, D7, D4
LEDS = ("led_3v3", "led_5v", "led_pwr", "led_act", "led_pg", "led_chg", "led_full")
INPUTS = {"up", "down", "left", "right", "a", "b", "x", "y", "start",
          "select", "nav_up", "nav_down", "nav_click", "power", "usb",
          "jack"}


PANEL = 720
SLOT = PANEL * PANEL * 4


def panel_png(pixels):
    """Encode the panel's native XRGB8888 outside the QEMU device lock."""
    def chunk(tag, data):
        crc = zlib.crc32(data, zlib.crc32(tag))
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', crc)

    rgb = bytearray(PANEL * PANEL * 3)
    order = (2, 1, 0) if sys.byteorder == 'little' else (1, 2, 3)
    for i, channel in enumerate(order):
        rgb[i::3] = pixels[channel::4]
    pitch = PANEL * 3
    rows = b''.join(b'\0' + rgb[y:y + pitch] for y in range(0, len(rgb), pitch))
    header = struct.pack('>IIBBBBB', PANEL, PANEL, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) +
            chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b''))


class Board:
    """What the UI shows of the board; the emulator updates it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"serialConnected": False, "power": False, "powerSwitch": False,
                      "usb": False, "jack": False, "gamepad": False, "gamepadConnected": False,
                      "battery": 80, "sound": False, "leds": {},
                      "wifi": None, "fps": None}
        self.inputs = {}
        self.frame = None
        self.mirror = None
        self.pixels = None
        self.frame_lock = threading.Lock()
        self.monitor = None
        self.qmp_lock = threading.Lock()
        self.capture_at = 0
        self.listeners = []
        self.backlog = ""
        self.serial = None
        self.aux_active = False

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.state))

    def publish(self, event, data):
        with self.lock:
            listeners = list(self.listeners)
        for q in listeners:
            q.put((event, data))

    def update(self, **changes):
        with self.lock:
            self.state.update(changes)
        self.publish("state", self.snapshot())

    def console_output(self, text):
        with self.lock:
            self.backlog = (self.backlog + text)[-BACKLOG:]
            for listener in self.listeners:
                listener.put(("console", text))

    def console_input(self, data):
        sock = self.serial
        if sock is None:
            raise ConnectionError('UART disconnected')
        sock.sendall(data)

    def command(self, command, **kwargs):
        with self.qmp_lock:
            if not self.monitor:
                raise ConnectionError("monitor unavailable")
            return qmp_command(self.monitor, command, **kwargs)

    def capture(self):
        if self.mirror is not None:
            with self.frame_lock:
                for _ in range(3):
                    seq = struct.unpack_from('=I', self.mirror)[0]
                    if not seq or not self.state['power']:
                        return None
                    start = 4 + (seq & 1) * SLOT
                    pixels = self.mirror[start:start + SLOT]
                    if seq == struct.unpack_from('=I', self.mirror)[0]:
                        if self.frame is None or pixels != self.pixels:
                            self.frame = panel_png(pixels)
                            self.pixels = pixels
                        return self.frame
                raise ValueError('Panel changed during capture')
        requested = time.monotonic()
        with self.qmp_lock:
            if not self.monitor or not self.state["power"]:
                return None
            if requested >= self.capture_at:
                started = time.monotonic()
                qmp_command(self.monitor, "screendump", filename=str(self.image), format="png")
                active = qmp_command(self.monitor, "qom-get", path="/machine/lcd",
                                     property="scanning")
                self.frame = self.image.read_bytes() if active else None
                # Share captures across clients, allowing jitter at 60 Hz.
                self.capture_at = started + 1 / 75
            return self.frame

    def power_switch(self, on):
        with self.qmp_lock:
            if not self.monitor:
                raise ConnectionError("monitor unavailable")
            qmp_command(self.monitor, "qom-set", path="/machine",
                        property="power-switch", value=on)
            if on and qmp_command(self.monitor, "query-status")["status"] == "shutdown":
                # Restart the firmware on the same SD overlay, not a resumed CPU.
                self.aux_active = False
                qmp_command(self.monitor, "system_reset")
                qmp_command(self.monitor, "cont")
            self.update(powerSwitch=on)

    def set_input(self, name, pressed):
        if name == "power":
            return self.power_switch(pressed)
        if name == "usb":
            self.command("qom-set", path="/machine", property="usb-vbus", value=pressed)
        elif name != "jack":
            self.command("qom-set", path="/machine", property="key-" + name, value=pressed)
        with self.lock:
            self.inputs[name] = pressed
        if name in ("usb", "jack"):
            self.update(**{name: pressed})


class Handler(SimpleHTTPRequestHandler):
    board = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=HERE, **kwargs)

    def log_message(self, fmt, *args):
        pass

    def _json(self):
        length = int(self.headers.get("Content-Length", 0))
        self._raw = self.rfile.read(length)
        if self.path == "/console/input":
            return {}
        try:
            return json.loads(self._raw or b"{}")
        except json.JSONDecodeError:
            return None

    def _reply(self, status, body=b"", ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/events":
            return self._events()
        if self.path == "/api/state":
            return self._reply(200, json.dumps(self.board.snapshot()).encode())
        if self.path == "/api/console":
            return self._reply(200, self.board.backlog.encode(), "text/plain; charset=utf-8")
        if self.path == "/api/frame":
            try:
                frame = self.board.capture()
            except (OSError, ValueError, RuntimeError):
                return self._reply(503)
            if frame is None:
                return self._reply(HTTPStatus.NO_CONTENT)
            return self._reply(HTTPStatus.OK, frame, "image/png")
        if self.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        if self.headers.get("Origin") not in (None, "http://" + self.headers.get("Host", "")):
            return self._reply(403)
        body = self._json()
        if not isinstance(body, dict):
            return self._reply(HTTPStatus.BAD_REQUEST)
        if self.path == "/console/input":
            try:
                self.board.console_input(self._raw)
            except OSError:
                return self._reply(HTTPStatus.SERVICE_UNAVAILABLE, b'UART unavailable', 'text/plain')
            return self._reply(HTTPStatus.NO_CONTENT)
        if self.path in ("/api/reset", "/api/input"):
            try:
                if self.path == "/api/reset":
                    self.board.aux_active = False
                    self.board.command("system_reset")
                    self.board.frame = None
                else:
                    name = body.get("input")
                    if not isinstance(name, str) or name not in INPUTS or type(body.get("pressed")) is not bool:
                        return self._reply(400)
                    self.board.set_input(name, body["pressed"])
            except (OSError, ValueError, RuntimeError) as exc:
                return self._reply(503, str(exc).encode(), "text/plain")
        elif self.path == "/api/battery":
            pct = max(0, min(100, int(body.get("percent", 0))))
            try:
                # Fit a cell charged to pct; the model then drains or charges it
                self.board.command("qom-set", path="/machine", property="battery-soc", value=pct)
            except (OSError, ValueError, RuntimeError) as exc:
                return self._reply(503, str(exc).encode(), "text/plain")
            self.board.update(battery=pct)
        elif self.path == "/api/sound":
            self.board.update(sound=bool(body.get("on")))
        elif self.path == "/api/gamepad":
            value = body.get("input", 0)
            if ("on" in body and type(body["on"]) is not bool) or \
                    type(value) is not int or not 0 <= value < 1 << 48:
                return self._reply(400)
            try:
                if "on" in body:
                    self.board.command("qom-set", path="/machine/bt", property="gamepad",
                                       value=body["on"])
                    self.board.update(gamepad=body["on"])
                if "input" in body:
                    self.board.command("qom-set", path="/machine/bt",
                                       property="gamepad-input", value=value)
            except (OSError, ValueError, RuntimeError) as exc:
                return self._reply(503, str(exc).encode(), "text/plain")
        else:
            return self._reply(HTTPStatus.NOT_FOUND)
        return self._reply(HTTPStatus.NO_CONTENT)

    def _events(self):
        q = queue.Queue()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with self.board.lock:
            q.put(("state", self.board.state.copy()))
            q.put(("console-backlog", self.board.backlog))
            self.board.listeners.append(q)
        try:
            while True:
                try:
                    event, data = q.get(timeout=15)
                    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n"
                except queue.Empty:
                    msg = ": keepalive\n\n"
                self.wfile.write(msg.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with self.board.lock:
                self.board.listeners.remove(q)


def serial_relay(board, path, boot=False):
    """Relay PL011 until the mini UART takes over; never send keys to BT."""
    while True:
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(path)
        except OSError:
            time.sleep(0.5)
            continue
        if not boot:
            board.serial = sock
            board.update(serialConnected=True)
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            try:
                data = sock.recv(4096)
            except OSError:
                data = b""
            if not data:
                break
            if boot and board.aux_active:
                continue
            if not boot:
                board.aux_active = True
            board.console_output(decoder.decode(data))
            sys.stdout.buffer.write(data)
            sys.stdout.flush()
        if not boot:
            board.serial = None
            board.update(serialConnected=False)
        sock.close()


def qmp_command(stream, command, **arguments):
    stream.write(json.dumps({"execute": command, "arguments": arguments}).encode() + b"\n")
    stream.flush()
    while True:
        line = stream.readline()
        if not line:
            raise ConnectionError("QMP disconnected")
        reply = json.loads(line)
        if "error" in reply:
            raise RuntimeError(reply["error"]["desc"])
        if "return" in reply:
            return reply["return"]


def display_relay(board, path):
    """Only publish a QEMU console capture if PV1 has a valid panel scanout."""
    board.image = Path(path).with_name("panel.png").resolve()
    while True:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(5)
                sock.connect(path)
                with sock.makefile("rwb") as stream:
                    if "QMP" not in json.loads(stream.readline()):
                        raise ConnectionError("Missing QMP greeting")
                    qmp_command(stream, "qmp_capabilities")
                    with board.qmp_lock:
                        board.monitor = stream
                    try:
                        while True:
                            with board.qmp_lock:
                                running = qmp_command(stream, "query-status")["running"]
                                switch = qmp_command(stream, "qom-get", path="/machine",
                                                     property="power-switch")
                                bits = qmp_command(stream, "qom-get", path="/machine",
                                                   property="leds")
                                battery = qmp_command(stream, "qom-get", path="/machine",
                                                      property="battery-soc")
                                usb = qmp_command(stream, "qom-get", path="/machine",
                                                  property="usb-vbus")
                                leds = {name: bool(bits >> i & 1) for i, name in enumerate(LEDS)}
                                ssid = qmp_command(stream, "qom-get", path="/machine/wlan",
                                                   property="link-ssid")
                                secured = qmp_command(stream, "qom-get", path="/machine/wlan",
                                                      property="link-secured")
                                pad = qmp_command(stream, "qom-get", path="/machine/bt",
                                                  property="gamepad")
                                linked = qmp_command(stream, "qom-get", path="/machine/bt",
                                                     property="gamepad-connected")
                                now = dict(power=running, powerSwitch=switch, leds=leds,
                                           battery=battery, usb=usb, gamepad=pad,
                                           gamepadConnected=linked,
                                           wifi={"ssid": ssid, "secured": secured} if ssid else None)
                                if any(board.state[k] != v for k, v in now.items()):
                                    board.update(**now)
                            time.sleep(0.25)
                    finally:
                        with board.qmp_lock:
                            board.monitor = None
        except (OSError, ValueError, RuntimeError) as err:
            if not isinstance(err, (FileNotFoundError, ConnectionRefusedError)):
                print(f"Display: {err}", file=sys.stderr)
            board.frame = None
            if board.state["power"]:
                board.update(power=False, leds={})
            time.sleep(0.5)


def fps_relay(board):
    """Count the distinct frames the panel showed in the last second."""
    shown, last_seq, last, report = collections.deque(), None, None, 0
    while True:
        seq = struct.unpack_from('=I', board.mirror)[0]
        if seq and seq != last_seq:
            start = 4 + (seq & 1) * SLOT
            pixels = board.mirror[start:start + SLOT]
            if seq == struct.unpack_from('=I', board.mirror)[0]:
                last_seq = seq
                if pixels != last:
                    shown.append(time.monotonic())
                    last = pixels
        now = time.monotonic()
        while shown and shown[0] < now - 1:
            shown.popleft()
        if now >= report:
            report = now + 0.5
            fps = len(shown) if board.state["power"] and seq else None
            if fps != board.state["fps"]:
                board.update(fps=fps)
        time.sleep(0.004)


def audio_relay(board, path):
    """Forward PCM1 packets to Web Audio; resync after short writes."""
    while True:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                # QEMU drops a packet the socket cannot take at once: room
                # for a second of audio (macOS gives 8 KiB, 46 ms).
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
                sock.connect(path)
                data = bytearray()
                while chunk := sock.recv(8192):
                    data.extend(chunk)
                    while len(data) >= 1032:
                        start = data.find(b"PCM1")
                        if start < 0:
                            del data[:-3]
                            break
                        del data[:start]
                        if len(data) < 1032:
                            break
                        if board.state["sound"]:
                            board.publish("audio", base64.b64encode(data[4:1032]).decode())
                        del data[:1032]
        except OSError:
            pass
        time.sleep(0.5)


def start_relays(args):
    if Handler.board.mirror is not None:
        threading.Thread(target=fps_relay, args=(Handler.board,), daemon=True).start()
    if args.audio:
        threading.Thread(target=audio_relay, args=(Handler.board, args.audio),
                         daemon=True).start()
    if args.qmp:
        threading.Thread(target=display_relay, args=(Handler.board, args.qmp),
                         daemon=True).start()
    if args.boot_serial:
        threading.Thread(target=serial_relay, args=(Handler.board, args.boot_serial, True),
                         daemon=True).start()
    if args.serial:
        threading.Thread(target=serial_relay, args=(Handler.board, args.serial),
                         daemon=True).start()


def launch(server, args):
    # Use a private socket directory per instance. All Unix paths must fit
    # sockaddr_un.sun_path, including on Darwin (104 bytes).
    state = Path(HERE).parent / '.state'
    state.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state, prefix='vm-') as tmp:
        args.boot_serial, args.serial, args.qmp, args.audio = (
            str(Path(tmp) / name) for name in ('boot', 'tty', 'qmp', 'pcm'))
        panel = Path(tmp) / 'scanout'
        with panel.open('x+b') as f:
            f.truncate(4 * 1024 * 1024)
            Handler.board.mirror = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        # The Orange Pi CM4 has one console, UART2, from boot loader to login
        opi = 'gbc-aio-opi-cm4' in args.launch
        serials = ['-chardev', f'socket,id=mini,path={args.serial},server=on,wait=on']
        if opi:
            args.boot_serial = None
            serials += ['-serial', 'chardev:mini']
        else:
            serials += ['-chardev', f'socket,id=uart0,path={args.boot_serial},server=on,wait=on',
                        '-serial', 'chardev:uart0', '-serial', 'chardev:mini']
        panel_device = 'lt031mdz4000' if opi else 'bcm2711-dsi1'
        cmd = [args.launch[0], '-display', 'none', '-monitor', 'none', '-no-shutdown',
               '-object', f'memory-backend-file,id=panel,mem-path={panel},size=4M,share=on',
               '-global', f'{panel_device}.mirror=panel',
               '-qmp', f'unix:{args.qmp},server=on,wait=off',
               '-chardev', f'socket,id=pcm-out,path={args.audio},server=on,wait=off',
               *serials, *args.launch[1:]]
        stopping = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, lambda *_: stopping.set())
        vm = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        try:
            start_relays(args)
            server.timeout = 0.2
            while not stopping.is_set():
                if vm.poll() is not None:
                    return vm.returncode
                server.handle_request()
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8079)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--serial", help="Interactive serial socket")
    ap.add_argument("--boot-serial", help="PL011 boot log socket before ttyS0")
    ap.add_argument("--qmp", help="QEMU display monitor socket")
    ap.add_argument("--audio", help="I2S monitor Unix socket")
    ap.add_argument("--launch", nargs=argparse.REMAINDER, help="QEMU executable and arguments")
    args = ap.parse_args()
    Handler.board = Board()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"GBC CM4 AIO UI on http://{args.host}:{server.server_port}", flush=True)
        if args.launch:
            return launch(server, args)
        start_relays(args)
        server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
