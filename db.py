"""Database operations for MySQL, PostgreSQL, and MongoDB."""

import hashlib
import re
import secrets
from datetime import date, datetime
from typing import Any

try:
    import mysql.connector as mysql
    from mysql.connector import Error as MySQLError
except ImportError:
    mysql = None
    MySQLError = Exception

try:
    import pg8000.dbapi as postgres
except ImportError:
    postgres = None

try:
    from pymongo import MongoClient
    from pymongo.errors import DuplicateKeyError
except ImportError:
    MongoClient = None
    DuplicateKeyError = Exception


_DATABASE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
_PBKDF2_ROUNDS = 120_000
_DATABASE_TYPES = {"mysql", "postgresql", "mongodb"}


def _validate_database(database: str) -> str:
    if not isinstance(database, str) or not _DATABASE_NAME.fullmatch(database):
        raise ValueError("Database name may contain only letters, numbers, and underscores")
    return database


def _database_type(db_type: str) -> str:
    value = (db_type or "mysql").lower()
    if value not in _DATABASE_TYPES:
        raise ValueError("Database type must be mysql, postgresql, or mongodb")
    return value


def _mysql_connect(host: str, port: int, username: str, password: str, database: str | None = None):
    if mysql is None:
        raise RuntimeError("MySQL support requires mysql-connector-python")
    try:
        settings: dict[str, Any] = {
            "host": host, "port": int(port), "user": username, "password": password, "connection_timeout": 5
        }
        if database is not None:
            settings["database"] = _validate_database(database)
        return mysql.connect(**settings)
    except (ValueError, TypeError):
        raise ValueError("Host, port, username, and password are required") from None
    except MySQLError as exc:
        raise RuntimeError(f"Could not connect to MySQL: {exc.msg}") from exc


def _postgres_connect(host: str, port: int, username: str, password: str, database: str):
    if postgres is None:
        raise RuntimeError("PostgreSQL support requires pg8000")
    try:
        return postgres.connect(
            user=username, password=password, host=host, port=int(port), database=_validate_database(database), timeout=5
        )
    except (ValueError, TypeError):
        raise ValueError("Host, port, username, password, and database are required") from None
    except Exception as exc:
        raise RuntimeError(f"Could not connect to PostgreSQL: {exc}") from exc


def _mongo_connect(host: str, port: int, username: str, password: str):
    if MongoClient is None:
        raise RuntimeError("MongoDB support requires pymongo")
    if bool(username) != bool(password):
        raise ValueError("MongoDB username and password must both be provided, or both be empty")
    try:
        settings: dict[str, Any] = {
            "host": host, "port": int(port), "serverSelectionTimeoutMS": 5000, "connectTimeoutMS": 5000
        }
        if username:
            settings.update(username=username, password=password)
        client = MongoClient(**settings)
        client.admin.command("ping")
        return client
    except (ValueError, TypeError):
        raise ValueError("Host and port are required") from None
    except Exception as exc:
        raise RuntimeError(f"Could not connect to MongoDB: {exc}") from exc


def connect_test(host: str, port: int, username: str, password: str, db_type: str = "mysql") -> bool:
    """Return True when the supplied connection details work."""
    db_type = _database_type(db_type)
    if db_type == "mysql":
        connection = _mysql_connect(host, port, username, password)
        connection.close()
    elif db_type == "postgresql":
        connection = _postgres_connect(host, port, username, password, "postgres")
        connection.close()
    else:
        client = _mongo_connect(host, port, username, password)
        client.close()
    return True


def list_databases(host: str, port: int, username: str, password: str, db_type: str = "mysql") -> list[str]:
    """List non-system databases for the selected database type."""
    db_type = _database_type(db_type)
    if db_type == "mysql":
        connection = _mysql_connect(host, port, username, password)
        try:
            cursor = connection.cursor()
            cursor.execute("SHOW DATABASES")
            system = {"information_schema", "mysql", "performance_schema", "sys"}
            return [row[0] for row in cursor.fetchall() if row[0].lower() not in system]
        except MySQLError as exc:
            raise RuntimeError(f"Could not list MySQL databases: {exc.msg}") from exc
        finally:
            connection.close()
    if db_type == "postgresql":
        connection = _postgres_connect(host, port, username, password, "postgres")
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT datname FROM pg_database WHERE datallowconn = TRUE AND NOT datistemplate "
                "AND datname NOT IN (%s, %s) ORDER BY datname", ("postgres", "rdsadmin")
            )
            return [row[0] for row in cursor.fetchall()]
        except Exception as exc:
            raise RuntimeError(f"Could not list PostgreSQL databases: {exc}") from exc
        finally:
            connection.close()
    client = _mongo_connect(host, port, username, password)
    try:
        return sorted(name for name in client.list_database_names() if name not in {"admin", "config", "local"})
    except Exception as exc:
        raise RuntimeError(f"Could not list MongoDB databases: {exc}") from exc
    finally:
        client.close()


