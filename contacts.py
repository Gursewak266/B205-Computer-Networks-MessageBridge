import json
import threading
from protocol import BASE, valid_username


class Contacts:
    def __init__(self, path=BASE / "data" / "contacts.json"):
        self.path = path
        # Only one contact update can run at a time.
        self.lock = threading.Lock()
        if not path.exists():
            path.write_text("{}\n", encoding="utf-8")

    def _read(self):

        return json.loads(self.path.read_text(encoding="utf-8"))

    def list(self, username):
        with self.lock:
            return self._read().get(username, [])

    def change(self, username, contact, remove=False):
        if not valid_username(contact) or contact == username:
            raise ValueError("Use another username: 1–24 letters, digits or underscores.")
        with self.lock:
            data = self._read()
            values = set(data.get(username, []))
            # A set avoids duplicate contacts.
            values.discard(contact) if remove else values.add(contact)
            data[username] = sorted(values, key=str.lower)
            temporary = self.path.with_suffix(".tmp")
            # Finish writing before replacing the old file.
            temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            temporary.replace(self.path)
            return data[username]
