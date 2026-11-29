"""DairyVoice API (FastAPI + SQLite).

Run from the backend folder:  uvicorn main:app --reload
"""
import hmac
import json
import os
import re
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import logic
from database import create_tables, get_connection

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
OWNER_PASSWORD = os.environ.get("DAIRYVOICE_OWNER_PASSWORD", "owner123")

app = FastAPI(title="DairyVoice API")
create_tables()

if OWNER_PASSWORD == "owner123":
    print("WARNING: using the default owner password 'owner123'. "
          "Set DAIRYVOICE_OWNER_PASSWORD before any real use.")


# ------------------------------------------------------------ auth helpers

def current_user(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Please log in.")
    data = logic.read_token(authorization[7:])
    if not data:
        raise HTTPException(401, "Your session has expired. Please log in again.")
    return data


def owner_only(user=Depends(current_user)):
    if user["role"] != "owner":
        raise HTTPException(403, "Only the owner can do this.")
    return user


def customer_only(user=Depends(current_user)):
    if user["role"] not in ("buyer", "seller"):
        raise HTTPException(403, "This page is for customers.")
    return user


# ------------------------------------------------------------------ models

class OwnerLogin(BaseModel):
    password: str


class CustomerLogin(BaseModel):
    phone: str
    person_id: str


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str
    role: str
    customer_id: str | None = None


class PersonUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str


class TransactionIn(BaseModel):
    person_id: str
    quantity: float = Field(gt=0, le=logic.MAX_QTY)
    session: str
    fat: float | None = None
    transaction_date: date | None = None
    rate: float | None = Field(default=None, ge=0)   # optional manual rate


class TransactionUpdate(BaseModel):
    quantity: float = Field(gt=0, le=logic.MAX_QTY)
    session: str
    fat: float | None = None
    transaction_date: date
    rate: float | None = Field(default=None, ge=0)


class PriceItem(BaseModel):
    role: str
    session: str
    pricing_type: str
    rate: float | None = Field(default=None, ge=0)   # None = clear the setting


class VoiceIn(BaseModel):
    text: str


# ----------------------------------------------------------------- helpers

def clean_session(value):
    session = (value or "").lower().strip()
    if session not in ("morning", "evening"):
        raise HTTPException(400, "Session must be morning or evening.")
    return session


def check_month(month):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        raise HTTPException(400, "Month must look like 2026-11.")
    return month


def month_range(month):
    return f"{month}-01", f"{month}-31"


def check_fat(fat, role):
    if fat is None:
        return None
    if role == "buyer":
        raise HTTPException(400, "Fat is only recorded for sellers.")
    if fat <= 0:
        raise HTTPException(400, "Fat must be more than zero. Leave it empty if it was not measured.")
    if fat > logic.MAX_FAT:
        raise HTTPException(400, f"Fat {fat:g} looks too high (for example the machine shows 7.8, not 78). Please check it.")
    return fat


def get_person(conn, person_id):
    person = conn.execute(
        "SELECT person_id, name, phone, role FROM people WHERE person_id = ?", (person_id,)
    ).fetchone()
    if not person:
        raise HTTPException(404, "Person not found.")
    return person


def rate_or_400(conn, role, session, fat):
    try:
        return logic.get_rate(conn, role, session, fat)
    except logic.PricingError as error:
        raise HTTPException(400, str(error))


def log_action(conn, transaction_id, action, details):
    conn.execute(
        "INSERT INTO activity_logs (transaction_id, action, details) VALUES (?, ?, ?)",
        (transaction_id, action, json.dumps(details)),
    )


def statement(conn, person_id, month):
    person = get_person(conn, person_id)
    start, end = month_range(month)
    rows = conn.execute(
        """SELECT id, transaction_date, session, quantity, fat, rate, total
           FROM transactions
           WHERE person_id = ? AND transaction_date BETWEEN ? AND ?
           ORDER BY transaction_date, CASE session WHEN 'morning' THEN 0 ELSE 1 END, id""",
        (person_id, start, end),
    ).fetchall()
    items = [dict(r) for r in rows]
    litres = round(sum(i["quantity"] for i in items), 3)
    amount = round(sum(i["total"] for i in items), 2)
    fat_items = [i for i in items if i["fat"] is not None]
    fat_litres = sum(i["quantity"] for i in fat_items)
    avg_fat = round(sum(i["fat"] * i["quantity"] for i in fat_items) / fat_litres, 2) if fat_litres else None
    return {
        "person": {"person_id": person["person_id"], "name": person["name"], "role": person["role"]},
        "month": month,
        "transactions": items,
        "totals": {"entries": len(items), "litres": litres, "amount": amount, "average_fat": avg_fat},
    }


# ---------------------------------------------------------------- frontend

@app.get("/", include_in_schema=False)
def home():
    page = FRONTEND_DIR / "index.html"
    if page.exists():
        return FileResponse(page)
    return {"message": "Welcome to DairyVoice!", "status": "running"}


@app.get("/api/health")
def health():
    return {"status": "healthy"}


# ------------------------------------------------------------------- login

@app.post("/api/login/owner")
def login_owner(body: OwnerLogin):
    if not hmac.compare_digest(body.password.encode(), OWNER_PASSWORD.encode()):
        raise HTTPException(401, "Wrong password.")
    return {"token": logic.make_token("owner"), "role": "owner", "name": "Owner"}


@app.post("/api/login/customer")
def login_customer(body: CustomerLogin):
    conn = get_connection()
    try:
        person = conn.execute(
            "SELECT person_id, name, phone, role FROM people WHERE person_id = ?",
            (body.person_id.strip().upper(),),
        ).fetchone()
        phone_ok = person and logic.normalize_phone(person["phone"]) == logic.normalize_phone(body.phone)
        if not phone_ok:
            raise HTTPException(401, "Phone number and customer ID do not match.")
        return {
            "token": logic.make_token(person["role"], person["person_id"]),
            "role": person["role"], "name": person["name"], "person_id": person["person_id"],
        }
    finally:
        conn.close()


# ------------------------------------------------------------------ people

@app.get("/api/people")
def list_people(user=Depends(owner_only)):
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT person_id, name, phone, role FROM people ORDER BY role, name"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/people")
def register_person(person: PersonIn, user=Depends(owner_only)):
    name = person.name.strip()
    role = person.role.lower().strip()
    phone = logic.normalize_phone(person.phone)
    if not name:
        raise HTTPException(400, "Name is required.")
    if role not in ("buyer", "seller"):
        raise HTTPException(400, "Role must be buyer or seller.")
    if len(phone) != 10:
        raise HTTPException(400, "Phone number must have 10 digits.")

    conn = get_connection()
    try:
        for row in conn.execute("SELECT phone FROM people").fetchall():
            if logic.normalize_phone(row["phone"]) == phone:
                raise HTTPException(400, "This phone number is already registered.")

        custom_id = (person.customer_id or "").strip().upper()
        if custom_id:
            if not re.fullmatch(r"[A-Z0-9]{3,12}", custom_id):
                raise HTTPException(400, "Customer ID must be 3-12 letters or digits.")
            if conn.execute("SELECT 1 FROM people WHERE person_id = ?", (custom_id,)).fetchone():
                raise HTTPException(400, "This customer ID is already used.")

        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO people (person_id, name, phone, role) VALUES (?, ?, ?, ?)",
            (f"TEMP-{os.urandom(4).hex()}", name, phone, role),
        )
        new_id = cursor.lastrowid
        if custom_id:
            person_id = custom_id
        else:
            prefix = "B" if role == "buyer" else "S"
            person_id = f"{prefix}{new_id:03d}"
            k = 0
            while conn.execute("SELECT 1 FROM people WHERE person_id = ?", (person_id,)).fetchone():
                k += 1
                person_id = f"{prefix}{new_id:03d}-{k}"
        cursor.execute("UPDATE people SET person_id = ? WHERE id = ?", (person_id, new_id))
        conn.commit()
        return {"message": "Registered successfully.", "person_id": person_id,
                "name": name, "phone": phone, "role": role}
    finally:
        conn.close()


