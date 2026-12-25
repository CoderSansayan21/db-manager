# Project rules
- Python 3.10+, desktop UI in tkinter. All screens are tkinter except the dashboard.
- Dashboard only: React from CDN with Babel, no Node, no build step.
  Served by Python http.server on 127.0.0.1, opened in the browser.
- Files: main.py, db.py, dashboard_server.py, dashboard/index.html, requirements.txt
- Databases: MySQL, PostgreSQL, MongoDB. Keep all database code in db.py.
  PostgreSQL and MongoDB can be added later.
- Saved hosts go in hosts.json: name, host, port, db user. Never save the db password.
- Store user passwords as salted PBKDF2 hashes. Never display or send them.
- Use parameterized queries. Database names: letters, numbers, _ only.
- No delete-database feature.
- Run database calls in background threads with timeouts; update tkinter
  only from the main thread.
- Keep code short and simple. Do only the task asked.