def create_database(host: str, port: int, username: str, password: str, database: str, db_type: str = "mysql") -> None:
    """Create a database, failing clearly if it already exists."""
    database = _validate_database(database)
    db_type = _database_type(db_type)
    if db_type == "mysql":
        connection = _mysql_connect(host, port, username, password)
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME = %s", (database,))
            if cursor.fetchone():
                raise RuntimeError(f"Database '{database}' already exists")
            cursor.execute(f"CREATE DATABASE `{database}`")
            connection.commit()
        except RuntimeError:
            raise
        except MySQLError as exc:
            if exc.errno == 1007:
                raise RuntimeError(f"Database '{database}' already exists") from exc
            raise RuntimeError(f"Could not create MySQL database '{database}': {exc.msg}") from exc
        finally:
            connection.close()
        return
    if db_type == "postgresql":
        connection = _postgres_connect(host, port, username, password, "postgres")
        try:
            # CREATE DATABASE is not allowed inside a PostgreSQL transaction.
            connection.autocommit = True
            cursor = connection.cursor()
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
            if cursor.fetchone():
                raise RuntimeError(f"Database '{database}' already exists")
            cursor.execute(f'CREATE DATABASE "{database}"')
        except RuntimeError:
            raise
        except Exception as exc:
            if "already exists" in str(exc).lower():
                raise RuntimeError(f"Database '{database}' already exists") from exc
            raise RuntimeError(f"Could not create PostgreSQL database '{database}': {exc}") from exc
        finally:
            connection.close()
        return
    client = _mongo_connect(host, port, username, password)
    try:
        if database in client.list_database_names():
            raise RuntimeError(f"Database '{database}' already exists")
        database_handle = client[database]
        database_handle.create_collection("app_users")
        database_handle.app_users.create_index("email", unique=True)
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Could not create MongoDB database '{database}': {exc}") from exc
    finally:
        client.close()


def _valid_object_name(name: str, allow_schema: bool = False) -> str:
    parts = name.split(".") if allow_schema else [name]
    if not parts or any(not _DATABASE_NAME.fullmatch(part) for part in parts):
        raise ValueError("Table or collection name contains invalid characters")
    return name


def _valid_collection_name(name: str) -> str:
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError("Collection name is invalid")
    return name


def _quote_identifier(name: str, quote: str) -> str:
    return quote + name.replace(quote, quote + quote) + quote


def _quote_postgres_object(name: str) -> str:
    _valid_object_name(name, allow_schema=True)
    return ".".join(_quote_identifier(part, '"') for part in name.split("."))


def _sensitive_field(name: Any) -> bool:
    field_name = str(name).lower()
    return any(term in field_name for term in ("password", "passwd", "hash", "salt", "token", "secret"))


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items() if not _sensitive_field(key)}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _safe_record(record: dict[str, Any]) -> dict[str, Any]:
    return _json_value(record)


def list_objects(host: str, port: int, username: str, password: str, database: str, db_type: str = "mysql") -> list[str]:
    """List tables or collections without modifying the selected database."""
    database = _validate_database(database)
    db_type = _database_type(db_type)
    if db_type == "mysql":
        connection = _mysql_connect(host, port, username, password, database)
        try:
            cursor = connection.cursor()
            cursor.execute("SHOW TABLES")
            return [row[0] for row in cursor.fetchall()]
        except MySQLError as exc:
            raise RuntimeError(f"Could not list MySQL tables: {exc.msg}") from exc
        finally:
            connection.close()
    if db_type == "postgresql":
        connection = _postgres_connect(host, port, username, password, database)
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_type = 'BASE TABLE' AND table_schema NOT IN (%s, %s) "
                "ORDER BY table_schema, table_name", ("pg_catalog", "information_schema")
            )
            return [f"{row[0]}.{row[1]}" for row in cursor.fetchall()]
        except Exception as exc:
            raise RuntimeError(f"Could not list PostgreSQL tables: {exc}") from exc
        finally:
            connection.close()
    client = _mongo_connect(host, port, username, password)
    try:
        return sorted(client[database].list_collection_names())
    except Exception as exc:
        raise RuntimeError(f"Could not list MongoDB collections: {exc}") from exc
    finally:
        client.close()


