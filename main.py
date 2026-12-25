"""Tkinter entry point for the MySQL database manager."""

import json
import re
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

import db
import dashboard_server


HOSTS_FILE = Path(__file__).with_name("hosts.json")
DATABASE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
EMAIL_FORMAT = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATABASE_TYPES = {"MySQL": "mysql", "PostgreSQL": "postgresql", "MongoDB": "mongodb"}
DEFAULT_PORTS = {"mysql": 3306, "postgresql": 5432, "mongodb": 27017}


def load_hosts() -> list[dict]:
    if not HOSTS_FILE.exists():
        return []
    try:
        with HOSTS_FILE.open("r", encoding="utf-8") as file:
            hosts = json.load(file)
        if not isinstance(hosts, list):
            raise ValueError("hosts.json must contain a list")
        for host in hosts:
            host.setdefault("type", "mysql")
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
    def __init__(self, parent: tk.Misc, on_save, initial_type: str = "mysql"):
        super().__init__(parent)
        self.on_save = on_save
        self.title("Add Database Host")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        ttk.Label(self, text="Database type").grid(row=0, column=0, padx=10, pady=6, sticky="w")
        initial_label = next((label for label, value in DATABASE_TYPES.items() if value == initial_type), "MySQL")
        self.type_var = tk.StringVar(value=initial_label)
        self.type_selector = ttk.Combobox(
            self, textvariable=self.type_var, values=list(DATABASE_TYPES), state="readonly", width=27
        )
        self.type_selector.grid(row=0, column=1, padx=10, pady=6)
        self.type_selector.bind("<<ComboboxSelected>>", self.type_changed)

        fields = ("Name", "Host", "Port", "DB user")
        self.entries: dict[str, ttk.Entry] = {}
        for row, label in enumerate(fields, start=1):
            ttk.Label(self, text=label).grid(row=row, column=0, padx=10, pady=6, sticky="w")
            entry = ttk.Entry(self, width=30)
            entry.grid(row=row, column=1, padx=10, pady=6)
            self.entries[label] = entry
        self.entries["Port"].insert(0, str(DEFAULT_PORTS.get(initial_type, 3306)))

        buttons = ttk.Frame(self)
        buttons.grid(row=len(fields) + 1, column=0, columnspan=2, pady=(4, 10))
        ttk.Button(buttons, text="Save", command=self.submit).pack(side="left", padx=5)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)
        self.bind("<Return>", lambda _event: self.submit())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.entries["Name"].focus_set()

    def type_changed(self, _event=None) -> None:
        self.entries["Port"].delete(0, tk.END)
        self.entries["Port"].insert(0, str(DEFAULT_PORTS[DATABASE_TYPES[self.type_var.get()]]))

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
        db_type = DATABASE_TYPES[self.type_var.get()]
        if not name or not host or (db_type != "mongodb" and not db_user):
            required = "Name, host, and DB user are required."
            if db_type == "mongodb":
                required = "Name and host are required. DB user is optional for MongoDB."
            messagebox.showerror("Missing details", required, parent=self)
            return
        self.on_save({"name": name, "type": db_type, "host": host, "port": port, "db_user": db_user})
        self.destroy()


class PasswordDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, db_type: str, on_submit):
        super().__init__(parent)
        self.on_submit = on_submit
        self.title(f"Connect to {db_type.title()}")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        label = "Database password (optional)" if db_type == "mongodb" else "Database password"
        ttk.Label(self, text=label).grid(row=0, column=0, padx=10, pady=10)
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


class DatabaseNameDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, on_submit):
        super().__init__(parent)
        self.on_submit = on_submit
        self.title("Create New Database")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        ttk.Label(self, text="Database name").grid(row=0, column=0, padx=10, pady=10)
        self.name = ttk.Entry(self, width=30)
        self.name.grid(row=0, column=1, padx=10, pady=10)
        buttons = ttk.Frame(self)
        buttons.grid(row=1, column=0, columnspan=2, pady=(0, 10))
        ttk.Button(buttons, text="Create", command=self.submit).pack(side="left", padx=5)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)
        self.bind("<Return>", lambda _event: self.submit())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.name.focus_set()

    def submit(self) -> None:
        name = self.name.get().strip()
        if not name:
            messagebox.showerror("Missing name", "Enter a database name.", parent=self)
        elif not DATABASE_NAME.fullmatch(name):
            messagebox.showerror(
                "Invalid name", "Database names may contain only letters, numbers, and underscores.", parent=self
            )
        else:
            self.on_submit(name)
            self.destroy()


