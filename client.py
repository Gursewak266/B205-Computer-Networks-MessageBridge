import queue
import re
import socket
import threading
import time
import uuid
from pathlib import Path
from protocol import BASE, CONFIG, Decoder, encode, get_logger

log = get_logger("client")


class ChatClient:
    def __init__(self, username):
        self.username = username
        self.events = queue.Queue()
        self.outgoing = queue.Queue(maxsize=20)
        self.connected = False
        self.stopped = threading.Event()
        self.sock = None

    def start(self):
        # Connect in the background so the window stays responsive.
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, metadata, payload=b""):
        # Put outgoing messages in the sender queue.
        if not self.connected:
            raise ValueError("Not connected. Please sign in again.")
        try:
            self.outgoing.put_nowait((metadata, payload))
        except queue.Full:
            raise ValueError("Transfers are busy. Please wait and try again.") from None

    def send_file(self, recipient, path):

        self.send({"type": "local_file", "to": recipient, "path": str(path)})

    def _sender(self):
        # Send queued text and files through TCP.
        while not self.stopped.is_set():
            try:
                metadata, payload = self.outgoing.get(timeout=.5)
            except queue.Empty:
                continue
            try:
                if metadata["type"] == "local_file":
                    path = Path(metadata["path"])
                    with path.open("rb") as source:
                        payload = source.read(CONFIG["max_file_bytes"] + 1)
                    if len(payload) > CONFIG["max_file_bytes"]:
                        raise ValueError("File exceeds the configured size limit.")
                    metadata = {"type": "file", "to": metadata["to"], "filename": path.name[:255]}
                self.sock.sendall(encode(metadata, payload))
            except (OSError, ValueError) as exc:
                log.warning("Send failed: %s", exc)
                self.events.put({"type": "error", "error": str(exc)})
                if isinstance(exc, (ConnectionError, socket.timeout)):
                    self.close()

    def _save_file(self, header, payload):
        # Give each user a folder and each file a unique name.

        folder = BASE / "received_files" / self.username
        folder.mkdir(exist_ok=True)
        name = re.sub(r'[^\w.() -]', '_', header["filename"]).strip(" .")[:150] or "attachment"
        path = folder / f"{uuid.uuid4().hex[:12]}_{name}"
        path.write_bytes(payload)
        log.info("File received by %s (%d bytes)", self.username, len(payload))
        return {**header, "path": str(path)}

    def _run(self):
        # Listen for messages and status updates from the server.
        try:
            self.sock = socket.create_connection((CONFIG["tcp_host"], CONFIG["tcp_port"]), timeout=5)
            self.sock.settimeout(2)
            if self.stopped.is_set():
                return
            self.sock.sendall(encode({"type": "login", "username": self.username}))
            decoder = Decoder(CONFIG["max_file_bytes"])
            last_ping = time.monotonic()
            login_deadline = last_ping + 10
            while not self.stopped.is_set():
                try:
                    chunk = self.sock.recv(65536)
                except socket.timeout:
                    chunk = None
                if chunk == b"":
                    break
                if chunk:
                    for header, payload in decoder.feed(chunk):
                        kind = header.get("type")
                        if kind == "welcome":
                            self.connected = True
                            threading.Thread(target=self._sender, daemon=True).start()
                            log.info("Connected as %s", self.username)
                        elif kind == "login_error":
                            self.events.put({"type": "error", "error": header["error"]})
                            return
                        elif kind == "file":
                            try:
                                header = self._save_file(header, payload)
                            except OSError as exc:
                                self.events.put({"type": "error", "error": f"Could not save file: {exc}"})
                                continue
                        if kind != "pong":
                            self.events.put(header)
                if not self.connected and time.monotonic() > login_deadline:
                    raise ValueError("Server did not accept the login.")
                if self.connected and time.monotonic() - last_ping > 20:
                    # Let the server know this client is still connected.
                    self.send({"type": "ping"})
                    last_ping = time.monotonic()
        except (OSError, ValueError) as exc:
            if not self.stopped.is_set():
                log.warning("Connection failed: %s", exc)
                self.events.put({"type": "error", "error": f"Connection failed: {exc}. Check server.py and config.json."})
        finally:
            self.close()
            log.info("Disconnected %s", self.username)
            self.events.put({"type": "disconnected"})

    def close(self):
        self.connected = False
        self.stopped.set()
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.sock.close()
