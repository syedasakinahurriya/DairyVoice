 
import sqlite3

DATABASE_NAME = "dairyvoice.db"


def get_connection():
    connection = sqlite3.connect(DATABASE_NAME)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def create_tables():
    connection = get_connection()
    cursor = connection.cursor()

    # Buyers and sellers
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS people (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            role TEXT NOT NULL
                CHECK(role IN ('buyer', 'seller')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Daily milk transactions
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id TEXT NOT NULL,
            quantity REAL NOT NULL CHECK(quantity > 0),
            session TEXT NOT NULL
                CHECK(session IN ('morning', 'evening')),
            fat REAL,
            rate REAL NOT NULL CHECK(rate >= 0),
            total REAL NOT NULL CHECK(total >= 0),
            transaction_date DATE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (person_id)
                REFERENCES people(person_id)
        )
    """)

    # Owner-configurable milk prices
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

    # History of owner corrections and deletions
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