@app.put("/api/people/{person_id}")
def update_person(person_id: str, body: PersonUpdate, user=Depends(owner_only)):
    phone = logic.normalize_phone(body.phone)
    if len(phone) != 10:
        raise HTTPException(400, "Phone number must have 10 digits.")
    conn = get_connection()
    try:
        get_person(conn, person_id)
        for row in conn.execute("SELECT person_id, phone FROM people").fetchall():
            if row["person_id"] != person_id and logic.normalize_phone(row["phone"]) == phone:
                raise HTTPException(400, "This phone number belongs to someone else.")
        conn.execute("UPDATE people SET name = ?, phone = ? WHERE person_id = ?",
                     (body.name.strip(), phone, person_id))
        conn.commit()
        return {"message": "Updated."}
    finally:
        conn.close()


@app.delete("/api/people/{person_id}")
def delete_person(person_id: str, user=Depends(owner_only)):
    conn = get_connection()
    try:
        get_person(conn, person_id)
        used = conn.execute("SELECT COUNT(*) FROM transactions WHERE person_id = ?", (person_id,)).fetchone()[0]
        if used:
            raise HTTPException(400, "This person has milk records, so they cannot be deleted.")
        conn.execute("DELETE FROM people WHERE person_id = ?", (person_id,))
        conn.commit()
        return {"message": "Deleted."}
    finally:
        conn.close()


