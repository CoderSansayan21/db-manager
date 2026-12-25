"""Tkinter entry point for the MySQL database manager."""

import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import db


HOSTS_FILE = Path(__file__).with_name("hosts.json")


def load_hosts() -> list[dict]:
    if not HOSTS_FILE.exists():
        return []
    try:
        with HOSTS_FILE.open("r", encoding="utf-8") as file:
            hosts = json.load(file)
        if not isinstance(hosts, list):
            raise ValueError("hosts.json must contain a list")
        return hosts
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"Could not read hosts.json: {exc}") from exc


def save_hosts(hosts: list[dict]) -> None:
    try:
        with HOSTS_FILE.open("w", encoding="utf-8") as file:
            json.dump(hosts, file, indent=2)
            file.write("\n")
    except OSError as exc:
        raise RuntimeError(f"Could not save hosts.json: {exc}") from exc


class HostDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, on_save):
        super().__init__(parent)
        self.on_save = on_save
        self.title("Add MySQL Host")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        fields = ("Name", "Host", "Port", "DB user")
        self.entries: dict[str, ttk.Entry] = {}
        for row, label in enumerate(fields):
            ttk.Label(self, text=label).grid(row=row, column=0, padx=10, pady=6, sticky="w")
            entry = ttk.Entry(self, width=30)
            entry.grid(row=row, column=1, padx=10, pady=6)
            self.entries[label] = entry
        self.entries["Port"].insert(0, "3306")

        buttons = ttk.Frame(self)
        buttons.grid(row=len(fields), column=0, columnspan=2, pady=(4, 10))
        ttk.Button(buttons, text="Save", command=self.submit).pack(side="left", padx=5)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)
        self.bind("<Return>", lambda _event: self.submit())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.entries["Name"].focus_set()

    def submit(self) -> None:
        name = self.entries["Name"].get().strip()
        host = self.entries["Host"].get().strip()
        db_user = self.entries["DB user"].get().strip()
        try:
            port = int(self.entries["Port"].get().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid port", "Port must be a number from 1 to 65535.", parent=self)
            return
        if not name or not host or not db_user:
            messagebox.showerror("Missing details", "Name, host, and DB user are required.", parent=self)
            return
        self.on_save({"name": name, "host": host, "port": port, "db_user": db_user})
        self.destroy()


class PasswordDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, on_submit):
        super().__init__(parent)
        self.on_submit = on_submit
        self.title("Connect to MySQL")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        ttk.Label(self, text="Database password").grid(row=0, column=0, padx=10, pady=10)
        self.password = ttk.Entry(self, width=30, show="*")
        self.password.grid(row=0, column=1, padx=10, pady=10)
        buttons = ttk.Frame(self)
        buttons.grid(row=1, column=0, columnspan=2, pady=(0, 10))
        ttk.Button(buttons, text="Connect", command=self.submit).pack(side="left", padx=5)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)
        self.bind("<Return>", lambda _event: self.submit())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.password.focus_set()

    def submit(self) -> None:
        self.on_submit(self.password.get())
        self.destroy()


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("MySQL Database Manager")
        self.root.geometry("560x360")
        self.hosts: list[dict] = []
        self.host_list = tk.Listbox(root, height=12)
        self.host_list.pack(fill="both", expand=True, padx=12, pady=(12, 6))
        self.host_list.bind("<Double-Button-1>", lambda _event: self.connect())

        buttons = ttk.Frame(root)
        buttons.pack(fill="x", padx=12, pady=(0, 12))
        ttk.Button(buttons, text="Add", command=self.add_host).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Remove", command=self.remove_host).pack(side="left", padx=6)
        ttk.Button(buttons, text="Connect", command=self.connect).pack(side="right")
        self.refresh_hosts()

    def refresh_hosts(self) -> None:
        self.host_list.delete(0, tk.END)
        for host in self.hosts:
            self.host_list.insert(tk.END, f"{host['name']} — {host['host']}:{host['port']} ({host['db_user']})")

    def add_host(self) -> None:
        def save(host: dict) -> None:
            self.hosts.append(host)
            try:
                save_hosts(self.hosts)
                self.refresh_hosts()
            except RuntimeError as exc:
                self.hosts.pop()
                messagebox.showerror("Save error", str(exc), parent=self.root)

        HostDialog(self.root, save)

    def remove_host(self) -> None:
        selection = self.host_list.curselection()
        if not selection:
            messagebox.showerror("No host selected", "Select a host to remove.", parent=self.root)
            return
        index = selection[0]
        if not messagebox.askyesno("Remove host", f"Remove '{self.hosts[index]['name']}'?", parent=self.root):
            return
        removed = self.hosts.pop(index)
        try:
            save_hosts(self.hosts)
            self.refresh_hosts()
        except RuntimeError as exc:
            self.hosts.insert(index, removed)
            self.refresh_hosts()
            messagebox.showerror("Save error", str(exc), parent=self.root)

    def connect(self) -> None:
        selection = self.host_list.curselection()
        if not selection:
            messagebox.showerror("No host selected", "Select a host to connect.", parent=self.root)
            return
        host = self.hosts[selection[0]]

        def start(password: str) -> None:
            self.root.config(cursor="watch")
            thread = threading.Thread(target=self.test_connection, args=(host, password), daemon=True)
            thread.start()

        PasswordDialog(self.root, start)

    def test_connection(self, host: dict, password: str) -> None:
        try:
            db.connect_test(host["host"], host["port"], host["db_user"], password)
        except Exception as exc:
            self.root.after(0, self.connection_failed, str(exc))
        else:
            self.root.after(0, self.open_database_screen, host)

    def connection_failed(self, error: str) -> None:
        self.root.config(cursor="")
        messagebox.showerror("Connection failed", error, parent=self.root)

    def open_database_screen(self, host: dict) -> None:
        self.root.config(cursor="")
        screen = tk.Toplevel(self.root)
        screen.title(f"Databases — {host['name']}")
        screen.geometry("480x240")
        ttk.Label(screen, text=f"Connected to {host['host']}:{host['port']}", font=("TkDefaultFont", 12, "bold")).pack(pady=(35, 10))
        ttk.Label(screen, text="Database screen coming soon.").pack()

    def load(self) -> None:
        try:
            self.hosts = load_hosts()
            self.refresh_hosts()
        except RuntimeError as exc:
            messagebox.showerror("Hosts error", str(exc), parent=self.root)


def main() -> None:
    root = tk.Tk()
    app = App(root)
    app.load()
    root.mainloop()


if __name__ == "__main__":
    main()
