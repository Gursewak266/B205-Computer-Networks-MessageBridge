import tkinter as tk
from interface import MessageBridge


if __name__ == "__main__":
    # Start the desktop window.
    root = tk.Tk()
    MessageBridge(root)
    root.mainloop()
