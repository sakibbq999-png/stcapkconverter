#!/usr/bin/env python3
"""STC COMMUNITY APK Builder Bot (Powered by STC Community).

Requirements: Python 3.10+ and python-telegram-bot 21/22 with httpx.

Set TELEGRAM_BOT_TOKEN in the environment (or replace DEFAULT_BOT_TOKEN).
Run: python stc_apk_creator_bot.py
"""

import hashlib
import hmac
import html
import io
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

# ======================== CONFIGURATION ========================
BRAND_NAME = "STC COMMUNITY"
POWERED_BY = "POWERED BY STC COMMUNITY"

OWNER_ID = 8628601100
OWNER_LINK = "https://t.me/ownerstcsakib"
CHANNEL_LINK = "https://t.me/stccommunitymain"

API_URL = "https://api.apkcreatorx.cv/api/v1/build"
DOCS_URL = "https://docs.apkcreatorx.cv/"

# Binance Pay / Spot Auto-Verification Config
BINANCE_PAY_ID = os.getenv("BINANCE_PAY_ID", "1073988500").strip()
BINANCE_API_KEY = os.getenv(
    "BINANCE_API_KEY",
    "RglMfSn3YLUg5a7W5VD19auQaE75Z86h6NycYZAKHmHu67Vdr5STWy1oQaKyXETs",
).strip()
BINANCE_API_SECRET = os.getenv(
    "BINANCE_API_SECRET",
    "oEcTobqH3bGbw8JsmtUibIevQJ8hyUXKbRu6s3uLrTEmH9cjm1qyj1Neua4kURmb",
).strip()
BINANCE_BASE_URL = "https://api.binance.com"

DB_PATH = os.getenv("BOT_DB_PATH", "stc_apk_bot.db")

# File limits
MAX_SOURCE = 16 * 1024 * 1024
MAX_ICON = 12 * 1024 * 1024

# Conversation states
(
    NAME,
    PACKAGE,
    SOURCE,
    PHP_CONSENT,
    ICON,
    CUSTOMIZE,
    WAIT_TX_ID,
    ADMIN_BROADCAST,
    ADMIN_ADD_PLAN,
    ADMIN_ADD_SUB,
    ADMIN_BAN_USER,
) = range(11)

SKIP_BUTTON = "⏭ Skip"
CANCEL_BUTTON = "✕ Cancel"
NEW_BUTTON = "＋ New Build"
PLANS_BUTTON = "💎 Buy Plan"
PROFILE_BUTTON = "👤 My Plan"
CHANNEL_BUTTON = "📢 Official Channel"
OWNER_BUTTON = "👑 Contact Owner"
CONSENT_BUTTON = "✅ I Consent"
DECLINE_BUTTON = "✕ No, Cancel"

DEFAULT_CUSTOMIZATION = {
    "version_name": "1.0",
    "version_code": "1",
    "appearance_mode": "auto",
    "rotation": "auto",
    "splash": "true",
    "splash_duration": "1500",
    "fullscreen": "false",
    "hide_title_bar": "true",
    "allow_long_press": "true",
    "show_loading": "true",
    "allow_zoom": "true",
    "pc_mode": "false",
    "media_autoplay": "false",
    "swipe_refresh": "true",
    "camera": "false",
    "microphone": "false",
}

CUSTOMIZATION_FIELDS = {
    "version_name",
    "version_code",
    "title_bar_color",
    "rotation",
    "homepage",
    "splash",
    "splash_duration",
    "fullscreen",
    "hide_title_bar",
    "allow_long_press",
    "show_loading",
    "allow_zoom",
    "pc_mode",
    "media_autoplay",
    "swipe_refresh",
    "camera",
    "microphone",
    "appearance_mode",
    "appearance_color",
    "update_token",
}

PACKAGE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+\Z")
COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\Z")


# ======================== DATABASE ========================
def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                plan_name TEXT,
                expires_at TEXT,
                builds_left INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                joined_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                price_usdt REAL NOT NULL,
                duration_days INTEGER NOT NULL,
                build_limit INTEGER NOT NULL,
                description TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                tx_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                plan_id INTEGER,
                plan_name TEXT,
                amount REAL,
                currency TEXT,
                verified_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        # Seed default plans if empty
        count = conn.execute("SELECT COUNT(*) FROM plans").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT INTO plans (name, price_usdt, duration_days, build_limit, description) VALUES (?, ?, ?, ?, ?)",
                [
                    ("Starter", 5.0, 30, 10, "10 APK Builds • 30 Days"),
                    ("Pro", 12.0, 30, 40, "40 APK Builds • 30 Days"),
                    ("Unlimited", 25.0, 30, 9999, "Unlimited APK Builds • 30 Days"),
                ],
            )
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('free_mode', '0')"
        )
        conn.commit()


def upsert_user(user) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT user_id FROM users WHERE user_id = ?", (user.id,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                (user.username or "", user.full_name or "", user.id),
            )
        else:
            conn.execute(
                "INSERT INTO users (user_id, username, full_name, joined_at) VALUES (?, ?, ?, ?)",
                (user.id, user.username or "", user.full_name or "", now),
            )
        conn.commit()


def get_user_row(user_id: int):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()


def get_setting(key: str, default: str = "0") -> str:
    with get_db() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()


