import os
import secrets
import sqlite3
import string
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, request


BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "telegram-webhook").strip("/")
DB_PATH = os.environ.get("DB_PATH", "bot.db")
REFERRALS_REQUIRED = int(os.environ.get("REFERRALS_REQUIRED", "10"))
REWARD_AMOUNT = int(os.environ.get("REWARD_AMOUNT", "100"))
FORCE_CHANNEL = os.environ.get("FORCE_CHANNEL", "@MorrisXhub").strip()
FORCE_CHANNEL_URL = os.environ.get("FORCE_CHANNEL_URL", "https://t.me/MorrisXhub").strip()
JOINED_STATUSES = {"creator", "administrator", "member"}

if not BOT_TOKEN:
    print("BOT_TOKEN is not set. The web app will run, but Telegram messages will fail.")

TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
app = Flask(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                first_name TEXT NOT NULL,
                username TEXT,
                referral_code TEXT NOT NULL UNIQUE,
                referred_by INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS referrals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                referrer_id INTEGER NOT NULL,
                referred_id INTEGER NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rewards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                code TEXT NOT NULL UNIQUE,
                amount INTEGER NOT NULL,
                issued_at TEXT NOT NULL
            );
            """
        )
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        if "channel_verified_at" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN channel_verified_at TEXT")


def telegram(method, payload):
    if not BOT_TOKEN:
        print(f"Skipped Telegram call {method}: BOT_TOKEN is missing")
        return None

    response = requests.post(f"{TELEGRAM_API}/{method}", json=payload, timeout=15)
    if not response.ok:
        print(f"Telegram {method} failed: {response.status_code} {response.text}")
    return response


def send_message(chat_id, text, reply_markup=None):
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return telegram("sendMessage", payload)


def answer_callback(callback_id, text=None, show_alert=False):
    payload = {"callback_query_id": callback_id, "show_alert": show_alert}
    if text:
        payload["text"] = text
    return telegram("answerCallbackQuery", payload)


def make_referral_code(telegram_id):
    return f"r{telegram_id}"


def make_reward_code():
    alphabet = string.ascii_uppercase + string.digits
    body = "".join(secrets.choice(alphabet) for _ in range(10))
    return f"RS{REWARD_AMOUNT}-{body}"


def bot_username():
    response = telegram("getMe", {})
    if not response or not response.ok:
        return None
    return response.json().get("result", {}).get("username")


def is_channel_member(telegram_id):
    if not FORCE_CHANNEL:
        return True

    response = telegram(
        "getChatMember",
        {"chat_id": FORCE_CHANNEL, "user_id": telegram_id},
    )
    if not response or not response.ok:
        return False

    result = response.json().get("result", {})
    return result.get("status") in JOINED_STATUSES


def referral_count(conn, telegram_id):
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM referrals WHERE referrer_id = ?",
        (telegram_id,),
    ).fetchone()
    return int(row["total"])


def ensure_user(conn, tg_user, referred_by=None):
    telegram_id = tg_user["id"]
    first_name = tg_user.get("first_name") or "Friend"
    username = tg_user.get("username")
    existing = conn.execute(
        "SELECT * FROM users WHERE telegram_id = ?",
        (telegram_id,),
    ).fetchone()

    if existing:
        conn.execute(
            "UPDATE users SET first_name = ?, username = ? WHERE telegram_id = ?",
            (first_name, username, telegram_id),
        )
        return existing, False

    conn.execute(
        """
        INSERT INTO users (
            telegram_id, first_name, username, referral_code, referred_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            telegram_id,
            first_name,
            username,
            make_referral_code(telegram_id),
            referred_by,
            utc_now(),
        ),
    )
    return conn.execute(
        "SELECT * FROM users WHERE telegram_id = ?",
        (telegram_id,),
    ).fetchone(), True


def get_referrer(conn, referral_code):
    if not referral_code:
        return None
    return conn.execute(
        "SELECT * FROM users WHERE referral_code = ?",
        (referral_code,),
    ).fetchone()


def reward_for_latest_block(conn, telegram_id, count):
    if count < REFERRALS_REQUIRED or count % REFERRALS_REQUIRED != 0:
        return None

    existing_rewards = conn.execute(
        "SELECT COUNT(*) AS total FROM rewards WHERE telegram_id = ?",
        (telegram_id,),
    ).fetchone()["total"]
    expected_rewards = count // REFERRALS_REQUIRED
    if existing_rewards >= expected_rewards:
        return None

    code = make_reward_code()
    conn.execute(
        "INSERT INTO rewards (telegram_id, code, amount, issued_at) VALUES (?, ?, ?, ?)",
        (telegram_id, code, REWARD_AMOUNT, utc_now()),
    )
    return code


def join_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "Join Channel", "url": FORCE_CHANNEL_URL}],
            [{"text": "Verify Join", "callback_data": "verify_join"}],
        ]
    }


def send_join_required(chat_id):
    send_message(
        chat_id,
        (
            "Please join our channel first.\n\n"
            "Your referral will count only after you join the channel and tap "
            "<b>Verify Join</b>."
        ),
        join_keyboard(),
    )


def menu_keyboard(ref_link):
    return {
        "inline_keyboard": [
            [{"text": "Share Referral Link", "url": ref_link}],
            [{"text": "My Progress", "callback_data": "progress"}],
        ]
    }


