# server_twilio.py
import os
import re
import sqlite3
from datetime import datetime
from flask import Flask, request, jsonify
from twilio.rest import Client
from twilio.request_validator import RequestValidator
from dotenv import load_dotenv

load_dotenv()

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")

if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN):
    raise RuntimeError("Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env")

client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
validator = RequestValidator(TWILIO_AUTH_TOKEN)

app = Flask(__name__)
DB_PATH = os.getenv("DB_PATH", "orders.db")

# DB helpers
def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_number TEXT,
                product TEXT,
                quantity INTEGER,
                address TEXT,
                raw_message TEXT,
                created_at TEXT
            )
        """)
        conn.commit()

def save_order(from_number, product, quantity, address, raw_message):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("""
            INSERT INTO orders (from_number, product, quantity, address, raw_message, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (from_number, product, quantity, address, raw_message, datetime.utcnow().isoformat()))
        conn.commit()
        return c.lastrowid

def parse_order_from_text(text):
    """
    Very simple heuristic parser. For real use, replace with NLP parser or structured template.
    Accepts messages like:
      "Order: 2 x Ridge Gourd | Address: 12 ABC Street"
      "I want 3 brinjals to 45 Main St"
    Returns: (product, quantity, address)
    """
    text_lower = text.lower()

    # quantity: find patterns like "2 x", "x 2", "qty 2", "quantity 2", or leading number
    qty = 1
    m = re.search(r'(\d+)\s*(?:x|pcs|pieces|qty|quantity)?', text_lower)
    if m:
        qty = int(m.group(1))

    # naive product extraction: look for known product keywords
    known_products = ["ridge gourd", "brinjal", "eggplant", "chilli", "red chilli", "tomato", "leafy", "greens"]
    found = None
    for p in known_products:
        if p in text_lower:
            found = p
            break
    if not found:
        # fallback: first word after qty or "order"
        m2 = re.search(r'(?:order[:\s]*)?(\d+\s*x\s*)?([a-zA-Z ]{3,30})', text)
        found = m2.group(2).strip() if m2 else "unknown"

    # address: attempt to extract after keywords "address", "to", "deliver to"
    addr = ""
    m3 = re.search(r'(?:address[:\s]*|deliver to[:\s]*|to[:\s]*)(.+)', text, re.IGNORECASE)
    if m3:
        addr = m3.group(1).strip()
    else:
        # fallback: last 30-80 chars may be address
        if len(text) > 40:
            addr = text[-60:].strip()

    return found, qty, addr

@app.route("/whatsapp/webhook", methods=["POST"])
def whatsapp_webhook():
    # Validate Twilio signature (recommended in production)
    twilio_signature = request.headers.get("X-Twilio-Signature", "")
    url = request.url
    params = request.form.to_dict()
    if not validator.validate(url, params, twilio_signature):
        return "Invalid request signature", 403

    from_number = request.form.get("From")  # e.g. whatsapp:+919999999999
    body = request.form.get("Body", "").strip()
    if not body:
        # Could be media message; handle if needed
        body = ""

    product, qty, address = parse_order_from_text(body)
    order_id = save_order(from_number, product, qty, address, body)

    # send an acknowledgment back
    ack_msg = f"Thanks! Your order #{order_id} received: {qty} x {product}. We'll deliver to: {address or 'Address not provided'}."
    client.messages.create(
        body=ack_msg,
        from_=TWILIO_WHATSAPP_FROM,
        to=from_number
    )

    return ("", 204)

@app.route("/orders", methods=["GET"])
def list_orders():
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("SELECT id, from_number, product, quantity, address, created_at FROM orders ORDER BY created_at DESC")
        rows = c.fetchall()
        keys = ["id", "from_number", "product", "quantity", "address", "created_at"]
        result = [dict(zip(keys, r)) for r in rows]
        return jsonify(result)

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=True)