def list_records(
    host: str, port: int, username: str, password: str, database: str, object_name: str,
    search: str = "", page: int = 1, page_size: int = 50, db_type: str = "mysql"
) -> dict[str, Any]:
    """Read a page of table/collection records and dynamic field names."""
    database = _validate_database(database)
    db_type = _database_type(db_type)
    try:
        page = max(1, int(page))
        page_size = min(100, max(1, int(page_size)))
    except (TypeError, ValueError):
        raise ValueError("Page and page size must be numbers") from None
    search = str(search or "")[:200]
    offset = (page - 1) * page_size

    if db_type == "mysql":
        table = _valid_object_name(object_name)
        connection = _mysql_connect(host, port, username, password, database)
        try:
            cursor = connection.cursor()
            cursor.execute(f"SHOW COLUMNS FROM {_quote_identifier(table, '`')}")
            fields = [row[0] for row in cursor.fetchall() if not _sensitive_field(row[0])]
            if not fields:
                return {"fields": [], "records": [], "total": 0, "page": page, "page_size": page_size}
            quoted_fields = ", ".join(_quote_identifier(field, "`") for field in fields)
            where = ""
            params: list[Any] = []
            if search:
                where = " WHERE " + " OR ".join(f"CAST({_quote_identifier(field, '`')} AS CHAR) LIKE %s" for field in fields)
                params = [f"%{search}%"] * len(fields)
            cursor.execute(f"SELECT COUNT(*) FROM {_quote_identifier(table, '`')}{where}", params)
            total = cursor.fetchone()[0]
            cursor.execute(
                f"SELECT {quoted_fields} FROM {_quote_identifier(table, '`')}{where} LIMIT %s OFFSET %s",
                params + [page_size, offset],
            )
            records = [dict(zip(fields, row)) for row in cursor.fetchall()]
            return {"fields": fields, "records": [_safe_record(record) for record in records], "total": total,
                    "page": page, "page_size": page_size}
        except MySQLError as exc:
            raise RuntimeError(f"Could not read MySQL table: {exc.msg}") from exc
        finally:
            connection.close()

    if db_type == "postgresql":
        object_name = _valid_object_name(object_name, allow_schema=True)
        schema, table = object_name.split(".")
        connection = _postgres_connect(host, port, username, password, database)
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position", (schema, table)
            )
            fields = [row[0] for row in cursor.fetchall() if not _sensitive_field(row[0])]
            if not fields:
                return {"fields": [], "records": [], "total": 0, "page": page, "page_size": page_size}
            quoted_fields = ", ".join(_quote_identifier(field, '"') for field in fields)
            quoted_object = _quote_postgres_object(object_name)
            where = ""
            params = []
            if search:
                where = " WHERE " + " OR ".join(f"CAST({_quote_identifier(field, chr(34))} AS TEXT) ILIKE %s" for field in fields)
                params = [f"%{search}%"] * len(fields)
            cursor.execute(f"SELECT COUNT(*) FROM {quoted_object}{where}", params)
            total = cursor.fetchone()[0]
            cursor.execute(
                f"SELECT {quoted_fields} FROM {quoted_object}{where} LIMIT %s OFFSET %s", params + [page_size, offset]
            )
            records = [dict(zip(fields, row)) for row in cursor.fetchall()]
            return {"fields": fields, "records": [_safe_record(record) for record in records], "total": total,
                    "page": page, "page_size": page_size}
        except Exception as exc:
            raise RuntimeError(f"Could not read PostgreSQL table: {exc}") from exc
        finally:
            connection.close()

    object_name = _valid_collection_name(object_name)
    client = _mongo_connect(host, port, username, password)
    try:
        collection = client[database][object_name]
        sample = list(collection.find({}, {"_id": 0}).limit(1000))
        fields = sorted({str(field) for record in sample for field in record if not _sensitive_field(field)})
        query: dict[str, Any] = {}
        if search and fields:
            query["$or"] = [{field: {"$regex": re.escape(search), "$options": "i"}} for field in fields]
        total = collection.count_documents(query)
        records = list(collection.find(query, {"_id": 0}).skip(offset).limit(page_size))
        return {"fields": fields, "records": [_safe_record(record) for record in records], "total": total,
                "page": page, "page_size": page_size}
    except Exception as exc:
        raise RuntimeError(f"Could not read MongoDB collection: {exc}") from exc
    finally:
        client.close()


