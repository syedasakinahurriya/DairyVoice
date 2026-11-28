import sqlite3

DATABASE_NAME = "dairyvoice.db"


def get_connection():
    connection = sqlite3.connect(DATABASE_NAME)
    connection.row_factory = sqlite3.Row
    return connection


def create_tables():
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

    connection.commit()
    connection.close()

