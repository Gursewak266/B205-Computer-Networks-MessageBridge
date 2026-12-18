import selectors
import socket
import time
import uuid
from dataclasses import dataclass, field
from protocol import Decoder, encode, valid_username, CONFIG, get_logger
from contacts import Contacts

log = get_logger("server")


@dataclass
class Peer:
    # Store the socket and pending data for one client.
    sock: socket.socket
    decoder: Decoder
    username: str = ""
    output: bytearray = field(default_factory=bytearray)
    last_seen: float = field(default_factory=time.monotonic)


class MessageServer:
    def __init__(self, host=None, port=None):
        self.selector = selectors.DefaultSelector()
        # Watch several client sockets without blocking.
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((host or CONFIG["tcp_host"], CONFIG["tcp_port"] if port is None else port))
        self.listener.listen()
        self.listener.setblocking(False)
        self.selector.register(self.listener, selectors.EVENT_READ)
        self.users = {}
        self.contacts = Contacts()
        self.running = True

    def queue(self, peer, metadata, payload=b""):
        # Keep outgoing bytes until the socket is ready.
        packet = encode(metadata, payload)

        if len(peer.output) + len(packet) > CONFIG["max_file_bytes"] * 4 + 65536:
            raise ValueError("Receiver is too slow; retry later")
        peer.output.extend(packet)
        self.selector.modify(peer.sock, selectors.EVENT_READ | selectors.EVENT_WRITE, peer)

    def presence(self):
        # Send the online user list to every client.
        for peer in list(self.users.values()):
            try:
                self.queue(peer, {"type": "presence", "users": sorted(self.users)})
            except (ValueError, OSError):
                log.warning("Presence update could not be queued for %s", peer.username)

    def close_peer(self, peer):
        # Remove the disconnected user and update everyone.
        self.selector.unregister(peer.sock)
        peer.sock.close()
        if self.users.get(peer.username) is peer:
            del self.users[peer.username]
            log.info("Disconnected %s", peer.username)
            self.presence()

    def handle(self, peer, header, payload):
        kind = header.get("type")
        if not peer.username:
            # The first message must contain a valid username.
            name = header.get("username")
            if kind != "login" or not valid_username(name):
                raise ValueError("Invalid username")
            if name in self.users:
                self.queue(peer, {"type": "login_error", "error": "That username is already online."})
                return
            peer.username = name
            self.users[name] = peer
            self.queue(peer, {"type": "welcome", "username": name})
            log.info("Connected %s", name)
            self.presence()
            self.queue(peer, {"type": "contacts", "contacts": self.contacts.list(name)})
            return
        if kind == "ping":
            self.queue(peer, {"type": "pong"})
            return
        if kind in ("add_contact", "remove_contact"):
            # Keep contact storage on the server.
            values = self.contacts.change(peer.username, header.get("username"), kind == "remove_contact")
            self.queue(peer, {"type": "contacts", "contacts": values})
            return
        if kind not in ("text", "file"):
            raise ValueError("Unsupported message type")
        recipient = header.get("to")
        if not valid_username(recipient) or recipient == peer.username:
            raise ValueError("Choose another valid recipient")
        target = self.users.get(recipient)
        # Offline users cannot receive messages.
        if target is None:
            raise ValueError("Recipient is offline. Messages are not queued offline.")
        message = {"type": kind, "id": uuid.uuid4().hex, "from": peer.username,
                   "to": recipient, "time": time.time()}
        if kind == "text":
            text = header.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > CONFIG["max_text_length"] or payload:
                raise ValueError("Invalid text message")
            message["text"] = text.strip()
        else:
            filename = header.get("filename")
            if not isinstance(filename, str) or not filename or len(filename) > 255:
                raise ValueError("Invalid filename")
            message["filename"] = filename
            message["size"] = len(payload)


        packet_size = len(encode(message, payload))
        # Check space for both copies before sending.
        limit = CONFIG["max_file_bytes"] * 4 + 65536
        if any(len(connection.output) + packet_size > limit for connection in (peer, target)):
            raise ValueError("Transfer queue is full; retry later")
        self.queue(target, message, payload)

        self.queue(peer, message, payload)
        # The sender also gets a copy for their chat window.
        log.info("Routed %s %s -> %s (%d bytes)", kind, peer.username, recipient, len(payload))

    def run(self):
        log.info("TCP server listening on %s", self.listener.getsockname())
        try:
            while self.running:
                for key, mask in self.selector.select(timeout=1):
                    # Handle only sockets that are ready.
                    if key.fileobj is self.listener:
                        sock, _ = self.listener.accept()
                        sock.setblocking(False)
                        self.selector.register(sock, selectors.EVENT_READ,
                                               Peer(sock, Decoder(CONFIG["max_file_bytes"])))
                        continue
                    peer = key.data
                    try:
                        if mask & selectors.EVENT_READ:
                            chunk = peer.sock.recv(65536)
                            if not chunk:
                                self.close_peer(peer)
                                continue
                            peer.last_seen = time.monotonic()
                            for header, payload in peer.decoder.feed(chunk):
                                try:
                                    self.handle(peer, header, payload)
                                except ValueError as exc:
                                    self.queue(peer, {"type": "error", "error": str(exc)})
                        if mask & selectors.EVENT_WRITE and peer.output:
                            sent = peer.sock.send(peer.output)
                            del peer.output[:sent]
                            if not peer.output:
                                self.selector.modify(peer.sock, selectors.EVENT_READ, peer)
                    except BlockingIOError:
                        pass
                    except (OSError, ValueError, TypeError) as exc:
                        log.warning("Connection error for %s: %s", peer.username, exc)
                        self.close_peer(peer)
                for key in list(self.selector.get_map().values()):
                    if key.data and time.monotonic() - key.data.last_seen > 90:
                        self.close_peer(key.data)
        finally:
            for key in list(self.selector.get_map().values()):
                key.fileobj.close()
            self.selector.close()


if __name__ == "__main__":
    server = MessageServer()
    print(f"MessageBridge TCP server: {server.listener.getsockname()}")
    try:
        server.run()
    except KeyboardInterrupt:
        print("Server stopped.")
