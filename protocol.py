import json
import re
import struct
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


BASE = Path(__file__).resolve().parent
# Read the settings shared by client and server.
CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
if type(CONFIG["tcp_port"]) is not int or not 1 <= CONFIG["tcp_port"] <= 65535:
    raise ValueError("tcp_port must be between 1 and 65535")
for key in ("max_file_bytes", "max_text_length"):
    if type(CONFIG[key]) is not int or CONFIG[key] <= 0:
        raise ValueError(f"{key} must be a positive integer")
for directory in ("data", "received_files", "logs"):
    # Create folders if they are missing.
    (BASE / directory).mkdir(exist_ok=True)


def get_logger(name):
    logger = logging.getLogger(name)
    logger.setLevel(CONFIG.get("log_level", "INFO"))
    if not logger.handlers:
        # Start a new log file when this one gets too large.
        handler = RotatingFileHandler(BASE / "logs" / f"{name}.log",
                                      maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger

MAX_HEADER = 16384
USERNAME = re.compile(r"^[A-Za-z0-9_]{1,24}$")


def valid_username(value):
    return isinstance(value, str) and USERNAME.fullmatch(value) is not None


def encode(metadata, payload=b""):
    # Send header length, JSON header, then file bytes.
    header = json.dumps({**metadata, "payload_size": len(payload)},
                        separators=(",", ":")).encode("utf-8")
    if len(header) > MAX_HEADER:
        raise ValueError("Header too large")
    return struct.pack("!I", len(header)) + header + payload


class Decoder:
    def __init__(self, max_payload):
        self.buffer = bytearray()
        self.max_payload = max_payload

    def feed(self, chunk):
        # Keep partial data until the full message arrives.
        self.buffer.extend(chunk)
        frames = []
        while len(self.buffer) >= 4:
            header_size = struct.unpack("!I", self.buffer[:4])[0]
            if not 0 < header_size <= MAX_HEADER:
                raise ValueError("Invalid header size")
            if len(self.buffer) < 4 + header_size:
                break
            header = json.loads(self.buffer[4:4 + header_size])
            if not isinstance(header, dict):
                raise ValueError("Header must be an object")
            size = header.get("payload_size", 0)
            if type(size) is not int or not 0 <= size <= self.max_payload:
                raise ValueError("Invalid payload size")
            end = 4 + header_size + size
            if len(self.buffer) < end:
                break
            frames.append((header, bytes(self.buffer[4 + header_size:end])))
            del self.buffer[:end]
        return frames
