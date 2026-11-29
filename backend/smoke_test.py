"""End-to-end API check. Starts the server on a throwaway database and tests the
real HTTP endpoints, including who-can-see-what.

  cd backend && pip install -r requirements.txt && python smoke_test.py
"""
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
tmp = tempfile.mkdtemp()
env = dict(os.environ, DAIRYVOICE_DB=os.path.join(tmp, "smoke.db"), DAIRYVOICE_OWNER_PASSWORD="test-pass",
           DAIRYVOICE_SECRET="smoke-secret")
server = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--port", str(PORT), "--log-level", "warning"], env=env)
passed = failed = 0


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1; print("PASS", name)
    else:
        failed += 1; print("FAIL", name, extra)


try:
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + "/api/health"); break
        except Exception:
            time.sleep(0.2)

    check("health", call("GET", "/api/health")[0] == 200)
    check("owner endpoints need login", call("GET", "/api/people")[0] == 401)
    check("wrong owner password", call("POST", "/api/login/owner", {"password": "x"})[0] == 401)
    s, d = call("POST", "/api/login/owner", {"password": "test-pass"}); O = d.get("token")
    check("owner login", s == 200 and O)

    s, b = call("POST", "/api/people", {"name": "Ramesh", "phone": "98765 43210", "role": "buyer"}, O)
    check("register buyer", s == 200 and b["person_id"].startswith("B"), b)
    BID = b["person_id"]
    s, sl = call("POST", "/api/people", {"name": "Suresh", "phone": "9123456789", "role": "seller"}, O)
    SID = sl["person_id"]
    check("register seller", s == 200 and SID.startswith("S"), sl)
    check("duplicate phone rejected", call("POST", "/api/people", {"name": "X", "phone": "+91 9876543210", "role": "buyer"}, O)[0] == 400)
    check("bad phone rejected", call("POST", "/api/people", {"name": "X", "phone": "123", "role": "buyer"}, O)[0] == 400)
    check("bad role rejected", call("POST", "/api/people", {"name": "X", "phone": "9000000009", "role": "boss"}, O)[0] == 400)

    s, e = call("POST", "/api/transactions", {"person_id": BID, "quantity": 2, "session": "morning"}, O)
    check("no price set -> friendly error", s == 400 and "not set" in e["detail"], e)

    prices = [{"role": "buyer", "session": "morning", "pricing_type": "fixed", "rate": 60},
              {"role": "seller", "session": "morning", "pricing_type": "fixed", "rate": 45},
              {"role": "seller", "session": "morning", "pricing_type": "per_fat_point", "rate": 8}]
    check("save prices", call("PUT", "/api/prices", prices, O)[0] == 200)

    s, t1 = call("POST", "/api/transactions", {"person_id": BID, "quantity": 2, "session": "morning", "transaction_date": "2026-11-10"}, O)
    check("buyer total 120", s == 200 and t1["total"] == 120 and t1["fat"] is None, t1)
    s, t2 = call("POST", "/api/transactions", {"person_id": SID, "quantity": 3, "session": "morning", "fat": 7.8, "transaction_date": "2026-11-10"}, O)
    check("seller fat total 187.2", s == 200 and t2["rate"] == 62.4 and t2["total"] == 187.2, t2)
    s, t3 = call("POST", "/api/transactions", {"person_id": SID, "quantity": 2, "session": "morning", "transaction_date": "2026-11-11"}, O)
    check("seller no fat -> fixed rate, fat stays empty", s == 200 and t3["rate"] == 45 and t3["fat"] is None, t3)
    check("fat on buyer rejected", call("POST", "/api/transactions", {"person_id": BID, "quantity": 1, "session": "morning", "fat": 4}, O)[0] == 400)
    s, e = call("POST", "/api/transactions", {"person_id": SID, "quantity": 1, "session": "morning", "fat": 78}, O)
    check("fat 78 rejected", s == 400 and "7.8" in e["detail"], e)
    check("zero quantity rejected", call("POST", "/api/transactions", {"person_id": SID, "quantity": 0, "session": "morning"}, O)[0] in (400, 422))
    check("bad session rejected", call("POST", "/api/transactions", {"person_id": SID, "quantity": 1, "session": "noon"}, O)[0] == 400)
    check("unknown person rejected", call("POST", "/api/transactions", {"person_id": "NOPE", "quantity": 1, "session": "morning"}, O)[0] == 404)

    call("PUT", "/api/prices", [{"role": "buyer", "session": "morning", "pricing_type": "fixed", "rate": 70}], O)
    s, old = call("GET", f"/api/statement/{BID}?month=2026-11", None, O)
    check("price change does not alter old rate", old["transactions"][0]["rate"] == 60 and old["totals"]["amount"] == 120, old)
    s, t4 = call("POST", "/api/transactions", {"person_id": BID, "quantity": 1, "session": "morning", "transaction_date": "2026-11-12"}, O)
    check("new entry uses new price", t4["rate"] == 70, t4)

    s, v = call("POST", "/api/voice/parse", {"text": "Suresh sells 3 litres with fat 7.8"}, O)
    check("voice parse", v["status"] == "ok" and v["person"]["person_id"] == SID and v["quantity"] == 3 and v["fat"] == 7.8, v)

    s, m = call("GET", "/api/reports/monthly?month=2026-11", None, O)
    check("monthly report totals", m["totals"]["buyer"]["amount"] == 190 and m["totals"]["seller"]["amount"] == 277.2, m)
    s, dr = call("GET", "/api/reports/daily?day=2026-11-10", None, O)
    check("daily report", dr["totals"]["buyer"]["litres"] == 2 and dr["totals"]["seller"]["litres"] == 3, dr)

    s, c = call("PUT", f"/api/transactions/{t1['id']}", {"quantity": 3, "session": "morning", "transaction_date": "2026-11-10"}, O)
    check("edit keeps saved rate", s == 200 and c["rate"] == 60 and c["total"] == 180, c)

    # customers
    check("customer wrong ID", call("POST", "/api/login/customer", {"phone": "9876543210", "person_id": SID})[0] == 401)
    s, cb = call("POST", "/api/login/customer", {"phone": "+91 98765-43210", "person_id": BID.lower()}); CB = cb.get("token")
    check("buyer login", s == 200 and cb["role"] == "buyer")
    s, my = call("GET", "/api/my/statement?month=2026-11", None, CB)
    check("buyer sees only own records", s == 200 and {t["id"] for t in my["transactions"]} == {t1["id"], t4["id"]} and my["person"]["person_id"] == BID, my)
    check("buyer cannot see people list", call("GET", "/api/people", None, CB)[0] == 403)
    check("buyer cannot see other statement", call("GET", f"/api/statement/{SID}?month=2026-11", None, CB)[0] == 403)
    check("buyer cannot add transaction", call("POST", "/api/transactions", {"person_id": BID, "quantity": 1, "session": "morning"}, CB)[0] == 403)
    check("buyer cannot delete transaction", call("DELETE", f"/api/transactions/{t1['id']}", None, CB)[0] == 403)
    check("owner token cannot use customer page", call("GET", "/api/my/statement?month=2026-11", None, O)[0] == 403)
    s, cs = call("POST", "/api/login/customer", {"phone": "9123456789", "person_id": SID})
    s, my2 = call("GET", "/api/my/statement?month=2026-11", None, cs["token"])
    check("seller sees fat + only own", all(t["id"] in (t2["id"], t3["id"]) for t in my2["transactions"]) and my2["totals"]["average_fat"] == 7.8, my2)
    check("tampered token rejected", call("GET", "/api/my/statement?month=2026-11", None, CB[:-3] + "abc")[0] == 401)

    check("cannot delete person with records", call("DELETE", f"/api/people/{BID}", None, O)[0] == 400)
    check("delete transaction", call("DELETE", f"/api/transactions/{t4['id']}", None, O)[0] == 200)
    check("bad month rejected", call("GET", "/api/reports/monthly?month=2026-13", None, O)[0] == 400)
finally:
    server.terminate()
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
