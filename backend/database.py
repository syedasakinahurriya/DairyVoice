"""DairyVoice database setup.

Safe to run many times: it only creates what is missing and never deletes data.
Set the DAIRYVOICE_DB environment variable to use a different database file
(for example a separate demo database).
"""
import os
import shutil
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATABASE_NAME = os.environ.get("DAIRYVOICE_DB", str(BASE_DIR / "dairyvoice.db"))


def get_connection():
    connection = sqlite3.connect(DATABASE_NAME)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _add_column_if_missing(cursor, table, column, definition):
    existing = [row[1] for row in cursor.execute(f"PRAGMA table_info({table})")]
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_tables():
    # One-time safety copy of an existing database before we touch it.
    backup = Path(DATABASE_NAME + ".before_v2.bak")
    if Path(DATABASE_NAME).exists() and not backup.exists():
        shutil.copy2(DATABASE_NAME, backup)

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS people (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('buyer', 'seller')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id TEXT NOT NULL,
            quantity REAL NOT NULL,
            session TEXT NOT NULL,
            fat REAL,
            rate REAL NOT NULL,
            total REAL NOT NULL,
            transaction_date DATE NOT NULL,
            FOREIGN KEY (person_id) REFERENCES people(person_id)
        )
    """)
    # Older databases do not have these columns yet.
    _add_column_if_missing(cursor, "transactions", "created_at", "TIMESTAMP")
    _add_column_if_missing(cursor, "transactions", "updated_at", "TIMESTAMP")

    # pricing_type values used by the app:
    #   buyer  + 'fixed'         -> Rs per litre
    #   seller + 'fixed'         -> Rs per litre when fat was NOT measured
    #   seller + 'per_fat_point' -> Rs per litre for each 1.0 of fat
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS price_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            session TEXT NOT NULL,
            pricing_type TEXT NOT NULL,
            rate REAL NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(role, session, pricing_type)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id INTEGER,
            action TEXT NOT NULL,
            details TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_transaction_person_date
        ON transactions(person_id, transaction_date)
    """)

    connection.commit()
    connection.close()


if __name__ == "__main__":
    create_tables()
    print("DairyVoice database updated successfully!")