def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def _ensure_mongo_users(database_handle):
    if "app_users" not in database_handle.list_collection_names():
        database_handle.create_collection("app_users")
    collection = database_handle.app_users
    collection.create_index("email", unique=True)
    return collection


def save_user(
    host: str, port: int, username: str, db_password: str, database: str, user_username: str, email: str,
    password: str, db_type: str = "mysql"
) -> None:
    """Save a user with a salted PBKDF2 hash and never return the hash."""
    if not user_username or not email or not password:
        raise ValueError("Username, email, and password are required")
    database = _validate_database(database)
    db_type = _database_type(db_type)
    if db_type == "mongodb":
        client = _mongo_connect(host, port, username, db_password)
        try:
            collection = _ensure_mongo_users(client[database])
            collection.insert_one({
                "username": user_username, "email": email, "password_hash": _password_hash(password),
                "created_at": datetime.utcnow(),
            })
        except DuplicateKeyError as exc:
            raise RuntimeError(f"A user with email '{email}' already exists") from exc
        except Exception as exc:
            raise RuntimeError(f"Could not save MongoDB user: {exc}") from exc
        finally:
            client.close()
        return
    if db_type == "postgresql":
        connection = _postgres_connect(host, port, username, db_password, database)
        try:
            cursor = connection.cursor()
            cursor.execute(
                """CREATE TABLE IF NOT EXISTS app_users (
                    id BIGSERIAL PRIMARY KEY, username VARCHAR(255) NOT NULL,
                    email VARCHAR(255) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            cursor.execute(
                "INSERT INTO app_users (username, email, password_hash) VALUES (%s, %s, %s)",
                (user_username, email, _password_hash(password)),
            )
            connection.commit()
        except Exception as exc:
            connection.rollback()
            if "23505" in str(getattr(exc, "sqlstate", "")) or "duplicate key" in str(exc).lower():
                raise RuntimeError(f"A user with email '{email}' already exists") from exc
            raise RuntimeError(f"Could not save PostgreSQL user: {exc}") from exc
        finally:
            connection.close()
        return
    connection = _mysql_connect(host, port, username, db_password, database)
    try:
        cursor = connection.cursor()
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS app_users (
                id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        cursor.execute(
            "INSERT INTO app_users (username, email, password_hash) VALUES (%s, %s, %s)",
            (user_username, email, _password_hash(password)),
        )
        connection.commit()
    except MySQLError as exc:
        connection.rollback()
        if exc.errno == 1062:
            raise RuntimeError(f"A user with email '{email}' already exists") from exc
        raise RuntimeError(f"Could not save MySQL user: {exc.msg}") from exc
    finally:
        connection.close()


def list_users(
    host: str, port: int, username: str, db_password: str, database: str, db_type: str = "mysql"
) -> list[dict[str, Any]]:
    """Return usernames, emails, and dates without password hashes."""
    database = _validate_database(database)
    db_type = _database_type(db_type)
    if db_type == "mongodb":
        client = _mongo_connect(host, port, username, db_password)
        try:
            database_handle = client[database]
            if "app_users" not in database_handle.list_collection_names():
                return []
            return list(database_handle.app_users.find(
                {}, {"_id": 0, "username": 1, "email": 1, "created_at": 1}
            ).sort("created_at", 1))
        except Exception as exc:
            raise RuntimeError(f"Could not list MongoDB users: {exc}") from exc
        finally:
            client.close()
    if db_type == "postgresql":
        connection = _postgres_connect(host, port, username, db_password, database)
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT EXISTS (SELECT FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = 'app_users')"
            )
            if not cursor.fetchone()[0]:
                return []
            cursor.execute("SELECT username, email, created_at FROM app_users ORDER BY id")
            return [{"username": row[0], "email": row[1], "created_at": row[2]} for row in cursor.fetchall()]
        except Exception as exc:
            raise RuntimeError(f"Could not list PostgreSQL users: {exc}") from exc
        finally:
            connection.close()
    connection = _mysql_connect(host, port, username, db_password, database)
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SHOW TABLES LIKE 'app_users'")
        if not cursor.fetchone():
            return []
        cursor.execute("SELECT username, email, created_at FROM app_users ORDER BY id")
        return list(cursor.fetchall())
    except MySQLError as exc:
        raise RuntimeError(f"Could not list MySQL users: {exc.msg}") from exc
    finally:
        connection.close()