# ------------------------------------------------------------------ prices

@app.get("/api/prices")
def get_prices(user=Depends(owner_only)):
    conn = get_connection()
    try:
        rows = conn.execute("SELECT role, session, pricing_type, rate FROM price_settings").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.put("/api/prices")
def save_prices(items: list[PriceItem], user=Depends(owner_only)):
    allowed = {("buyer", "fixed"), ("seller", "fixed"), ("seller", "per_fat_point")}
    conn = get_connection()
    try:
        for item in items:
            session = clean_session(item.session)
            if (item.role, item.pricing_type) not in allowed:
                raise HTTPException(400, f"Unknown price type: {item.role} / {item.pricing_type}")
            if item.rate is None:
                conn.execute(
                    "DELETE FROM price_settings WHERE role=? AND session=? AND pricing_type=?",
                    (item.role, session, item.pricing_type))
            else:
                conn.execute(
                    """INSERT INTO price_settings (role, session, pricing_type, rate)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(role, session, pricing_type)
                       DO UPDATE SET rate = excluded.rate, updated_at = CURRENT_TIMESTAMP""",
                    (item.role, session, item.pricing_type, item.rate))
        conn.commit()
        return {"message": "Prices saved. Old transactions keep the rate they were saved with."}
    finally:
        conn.close()


@app.get("/api/rate")
def preview_rate(person_id: str, session: str, fat: float | None = None, user=Depends(owner_only)):
    """Shows the rate and formula that would be used (for the entry form)."""
    conn = get_connection()
    try:
        person = get_person(conn, person_id)
        session = clean_session(session)
        fat = check_fat(fat, person["role"])
        rate, ptype = rate_or_400(conn, person["role"], session, fat)
        if ptype == "per_fat_point":
            note = f"fat {fat:g} x per-fat rate = Rs {rate:g} per litre"
        else:
            note = f"fixed rate Rs {rate:g} per litre"
        return {"rate": rate, "pricing_type": ptype, "note": note}
    finally:
        conn.close()


# ------------------------------------------------------------ transactions

@app.post("/api/transactions")
def add_transaction(entry: TransactionIn, user=Depends(owner_only)):
    session = clean_session(entry.session)
    conn = get_connection()
    try:
        person = get_person(conn, entry.person_id)
        fat = check_fat(entry.fat, person["role"])
        if entry.rate is not None:
            rate = round(entry.rate, 2)
        else:
            rate, _ = rate_or_400(conn, person["role"], session, fat)
        total = logic.calc_total(entry.quantity, rate)
        day = (entry.transaction_date or date.today()).isoformat()
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO transactions
               (person_id, quantity, session, fat, rate, total, transaction_date, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
            (entry.person_id, entry.quantity, session, fat, rate, total, day))
        log_action(conn, cursor.lastrowid, "create",
                   {"person_id": entry.person_id, "quantity": entry.quantity, "session": session,
                    "fat": fat, "rate": rate, "total": total, "date": day})
        conn.commit()
        return {"message": "Saved.", "id": cursor.lastrowid, "person_name": person["name"],
                "role": person["role"], "quantity": entry.quantity, "session": session,
                "fat": fat, "rate": rate, "total": total, "date": day}
    finally:
        conn.close()


@app.get("/api/transactions")
def list_transactions(person_id: str | None = None, day: str | None = None,
                      month: str | None = None, user=Depends(owner_only)):
    sql = """SELECT t.id, t.person_id, p.name, p.role, t.transaction_date, t.session,
                    t.quantity, t.fat, t.rate, t.total
             FROM transactions t JOIN people p ON p.person_id = t.person_id WHERE 1=1"""
    args = []
    if person_id:
        sql += " AND t.person_id = ?"
        args.append(person_id)
    if day:
        sql += " AND t.transaction_date = ?"
        args.append(day)
    if month:
        start, end = month_range(check_month(month))
        sql += " AND t.transaction_date BETWEEN ? AND ?"
        args += [start, end]
    sql += " ORDER BY t.transaction_date DESC, t.id DESC LIMIT 500"
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