class DatabaseWindow(tk.Toplevel):
    def __init__(self, parent: tk.Misc, host: dict, db_password: str):
        super().__init__(parent)
        self.host = host
        self.db_password = db_password
        self.title(f"Databases — {host['name']}")
        self.geometry("620x430")
        self.protocol("WM_DELETE_WINDOW", self.close)

        ttk.Label(self, text=f"Connected to {host['host']}:{host['port']}", font=("TkDefaultFont", 12, "bold")).pack(
            pady=(12, 8)
        )
        self.databases = tk.Listbox(self, height=8)
        self.databases.pack(fill="x", padx=12)
        self.databases.bind("<<ListboxSelect>>", self.database_selected)

        buttons = ttk.Frame(self)
        buttons.pack(fill="x", padx=12, pady=8)
        ttk.Button(buttons, text="Create New Database", command=self.create_database).pack(side="left")
        ttk.Button(buttons, text="View Data", command=self.view_data).pack(side="left", padx=6)
        ttk.Button(buttons, text="Back", command=self.close).pack(side="right")

        self.form = ttk.LabelFrame(self, text="Add user")
        self.form.pack(fill="x", padx=12, pady=(0, 12))
        self.form_entries: dict[str, ttk.Entry] = {}
        for row, label in enumerate(("Username", "Email", "Password")):
            ttk.Label(self.form, text=label).grid(row=row, column=0, padx=10, pady=6, sticky="w")
            entry = ttk.Entry(self.form, width=35, show="*" if label == "Password" else "")
            entry.grid(row=row, column=1, padx=10, pady=6, sticky="ew")
            self.form_entries[label] = entry
        self.form.columnconfigure(1, weight=1)
        self.selected_database: str | None = None
        self.save_button = ttk.Button(self.form, text="Save User", command=self.save_user)
        self.save_button.grid(row=3, column=0, columnspan=2, pady=(4, 10))
        self.form.pack_forget()
        self.load_databases()

    def close(self) -> None:
        self.destroy()

    def _alive(self) -> bool:
        return bool(self.winfo_exists())

    def load_databases(self, select_name: str | None = None) -> None:
        self.config(cursor="watch")
        thread = threading.Thread(target=self.fetch_databases, args=(select_name,), daemon=True)
        thread.start()

    def fetch_databases(self, select_name: str | None) -> None:
        try:
            databases = db.list_databases(
                self.host["host"], self.host["port"], self.host.get("db_user", ""), self.db_password,
                self.host.get("type", "mysql")
            )
        except Exception as exc:
            self.after(0, self.database_error, str(exc))
        else:
            self.after(0, self.show_databases, databases, select_name)

    def show_databases(self, databases: list[str], select_name: str | None) -> None:
        if not self._alive():
            return
        self.config(cursor="")
        self.databases.delete(0, tk.END)
        for database in databases:
            self.databases.insert(tk.END, database)
        if select_name in databases:
            index = databases.index(select_name)
            self.databases.selection_set(index)
            self.databases.activate(index)
            self.show_user_form(select_name)

    def database_error(self, error: str) -> None:
        if self._alive():
            self.config(cursor="")
            messagebox.showerror("Database error", error, parent=self)

    def database_selected(self, _event=None) -> None:
        selection = self.databases.curselection()
        if selection:
            self.show_user_form(self.databases.get(selection[0]))

    def show_user_form(self, database: str) -> None:
        self.selected_database = database
        self.form.configure(text=f"Add user to {database}")
        self.form.pack(fill="x", padx=12, pady=(0, 12))
        self.form_entries["Username"].focus_set()

    def create_database(self) -> None:
        DatabaseNameDialog(self, self.start_create_database)

    def view_data(self) -> None:
        if not self.selected_database:
            messagebox.showinfo("No database selected", "Select a database first.", parent=self)
            return
        self.open_dashboard()

    def open_dashboard(self) -> None:
        try:
            dashboard_url = dashboard_server.start_server(self.host, self.db_password, self.selected_database)
            webbrowser.open(dashboard_url)
        except Exception as exc:
            messagebox.showerror("Dashboard error", str(exc), parent=self)

    def start_create_database(self, database: str) -> None:
        self.config(cursor="watch")
        thread = threading.Thread(target=self.create_database_in_background, args=(database,), daemon=True)
        thread.start()

    def create_database_in_background(self, database: str) -> None:
        try:
            db.create_database(
                self.host["host"], self.host["port"], self.host.get("db_user", ""), self.db_password, database,
                self.host.get("type", "mysql")
            )
        except Exception as exc:
            self.after(0, self.database_error, str(exc))
        else:
            self.after(0, self.database_created, database)

    def database_created(self, database: str) -> None:
        if self._alive():
            messagebox.showinfo("Database created", f"Database '{database}' was created.", parent=self)
            self.load_databases(database)

    def save_user(self) -> None:
        database = self.selected_database
        values = {label: entry.get().strip() for label, entry in self.form_entries.items()}
        if not database:
            messagebox.showerror("No database selected", "Select a database first.", parent=self)
            return
        if not all(values.values()):
            messagebox.showerror("Missing fields", "Username, email, and password are required.", parent=self)
            return
        if not EMAIL_FORMAT.fullmatch(values["Email"]):
            messagebox.showerror("Invalid email", "Enter a valid email address.", parent=self)
            return
        self.config(cursor="watch")
        self.save_button.configure(state="disabled")
        thread = threading.Thread(target=self.save_user_in_background, args=(database, values), daemon=True)
        thread.start()

    def save_user_in_background(self, database: str, values: dict[str, str]) -> None:
        try:
            db.save_user(
                self.host["host"],
                self.host["port"],
                self.host.get("db_user", ""),
                self.db_password,
                database,
                values["Username"],
                values["Email"],
                values["Password"],
                self.host.get("type", "mysql"),
            )
        except Exception as exc:
            self.after(0, self.user_save_failed, str(exc))
        else:
            self.after(0, self.user_saved)

    def user_save_failed(self, error: str) -> None:
        if self._alive():
            self.config(cursor="")
            self.save_button.configure(state="normal")
            messagebox.showerror("Save failed", error, parent=self)

    def user_saved(self) -> None:
        if not self._alive():
            return
        self.config(cursor="")
        self.save_button.configure(state="normal")
        for entry in self.form_entries.values():
            entry.delete(0, tk.END)
        messagebox.showinfo("User saved", "The user was saved successfully.", parent=self)
        self.open_dashboard()


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Database Manager")
        self.root.geometry("560x360")
        self.hosts: list[dict] = []
        type_frame = ttk.Frame(root)
        type_frame.pack(fill="x", padx=12, pady=(12, 0))
        ttk.Label(type_frame, text="Database type for new host:").pack(side="left", padx=(0, 8))
        self.type_var = tk.StringVar(value="MySQL")
        ttk.Combobox(
            type_frame, textvariable=self.type_var, values=list(DATABASE_TYPES), state="readonly", width=18
        ).pack(side="left")
        self.host_list = tk.Listbox(root, height=12)
        self.host_list.pack(fill="both", expand=True, padx=12, pady=(8, 6))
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
            db_type = host.get("type", "mysql")
            self.host_list.insert(
                tk.END, f"[{db_type}] {host['name']} — {host['host']}:{host['port']} ({host.get('db_user', '')})"
            )

    def add_host(self) -> None:
        def save(host: dict) -> None:
            self.hosts.append(host)
            try:
                save_hosts(self.hosts)
                self.refresh_hosts()
            except RuntimeError as exc:
                self.hosts.pop()
                messagebox.showerror("Save error", str(exc), parent=self.root)

        HostDialog(self.root, save, DATABASE_TYPES[self.type_var.get()])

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

        PasswordDialog(self.root, host.get("type", "mysql"), start)

    def test_connection(self, host: dict, password: str) -> None:
        try:
            db.connect_test(host["host"], host["port"], host.get("db_user", ""), password, host.get("type", "mysql"))
        except Exception as exc:
            self.root.after(0, self.connection_failed, str(exc))
        else:
            self.root.after(0, self.open_database_screen, host, password)

    def connection_failed(self, error: str) -> None:
        self.root.config(cursor="")
        messagebox.showerror("Connection failed", error, parent=self.root)

    def open_database_screen(self, host: dict, password: str) -> None:
        self.root.config(cursor="")
        DatabaseWindow(self.root, host, password)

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
