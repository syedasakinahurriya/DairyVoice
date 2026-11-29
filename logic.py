"""DairyVoice business logic (no web framework needed, so it is easy to test).

Contains: phone cleaning, price lookup, login tokens, and the voice/text
command parser.
"""
import base64
import difflib
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MAX_FAT = 15.0       # sanity limit only (a reading of 78 is almost surely 7.8)
MAX_QTY = 1000.0     # sanity limit in litres
TOKEN_HOURS = 12

# ---------------------------------------------------------------- phone

def normalize_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) > 10 else digits


# -------------------------------------------------------------- pricing

class PricingError(Exception):
    pass


def get_rate(conn, role, session, fat):
    """Return (rate_per_litre, pricing_type) using the owner's current settings.

    buyer  : fixed price for that session
    seller : fat * per_fat_point price when fat is measured,
             otherwise the fixed price for that session
    """
    def fetch(ptype):
        row = conn.execute(
            "SELECT rate FROM price_settings WHERE role=? AND session=? AND pricing_type=?",
            (role, session, ptype)).fetchone()
        return None if row is None else row["rate"]

    if role == "buyer":
        fixed = fetch("fixed")
        if fixed is None:
            raise PricingError(f"The buyer price for {session} is not set yet. Please set it in Pricing.")
        return round(fixed, 2), "fixed"

    if fat is not None:
        per_point = fetch("per_fat_point")
        if per_point is None:
            raise PricingError(f"The seller fat-based rate for {session} is not set yet. Please set it in Pricing.")
        return round(fat * per_point, 2), "per_fat_point"

    fixed = fetch("fixed")
    if fixed is None:
        raise PricingError(f"The seller fixed rate (no fat reading) for {session} is not set yet. Please set it in Pricing.")
    return round(fixed, 2), "fixed"


def calc_total(quantity, rate):
    return round(quantity * rate, 2)


# --------------------------------------------------------------- tokens

def _secret():
    env = os.environ.get("DAIRYVOICE_SECRET")
    if env:
        return env.encode()
    path = Path(__file__).resolve().parent / ".secret"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip().encode()


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(role, person_id=None, hours=TOKEN_HOURS):
    payload = json.dumps({"role": role, "pid": person_id,
                          "exp": int(time.time() + hours * 3600)}).encode()
    sig = hmac.new(_secret(), payload, hashlib.sha256).digest()
    return _b64(payload) + "." + _b64(sig)


def read_token(token):
    try:
        payload_b64, sig_b64 = token.split(".")
        payload = _unb64(payload_b64)
        expected = hmac.new(_secret(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(sig_b64)):
            return None
        data = json.loads(payload)
        if data["exp"] < time.time():
            return None
        return data
    except Exception:
        return None


# --------------------------------------------------------- voice parser

NUMWORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50,
}
TENS = {"twenty", "thirty", "forty", "fifty"}
DIGIT_WORDS = {w: v for w, v in NUMWORDS.items() if v < 10}

BUYER_VERBS = {"takes", "take", "took", "taking", "buys", "buy", "bought", "buying", "purchase", "purchased"}
SELLER_VERBS = {"sells", "sell", "sold", "selling", "supplies", "supplied", "supply", "brings", "brought", "gives", "gave"}
STOPWORDS = BUYER_VERBS | SELLER_VERBS | {
    "with", "fat", "litre", "litres", "liter", "liters", "morning", "evening",
    "session", "today", "yesterday", "and", "the", "for", "add", "record",
    "milk", "percent", "from", "has", "his", "her", "night", "ltr", "ltrs",
}


def _num(token):
    if re.fullmatch(r"\d+(\.\d+)?", token):
        return float(token)
    return NUMWORDS.get(token)


