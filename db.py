"""Small MySQL helpers used by the database manager."""

import hashlib
import re
import secrets
from typing import Any

import mysql.connector
from mysql.connector import Error


_DATABASE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
_PBKDF2_ROUNDS = 120_000


def _validate_database(database: str) -> str:
    if not isinstance(database, str) or not _DATABASE_NAME.fullmatch(database):
        raise ValueError("Database name may contain only letters, numbers, and underscores")
    return database


def _connect(host: str, port: int, username: str, password: str, database: str | None = None):
    try:
        settings: dict[str, Any] = {
            "host": host,
            "port": int(port),
            "user": username,
            "password": password,
            "connection_timeout": 5,
        }
        if database is not None:
            settings["database"] = _validate_database(database)
        return mysql.connector.connect(**settings)
    except (ValueError, TypeError):
        raise ValueError("Host, port, username, and password are required") from None
    except Error as exc:
        raise RuntimeError(f"Could not connect to MySQL: {exc.msg}") from exc


def connect_test(host: str, port: int, username: str, password: str) -> bool:
    """Return True when the supplied MySQL connection details work."""
    connection = _connect(host, port, username, password)
    connection.close()
    return True


def list_databases(host: str, port: int, username: str, password: str) -> list[str]:
    """List user databases, excluding MySQL's system databases."""
    connection = _connect(host, port, username, password)
    try:
        cursor = connection.cursor()
        cursor.execute("SHOW DATABASES")
        system = {"information_schema", "mysql", "performance_schema", "sys"}
        return [row[0] for row in cursor.fetchall() if row[0].lower() not in system]
    except Error as exc:
        raise RuntimeError(f"Could not list databases: {exc.msg}") from exc
    finally:
        connection.close()


def create_database(host: str, port: int, username: str, password: str, database: str) -> None:
    """Create a database, failing clearly if it already exists."""
    database = _validate_database(database)
    connection = _connect(host, port, username, password)
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME = %s", (database,))
        if cursor.fetchone():
            raise RuntimeError(f"Database '{database}' already exists")
        cursor.execute(f"CREATE DATABASE `{database}`")
        connection.commit()
    except RuntimeError:
        raise
    except Error as exc:
        if exc.errno == 1007:
            raise RuntimeError(f"Database '{database}' already exists") from exc
        raise RuntimeError(f"Could not create database '{database}': {exc.msg}") from exc
    finally:
        connection.close()


def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def save_user(
    host: str,
    port: int,
    username: str,
    db_password: str,
    database: str,
    user_username: str,
    email: str,
    password: str,
) -> None:
    """Create app_users if needed and save one user without exposing its password."""
    if not user_username or not email or not password:
        raise ValueError("Username, email, and password are required")
    connection = _connect(host, port, username, db_password, database)
    try:
        cursor = connection.cursor()
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS app_users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                username VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        cursor.execute(
            "INSERT INTO app_users (username, email, password_hash) VALUES (%s, %s, %s)",
            (user_username, email, _password_hash(password)),
        )
        connection.commit()
    except Error as exc:
        connection.rollback()
        if exc.errno == 1062:
            raise RuntimeError(f"A user with email '{email}' already exists") from exc
        raise RuntimeError(f"Could not save user: {exc.msg}") from exc
    finally:
        connection.close()


def list_users(host: str, port: int, username: str, db_password: str, database: str) -> list[dict[str, Any]]:
    """Return users without password hashes."""
    connection = _connect(host, port, username, db_password, database)
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SHOW TABLES LIKE 'app_users'")
        if not cursor.fetchone():
            return []
        cursor.execute("SELECT id, username, email, created_at FROM app_users ORDER BY id")
        return list(cursor.fetchall())
    except Error as exc:
        raise RuntimeError(f"Could not list users: {exc.msg}") from exc
    finally:
        connection.close()