def credit_referral_if_ready(conn, user):
    if not user["referred_by"]:
        return False

    existing = conn.execute(
        "SELECT id FROM referrals WHERE referred_id = ?",
        (user["telegram_id"],),
    ).fetchone()
    if existing:
        return False

    if not is_channel_member(user["telegram_id"]):
        return False

    conn.execute(
        """
        INSERT OR IGNORE INTO referrals (referrer_id, referred_id, created_at)
        VALUES (?, ?, ?)
        """,
        (user["referred_by"], user["telegram_id"], utc_now()),
    )
    conn.execute(
        "UPDATE users SET channel_verified_at = ? WHERE telegram_id = ?",
        (utc_now(), user["telegram_id"]),
    )

    count = referral_count(conn, user["referred_by"])
    reward_code = reward_for_latest_block(conn, user["referred_by"], count)
    referrer = conn.execute(
        "SELECT * FROM users WHERE telegram_id = ?",
        (user["referred_by"],),
    ).fetchone()

    if referrer:
        send_message(
            referrer["telegram_id"],
            (
                f"<b>{user['first_name']}</b> joined {FORCE_CHANNEL} and verified.\n"
                f"Referral successful! Progress: <b>{count}/{REFERRALS_REQUIRED}</b>"
            ),
        )
        if reward_code:
            send_message(
                referrer["telegram_id"],
                (
                    f"Congratulations! You completed {REFERRALS_REQUIRED} successful referrals.\n\n"
                    f"Your Rs {REWARD_AMOUNT} redeem code is:\n"
                    f"<code>{reward_code}</code>"
                ),
            )

    return True


def user_home_text(conn, user, bot_name):
    count = referral_count(conn, user["telegram_id"])
    remaining = max(REFERRALS_REQUIRED - (count % REFERRALS_REQUIRED), 0)
    if remaining == REFERRALS_REQUIRED and count:
        remaining = 0
    link = f"https://t.me/{bot_name}?start={user['referral_code']}" if bot_name else user["referral_code"]

    return (
        f"Hi <b>{user['first_name']}</b>!\n\n"
        f"Your referral link:\n{link}\n\n"
        f"Successful referrals: <b>{count}</b>\n"
        f"Reward: Rs {REWARD_AMOUNT} redeem code after every {REFERRALS_REQUIRED} successful referrals.\n"
        f"Needed for next reward: <b>{remaining}</b>"
    )


def handle_start(message):
    tg_user = message.get("from", {})
    chat_id = message["chat"]["id"]
    text = message.get("text", "")
    parts = text.split(maxsplit=1)
    referral_code = parts[1].strip() if len(parts) > 1 else None

    with db() as conn:
        referrer = get_referrer(conn, referral_code)
        referred_by = None
        if referrer and referrer["telegram_id"] != tg_user["id"]:
            referred_by = referrer["telegram_id"]

        user, is_new = ensure_user(conn, tg_user, referred_by)

        if is_new and referrer and referrer["telegram_id"] != tg_user["id"]:
            referred_name = tg_user.get("first_name") or "Someone"
            send_message(
                referrer["telegram_id"],
                (
                    f"<b>{referred_name}</b> started the bot from your referral link.\n"
                    f"Waiting for them to join {FORCE_CHANNEL} before the referral is counted."
                ),
            )

        if FORCE_CHANNEL and not is_channel_member(tg_user["id"]):
            send_join_required(chat_id)
            return

        credit_referral_if_ready(conn, user)

        bot_name = bot_username()
        ref_link = f"https://t.me/{bot_name}?start={user['referral_code']}" if bot_name else ""
        send_message(chat_id, user_home_text(conn, user, bot_name), menu_keyboard(ref_link) if ref_link else None)


def handle_callback(callback):
    tg_user = callback.get("from", {})
    chat_id = callback["message"]["chat"]["id"]
    data = callback.get("data")

    with db() as conn:
        user, _ = ensure_user(conn, tg_user)
        if data == "progress":
            if FORCE_CHANNEL and not is_channel_member(tg_user["id"]):
                send_join_required(chat_id)
                answer_callback(callback["id"], "Join the channel first.", True)
                return
            bot_name = bot_username()
            send_message(chat_id, user_home_text(conn, user, bot_name))
        elif data == "verify_join":
            if not is_channel_member(tg_user["id"]):
                answer_callback(callback["id"], "You have not joined the channel yet.", True)
                send_join_required(chat_id)
                return

            conn.execute(
                "UPDATE users SET channel_verified_at = ? WHERE telegram_id = ?",
                (utc_now(), tg_user["id"]),
            )
            credited = credit_referral_if_ready(conn, user)
            bot_name = bot_username()
            if credited:
                send_message(chat_id, "Channel verified. Your referrer has received one successful referral.")
            else:
                send_message(chat_id, "Channel verified.")
            send_message(chat_id, user_home_text(conn, user, bot_name), menu_keyboard(f"https://t.me/{bot_name}?start={user['referral_code']}") if bot_name else None)

    answer_callback(callback["id"])


@app.get("/")
@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "redeem-referral-bot"})


@app.post(f"/webhook/{WEBHOOK_SECRET}")
def webhook():
    update = request.get_json(force=True, silent=True) or {}
    if "message" in update and update["message"].get("text", "").startswith("/start"):
        handle_start(update["message"])
    elif "callback_query" in update:
        handle_callback(update["callback_query"])
    return jsonify({"ok": True})


def set_webhook():
    if not BOT_TOKEN or not PUBLIC_URL:
        return
    webhook_url = f"{PUBLIC_URL}/webhook/{WEBHOOK_SECRET}"
    telegram("setWebhook", {"url": webhook_url})
    print(f"Webhook set to {webhook_url}")


init_db()
set_webhook()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