@app.put("/api/transactions/{transaction_id}")
def update_transaction(transaction_id: int, body: TransactionUpdate, user=Depends(owner_only)):
    session = clean_session(body.session)
    conn = get_connection()
    try:
        old = conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
        if not old:
            raise HTTPException(404, "Record not found.")
        person = get_person(conn, old["person_id"])
        fat = check_fat(body.fat, person["role"])
        if body.rate is not None:
            rate = round(body.rate, 2)
        elif session == old["session"] and fat == old["fat"]:
            rate = old["rate"]            # keep the rate the record was saved with
        else:
            rate, _ = rate_or_400(conn, person["role"], session, fat)
        total = logic.calc_total(body.quantity, rate)
        conn.execute(
            """UPDATE transactions SET quantity=?, session=?, fat=?, rate=?, total=?,
               transaction_date=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (body.quantity, session, fat, rate, total, body.transaction_date.isoformat(), transaction_id))
        log_action(conn, transaction_id, "update", {"before": dict(old), "after": {
            "quantity": body.quantity, "session": session, "fat": fat, "rate": rate,
            "total": total, "date": body.transaction_date.isoformat()}})
        conn.commit()
        return {"message": "Updated.", "rate": rate, "total": total}
    finally:
        conn.close()


@app.delete("/api/transactions/{transaction_id}")
def delete_transaction(transaction_id: int, user=Depends(owner_only)):
    conn = get_connection()
    try:
        old = conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
        if not old:
            raise HTTPException(404, "Record not found.")
        log_action(conn, transaction_id, "delete", dict(old))
        conn.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))
        conn.commit()
        return {"message": "Deleted."}
    finally:
        conn.close()


# ------------------------------------------------------------------- voice

@app.post("/api/voice/parse")
def voice_parse(body: VoiceIn, user=Depends(owner_only)):
    """Understands a spoken or typed command. It never saves anything."""
    conn = get_connection()
    try:
        people = [dict(r) for r in conn.execute("SELECT person_id, name, role FROM people").fetchall()]
    finally:
        conn.close()
    return logic.parse_command(body.text[:300], people)


# ----------------------------------------------------------------- reports

@app.get("/api/reports/daily")
def daily_report(day: str, user=Depends(owner_only)):
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, "Date must look like 2026-11-28.")
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT p.role, t.session, COUNT(*) AS entries,
                      ROUND(SUM(t.quantity), 3) AS litres, ROUND(SUM(t.total), 2) AS amount
               FROM transactions t JOIN people p ON p.person_id = t.person_id
               WHERE t.transaction_date = ? GROUP BY p.role, t.session""", (day,)).fetchall()
        groups = [dict(r) for r in rows]
        totals = {}
        for role in ("buyer", "seller"):
            mine = [g for g in groups if g["role"] == role]
            totals[role] = {"litres": round(sum(g["litres"] for g in mine), 3),
                            "amount": round(sum(g["amount"] for g in mine), 2)}
        return {"date": day, "groups": groups, "totals": totals}
    finally:
        conn.close()


@app.get("/api/reports/monthly")
def monthly_report(month: str, user=Depends(owner_only)):
    check_month(month)
    conn = get_connection()
    try:
        ids = conn.execute(
            """SELECT DISTINCT p.person_id FROM transactions t
               JOIN people p ON p.person_id = t.person_id
               WHERE t.transaction_date BETWEEN ? AND ?""", month_range(month)).fetchall()
        people = []
        for row in ids:
            s = statement(conn, row["person_id"], month)
            people.append({**s["person"], **s["totals"]})
        people.sort(key=lambda p: (p["role"], p["name"].lower()))
        sums = {}
        for role in ("buyer", "seller"):
            mine = [p for p in people if p["role"] == role]
            sums[role] = {"litres": round(sum(p["litres"] for p in mine), 3),
                          "amount": round(sum(p["amount"] for p in mine), 2)}
        return {"month": month, "people": people, "totals": sums}
    finally:
        conn.close()


@app.get("/api/statement/{person_id}")
def owner_statement(person_id: str, month: str, user=Depends(owner_only)):
    check_month(month)
    conn = get_connection()
    try:
        return statement(conn, person_id, month)
    finally:
        conn.close()


# ---------------------------------------------- customer (read-only, own data)

@app.get("/api/my/statement")
def my_statement(month: str, user=Depends(customer_only)):
    """The person is taken from the login token, never from the request,
    so a customer can only ever see their own records."""
    check_month(month)
    conn = get_connection()
    try:
        return statement(conn, user["pid"], month)
    finally:
        conn.close()
