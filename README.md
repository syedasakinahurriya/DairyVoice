# 🥛 DairyVoice – Voice-First Dairy Management

Small dairies in India still write milk quantities in notebooks and on customer cards, then calculate bills by hand every month. DairyVoice lets the owner **speak or type** an entry ("Suresh sells 3 litres with fat 7.8"), checks it, saves it, and calculates daily totals, monthly buyer bills and seller payments automatically. Buyers and sellers can log in and verify their own records anytime.

Built for the India Runs on Voice Hackathon 2026 (Scaler × Wispr Flow).

## Features
- **Voice + text entry** using the browser's built-in speech recognition (no API key, no cost). The entry is understood, shown in a form, and **only saved after the owner presses Save**. Unclear names, missing litres, a wrong role, or fat like `78` (probably 7.8) trigger a question instead of a guess.
- **Three roles:** Owner (full control), Buyer and Seller (read-only, own records only).
- **Pricing set by the owner.** Nothing is assumed. The rate used is stored with every transaction, so changing prices later never changes old records.
- Fat is recorded for sellers only and is optional. A missing fat reading is stored as empty, never as zero.
- Daily totals, monthly buyer bills, monthly seller payments, printable statements.
- Owner can correct or delete entries (changes are logged in `activity_logs`).
- Works on phones and laptops.

## How amounts are calculated
| Who | Formula |
|---|---|
| Buyer | litres × buyer price (per session) |
| Seller, fat measured | litres × (fat × price per fat point) |
| Seller, fat not measured | litres × fixed seller price |

Example: 3 L at fat 7.8 with ₹8 per fat point → rate ₹62.40/L → ₹187.20. (Numbers are an example, not real dairy prices.) The owner can also type a manual rate on any entry.

## Run it
```bash
cd backend
pip install -r requirements.txt
export DAIRYVOICE_OWNER_PASSWORD="choose-a-password"   # default is owner123: change it!
uvicorn main:app --reload
```
Open `http://localhost:8000` (in Codespaces, open the forwarded port 8000). The first run makes a safety copy of an existing database (`dairyvoice.db.before_v2.bak`) and adds missing columns without deleting data.

**Owner login:** the password above. **Customer login:** phone number + customer ID (for example `B001`), given by the owner when registering.

## Demo with fake data (never show real customers)
```bash
cd backend
python seed_demo.py
DAIRYVOICE_DB=demo.db uvicorn main:app
```
Demo customer logins: `9000000001` + `B001` (buyer), `9000000003` + `S003` (seller). Demo prices are made-up numbers.

## Tests
```bash
cd backend
python test_logic.py     # pricing, voice parser, tokens, database upgrade
python smoke_test.py     # starts the server on a temporary database and tests the real API and access rules
```

## Project layout
```
backend/   main.py (API) · logic.py (pricing, voice parser, login tokens) · database.py (tables) · seed_demo.py · tests
frontend/  index.html (the whole app: plain HTML/CSS/JavaScript, no build step)
```

## Honest limitations
- **Voice** uses the browser's speech recognition, which works best in Google Chrome and needs internet. English is the main supported language. **Telugu speech recognition is offered but not fully tested**, and names must be registered in the same script that is spoken. Typing always works as a fallback.
- Login is a simple prototype (owner password; customers use phone + ID). There is no OTP/SMS and no login attempt limit. Add these before real-world use.
- Prices are configured by the owner; the only fat formula built in is "fat × price per fat point". Other formulas need a code change.
- Fat above 15 is rejected as a likely typing/speech mistake (a sanity limit, not a dairy rule).
- Data is stored in a single SQLite file, which is fine for one dairy. Back it up regularly.