def has_active_subscription(user_id: int) -> tuple[bool, str]:
    if user_id == OWNER_ID:
        return True, "Owner Access"
    row = get_user_row(user_id)
    if row and row["is_banned"]:
        return False, "You are banned from using this bot."
    if get_setting("free_mode", "0") == "1":
        return True, "Free Mode Active"
    if not row or not row["expires_at"]:
        return False, "No active subscription."
    try:
        exp = datetime.fromisoformat(row["expires_at"])
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
    except ValueError:
        return False, "Invalid subscription expiry."
    if datetime.now(timezone.utc) > exp:
        return False, "Your subscription has expired."
    if (row["builds_left"] or 0) <= 0:
        return False, "You have used all your APK builds."
    return True, f"Plan: {row['plan_name']} | Builds left: {row['builds_left']}"


def consume_build(user_id: int) -> None:
    if user_id == OWNER_ID or get_setting("free_mode", "0") == "1":
        return
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET builds_left = MAX(0, builds_left - 1) WHERE user_id = ?",
            (user_id,),
        )
        conn.commit()


def activate_plan(user_id: int, plan_name: str, days: int, builds: int) -> datetime:
    now = datetime.now(timezone.utc)
    row = get_user_row(user_id)
    base = now
    if row and row["expires_at"]:
        try:
            old_exp = datetime.fromisoformat(row["expires_at"])
            if old_exp.tzinfo is None:
                old_exp = old_exp.replace(tzinfo=timezone.utc)
            if old_exp > now:
                base = old_exp
        except ValueError:
            pass
    new_exp = base + timedelta(days=days)
    old_builds = row["builds_left"] if (row and row["builds_left"] and base > now) else 0
    total_builds = old_builds + builds
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, plan_name, expires_at, builds_left, joined_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                plan_name = excluded.plan_name,
                expires_at = excluded.expires_at,
                builds_left = ?
            """,
            (user_id, plan_name, new_exp.isoformat(), total_builds, now.isoformat(), total_builds),
        )
        conn.commit()
    return new_exp


# ======================== BINANCE AUTO-VERIFICATION ========================
def sign_binance_query(query_string: str) -> str:
    return hmac.new(
        BINANCE_API_SECRET.encode("utf-8"),
        query_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


async def verify_binance_payment(tx_id: str, expected_amount: float) -> tuple[bool, str, float, str]:
    """Verify a Binance Pay / Deposit transaction automatically via Binance API.

    Checks:
      1. Binance Pay Transactions (/sapi/v1/pay/transactions)
      2. Spot Deposit History (/sapi/v1/capital/deposit/hisrec)
    """
    tx_id_clean = tx_id.strip()
    if not tx_id_clean:
        return False, "Transaction ID cannot be empty.", 0.0, ""

    with get_db() as conn:
        used = conn.execute(
            "SELECT tx_id FROM transactions WHERE tx_id = ?", (tx_id_clean,)
        ).fetchone()
    if used:
        return False, "This Transaction ID / Order ID has already been used.", 0.0, ""

    headers = {"X-MBX-APIKEY": BINANCE_API_KEY}
    timestamp = int(time.time() * 1000)

    async with httpx.AsyncClient(timeout=20.0) as client:
        # 1) Check Binance Pay Transactions
        try:
            qs = f"timestamp={timestamp}&recvWindow=15000&limit=100"
            sig = sign_binance_query(qs)
            url = f"{BINANCE_BASE_URL}/sapi/v1/pay/transactions?{qs}&signature={sig}"
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                payload = resp.json()
                for item in payload.get("data", []) or []:
                    order_id = str(item.get("orderId", "")).strip()
                    txn_id = str(item.get("transactionId", "")).strip()
                    if tx_id_clean in (order_id, txn_id):
                        amount = float(item.get("amount", 0) or 0)
                        currency = str(item.get("currency", "USDT")).upper()
                        # Incoming payments are positive in Binance Pay
                        if amount > 0 and amount + 0.01 >= expected_amount:
                            return True, "Binance Pay payment verified!", amount, currency
                        return (
                            False,
                            f"Found payment of {amount} {currency}, but required {expected_amount} USDT.",
                            amount,
                            currency,
                        )
        except Exception:
            pass

        # 2) Fallback: Check Spot Deposit History (on-chain TxID)
        try:
            qs = f"timestamp={timestamp}&recvWindow=15000&status=1&limit=100"
            sig = sign_binance_query(qs)
            url = f"{BINANCE_BASE_URL}/sapi/v1/capital/deposit/hisrec?{qs}&signature={sig}"
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                deposits = resp.json()
                if isinstance(deposits, list):
                    for dep in deposits:
                        d_tx = str(dep.get("txId", "")).strip()
                        if tx_id_clean == d_tx:
                            amount = float(dep.get("amount", 0) or 0)
                            coin = str(dep.get("coin", "USDT")).upper()
                            if amount + 0.01 >= expected_amount:
                                return True, "Binance deposit verified!", amount, coin
                            return (
                                False,
                                f"Found deposit of {amount} {coin}, but required {expected_amount} USDT.",
                                amount,
                                coin,
                            )
        except Exception:
            pass

    return (
        False,
        "Payment not found yet. Make sure you sent the exact amount to Binance ID "
        f"{BINANCE_PAY_ID} and entered the correct Order ID / TxID. Wait 30–60s and try again.",
        0.0,
        "",
    )


# ======================== KEYBOARDS & HELPERS ========================
def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [NEW_BUTTON, PLANS_BUTTON],
            [PROFILE_BUTTON, CHANNEL_BUTTON],
            [OWNER_BUTTON],
        ],
        resize_keyboard=True,
        input_field_placeholder=f"{BRAND_NAME} • Choose an option",
    )


def controls(*, skip: bool = False) -> ReplyKeyboardMarkup:
    row = [SKIP_BUTTON, CANCEL_BUTTON] if skip else [CANCEL_BUTTON]
    return ReplyKeyboardMarkup(
        [row],
        resize_keyboard=True,
        input_field_placeholder=POWERED_BY,
    )


def consent_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[CONSENT_BUTTON, DECLINE_BUTTON]],
        resize_keyboard=True,
        input_field_placeholder=POWERED_BY,
    )


def admin_panel_keyboard() -> InlineKeyboardMarkup:
    free_mode = get_setting("free_mode", "0") == "1"
    free_label = "🟢 Free Mode: ON (Tap to OFF)" if free_mode else "🔴 Free Mode: OFF (Tap to ON)"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📊 Stats", callback_data="adm_stats"),
                InlineKeyboardButton("📢 Broadcast", callback_data="adm_broadcast"),
            ],
            [
                InlineKeyboardButton("➕ Add Plan", callback_data="adm_add_plan"),
                InlineKeyboardButton("🗑 Delete Plan", callback_data="adm_del_plan_list"),
            ],
            [
                InlineKeyboardButton("🎁 Add Subscription", callback_data="adm_add_sub"),
                InlineKeyboardButton("🚫 Ban / Unban", callback_data="adm_ban"),
            ],
            [InlineKeyboardButton(free_label, callback_data="adm_toggle_free")],
            [InlineKeyboardButton("📋 View Plans", callback_data="adm_view_plans")],
        ]
    )


def display(value: str, limit: int = 60) -> str:
    value = str(value)
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    return html.escape(value)


def valid_name(name: str) -> bool:
    return (
        bool(name)
        and len(name.encode("utf-16-le")) // 2 <= 80
        and len(name.encode("utf-8")) <= 120
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
    )


def apk_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", name)
    name = re.sub(r"\.apk$", "", name, flags=re.IGNORECASE).rstrip(". ").strip()
    return (name or "STC_App") + ".apk"


def upload_name(name: str) -> str:
    return (name or "").replace("\\", "/").rsplit("/", 1)[-1]


def is_admin(update: Update) -> bool:
    return update.effective_user is not None and update.effective_user.id == OWNER_ID


# ======================== USER FLOWS ========================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.effective_chat.type != "private":
        await update.effective_message.reply_text(
            f"Please use {BRAND_NAME} bot in private chat.
{POWERED_BY}"
        )
        return ConversationHandler.END

    upsert_user(update.effective_user)
    row = get_user_row(update.effective_user.id)
    if row and row["is_banned"] and update.effective_user.id != OWNER_ID:
        await update.message.reply_text(
            f"🚫 You are banned from {BRAND_NAME}.
Contact Owner: {OWNER_LINK}"
        )
        return ConversationHandler.END

    context.user_data.clear()
    await update.message.reply_text(
        f"✦ <b>{BRAND_NAME} — APK BUILDER</b>
"
        f"<i>HTML, ZIP, PHP &amp; Website to APK</i>

"
        f"Welcome! Build Android APKs directly on Telegram.
"
        f"• Official Channel: {CHANNEL_LINK}
"
        f"• Owner: {OWNER_LINK}
"
        f"• Payment Method: <b>Binance Pay (Auto-Verify)</b>

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
        disable_web_page_preview=True,
    )
    return ConversationHandler.END


async def show_plans(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    upsert_user(update.effective_user)
    with get_db() as conn:
        plans = conn.execute("SELECT * FROM plans ORDER BY price_usdt ASC").fetchall()

    if not plans:
        await update.message.reply_text(
            f"No subscription plans available right now.
Contact Owner: {OWNER_LINK}

<b>{POWERED_BY}</b>",
            parse_mode="HTML",
        )
        return

    buttons = [
        [
            InlineKeyboardButton(
                f"💎 {p['name']} — {p['price_usdt']:g} USDT ({p['duration_days']}d / {p['build_limit']} builds)",
                callback_data=f"buy_plan:{p['id']}",
            )
        ]
        for p in plans
    ]
    await update.message.reply_text(
        f"💎 <b>{BRAND_NAME} — SUBSCRIPTION PLANS</b>

"
        f"Payment Method: <b>Binance Pay (Auto-Verify)</b>
"
        f"Binance ID: <code>{BINANCE_PAY_ID}</code>

"
        f"Select a plan below to activate automatically:

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    upsert_user(update.effective_user)
    user_id = update.effective_user.id
    row = get_user_row(user_id)
    active, reason = has_active_subscription(user_id)

    plan = row["plan_name"] if row and row["plan_name"] else "None"
    builds = row["builds_left"] if row and row["builds_left"] is not None else 0
    exp = row["expires_at"][:19].replace("T", " ") + " UTC" if row and row["expires_at"] else "N/A"
    status_emoji = "✅ Active" if active else "❌ Inactive"

    await update.message.reply_text(
        f"👤 <b>MY PROFILE — {BRAND_NAME}</b>

"
        f"<b>User ID:</b> <code>{user_id}</code>
"
        f"<b>Status:</b> {status_emoji}
"
        f"<b>Note:</b> {html.escape(reason)}
"
        f"<b>Plan:</b> {html.escape(plan)}
"
        f"<b>Builds Left:</b> {builds}
"
        f"<b>Expires:</b> {exp}

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


async def show_channel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"📢 <b>{BRAND_NAME} OFFICIAL CHANNEL</b>

"
        f"Join for updates &amp; support:
{CHANNEL_LINK}

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


async def show_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"👑 <b>{BRAND_NAME} OWNER</b>

"
        f"Owner: {OWNER_LINK}
"
        f"Owner ID: <code>{OWNER_ID}</code>

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


# ======================== PAYMENT & AUTO-VERIFY ========================
async def select_plan_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    plan_id = int(query.data.split(":", 1)[1])

    with get_db() as conn:
        plan = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if not plan:
        await query.edit_message_text("This plan no longer exists.")
        return ConversationHandler.END

    context.user_data["pending_plan_id"] = plan["id"]
    await query.edit_message_text(
        f"💳 <b>BINANCE PAYMENT — {BRAND_NAME}</b>

"
        f"<b>Plan:</b> {html.escape(plan['name'])}
"
        f"<b>Amount:</b> <code>{plan['price_usdt']:g}</code> USDT
"
        f"<b>Duration:</b> {plan['duration_days']} days
"
        f"<b>Build Limit:</b> {plan['build_limit']} APKs

"
        f"1️⃣ Send exactly <b>{plan['price_usdt']:g} USDT</b> to:
"
        f"   Binance ID: <code>{BINANCE_PAY_ID}</code>
"
        f"2️⃣ After payment, send your <b>Binance Order ID / Transaction ID</b> in this chat.

"
        f"⚡ System will <b>automatically verify</b> and activate your plan!
"
        f"Send /cancel to abort.

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
    )
    return WAIT_TX_ID


async def receive_tx_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    tx_id = update.message.text.strip()
    plan_id = context.user_data.get("pending_plan_id")
    if not plan_id:
        await update.message.reply_text(
            "No plan selected. Tap Buy Plan to choose one.",
            reply_markup=main_menu_keyboard(),
        )
        return ConversationHandler.END

    with get_db() as conn:
        plan = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if not plan:
        await update.message.reply_text("Plan not found.", reply_markup=main_menu_keyboard())
        return ConversationHandler.END

    checking = await update.message.reply_text(
        f"⏳ Verifying your Binance payment with {BRAND_NAME} Auto-Verify…",
    )
    ok, msg, amount, currency = await verify_binance_payment(tx_id, float(plan["price_usdt"]))
    if not ok:
        await checking.edit_text(
            f"❌ <b>Verification Failed</b>
{html.escape(msg)}

"
            f"Send the correct Order ID / TxID again, or /cancel.

<b>{POWERED_BY}</b>",
            parse_mode="HTML",
        )
        return WAIT_TX_ID

    user_id = update.effective_user.id
    with get_db() as conn:
        conn.execute(
            "INSERT INTO transactions (tx_id, user_id, plan_id, plan_name, amount, currency, verified_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                tx_id,
                user_id,
                plan["id"],
                plan["name"],
                amount,
                currency,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        conn.commit()

    new_exp = activate_plan(user_id, plan["name"], plan["duration_days"], plan["build_limit"])
    context.user_data.pop("pending_plan_id", None)

    await checking.edit_text(
        f"✅ <b>PAYMENT VERIFIED &amp; PLAN ACTIVATED!</b>

"
        f"<b>Plan:</b> {html.escape(plan['name'])}
"
        f"<b>Paid:</b> {amount:g} {currency}
"
        f"<b>Tx/Order ID:</b> <code>{html.escape(tx_id)}</code>
"
        f"<b>Builds Added:</b> {plan['build_limit']}
"
        f"<b>Valid Until:</b> {new_exp.strftime('%Y-%m-%d %H:%M UTC')}

"
        f"Tap <b>{NEW_BUTTON}</b> to start building your APK!

<b>{POWERED_BY}</b>",
        parse_mode="HTML",
    )

    try:
        await context.bot.send_message(
            OWNER_ID,
            f"💰 <b>New Verified Payment ({BRAND_NAME})</b>
"
            f"User: <code>{user_id}</code>
"
            f"Plan: {html.escape(plan['name'])}
"
            f"Amount: {amount:g} {currency}
"
            f"TxID: <code>{html.escape(tx_id)}</code>",
            parse_mode="HTML",
        )
    except TelegramError:
        pass

    return ConversationHandler.END


# ======================== APK BUILD FLOW ========================
async def new_build(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    upsert_user(update.effective_user)
    active, reason = has_active_subscription(update.effective_user.id)
    if not active:
        await update.message.reply_text(
            f"🔒 <b>Subscription Required</b>

"
            f"{html.escape(reason)}
"
            f"Tap <b>{PLANS_BUTTON}</b> to activate a plan via Binance Pay.

"
            f"<b>{POWERED_BY}</b>",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        return ConversationHandler.END

    context.user_data.clear()
    await update.message.reply_text(
        f"✦ <b>{BRAND_NAME} — NEW APK BUILD</b>
"
        f"<i>{html.escape(reason)}</i>

"
        f"<b>01 / App Name</b>
"
        f"Send the name you want on your app.

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=controls(),
    )
    return NAME


async def app_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not valid_name(name):
        await update.message.reply_text(
            "Enter a valid app name: up to 80 UTF-16 units and 120 UTF-8 bytes."
        )
        return NAME

    context.user_data["app_name"] = name
    await update.message.reply_text(
        f"<b>02 / Package Name</b>
"
        f"Send your app ID, for example <code>com.stccommunity.app</code>.

"
        f"Choose Skip to create one automatically.

<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=controls(skip=True),
    )
    return PACKAGE


async def package_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    package = update.message.text.strip()
    if len(package) > 200 or not PACKAGE_RE.fullmatch(package):
        await update.message.reply_text("Invalid package name. Try com.myapp or use /skip.")
        return PACKAGE

    context.user_data["package_name"] = package
    return await prompt_source(update)


async def skip_package(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("package_name", None)
    return await prompt_source(update)


async def prompt_source(update: Update) -> int:
    await update.message.reply_text(
        f"<b>03 / App Source</b>
"
        f"Send an HTML, ZIP or PHP file, or paste a website URL.

"
        f"• Telegram file limit in this bot: up to 16 MiB
"
        f"• ZIP projects need <code>index.html</code> or <code>index.php</code>.

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=controls(),
    )
    return SOURCE


async def receive_source(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message

    if message.document:
        document = message.document
        name = upload_name(document.file_name)
        is_php = bool(re.search(r"\.php$", name, re.IGNORECASE))
        if not re.search(r"\.(?:html?|zip|php)$", name, re.IGNORECASE):
            await message.reply_text("Send an .html, .htm, .zip or .php file.")
            return SOURCE
        if document.file_size is not None and (
            document.file_size <= 0 or document.file_size > MAX_SOURCE
        ):
            await message.reply_text("The file must be nonempty and no larger than 16 MiB.")
            return SOURCE
        try:
            remote = await document.get_file()
            data = bytes(await remote.download_as_bytearray())
        except TelegramError:
            await message.reply_text("Could not download the file from Telegram. Please try again.")
            return SOURCE
        if not data or len(data) > MAX_SOURCE:
            await message.reply_text("The file must be nonempty and no larger than 16 MiB.")
            return SOURCE

        context.user_data["source_file"] = (name, data)
        context.user_data["source_kind"] = "php" if is_php else "html"
        context.user_data.pop("url", None)

        if is_php:
            await message.reply_text(
                f"<b>PHP Consent</b>
"
                f"SQLite, persistent storage, and PHP file uploads are unsupported.

"
                f"Tap <b>{CONSENT_BUTTON}</b> to continue.

<b>{POWERED_BY}</b>",
                parse_mode="HTML",
                reply_markup=consent_keyboard(),
            )
            return PHP_CONSENT

    elif message.text:
        value = message.text.strip()
        try:
            parsed = urlsplit(value if "://" in value else "https://" + value)
            valid = (
                parsed.scheme.lower() in ("http", "https")
                and parsed.hostname
                and not parsed.username
                and not parsed.password
                and len(value) <= 2048
                and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
            )
        except ValueError:
            valid = False
        if not valid:
            await message.reply_text(
                "Send an HTTP(S) URL without a username or password, or an HTML/ZIP/PHP file."
            )
            return SOURCE
        context.user_data["url"] = value
        context.user_data["source_kind"] = "url"
        context.user_data.pop("source_file", None)
    else:
        await message.reply_text("Send an HTML/ZIP/PHP file or a website URL.")
        return SOURCE

    return await prompt_icon(update)


async def php_consent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["php_consent"] = "yes"
    return await prompt_icon(update)


async def prompt_icon(update: Update) -> int:
    await update.message.reply_text(
        f"<b>04 / App Icon</b>
"
        f"Send a PNG or JPEG image (up to 12 MiB), or choose Skip to use the default icon.

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=controls(skip=True),
    )
    return ICON


async def receive_icon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    if message.photo:
        item = message.photo[-1]
        filename = "icon.jpg"
    elif message.document:
        item = message.document
        filename = upload_name(item.file_name)
        if not re.search(r"\.(?:png|jpe?g)$", filename, re.IGNORECASE):
            await message.reply_text("Send a PNG or JPEG icon, or use /skip.")
            return ICON
    else:
        await message.reply_text("Send a PNG or JPEG icon, or use /skip.")
        return ICON

    if item.file_size is not None and (item.file_size <= 0 or item.file_size > MAX_ICON):
        await message.reply_text("The icon must be nonempty and no larger than 12 MiB.")
        return ICON
    try:
        remote = await item.get_file()
        data = bytes(await remote.download_as_bytearray())
    except TelegramError:
        await message.reply_text("Could not download the icon from Telegram. Please try again.")
        return ICON
    if not data or len(data) > MAX_ICON:
        await message.reply_text("The icon must be nonempty and no larger than 12 MiB.")
        return ICON

    context.user_data["icon"] = (filename, data)
    return await prompt_customize(update)


async def skip_icon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("icon", None)
    return await prompt_customize(update)


async def prompt_customize(update: Update) -> int:
    await update.message.reply_text(
        f"<b>05 / Customize</b>
"
        f"Choose Skip for defaults, or send one setting per line:

"
        f"<code>version_name=1.2.0
"
        f"version_code=7
"
        f"appearance_mode=custom
"
        f"appearance_color=#6d5ae0
"
        f"rotation=portrait
"
        f"fullscreen=false</code>

"
        f"Docs: {DOCS_URL}
<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=controls(skip=True),
    )
    return CUSTOMIZE


def parse_customization(text: str) -> dict:
    result = dict(DEFAULT_CUSTOMIZATION)
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "=" not in line:
            raise ValueError(f"Invalid line: {line}")
        key, value = [part.strip() for part in line.split("=", 1)]
        if key not in CUSTOMIZATION_FIELDS:
            raise ValueError(f"Unknown customization field: {key}")
        if key in {"appearance_color", "title_bar_color"} and not COLOR_RE.fullmatch(value):
            raise ValueError(f"{key} must look like #6d5ae0")
        if key == "appearance_mode" and value not in {"auto", "custom"}:
            raise ValueError("appearance_mode must be auto or custom")
        if key == "rotation" and value not in {"auto", "portrait", "landscape"}:
            raise ValueError("rotation must be auto, portrait or landscape")
        result[key] = value
    return result


async def receive_customize(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        context.user_data["customization"] = parse_customization(update.message.text)
    except ValueError as error:
        await update.message.reply_text(f"{error}\n\nFix it, or choose Skip for defaults.")
        return CUSTOMIZE
    return await build(update, context)


async def skip_customize(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["customization"] = dict(DEFAULT_CUSTOMIZATION)
    return await build(update, context)


async def request_apk(data: dict) -> tuple[bytes, dict]:
    fields = {"app_name": (None, data["app_name"])}
    if data.get("package_name"):
        fields["package_name"] = (None, data["package_name"])

    if "source_file" in data:
        filename, contents = data["source_file"]
        field = "php" if data.get("source_kind") == "php" else "html"
        fields[field] = (filename, contents, "application/octet-stream")
        if field == "php":
            fields["php_consent"] = (None, data.get("php_consent", ""))
    else:
        fields["url"] = (None, data["url"])

    if "icon" in data:
        filename, contents = data["icon"]
        fields["icon"] = (filename, contents, "application/octet-stream")

    for key, value in data.get("customization", {}).items():
        fields[key] = (None, str(value))

    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=20.0)) as client:
        response = await client.post(API_URL, files=fields)

    if response.status_code != 200:
        try:
            payload = response.json()
            detail = payload.get("error", "") if isinstance(payload, dict) else ""
        except ValueError:
            detail = ""
        raise RuntimeError(detail or f"API request failed (HTTP {response.status_code}).")

    if not response.content or not response.headers.get(
        "content-type", ""
    ).lower().startswith("application/vnd.android.package-archive"):
        raise RuntimeError("The API did not return an APK. Please try again.")

    metadata = {
        "sha256": response.headers.get("x-apk-sha256", ""),
        "package": response.headers.get("x-apk-package", ""),
        "size": response.headers.get("x-apk-size", ""),
    }
    return response.content, metadata


async def build(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    details = context.user_data
    source = details["source_file"][0] if "source_file" in details else details.get("url", "Website")
    summary = (
        f"⏳ <b>Building your APK ({BRAND_NAME})</b>

"
        f"<b>App:</b> {display(details['app_name'])}
"
        f"<b>Package:</b> {display(details.get('package_name', 'Automatic'))}
"
        f"<b>Source:</b> {display(source)}

"
        f"Please keep this chat open.
<b>{POWERED_BY}</b>"
    )
    progress = await update.message.reply_text(
        summary, parse_mode="HTML", reply_markup=ReplyKeyboardRemove()
    )
    try:
        apk, metadata = await request_apk(details)
        consume_build(update.effective_user.id)
        caption = (
            f"✅ Your APK is ready!
"
            f"<b>{POWERED_BY}</b>
"
            f"Channel: {CHANNEL_LINK}"
        )
        if metadata.get("sha256"):
            caption += f"
SHA-256: <code>{metadata['sha256']}</code>"
        await update.message.reply_document(
            document=io.BytesIO(apk),
            filename=apk_filename(details["app_name"]),
            caption=caption,
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        await progress.edit_text(
            f"✅ <b>Build Complete — {BRAND_NAME}</b>
Your APK has been sent below.

<b>{POWERED_BY}</b>",
            parse_mode="HTML",
        )
    except (httpx.HTTPError, RuntimeError, TelegramError) as error:
        message = str(error) if isinstance(error, RuntimeError) else "Network error. Please try again."
        await progress.edit_text(
            f"⚠️ <b>Build Failed</b>
{display(message, 500)}

Send /start to try again.
<b>{POWERED_BY}</b>",
            parse_mode="HTML",
        )
    finally:
        context.user_data.clear()
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text(
        f"Action cancelled.

<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    return ConversationHandler.END


# ======================== ADMIN PANEL ========================
async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        await update.message.reply_text("⛔ Unauthorized. Owner only.")
        return
    await update.message.reply_text(
        f"👑 <b>{BRAND_NAME} — ADMIN PANEL</b>
"
        f"Manage users, plans, subscriptions &amp; broadcasts.

"
        f"<b>{POWERED_BY}</b>",
        parse_mode="HTML",
        reply_markup=admin_panel_keyboard(),
    )


async def admin_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("Unauthorized!", show_alert=True)
        return ConversationHandler.END
    await query.answer()
    data = query.data

    if data == "adm_stats":
        with get_db() as conn:
            total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            total_tx = conn.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM transactions").fetchone()
            plans_cnt = conn.execute("SELECT COUNT(*) FROM plans").fetchone()[0]
            now_iso = datetime.now(timezone.utc).isoformat()
            active_subs = conn.execute(
                "SELECT COUNT(*) FROM users WHERE expires_at > ? AND builds_left > 0",
                (now_iso,),
            ).fetchone()[0]
        await query.edit_message_text(
            f"📊 <b>{BRAND_NAME} — BOT STATS</b>

"
            f"• Total Users: <b>{total_users}</b>
"
            f"• Active Subscriptions: <b>{active_subs}</b>
"
            f"• Total Plans: <b>{plans_cnt}</b>
"
            f"• Verified Payments: <b>{total_tx[0]}</b>
"
            f"• Total Revenue: <b>{total_tx[1]:g} USDT</b>
"
            f"• Free Mode: <b>{'ON' if get_setting('free_mode') == '1' else 'OFF'}</b>

"
            f"<b>{POWERED_BY}</b>",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return ConversationHandler.END

    if data == "adm_toggle_free":
        curr = get_setting("free_mode", "0")
        new_val = "0" if curr == "1" else "1"
        set_setting("free_mode", new_val)
        await query.edit_message_text(
            f"✅ Free Mode is now <b>{'ON' if new_val == '1' else 'OFF'}</b>.

<b>{POWERED_BY}</b>",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return ConversationHandler.END

    if data == "adm_view_plans":
        with get_db() as conn:
            plans = conn.execute("SELECT * FROM plans ORDER BY price_usdt ASC").fetchall()
        text = "
".join(
            [f"• <b>{p['name']}</b> — {p['price_usdt']:g} USDT | {p['duration_days']}d | {p['build_limit']} builds" for p in plans]
        ) or "No plans added."
        await query.edit_message_text(
            f"📋 <b>CURRENT PLANS</b>

{text}

<b>{POWERED_BY}</b>",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return ConversationHandler.END

    if data == "adm_del_plan_list":
        with get_db() as conn:
            plans = conn.execute("SELECT * FROM plans ORDER BY id ASC").fetchall()
        if not plans:
            await query.edit_message_text("No plans to delete.", reply_markup=admin_panel_keyboard())
            return ConversationHandler.END
        kb = [
            [InlineKeyboardButton(f"🗑 Delete {p['name']} ({p['price_usdt']:g} USDT)", callback_data=f"adm_del_plan:{p['id']}")]
            for p in plans
        ]
        kb.append([InlineKeyboardButton("⬅️ Back", callback_data="adm_back")])
        await query.edit_message_text("Select a plan to delete:", reply_markup=InlineKeyboardMarkup(kb))
        return ConversationHandler.END

    if data.startswith("adm_del_plan:"):
        pid = int(data.split(":", 1)[1])
        with get_db() as conn:
            conn.execute("DELETE FROM plans WHERE id = ?", (pid,))
            conn.commit()
        await query.edit_message_text(
            "✅ Plan deleted.",
            reply_markup=admin_panel_keyboard(),
        )
        return ConversationHandler.END

    if data == "adm_back":
        await query.edit_message_text(
            f"👑 <b>{BRAND_NAME} — ADMIN PANEL</b>

<b>{POWERED_BY}</b>",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return ConversationHandler.END

    if data == "adm_broadcast":
        await query.message.reply_text(
            "📢 Send the broadcast message (text) to send to all users, or /cancel:"
        )
        return ADMIN_BROADCAST

    if data == "adm_add_plan":
        await query.message.reply_text(
            "➕ Send the new plan in this format:
"
            "<code>Name | PriceUSDT | Days | Builds</code>

"
            "Example:
<code>VIP | 15 | 30 | 100</code>

Send /cancel to abort.",
            parse_mode="HTML",
        )
        return ADMIN_ADD_PLAN

    if data == "adm_add_sub":
        await query.message.reply_text(
            "🎁 Send subscription details in this format:
"
            "<code>USER_ID | PlanName | Days | Builds</code>

"
            "Example:
<code>123456789 | VIP | 30 | 50</code>

Send /cancel to abort.",
            parse_mode="HTML",
        )
        return ADMIN_ADD_SUB

    if data == "adm_ban":
        await query.message.reply_text(
            "🚫 Send <code>USER_ID ban</code> or <code>USER_ID unban</code>:

Send /cancel to abort.",
            parse_mode="HTML",
        )
        return ADMIN_BAN_USER

    return ConversationHandler.END


async def admin_broadcast_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    text = update.message.text
    with get_db() as conn:
        users = conn.execute("SELECT user_id FROM users").fetchall()

    sent = 0
    failed = 0
    for u in users:
        try:
            await context.bot.send_message(
                u["user_id"],
                f"📢 <b>{BRAND_NAME} ANNOUNCEMENT</b>

{text}

<b>{POWERED_BY}</b>",
                parse_mode="HTML",
            )
            sent += 1
        except TelegramError:
            failed += 1
    await update.message.reply_text(
        f"✅ Broadcast complete!
• Sent: {sent}
• Failed: {failed}",
        reply_markup=admin_panel_keyboard(),
    )
    return ConversationHandler.END


async def admin_add_plan_save(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    try:
        parts = [p.strip() for p in update.message.text.split("|")]
        if len(parts) != 4:
            raise ValueError("Use 4 values separated by |")
        name, price, days, builds = parts[0], float(parts[1]), int(parts[2]), int(parts[3])
        with get_db() as conn:
            conn.execute(
                "INSERT INTO plans (name, price_usdt, duration_days, build_limit) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET price_usdt=excluded.price_usdt, duration_days=excluded.duration_days, build_limit=excluded.build_limit",
                (name, price, days, builds),
            )
            conn.commit()
        await update.message.reply_text(
            f"✅ Plan saved: <b>{html.escape(name)}</b> ({price:g} USDT, {days}d, {builds} builds).",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}
Try again or /cancel.")
        return ADMIN_ADD_PLAN
    return ConversationHandler.END


async def admin_add_sub_save(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    try:
        parts = [p.strip() for p in update.message.text.split("|")]
        if len(parts) != 4:
            raise ValueError("Use 4 values separated by |")
        uid, plan_name, days, builds = int(parts[0]), parts[1], int(parts[2]), int(parts[3])
        new_exp = activate_plan(uid, plan_name, days, builds)
        await update.message.reply_text(
            f"✅ Subscription added for <code>{uid}</code>!
"
            f"Plan: {html.escape(plan_name)} | +{builds} builds | Until: {new_exp.strftime('%Y-%m-%d')}",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        try:
            await context.bot.send_message(
                uid,
                f"🎁 <b>Subscription Activated by Admin!</b>

"
                f"Plan: <b>{html.escape(plan_name)}</b>
"
                f"Builds Added: <b>{builds}</b>
"
                f"Valid Until: <b>{new_exp.strftime('%Y-%m-%d %H:%M UTC')}</b>

"
                f"<b>{POWERED_BY}</b>",
                parse_mode="HTML",
            )
        except TelegramError:
            pass
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}
Try again or /cancel.")
        return ADMIN_ADD_SUB
    return ConversationHandler.END


async def admin_ban_save(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    try:
        parts = update.message.text.strip().split()
        uid = int(parts[0])
        action = parts[1].lower()
        val = 1 if action == "ban" else 0
        with get_db() as conn:
            conn.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (val, uid))
            conn.commit()
        await update.message.reply_text(
            f"✅ User <code>{uid}</code> is now <b>{'BANNED' if val else 'UNBANNED'}</b>.",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}
Format: <code>USER_ID ban</code> or /cancel.", parse_mode="HTML")
        return ADMIN_BAN_USER
    return ConversationHandler.END


# ======================== MAIN ========================
def main() -> None:
    init_db()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set the TELEGRAM_BOT_TOKEN environment variable before starting the bot.")

    app = Application.builder().token(token).build()
    cancel_filter = filters.Regex("^" + re.escape(CANCEL_BUTTON) + "$")
    skip_filter = filters.Regex("^" + re.escape(SKIP_BUTTON) + "$")

    # Main menu shortcuts
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(PLANS_BUTTON) + "$"), show_plans))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(PROFILE_BUTTON) + "$"), show_profile))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(CHANNEL_BUTTON) + "$"), show_channel))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(OWNER_BUTTON) + "$"), show_owner))

    # Payment & Auto-Verify Conversation
    app.add_handler(
        ConversationHandler(
            entry_points=[CallbackQueryHandler(select_plan_callback, pattern="^buy_plan:")],
            states={
                WAIT_TX_ID: [
                    MessageHandler(filters.TEXT & ~filters.COMMAND, receive_tx_id),
                ],
            },
            fallbacks=[CommandHandler("cancel", cancel)],
            allow_reentry=True,
        )
    )

    # Admin Panel Conversation
    app.add_handler(
        ConversationHandler(
            entry_points=[CallbackQueryHandler(admin_callbacks, pattern="^adm_")],
            states={
                ADMIN_BROADCAST: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_broadcast_send)],
                ADMIN_ADD_PLAN: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_plan_save)],
                ADMIN_ADD_SUB: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_sub_save)],
                ADMIN_BAN_USER: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_ban_save)],
            },
            fallbacks=[CommandHandler("cancel", cancel)],
            allow_reentry=True,
        )
    )

    # APK Build Conversation
    app.add_handler(
        ConversationHandler(
            entry_points=[
                MessageHandler(filters.Regex("^" + re.escape(NEW_BUTTON) + "$"), new_build),
                CommandHandler("build", new_build),
            ],
            states={
                NAME: [
                    MessageHandler(cancel_filter, cancel),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, app_name),
                ],
                PACKAGE: [
                    CommandHandler("skip", skip_package),
                    MessageHandler(skip_filter, skip_package),
                    MessageHandler(cancel_filter, cancel),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, package_name),
                ],
                SOURCE: [
                    MessageHandler(cancel_filter, cancel),
                    MessageHandler(
                        (filters.Document.ALL | filters.TEXT) & ~filters.COMMAND,
                        receive_source,
                    ),
                ],
                PHP_CONSENT: [
                    MessageHandler(
                        filters.Regex("^" + re.escape(CONSENT_BUTTON) + "$"),
                        php_consent,
                    ),
                    MessageHandler(
                        filters.Regex("^" + re.escape(DECLINE_BUTTON) + "$"),
                        cancel,
                    ),
                ],
                ICON: [
                    CommandHandler("skip", skip_icon),
                    MessageHandler(skip_filter, skip_icon),
                    MessageHandler(cancel_filter, cancel),
                    MessageHandler(
                        (filters.Document.ALL | filters.PHOTO | filters.TEXT)
                        & ~filters.COMMAND,
                        receive_icon,
                    ),
                ],
                CUSTOMIZE: [
                    CommandHandler("skip", skip_customize),
                    MessageHandler(skip_filter, skip_customize),
                    MessageHandler(cancel_filter, cancel),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, receive_customize),
                ],
            },
            fallbacks=[CommandHandler("cancel", cancel)],
            allow_reentry=True,
        )
    )

    print(f"{BRAND_NAME} Bot is running... ({POWERED_BY})")
    print(f"API: {API_URL}")
    print(f"Docs: {DOCS_URL}")
    app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
