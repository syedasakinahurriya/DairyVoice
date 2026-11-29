"""Run with:  python test_logic.py   (no extra libraries needed)"""
import os, sqlite3, tempfile, time, unittest

_tmp = tempfile.mkdtemp()
os.environ["DAIRYVOICE_DB"] = os.path.join(_tmp, "test.db")
os.environ["DAIRYVOICE_SECRET"] = "test-secret"

import database, logic  # noqa: E402

PEOPLE = [
    {"person_id": "B001", "name": "Ramesh Kumar", "role": "buyer"},
    {"person_id": "S002", "name": "Suresh Reddy", "role": "seller"},
    {"person_id": "B003", "name": "Anita", "role": "buyer"},
]


class Numbers(unittest.TestCase):
    def test_words(self):
        self.assertEqual(logic.words_to_numbers("seven point eight"), "7.8")
        self.assertEqual(logic.words_to_numbers("one and a half litres"), "1.5 litres")
        self.assertEqual(logic.words_to_numbers("twenty five litres"), "25 litres")
        self.assertEqual(logic.words_to_numbers("7 point 8"), "7.8")
        self.assertEqual(logic.words_to_numbers("2l"), "2 litres")
        self.assertEqual(logic.words_to_numbers("half litre"), "0.5 litre")


class Parser(unittest.TestCase):
    def test_buyer(self):
        r = logic.parse_command("Ramesh takes 2 litres", PEOPLE)
        self.assertEqual((r["status"], r["person"]["person_id"], r["quantity"], r["fat"]), ("ok", "B001", 2.0, None))

    def test_seller_with_fat(self):
        r = logic.parse_command("Suresh sells 3 litres with fat 7.8", PEOPLE)
        self.assertEqual((r["status"], r["person"]["person_id"], r["quantity"], r["fat"]), ("ok", "S002", 3.0, 7.8))

    def test_spoken_numbers_evening(self):
        r = logic.parse_command("suresh sold three litres fat seven point eight evening", PEOPLE)
        self.assertEqual((r["quantity"], r["fat"], r["session"]), (3.0, 7.8, "evening"))

    def test_no_fat_is_none_not_zero(self):
        r = logic.parse_command("Suresh sells 3 litres", PEOPLE)
        self.assertIsNone(r["fat"])

    def test_fat_78_is_caught(self):
        r = logic.parse_command("Suresh sells 3 litres with fat 78", PEOPLE)
        self.assertEqual(r["status"], "clarify")
        self.assertIsNone(r["fat"])
        self.assertIn("7.8", r["message"])

    def test_buyer_fat_rejected(self):
        r = logic.parse_command("Ramesh takes 2 litres fat 4", PEOPLE)
        self.assertEqual(r["status"], "clarify")
        self.assertIsNone(r["fat"])

    def test_ambiguous_name(self):
        people = PEOPLE + [{"person_id": "B004", "name": "Ramesh Naidu", "role": "buyer"}]
        r = logic.parse_command("Ramesh takes 2 litres", people)
        self.assertEqual(r["status"], "clarify")
        self.assertEqual(len(r["candidates"]), 2)
        self.assertIsNone(r["person"])
        r2 = logic.parse_command("Ramesh Naidu takes 2 litres", people)
        self.assertEqual(r2["person"]["person_id"], "B004")

    def test_role_mismatch(self):
        r = logic.parse_command("Ramesh sells 2 litres", PEOPLE)
        self.assertEqual(r["status"], "clarify")
        self.assertIn("registered as a buyer", r["message"])

    def test_missing_quantity_and_unknown_person(self):
        self.assertEqual(logic.parse_command("Ramesh takes milk", PEOPLE)["status"], "clarify")
        r = logic.parse_command("Zubair takes 2 litres", PEOPLE)
        self.assertEqual(r["status"], "clarify")
        self.assertIsNone(r["person"])

    def test_id_not_read_as_quantity(self):
        r = logic.parse_command("B001 takes 2 litres", PEOPLE)
        self.assertEqual((r["person"]["person_id"], r["quantity"]), ("B001", 2.0))

    def test_empty(self):
        self.assertEqual(logic.parse_command("  ", PEOPLE)["status"], "error")


class Pricing(unittest.TestCase):
    def setUp(self):
        database.create_tables()
        c = database.get_connection()
        c.execute("DELETE FROM price_settings")
        c.commit(); c.close()

    def put(self, role, session, ptype, rate):
        c = database.get_connection()
        c.execute("INSERT INTO price_settings(role,session,pricing_type,rate) VALUES(?,?,?,?)", (role, session, ptype, rate))
        c.commit(); c.close()

    def test_missing_prices_raise(self):
        c = database.get_connection()
        for args in [("buyer", "morning", None), ("seller", "morning", 7.8), ("seller", "morning", None)]:
            with self.assertRaises(logic.PricingError):
                logic.get_rate(c, *args)
        c.close()

    def test_rates(self):
        self.put("buyer", "morning", "fixed", 60)
        self.put("seller", "morning", "per_fat_point", 8)
        self.put("seller", "morning", "fixed", 45)
        c = database.get_connection()
        self.assertEqual(logic.get_rate(c, "buyer", "morning", None), (60.0, "fixed"))
        self.assertEqual(logic.get_rate(c, "seller", "morning", 7.8), (62.4, "per_fat_point"))
        self.assertEqual(logic.get_rate(c, "seller", "morning", None), (45.0, "fixed"))
        with self.assertRaises(logic.PricingError):
            logic.get_rate(c, "buyer", "evening", None)  # evening not set
        c.close()
        self.assertEqual(logic.calc_total(3, 62.4), 187.2)


class Auth(unittest.TestCase):
    def test_token(self):
        tok = logic.make_token("buyer", "B001")
        self.assertEqual(logic.read_token(tok)["pid"], "B001")
        body, sig = tok.split(".")
        self.assertIsNone(logic.read_token(body + "." + sig[:-2] + "AA"))
        self.assertIsNone(logic.read_token("garbage"))
        self.assertIsNone(logic.read_token(logic.make_token("owner", hours=-1)))

    def test_phone(self):
        self.assertEqual(logic.normalize_phone("+91 98765-43210"), "9876543210")
        self.assertEqual(logic.normalize_phone("9876543210"), "9876543210")


class Migration(unittest.TestCase):
    def test_old_db_keeps_data(self):
        path = os.path.join(_tmp, "old.db")
        old = sqlite3.connect(path)
        old.executescript("""
        CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, person_id TEXT UNIQUE NOT NULL, name TEXT NOT NULL, phone TEXT UNIQUE NOT NULL, role TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, person_id TEXT NOT NULL, quantity REAL NOT NULL, session TEXT NOT NULL, fat REAL, rate REAL NOT NULL, total REAL NOT NULL, transaction_date DATE NOT NULL);
        INSERT INTO people(person_id,name,phone,role) VALUES('B001','Demo','9999999999','buyer');
        INSERT INTO transactions(person_id,quantity,session,rate,total,transaction_date) VALUES('B001',2,'morning',60,120,'2026-11-01');
        """)
        old.commit(); old.close()
        database.DATABASE_NAME = path
        database.create_tables(); database.create_tables()  # twice is safe
        c = sqlite3.connect(path)
        cols = [r[1] for r in c.execute("PRAGMA table_info(transactions)")]
        self.assertIn("created_at", cols); self.assertIn("updated_at", cols)
        self.assertEqual(c.execute("SELECT total FROM transactions").fetchone()[0], 120)
        self.assertTrue(os.path.exists(path + ".before_v2.bak"))
        c.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
