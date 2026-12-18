import queue
import sys
import shutil
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox, simpledialog
from client import ChatClient
from protocol import CONFIG, valid_username


class MessageBridge:
    def __init__(self, root):
        self.root = root
        root.title("MessageBridge")
        self.fit_window()
        root.configure(bg="#f2f6f5")
        self.client = None
        self.contacts = []
        self.online = set()
        self.history = {}
        self.unread = {}
        self.selected = None
        self.images = []
        self.rows = []
        self.error_text = ""
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f2f6f5")
        style.configure("TLabel", background="#f2f6f5", foreground="#194b58", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 25, "bold"))
        style.configure("TButton", font=("Segoe UI", 10), padding=(8, 7), width=7)
        style.configure("Accent.TButton", background="#175568", foreground="white")
        style.map("Accent.TButton", background=[("active", "#24758a")])
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.show_login()
        root.after(100, self.poll)

    def fit_window(self):
        # Leave room for a second client beside this one.
        left, top = 0, 0
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        side = 0
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
            user32.GetAncestor.restype = wintypes.HWND
            own_window = user32.GetAncestor(self.root.winfo_id(), 2)
            area = wintypes.RECT()
            if user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0):
                left, top = area.left, area.top
                screen_width = area.right - area.left
                screen_height = area.bottom - area.top
            occupied = []
            callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            @callback_type
            def find_client(handle, unused):
                if handle == own_window:
                    return True
                title = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(handle, title, len(title))
                if user32.IsWindowVisible(handle) and title.value == "MessageBridge":
                    position = wintypes.RECT()
                    user32.GetWindowRect(handle, ctypes.byref(position))
                    occupied.append(0 if position.left < left + screen_width // 2 else 1)
                return True

            user32.EnumWindows(find_client, 0)
            side = 1 if 0 in occupied and 1 not in occupied else 0
        width = screen_width // 2 - 24
        height = min(760, screen_height - 60)
        self.root.minsize(min(500, width), min(480, height))
        self.root.geometry(f"{width}x{height}+{left + side * (screen_width // 2) + 8}+{top + 8}")

    def clear(self):
        for child in self.root.winfo_children():
            child.destroy()

    def show_login(self):
        # Build the username and connect screen.
        self.clear()
        panel = ttk.Frame(self.root, padding=20)
        panel.place(relx=.5, rely=.5, anchor="center")
        ttk.Label(panel, text="MessageBridge", style="Title.TLabel").pack(pady=(0, 12))
        ttk.Label(panel, text="Connect. Share. Keep the conversation going.").pack(pady=(0, 28))
        ttk.Label(panel, text="Your username").pack(anchor="w")
        self.username_entry = ttk.Entry(panel, width=36, font=("Segoe UI", 12))
        self.username_entry.pack(pady=10, ipady=6)
        self.username_entry.focus_set()
        self.username_entry.bind("<Return>", lambda event: self.login())
        ttk.Label(panel, text="1–24 letters, digits or underscores · Case-sensitive").pack()
        self.login_button = ttk.Button(panel, text="Connect →", style="Accent.TButton", command=self.login)
        self.login_button.pack(fill="x", pady=20)
        self.login_status = ttk.Label(panel, text=self.error_text, wraplength=360)
        self.login_status.pack()
        ttk.Label(panel, text="Private-network demo · No passwords or encryption").pack(pady=(25, 0))

    def login(self):
        if self.client is not None:
            return
        username = self.username_entry.get().strip()
        if not valid_username(username):
            self.login_status.config(text="Use 1–24 letters, digits or underscores.")
            return
        self.error_text = ""
        self.contacts, self.history, self.unread = [], {}, {}
        self.online, self.selected = set(), None
        self.client = ChatClient(username)
        self.login_button.state(["disabled"])
        self.login_status.config(text="Connecting to the server…")
        self.client.start()

    def show_chat(self):
        # Build the contact list and chat area.
        self.clear()
        top = tk.Frame(self.root, bg="#184f60", height=75)
        top.pack(fill="x")
        brand = tk.Frame(top, bg="#184f60")
        brand.pack(side="left", padx=14, pady=10)
        tk.Label(brand, text="MessageBridge ↗", bg="#184f60", fg="white", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        tk.Label(brand, text=f"● Connected   |   {self.client.username}", bg="#184f60", fg="#d5f1e5", font=("Segoe UI", 10)).pack(anchor="w")
        ttk.Button(top, text="Sign out", command=self.logout).pack(side="right", padx=12)
        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True)
        side = ttk.Frame(body, padding=10, width=155)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ttk.Label(side, text="Contacts", font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(0, 15))
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.draw_contacts())
        ttk.Entry(side, textvariable=self.search).pack(fill="x", pady=(0, 8))
        ttk.Label(side, text="Search by username").pack(anchor="w", pady=(0, 15))
        self.contact_list = tk.Listbox(side, bg="#f2f6f5", fg="#214f5d", selectbackground="#cde5de", selectforeground="#173e48", relief="flat", highlightthickness=0, font=("Segoe UI", 12), activestyle="none", exportselection=False)
        self.contact_list.pack(fill="both", expand=True)
        self.contact_list.bind("<<ListboxSelect>>", self.choose_contact)
        ttk.Button(side, text="+ Add contact", command=self.add_contact).pack(fill="x", pady=(12, 8))
        ttk.Button(side, text="Remove contact", command=self.remove_contact).pack(fill="x")
        chat = ttk.Frame(body, padding=(10, 12, 12, 10))
        chat.pack(side="left", fill="both", expand=True)
        self.heading = ttk.Label(chat, text="Your next conversation", font=("Segoe UI", 14, "bold"))
        self.heading.pack(anchor="w")
        self.presence_label = ttk.Label(chat, text="Select a contact to begin")
        self.presence_label.pack(anchor="w", pady=(3, 12))
        transcript = ttk.Frame(chat)
        transcript.pack(fill="both", expand=True)
        self.messages = tk.Text(transcript, width=1, height=1, wrap="word", bg="white", fg="#234752", relief="flat", font=("Segoe UI", 11), padx=10, pady=12, state="disabled", cursor="arrow")
        scrollbar = ttk.Scrollbar(transcript, command=self.messages.yview)
        self.messages.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.messages.pack(fill="both", expand=True)
        self.messages.tag_configure("mine", foreground="#126451", lmargin1=60, lmargin2=60, spacing3=14)
        self.messages.tag_configure("other", foreground="#264e69", spacing3=14)
        self.messages.tag_configure("meta", foreground="#7a8d91", font=("Segoe UI", 9), spacing1=10)
        self.status = ttk.Label(chat, text="Messages last for this session. Received files are saved locally.", wraplength=600)
        self.status.pack(anchor="w", pady=8)
        self.composer = tk.Text(chat, width=1, height=3, wrap="word", font=("Segoe UI", 11), relief="solid", borderwidth=1, padx=10, pady=10)
        self.composer.pack(fill="x")
        self.composer.bind("<Return>", self.enter_send)
        actions = ttk.Frame(chat)
        actions.pack(fill="x", pady=(10, 0))
        self.photo_button = ttk.Button(actions, text="Photo", command=lambda: self.attach(True))
        self.photo_button.pack(side="left", padx=(0, 8))
        self.file_button = ttk.Button(actions, text="File", command=self.attach)
        self.file_button.pack(side="left")
        self.send_button = ttk.Button(actions, text="Send ↗", style="Accent.TButton", command=self.send_text)
        self.send_button.pack(side="right")
        ttk.Label(chat, text=f"Files up to {CONFIG['max_file_bytes'] / 1048576:g} MB").pack(anchor="w", pady=(5, 0))
        chat.bind("<Configure>", self.wrap_labels)
        self.draw_contacts()
        self.draw_messages()
        self.update_presence()

    def wrap_labels(self, event):
        # Wrap long text when the window is narrow.
        width = max(120, event.width - 24)
        for label in (self.heading, self.presence_label, self.status):
            label.configure(wraplength=width)

    def draw_contacts(self):
        if not hasattr(self, "contact_list") or not self.contact_list.winfo_exists():
            return
        self.contact_list.delete(0, "end")
        query = self.search.get().lower()
        self.rows = sorted(name for name in set(self.contacts) | set(self.history) if query in name.lower())
        for index, name in enumerate(self.rows):
            count = f"  ({self.unread[name]})" if self.unread.get(name) else ""
            self.contact_list.insert("end", f"{'●' if name in self.online else '○'}  {name}{count}")
            if name == self.selected:
                self.contact_list.selection_set(index)

    def choose_contact(self, event=None):
        selection = self.contact_list.curselection()
        if selection:
            self.selected = self.rows[selection[0]]
            self.unread.pop(self.selected, None)
            self.heading.config(text=self.selected)
            self.draw_contacts()
            self.draw_messages()
            self.update_presence()

    def update_presence(self):
        # Allow sending only when the selected user is online.
        active = bool(self.client and self.client.connected and self.selected in self.online)
        for button in (self.photo_button, self.file_button, self.send_button):
            button.state(["!disabled"] if active else ["disabled"])
        self.composer.config(state="normal" if active else "disabled")
        if self.selected:
            self.presence_label.config(text="● Online" if self.selected in self.online else "○ Offline — messages cannot be sent yet")

    def draw_messages(self):
        # Show the conversation for the selected contact.
        self.messages.config(state="normal")
        self.messages.delete("1.0", "end")

        for child in self.messages.winfo_children():
            # Remove old file buttons before drawing again.
            child.destroy()
        self.images.clear()
        if not self.selected:
            self.messages.insert("end", "Good conversations start here.\n\nAdd a friend by username, then say hello.")
        for index, event in enumerate(self.history.get(self.selected, [])):
            mine = event["from"] == self.client.username
            tag = "mine" if mine else "other"
            clock = time.strftime("%H:%M", time.localtime(event["time"]))
            self.messages.insert("end", f"{'You' if mine else event['from']} · {clock}\n", "meta")
            if event["type"] == "text":
                self.messages.insert("end", event["text"] + "\n", tag)
            else:
                self.messages.insert("end", f"{event['filename']} ({event['size']:,} bytes)\n", tag)
                path = event["path"]

                if Path(path).suffix.lower() in (".png", ".gif") and event["size"] < 2_000_000:
                    # Tk can preview PNG and GIF without extra packages.
                    try:
                        image = tk.PhotoImage(file=path)
                        scale = max(1, (image.width() + 319) // 320, (image.height() + 219) // 220)
                        image = image.subsample(scale)
                        self.images.append(image)
                        self.messages.image_create("end", image=image)
                        self.messages.insert("end", "\n")
                    except tk.TclError:
                        self.messages.insert("end", "Preview unavailable; save the photo to view it.\n", "meta")
                save = ttk.Button(self.messages, text="Save as…", command=lambda p=path, n=event["filename"]: self.save_as(p, n))
                self.messages.window_create("end", window=save)
                self.messages.insert("end", "\n")
        self.messages.config(state="disabled")
        self.messages.see("end")

    def send_command(self, command):
        try:
            self.client.send(command)
        except (ValueError, OSError) as exc:
            self.status.config(text=str(exc))

    def add_contact(self):
        name = simpledialog.askstring("Add contact", "Exact username:", parent=self.root)
        if name:
            self.send_command({"type": "add_contact", "username": name.strip()})

    def remove_contact(self):
        if self.selected:
            self.send_command({"type": "remove_contact", "username": self.selected})

    def enter_send(self, event):
        # Shift+Enter adds a line; Enter sends the message.
        if event.state & 1:
            return None
        self.send_text()
        return "break"

    def send_text(self):
        if not self.selected or self.selected not in self.online:
            return
        text = self.composer.get("1.0", "end-1c").strip()
        if not text:
            return
        if len(text) > CONFIG["max_text_length"]:
            self.status.config(text=f"Maximum message length: {CONFIG['max_text_length']} characters.")
            return
        try:
            self.client.send({"type": "text", "to": self.selected, "text": text})
            self.composer.delete("1.0", "end")
        except ValueError as exc:
            self.status.config(text=str(exc))

    def attach(self, photo=False):
        if not self.selected or self.selected not in self.online:
            return
        types = [("Photos", "*.png *.gif *.jpg *.jpeg"), ("All files", "*.*")] if photo else [("All files", "*.*")]
        path = filedialog.askopenfilename(parent=self.root, filetypes=types)
        if path:
            try:
                self.client.send_file(self.selected, path)
                self.status.config(text="Sending file… PNG/GIF preview inline; other formats can be saved.")
            except ValueError as exc:
                self.status.config(text=str(exc))

    def save_as(self, source, filename):
        # Copy the received file to the chosen location.
        destination = filedialog.asksaveasfilename(parent=self.root, initialfile=Path(source).name.split("_", 1)[-1])
        if destination:
            try:
                shutil.copyfile(source, destination)
                self.status.config(text=f"Saved to {destination}")
            except OSError as exc:
                messagebox.showerror("Save failed", str(exc), parent=self.root)

    def poll(self):
        # Read network events here so only Tk updates the widgets.
        client = self.client
        if client:

            for _ in range(100):
                try:
                    event = client.events.get_nowait()
                except queue.Empty:
                    break
                kind = event["type"]
                if kind == "welcome":
                    self.show_chat()
                elif kind == "presence":
                    self.online = set(event["users"])
                    self.draw_contacts()
                    self.update_presence()
                elif kind == "contacts":
                    self.contacts = event["contacts"]
                    self.draw_contacts()
                elif kind in ("text", "file"):
                    other = event["to"] if event["from"] == client.username else event["from"]
                    self.history.setdefault(other, []).append(event)
                    if self.selected == other:
                        self.draw_messages()
                    elif event["from"] != client.username:
                        self.unread[other] = self.unread.get(other, 0) + 1
                    self.draw_contacts()
                    self.status.config(text="File saved in received_files." if kind == "file" else "Message routed through TCP.")
                elif kind == "error":
                    self.error_text = event["error"]
                    if hasattr(self, "status") and self.status.winfo_exists():
                        self.status.config(text=self.error_text)
                    else:
                        self.login_status.config(text=self.error_text)
                elif kind == "disconnected":
                    self.client = None
                    self.error_text = self.error_text or "Disconnected. Sign in to reconnect."
                    self.show_login()
                    break
        self.root.after(100, self.poll)

    def logout(self):
        if self.client:
            self.client.close()
        self.client = None
        self.error_text = ""
        self.show_login()

    def close(self):
        if self.client:
            self.client.close()
        self.root.destroy()
