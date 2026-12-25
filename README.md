# Database Manager

A desktop app (Python, tkinter) to connect to MySQL, PostgreSQL and MongoDB servers, add users to a database, and view data in a React dashboard.

## Features

- Add, connect to and remove multiple database hosts
- Default port is filled in for the selected database type
- List existing databases or create a new one
- Add a user (username, email, password) with input validation
- Duplicate emails are rejected
- User passwords are stored as salted hashes
- **View Data**: browse tables or collections and their rows (up to 100) in the dashboard, with search
- Password and other secret fields are hidden in the dashboard

## Requirements

- Python 3.10 or later
- At least one running server: MySQL, PostgreSQL or MongoDB
- Internet connection (the dashboard loads React from a CDN)

## Setup (Windows)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

On Mac or Linux, activate with `source .venv/bin/activate`.

## How to use

1. Select the database type and click **Add**.
2. Enter a name, host, port and database user.
3. Select the host, click **Connect** and enter the database password.
4. Select a database or create a new one. Names can use letters, numbers and `_`.
5. Fill in the form and save. The dashboard opens in your browser.
6. Use **View Data** to see existing data without saving anything.

## Default ports

| Database | Port |
|---|---|
| MySQL | 3306 |
| PostgreSQL | 5432 |
| MongoDB | 27017 |

## MongoDB login

If authentication is not enabled, leave the database user and password empty. If it is enabled, enter your MongoDB username and password.

## Remote servers

Use the server's IP address instead of `localhost`. The server must allow remote connections, the port must be open in the firewall, and the database user needs permission.

## Project files

| File | Purpose |
|---|---|
| `main.py` | Desktop windows |
| `db.py` | Database operations |
| `dashboard_server.py` | Local server for dashboard data |
| `dashboard/index.html` | React dashboard |
| `requirements.txt` | Python packages |
| `hosts.json` | Saved hosts, created by the app (no passwords, not committed) |