def _fmt(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def words_to_numbers(text):
    """'seven point eight' -> '7.8', 'one and a half' -> '1.5', 'half' -> '0.5'."""
    text = re.sub(r"(\d)\s*(?:ltrs?|l)\b", r"\1 litres", text.lower())
    toks = text.replace(",", " ").split()
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        val = _num(t)
        if val is not None:
            if t in TENS and i + 1 < len(toks) and toks[i + 1] in DIGIT_WORDS:
                val += DIGIT_WORDS[toks[i + 1]]
                i += 1
            if toks[i + 1:i + 4] == ["and", "a", "half"]:
                val += 0.5
                i += 3
            elif toks[i + 1:i + 3] == ["and", "half"]:
                val += 0.5
                i += 2
            elif i + 2 < len(toks) and toks[i + 1] == "point" and (
                    toks[i + 2] in DIGIT_WORDS or re.fullmatch(r"\d+", toks[i + 2])):
                j, frac = i + 2, ""
                while j < len(toks) and (toks[j] in DIGIT_WORDS or re.fullmatch(r"\d+", toks[j])):
                    frac += str(DIGIT_WORDS[toks[j]]) if toks[j] in DIGIT_WORDS else toks[j]
                    j += 1
                val = float(f"{int(val)}.{frac}")
                i = j - 1
            out.append(_fmt(val))
        elif t == "half":
            out.append("0.5")
        else:
            out.append(t)
        i += 1
    return " ".join(out)


def _ist_now():
    return datetime.now(timezone(timedelta(hours=5, minutes=30)))


def _tokens(text):
    return [w for w in re.findall(r"[a-z\u0c00-\u0c7f]+", text.lower()) if len(w) >= 3 and w not in STOPWORDS]


def _match_people(text, people):
    """Return list of (score, person) best first. Higher score = better match."""
    found = []
    text_ids = set(re.findall(r"\b[bs]\d{3,}\b", text.lower()))
    words = _tokens(text)
    for p in people:
        if p["person_id"].lower() in text_ids:
            found.append((10.0, p))
            continue
        score = 0.0
        for name_tok in _tokens(p["name"]):
            best = max((difflib.SequenceMatcher(None, name_tok, w).ratio() for w in words), default=0)
            if best >= 0.8:
                score += best
        if score > 0:
            found.append((score, p))
    found.sort(key=lambda x: -x[0])
    return found


def parse_command(text, people):
    """Turn 'Suresh sells 3 litres with fat 7.8' into structured fields.

    people: list of dicts with person_id, name, role.
    Never saves anything. status is 'ok', 'clarify' or 'error'.
    """
    result = {"status": "ok", "message": "", "transcript": text, "person": None,
              "candidates": [], "quantity": None, "fat": None, "session": None, "date": None}
    problems = []
    if not text or not text.strip():
        result.update(status="error", message="I did not catch anything. Please speak or type the entry again.")
        return result

    t = words_to_numbers(text)

    # fat
    fat = None
    m = (re.search(r"(?:fat|ఫ్యాట్)\s*(?:is|of|at|=|:)?\s*(\d+(?:\.\d+)?)", t)
         or re.search(r"(\d+(?:\.\d+)?)\s*(?:percent|%)?\s*(?:fat|ఫ్యాట్)", t))
    rest = t
    if m:
        fat = float(m.group(1))
        rest = t[:m.start()] + " " + t[m.end():]

    # quantity
    rest_no_ids = re.sub(r"\b[bs]\d{3,}\b", " ", rest)
    qty = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:litres?|liters?|లీటర్లు|లీటర్స్|లీటర్)", rest_no_ids)
    if m:
        qty = float(m.group(1))
    else:
        nums = re.findall(r"\d+(?:\.\d+)?", rest_no_ids)
        if len(nums) == 1:
            qty = float(nums[0])

    # session and date
    if re.search(r"morning|ఉదయం", t):
        result["session"] = "morning"
    elif re.search(r"evening|night|సాయంత్రం", t):
        result["session"] = "evening"
    else:
        result["session"] = "morning" if _ist_now().hour < 12 else "evening"
    if "yesterday" in t:
        result["date"] = (_ist_now().date() - timedelta(days=1)).isoformat()

    # who
    words = set(re.findall(r"[a-z]+", t))
    hint = "buyer" if words & BUYER_VERBS else "seller" if words & SELLER_VERBS else None
    matches = _match_people(t, people)
    if not matches:
        problems.append("I could not find a registered person in that. Please say the name as registered, or pick the person below.")
    else:
        top = matches[0][0]
        tied = [p for s, p in matches if abs(s - top) < 0.05]
        if hint and not any(p["role"] == hint for p in tied) and not any(p["role"] == hint for _, p in matches):
            who = tied[0]
            problems.append(f"{who['name']} is registered as a {who['role']}, but you said \"{'takes' if hint == 'buyer' else 'sells'}\". Please check and pick the right person.")
            result["person"] = who
        else:
            if hint:
                preferred = [p for p in tied if p["role"] == hint]
                if preferred:
                    tied = preferred
            if len(tied) > 1:
                result["candidates"] = tied
                problems.append("More than one person matches. Which one did you mean?")
            else:
                result["person"] = tied[0]

    # checks
    if qty is None:
        problems.append("How many litres? I could not find the quantity.")
    elif qty <= 0 or qty > MAX_QTY:
        problems.append(f"{_fmt(qty)} litres does not look right. Please check the quantity.")
        qty = None
    result["quantity"] = qty

    if fat is not None:
        if result["person"] and result["person"]["role"] == "buyer":
            problems.append("Fat is only recorded for sellers, so I ignored the fat reading.")
            fat = None
        elif fat <= 0:
            problems.append("Fat must be more than zero. Leave it empty if it was not measured.")
            fat = None
        elif fat > MAX_FAT:
            suggestion = f" Did you mean {_fmt(round(fat / 10, 2))}?" if fat / 10 <= MAX_FAT else ""
            problems.append(f"Fat {_fmt(fat)} looks too high.{suggestion} Please enter the fat again.")
            fat = None
    result["fat"] = fat

    if problems:
        result["status"] = "clarify"
        result["message"] = " ".join(problems)
    else:
        result["message"] = "Please check the details below, then press Save."
    return result
