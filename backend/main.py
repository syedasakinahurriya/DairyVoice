
from datetime import date

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from database import create_tables, get_connection

app = FastAPI(title="DairyVoice API")

create_tables()


# Registration details
class PersonRegistration(BaseModel):
    name: str
    phone: str
    role: str


# Milk transaction details
class TransactionEntry(BaseModel):
    person_id: str
    quantity: float
    session: str
    rate: float
    fat: float | None = None
    transaction_date: date | None = None


@app.get("/")
def home():
    return {
        "message": "Welcome to DairyVoice!",
        "status": "running"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


# Register a buyer or seller
@app.post("/register")
def register_person(person: PersonRegistration):
    name = person.name.strip()
    phone = person.phone.strip()
    role = person.role.lower().strip()

    if not name or not phone:
        raise HTTPException(400, "Name and phone are required")

    if role not in ["buyer", "seller"]:
        raise HTTPException(400, "Role must be buyer or seller")

    connection = get_connection()

    try:
        cursor = connection.cursor()

        existing = cursor.execute(
            "SELECT id FROM people WHERE phone = ?",
            (phone,)
        ).fetchone()

        if existing:
            raise HTTPException(400, "Phone number already registered")

        cursor.execute(
            """
            INSERT INTO people (person_id, name, phone, role)
            VALUES (?, ?, ?, ?)
            """,
            ("TEMP", name, phone, role)
        )

        new_id = cursor.lastrowid
        person_id = ("B" if role == "buyer" else "S") + f"{new_id:03d}"

        cursor.execute(
            "UPDATE people SET person_id = ? WHERE id = ?",
            (person_id, new_id)
        )

        connection.commit()

        return {
            "message": "Registration successful",
            "person_id": person_id,
            "name": name,
            "role": role
        }

    finally:
        connection.close()


# View all registered people
@app.get("/people")
def get_people():
    connection = get_connection()

    try:
        people = connection.execute(
            """
            SELECT person_id, name, phone, role
            FROM people
            ORDER BY id
            """
        ).fetchall()

        return [dict(person) for person in people]

    finally:
        connection.close()


# Record a milk transaction
@app.post("/transactions")
def add_transaction(entry: TransactionEntry):

    if entry.quantity <= 0:
        raise HTTPException(400, "Quantity must be greater than zero")

    if entry.rate < 0:
        raise HTTPException(400, "Rate cannot be negative")

    session = entry.session.lower().strip()

    if session not in ["morning", "evening"]:
        raise HTTPException(400, "Session must be morning or evening")

    if entry.fat is not None and entry.fat <= 0:
        raise HTTPException(400, "Fat must be greater than zero")

    connection = get_connection()

    try:
        person = connection.execute(
            """
            SELECT person_id, name, role
            FROM people
            WHERE person_id = ?
            """,
            (entry.person_id,)
        ).fetchone()

        if not person:
            raise HTTPException(404, "Person not found")

        if person["role"] == "buyer" and entry.fat is not None:
            raise HTTPException(400, "Fat is only recorded for sellers")

        transaction_date = entry.transaction_date or date.today()
        total = entry.quantity * entry.rate

        cursor = connection.cursor()

        cursor.execute(
            """
            INSERT INTO transactions
            (person_id, quantity, session, fat, rate, total, transaction_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.person_id,
                entry.quantity,
                session,
                entry.fat,
                entry.rate,
                total,
                transaction_date.isoformat()
            )
        )

        connection.commit()

        return {
            "message": "Transaction saved successfully",
            "person_name": person["name"],
            "role": person["role"],
            "quantity": entry.quantity,
            "session": session,
            "fat": entry.fat,
            "rate": entry.rate,
            "total": total,
            "date": transaction_date.isoformat()
        }

    finally:
        connection.close()


# View transactions for one person
@app.get("/transactions/{person_id}")
def get_transactions(person_id: str):

    connection = get_connection()

    try:
        person = connection.execute(
            "SELECT name FROM people WHERE person_id = ?",
            (person_id,)
        ).fetchone()

        if not person:
            raise HTTPException(404, "Person not found")

        transactions = connection.execute(
            """
            SELECT quantity, session, fat, rate, total, transaction_date
            FROM transactions
            WHERE person_id = ?
            ORDER BY transaction_date DESC, id DESC
            """,
            (person_id,)
        ).fetchall()

        return {
            "person_name": person["name"],
            "transactions": [dict(row) for row in transactions]
        }

    finally:
        connection.close()
