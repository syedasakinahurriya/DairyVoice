"""Creates a SEPARATE demo database (backend/demo.db) with fake people and
made-up demo prices. Use it for the public demo so real customers are never shown.

  python seed_demo.py
  DAIRYVOICE_DB=demo.db uvicorn main:app        (Windows PowerShell: $env:DAIRYVOICE_DB="demo.db")

The prices below are DEMO NUMBERS ONLY, not real dairy prices.
"""
import os
from datetime import date, timedelta
from pathlib import Path

DEMO = str(Path(__file__).resolve().parent / "demo.db")
if Path(DEMO).exists():
    Path(DEMO).unlink()
os.environ["DAIRYVOICE_DB"] = DEMO

import database  # noqa: E402
import logic  # noqa: E402

database.create_tables()
conn = database.get_connection()

PEOPLE = [("B001", "Demo Buyer Ramesh", "9000000001", "buyer"),
          ("B002", "Demo Buyer Anita", "9000000002", "buyer"),
          ("S003", "Demo Seller Suresh", "9000000003", "seller"),
          ("S004", "Demo Seller Lakshmi", "9000000004", "seller")]
for pid, name, phone, role in PEOPLE:
    conn.execute("INSERT INTO people(person_id,name,phone,role) VALUES(?,?,?,?)", (pid, name, phone, role))

DEMO_PRICES = [("buyer", "morning", "fixed", 60), ("buyer", "evening", "fixed", 60),
               ("seller", "morning", "fixed", 45), ("seller", "evening", "fixed", 45),
               ("seller", "morning", "per_fat_point", 8), ("seller", "evening", "per_fat_point", 8)]
for r in DEMO_PRICES:
    conn.execute("INSERT INTO price_settings(role,session,pricing_type,rate) VALUES(?,?,?,?)", r)

today = date.today()
for d in range(10):
    day = (today - timedelta(days=d)).isoformat()
    for session in ("morning", "evening"):
        for pid, qty, fat in [("B001", 2, None), ("B002", 1.5, None), ("S003", 3 + d % 2, 7.8 - (d % 3) * 0.2),
                              ("S004", 2.5, None if d % 4 == 0 else 6.9)]:
            role = "buyer" if pid.startswith("B") else "seller"
            rate, _ = logic.get_rate(conn, role, session, fat)
            conn.execute("""INSERT INTO transactions(person_id,quantity,session,fat,rate,total,transaction_date,created_at)
                            VALUES(?,?,?,?,?,?,?,CURRENT_TIMESTAMP)""",
                         (pid, qty, session, fat, rate, logic.calc_total(qty, rate), day))
conn.commit()
conn.close()
print("Demo database created:", DEMO)
print("Owner password: the DAIRYVOICE_OWNER_PASSWORD you set (default owner123)")
print("Customer logins: phone 9000000001 + ID B001 (buyer), phone 9000000003 + ID S003 (seller)")
