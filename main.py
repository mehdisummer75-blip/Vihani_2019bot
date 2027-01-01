import asyncio
import contextvars
import functools
import hashlib
import json
import logging
import os
import queue
import random
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import unquote, urlparse

import aiohttp
import pg8000.dbapi
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.methods import EditMessageCaption, EditMessageText, SendDocument, SendMessage, SendPhoto
from aiogram.fsm.storage.base import BaseStorage
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    CallbackQuery,
    BufferedInputFile,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    ForceReply,
)
from aiohttp import web

try:
    from aiogram.types import CopyTextButton
except ImportError:  # aiogram قدیمی
    CopyTextButton = None
try:
    from aiogram.types import ReplyParameters
except ImportError:  # aiogram قدیمی
    ReplyParameters = None

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or 0)  # آیدی عددی تلگرام خودت
SUPPORT_URL = "https://t.me/Mahdi_hosseini1994"
DATABASE_URL = os.environ["DATABASE_URL"]  # آدرس اتصال Neon

# باشگاه مشتریان
CLUB_URL = "https://t.me/+CSKtwO1aC2ExM2Rk"
CLUB_DISCOUNT = 0  # تخفیف دائمی اعضا حذف شده؛ مزیت اعضا الان کش‌بک بیشتر + دسترسی زودتر به کمپین‌هاست
# آیدی عددی کانال خصوصی (مثل -1001234567890). ربات باید ادمین کانال باشه.
CLUB_CHAT_ID = int(os.environ.get("CLUB_CHAT_ID", "0") or 0)
CLUB_EARLY_HOURS = 4  # اعضا چند ساعت زودتر از بقیه به موجودی کمپین دسترسی دارن
CLUB_LEFT_TEXT = (
    "👑 <b>مزایای کلاب ویهانی فعلاً غیرفعاله!</b>\n"
    "💸 برگشت ۵٪ مبلغ خرید به کیف پول\n"
    "⏰ دسترسی ۴ ساعت زودتر به کمپین‌ها\n"
    "همین الان دوباره عضو کانال شو تا همه‌چیز دوباره برات فعال بشه. 👇"
)
# متن بخش جشنواره‌ها (هر وقت کمپین داشتی اینجا عوضش کن)
CAMPAIGNS_TEXT = (
    "🎉 <b>جشنواره‌ها و کمپین‌های فروش</b>\n"
    f"{'━' * 18}\n"
    "👑 شما عضو فعال کلاب ویهانی هستی و <b>۴ ساعت زودتر از همه</b> به موجودی کمپین‌ها دسترسی داری.\n"
    "در حال حاضر کمپین فعالی نداریم؛ به‌محض شروع، همین‌جا و داخل کانال خبرت می‌کنیم. 🔔"
)
CLUB_BTN = "VIP 💎 CLUB VIHANI"
CLUB_SHARE_BTN = "📱 ارسال شماره من"
CLUB_CANCEL_BTN = "🏠 بازگشت به منوی اصلی"
CLUB_TEXT = (
    "👑 <b>به کلاب ویهانی خوش اومدی!</b> 🔥\n"
    f"{'━' * 18}\n"
    "یه قدم جلوتر از بقیه باش:\n\n"
    "💸 <b>۵٪ برگشت پول!</b>\n"
    "هر خرید ۳ عدد به بالا، ۵٪ مبلغش مستقیم میره توی کیف پولت (کاربرای عادی ۳٪)\n\n"
    "⏰ <b>۴ ساعت زودتر از همه!</b>\n"
    "توی جشنواره‌ها و کمپین‌ها، موجودی رو ۴ ساعت قبل از بقیه می‌بینی و می‌تونی سفارش بدی\n\n"
    "📢 اولین نفری هستی که از کمپین‌ها خبردار می‌شه\n"
    f"{'━' * 18}\n"
    "✅ این مزایا تا وقتی عضو کانال باشی فعاله.\n"
    "👇 همین الان وارد کانال شو و اولین کمپین رو از دست نده!"
)

# مشخصات کارت (برای پرداخت کارت به کارت)
CARD_IMAGE = "card.png"
CARD_NUMBER = "6104337375248422"
CARD_OWNER = "مهدی حسینی"
CARD_BANK = "بانک ملت"

# مدل‌ها: کلید -> (اسم، قیمت به هزار تومن)
MODELS = {
    "pro": ("مدل پرو", 998),
    "promax": ("مدل پرومکس", 1399),
    "premium": ("مدل پرمیوم", 1599),
    # خرید عمده (تخفیف باشگاه شامل این‌ها نمی‌شه)
    "bulk_pro": ("مدل پرو (عمده)", 629),
    "bulk_promax": ("مدل پرومکس (عمده)", 829),
    "bulk_premium": ("مدل پرمیوم (عمده)", 899),
}


BULK_MIN_QTY = 6


def is_bulk(key):
    return str(key).startswith("bulk_")


# تخفیف پلکانی خرید تکی
FREE_SHIP_MIN_QTY = 2  # از این تعداد به بالا ارسال رایگان
CASHBACK_MIN_QTY = 3  # از این تعداد به بالا بخشی از مبلغ به کیف پول برمی‌گرده
CASHBACK_PERCENT = 3
CLUB_CASHBACK_PERCENT = 5  # برای اعضای فعال کلاب
FREE_SHIP_MIN_TOTAL = 2_700_000  # ارسال رایگان برای سفارش خرید تکی با جمع مبلغ حداقل این مقدار (تومن)


def ship_free(inv):
    """ارسال رایگان: خرید تکی با جمع مبلغ حداقل FREE_SHIP_MIN_TOTAL. عمده همیشه پس‌کرایه است."""
    return (not is_bulk(inv["model"])) and int(inv["total"]) >= FREE_SHIP_MIN_TOTAL


def inv_lines(inv):
    """[(مدل, تعداد)] : اول مدل اصلی فاکتور، بعد اقلام اضافهٔ سبد."""
    out = [(inv["model"], int(inv["qty"]))]
    out += [(k, int(q)) for k, q in (inv.get("items") or [])]
    return out


def inv_total_qty(inv):
    return sum(q for _, q in inv_lines(inv))


def inv_gross(inv):
    g = int(inv["unit_price"]) * int(inv["qty"])
    g += sum(MODELS[k][1] * 1000 * int(q) for k, q in (inv.get("items") or []) if k in MODELS)
    return g


def item_summary(inv):
    """مثلاً: مدل پرو × 2 + مدل پرمیوم × 1"""
    return " + ".join(f"{MODELS.get(k, (k,))[0]} × {fa(q)}" for k, q in inv_lines(inv))


def staff_items_lines(inv):
    ls = inv_lines(inv)
    if len(ls) == 1:
        k, q = ls[0]
        return [f"🛍 مدل: <b>{escape(MODELS.get(k, (k,))[0])}</b>", f"🔢 تعداد: <b>{fa(q)} عدد</b>"]
    return (
        ["🛍 اقلام سفارش:"]
        + [f"• <b>{escape(MODELS.get(k, (k,))[0])}</b> × {fa(q)}" for k, q in ls]
        + [f"🔢 جمع: <b>{fa(inv_total_qty(inv))} عدد</b>"]
    )


# عکس مدل‌ها: پوشهٔ models کنار main.py → pro.png / promax.png / premium.png (jpg و webp هم ok)
# مدل‌های عمده از عکس همون مدل تکی استفاده می‌کنن. اگه عکسی نبود، ربات فقط متن می‌فرسته.
MODEL_PHOTO_DIR = "models"
_photo_ids = {}  # کش file_id تلگرام تا هر بار آپلود نشه


def model_photo(key):
    return None  # عکس مدل‌ها غیرفعاله تا ربات سریع‌تر کار کنه
    base = str(key).removeprefix("bulk_")
    for ext in ("jpg", "jpeg", "png", "webp"):
        path = os.path.join(MODEL_PHOTO_DIR, f"{base}.{ext}")
        if os.path.exists(path):
            return path
    return None


_photo_bytes = {}  # عکس‌های بهینه‌شده (فقط یک بار ساخته می‌شن)


def _prepare_photo(path):
    """عکس رو برای تلگرام بهینه می‌کنه: حداکثر ۱۲۸۰ پیکسل، JPEG. اگه Pillow نبود، فایل اصلی."""
    if path in _photo_bytes:
        return _photo_bytes[path]
    try:
        import io
        from PIL import Image

        img = Image.open(path)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
        img.thumbnail((1280, 1280))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88, optimize=True)
        data = buf.getvalue()
    except Exception:
        log.exception("photo prepare failed (%s); using original file", path)
        data = None
    _photo_bytes[path] = data
    return data


def _photo_input(path):
    if path in _photo_ids:
        return _photo_ids[path]
    data = _prepare_photo(path)
    if data:
        return BufferedInputFile(data, filename=os.path.splitext(os.path.basename(path))[0] + ".jpg")
    return FSInputFile(path)


def _remember_photo(path, msg):
    if msg is not None and msg.photo:
        _photo_ids[path] = msg.photo[-1].file_id

STATUS = {
    "pending": "🟠 در انتظار پرداخت",
    "awaiting_receipt": "🟡 در انتظار ارسال فیش",
    "reviewing": "🔵 فیش در حال بررسی",
    "paid": "🟢 پرداخت شده",
    "rejected": "⛔️ پرداخت تأیید نشد",
    "cancelled": "🔴 لغو شده",
}
PAYABLE = ("pending", "awaiting_receipt")

LINE = "━━━━━━━━━━━━━━━━━━"
MAX_QTY_DIGITS = 6

FRESH_NOTE = (
    "\n💡 اگه نیمه‌کاره موند، از «فاکتورهای من» تو منوی اصلی "
    "می‌تونی بعداً ادامه‌اش بدی."
)

class PgStorage(BaseStorage):
    """مرحلهٔ مشتری رو توی دیتابیس نگه می‌داره تا با ری‌استارت/دیپلوی ربات گم نشه."""

    @staticmethod
    def _k(key):
        return ":".join(
            str(getattr(key, a, "") or "")
            for a in ("bot_id", "chat_id", "user_id", "thread_id", "destiny")
        )

    async def set_state(self, key, state=None):
        st = getattr(state, "state", state)
        (await run_db(q_exec, 
            "INSERT INTO fsm (k, state) VALUES (%s, %s)"
            " ON CONFLICT (k) DO UPDATE SET state = EXCLUDED.state",
            (self._k(key), st),
        ))

    async def get_state(self, key):
        row = (await run_db(q_one, "SELECT state FROM fsm WHERE k = %s", (self._k(key),)))
        return row["state"] if row else None

    async def set_data(self, key, data):
        (await run_db(q_exec, 
            "INSERT INTO fsm (k, data) VALUES (%s, %s)"
            " ON CONFLICT (k) DO UPDATE SET data = EXCLUDED.data",
            (self._k(key), json.dumps(data, ensure_ascii=False)),
        ))

    async def get_data(self, key):
        row = (await run_db(q_one, "SELECT data FROM fsm WHERE k = %s", (self._k(key),)))
        return json.loads(row["data"]) if row and row["data"] else {}

    async def close(self):
        pass


dp = Dispatcher(storage=PgStorage())


# ---------------------------------------------------------------- پاک‌سازی خودکار چت
# فقط «فاکتور موفق» توی چت مشتری می‌مونه؛ بقیهٔ پیام‌های ربات و پیام‌های خود مشتری پاک می‌شن.
KEEP = contextvars.ContextVar("keep", default=False)  # پیامی که نباید پاک بشه
TRANSIENT = contextvars.ContextVar("transient", default=False)  # پیام خطا/موقت
NEW = contextvars.ContextVar("new", default=None)
TRACK = {}  # chat_id -> [[message_id, kind]]  (kind: s=صفحه، t=موقت)
PENDING_DEL = {}  # chat_id -> {message_id}  پیام‌هایی که پاک‌کردنشون جواب نداد و دفعهٔ بعد دوباره تلاش می‌شه
LOADED = set()  # چت‌هایی که لیست پیام‌هاشون بعد از بالا اومدن ربات از دیتابیس برگشته
_bg = set()


def _bg_run(coro):
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


async def _persist_screen(chat_id, msg_id):
    """شناسهٔ پیام صفحه رو تو دیتابیس هم نگه می‌داره تا با ری‌استارت/خوابیدن ربات گم نشه."""
    try:
        await run_db(
            q_exec,
            "INSERT INTO screen_msgs (chat_id, msg_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (chat_id, msg_id),
        )
    except Exception:
        log.exception("screen_msgs insert failed")


async def _forget_screens(chat_id, ids):
    try:
        await run_db(q_exec, "DELETE FROM screen_msgs WHERE chat_id = %s AND msg_id = ANY(%s)", (chat_id, list(ids)))
    except Exception:
        log.exception("screen_msgs delete failed")


@contextmanager
def keeping():
    tok = KEEP.set(True)
    try:
        yield
    finally:
        KEEP.reset(tok)


async def err(message, text, **kw):
    """پیام خطای موقت: با اولین حرکت بعدی مشتری پاک می‌شه، ولی صفحهٔ اصلی سر جاش می‌مونه."""
    tok = TRANSIENT.set(True)
    try:
        return await message.answer(text, **kw)
    finally:
        TRANSIENT.reset(tok)


# ---------------------------------------------------------------- دکمه‌های رنگی
# آبی = primary ، سبز = success ، قرمز = danger  (بقیه همون خاکستری می‌مونن)
BACK_WORDS = ("بازگشت", "مرحله قبل", "منوی اصلی", "بستن لیست")
GREEN_CB = ("paycard:", "paywallet:", "wcard:", "wsend:", "invsend:", "wallet_add_pay", "qtyfit:", "invfit:")


def pick_style(text, cb):
    t, cb = text or "", cb or ""
    # قرمز: همهٔ دکمه‌های بازگشت / مرحله قبل / منوی اصلی + باشگاه VIP
    if cb == "main" or cb.startswith("invmain:") or t.startswith("🔙") or any(w in t for w in BACK_WORDS):
        return "danger"
    if cb == "vip_club":
        return "danger"
    # سبز: پشتیبانی + همهٔ گزینه‌های بخش پرداخت
    if "پشتیبانی" in t or cb.startswith(GREEN_CB) or t.startswith("📋 کپی"):
        return "success"
    # آبی: سوالات متداول
    if cb == "faq":
        return "primary"
    return None  # بقیه بی‌رنگ


def paint(markup):
    """به همهٔ دکمه‌های شیشه‌ای قبل از ارسال، رنگ می‌ده."""
    if not isinstance(markup, InlineKeyboardMarkup):
        return markup
    # منوی اصلی کاملاً بی‌رنگ می‌مونه (تشخیص: دکمهٔ cod_home فقط توی منوی اصلی هست)
    if any(b.callback_data == "cod_home" for r in markup.inline_keyboard for b in r):
        return markup
    rows = []
    for row in markup.inline_keyboard:
        new_row = []
        for b in row:
            st = None if getattr(b, "style", None) else pick_style(b.text, b.callback_data)
            new_row.append(b.model_copy(update={"style": st}) if st else b)
        rows.append(new_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


SPACING_MIN_LINES = 8
_NL_SINGLE = re.compile(r"(?<!\n)\n(?!\n)")
_TO_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٪٫٬", "01234567890123456789%.,")


def spaced(text, limit):
    """بین خطوط پیام‌های پرمتن یه خط خالی می‌ندازه (اگه از سقف تلگرام رد شد، همون متن اصلی)."""
    if not text or "<pre" in text:
        return text
    # فقط پیام‌های پرمتن (حداقل ۸ خط) فاصله می‌گیرن؛ بقیه مثل قبل جمع‌وجور می‌مونن
    if sum(1 for ln in text.split("\n") if ln.strip()) < SPACING_MIN_LINES:
        return text
    out = _NL_SINGLE.sub("\n\n", text)
    return out if len(out) <= limit else text


def _is_model_screen(mk):
    """صفحهٔ «انتخاب نوع محصول»: تنها جایی که ارقام فارسی می‌مونن."""
    return isinstance(mk, InlineKeyboardMarkup) and any(
        (b.callback_data or "").startswith("model:") for r in mk.inline_keyboard for b in r
    )


def _is_main_menu(mk):
    """منوی اصلی بدون فاصلهٔ اضافه می‌مونه تا کوچیک و جمع‌وجور باشه."""
    return isinstance(mk, InlineKeyboardMarkup) and any(
        b.callback_data == "cod_home" for r in mk.inline_keyboard for b in r
    )


def _en_markup(mk):
    if not isinstance(mk, InlineKeyboardMarkup):
        return mk
    rows = []
    for row in mk.inline_keyboard:
        rows.append([b.model_copy(update={"text": b.text.translate(_TO_EN)}) if b.text else b for b in row])
    return InlineKeyboardMarkup(inline_keyboard=rows)


class TrackRequests(BaseRequestMiddleware):
    async def __call__(self, make_request, bot, method):
        mk = getattr(method, "reply_markup", None)
        try:
            keep_fa = _is_model_screen(mk)
            for attr, limit in (("text", 4096), ("caption", 1024)):
                if isinstance(method, (SendMessage, EditMessageText, SendPhoto, SendDocument, EditMessageCaption)):
                    v = getattr(method, attr, None)
                    if isinstance(v, str) and v:
                        if not keep_fa:
                            v = v.translate(_TO_EN)
                        if not _is_main_menu(mk):
                            v = spaced(v, limit)
                        setattr(method, attr, v)
            if mk is not None and not keep_fa:
                mk = _en_markup(mk)
        except Exception:
            log.exception("spacing/digits failed")
        if mk is not None:
            try:
                method.reply_markup = paint(mk)
            except Exception:
                log.exception("paint failed")
        res = await make_request(bot, method)
        if isinstance(method, (EditMessageText, EditMessageCaption)):
            new = NEW.get()
            mid = getattr(method, "message_id", None)
            cid = getattr(method, "chat_id", None)
            if new is not None and mid and isinstance(cid, int):
                new.append((cid, mid, "e"))
            return res
        if isinstance(method, (SendMessage, SendPhoto, SendDocument)) and getattr(res, "message_id", None):
            chat = getattr(res, "chat", None)
            if chat is not None and chat.type == "private":
                kind = "k" if KEEP.get() else ("t" if TRANSIENT.get() else "s")
                if kind != "k":
                    TRACK.setdefault(chat.id, []).append([res.message_id, kind])
                    _bg_run(_persist_screen(chat.id, res.message_id))
                else:
                    try:
                        (await run_db(q_exec, 
                            "INSERT INTO kept_msgs (chat_id, msg_id) VALUES (%s, %s)"
                            " ON CONFLICT DO NOTHING",
                            (chat.id, res.message_id),
                        ))
                    except Exception:
                        log.exception("kept_msgs insert failed")
                new = NEW.get()
                if new is not None:
                    new.append((chat.id, res.message_id, kind))
        return res


async def _del(bot, chat_id, ids, tracked=True):
    """پیام‌ها رو پاک می‌کنه؛ اگه تلگرام محدودیت داد یا شبکه قطع شد چند بار دوباره تلاش می‌کنه.
    اونایی که بازم پاک نشدن برای دفعهٔ بعد نگه داشته می‌شن (قبلاً بی‌صدا رها می‌شدن)."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return
    failed = []
    gate = asyncio.Semaphore(5)

    async def one(i):
        async with gate:
            for attempt in range(4):
                try:
                    await bot.delete_message(chat_id, i)
                    return
                except TelegramRetryAfter as e:
                    await asyncio.sleep(min(float(e.retry_after), 8.0) + 0.3)
                except TelegramBadRequest:
                    return  # قبلاً پاک شده یا قابل پاک‌کردن نیست
                except Exception:
                    await asyncio.sleep(0.6 * (attempt + 1))
            failed.append(i)

    await asyncio.gather(*(one(i) for i in ids))
    if failed:
        PENDING_DEL.setdefault(chat_id, set()).update(failed)
        log.warning("delete failed for %s messages in chat %s", len(failed), chat_id)
    if tracked:
        done = [i for i in ids if i not in failed]
        if done:
            await _forget_screens(chat_id, done)


def _bg_delete(bot, chat_id, ids, tracked=True):
    if not ids:
        return
    _bg_run(_del(bot, chat_id, ids, tracked))


async def purge(bot, chat_id):
    """همهٔ پیام‌های ردگیری‌شدهٔ ربات توی این چت رو پاک می‌کنه."""
    items = TRACK.pop(chat_id, [])
    await _del(bot, chat_id, [i for i, _ in items])


async def sweep(bot, chat_id, around_id, exclude_id=None):
    """پیام‌های مونده (مثلاً بعد از ری‌استارت) دور و بر این پیام رو پاک می‌کنه؛
    فقط فاکتورهای ثبت‌شده و پیام جاری سر جاشون می‌مونن. باید قبل از فرستادن پیام جدید صدا زده بشه."""
    if not chat_id or chat_id == ADMIN_ID:
        return
    lo, hi = max(1, around_id - 90), around_id + 9
    try:
        rows = (await run_db(q_all, 
            "SELECT msg_id FROM kept_msgs WHERE chat_id = %s AND msg_id BETWEEN %s AND %s",
            (chat_id, lo, hi),
        ))
        protected = {r["msg_id"] for r in rows}
        protected.add(exclude_id)
        ids = [i for i in range(lo, hi + 1) if i not in protected]
        if ids:
            await bot.delete_messages(chat_id, ids)
    except Exception:
        log.exception("sweep failed")


async def sweep_before(bot, chat_id, anchor_id, span=40):
    """همهٔ پیام‌های قدیمی‌تر از anchor (به‌جز فاکتورهای ثبت‌شده) رو پاک می‌کنه.
    به حافظه وابسته نیست، پس بعد از ری‌استارت هم کار می‌کنه."""
    lo, hi = max(1, anchor_id - span), anchor_id - 1
    if hi < lo:
        return
    try:
        rows = (await run_db(q_all, 
            "SELECT msg_id FROM kept_msgs WHERE chat_id = %s AND msg_id BETWEEN %s AND %s",
            (chat_id, lo, hi),
        ))
        protected = {r["msg_id"] for r in rows}
        ids = [i for i in range(lo, hi + 1) if i not in protected]
        if ids:
            await bot.delete_messages(chat_id, ids)
    except Exception:
        log.exception("sweep_before failed")


def _bg_sweep(bot, chat_id, anchor_id):
    t = asyncio.create_task(sweep_before(bot, chat_id, anchor_id))
    _bg.add(t)
    t.add_done_callback(_bg.discard)


LOCKS = {}  # chat_id -> asyncio.Lock  (هر چت فقط یک آپدیت همزمان)


def _chat_lock(chat_id):
    lk = LOCKS.get(chat_id)
    if lk is None:
        lk = LOCKS[chat_id] = asyncio.Lock()
    return lk


class GroupGuard(BaseMiddleware):
    """ربات توی گروه‌ها فقط به دکمه‌های آماده‌سازی پرسنل جواب می‌ده؛ بقیه چیز رو نادیده می‌گیره."""

    STAFF_PREFIXES = ("pstart", "pdone", "prel", "ptrack", "pprint", "scanok", "scanno")

    async def __call__(self, handler, event, data):
        is_cb = isinstance(event, CallbackQuery)
        msg = event.message if is_cb else event
        chat = getattr(msg, "chat", None)
        if chat is None or chat.type == "private":
            return await handler(event, data)
        if is_cb and (event.data or "").split(":")[0] in self.STAFF_PREFIXES:
            return await handler(event, data)
        # گروه «آماده ارسال»: عکس ورق پست برای اسکن خودکار کد پیگیری
        if (
            not is_cb
            and READY_CHAT_ID
            and chat.id == READY_CHAT_ID
            and (event.photo or (event.document and (event.document.mime_type or "").lower().startswith("image/")))
        ):
            return await handler(event, data)
        # گروه پرسنل: فقط دستورهای گزارش مجازه (و دکمهٔ یادآوری که خودش چک می‌کنه ادمینه)
        if chat.id in staff_chats() or (READY_CHAT_ID and chat.id == READY_CHAT_ID):
            if is_cb and (event.data or "").startswith("remind:"):
                return await handler(event, data)
            if not is_cb and (event.text or "").startswith("/"):
                cmd = (event.text.split(maxsplit=1) or [""])[0].lstrip("/").split("@")[0].lower()
                if cmd in STAFF_CMDS:
                    return await handler(event, data)
        # گروه «آماده ارسال»: جواب (ریپلای) به پیام درخواست کد پیگیری که خود ربات فرستاده
        if (
            not is_cb
            and READY_CHAT_ID
            and chat.id == READY_CHAT_ID
            and msg.reply_to_message is not None
            and getattr(msg.reply_to_message.from_user, "is_bot", False)
            and (msg.reply_to_message.text or "").startswith(TRACK_PROMPT_MARK)
        ):
            return await handler(event, data)
        if (
            not is_cb
            and ADMIN_ID
            and getattr(event.from_user, "id", None) == ADMIN_ID
            and (event.text or "").startswith(("/groupid", "/staffreport"))
        ):
            return await handler(event, data)
        if is_cb:
            try:
                await event.answer()
            except Exception:
                pass
        return None


class Clean(BaseMiddleware):
    async def __call__(self, handler, event, data):
        is_cb = isinstance(event, CallbackQuery)
        msg = event.message if is_cb else event
        if msg is None or msg.chat.type != "private":
            return await handler(event, data)
        chat = msg.chat.id
        bot = data.get("bot") or event.bot
        cb_id = msg.message_id if is_cb else None
        # آپدیت‌های یک چت پشت سر هم اجرا بشن؛ وگرنه کلیک سریع/عوض‌کردن مسیر باعث می‌شه
        # صفحهٔ یکی از دو هندلر از لیست پاک‌سازی جا بمونه.
        async with _chat_lock(chat):
            if chat not in LOADED:
                # بعد از ری‌استارت/خوابیدن ربات، لیست پیام‌های مونده از دیتابیس برمی‌گرده
                LOADED.add(chat)
                try:
                    rows = await run_db(q_all, "SELECT msg_id FROM screen_msgs WHERE chat_id = %s", (chat,))
                    cur_list = TRACK.setdefault(chat, [])
                    have = {e[0] for e in cur_list}
                    cur_list[:0] = [[r["msg_id"], "s"] for r in rows if r["msg_id"] not in have]
                except Exception:
                    log.exception("screen_msgs load failed")
            token = NEW.set([])
            try:
                result = await handler(event, data)
                new = [n for n in NEW.get() if n[0] == chat]
            finally:
                NEW.reset(token)

            new_ids = {n[1] for n in new}
            sent_screen = any(n[2] in ("s", "k") for n in new)
            edited_screen = any(n[2] == "e" for n in new)
            has_screen = sent_screen or edited_screen

            # لیست «الان» رو می‌گیریم (نه قبل از هندلر) تا چیزی جا نمونه
            current = [(i, k) for i, k in TRACK.get(chat, [])]
            to_del = [
                i for i, k in current
                if i not in new_ids and i != cb_id and (has_screen or k == "t")
            ]
            retry = [i for i in PENDING_DEL.pop(chat, set()) if i not in new_ids and i != cb_id]
            if to_del or retry:
                gone = set(to_del)
                TRACK[chat] = [e for e in TRACK.get(chat, []) if e[0] not in gone]
                _bg_delete(bot, chat, list(dict.fromkeys(to_del + retry)))

            # جارو: هر چیز مونده (قبل و بعد از پیام جاری) به‌جز فاکتورها و صفحهٔ فعلی
            if chat != ADMIN_ID and has_screen:
                keep_now = set(new_ids)
                if cb_id is not None:
                    keep_now.add(cb_id)
                top = max([i for i, _ in TRACK.get(chat, [])] + list(keep_now) + [event.message_id if not is_cb else cb_id])
                await sweep_range(bot, chat, top, keep_now)

            if is_cb:  # پیامی که ویرایش شد الان «صفحهٔ فعلی»ه
                if edited_screen or sent_screen:
                    for e in TRACK.get(chat, []):
                        if e[0] == cb_id:
                            e[1] = "s"
            else:
                _bg_delete(bot, chat, [event.message_id], tracked=False)
            return result


async def sweep_range(bot, chat_id, top_id, keep, span=100):
    """همهٔ پیام‌های بین top-span و top (به‌جز فاکتورهای ثبت‌شده و keep) رو پاک می‌کنه."""
    lo, hi = max(1, top_id - span), top_id
    try:
        rows = (await run_db(q_all, 
            "SELECT msg_id FROM kept_msgs WHERE chat_id = %s AND msg_id BETWEEN %s AND %s",
            (chat_id, lo, hi),
        ))
        protected = {r["msg_id"] for r in rows} | set(keep)
        ids = [i for i in range(lo, hi + 1) if i not in protected]
        for n in range(0, len(ids), 100):
            await bot.delete_messages(chat_id, ids[n:n + 100])
        if ids:
            _bg_run(_forget_screens(chat_id, ids))
    except Exception:
        log.exception("sweep_range failed")


# ---------------------------------------------------------------- دیتابیس (Postgres روی Neon)
CUSTOMER_FIELDS = ("full_name", "phone", "landline", "address", "postal", "emergency")
_conn = None


def _connect():
    u = urlparse(DATABASE_URL)
    return pg8000.dbapi.connect(
        user=unquote(u.username or ""),
        password=unquote(u.password or ""),
        host=u.hostname,
        port=u.port or 5432,
        database=(u.path or "/").lstrip("/") or None,
        ssl_context=True,
        timeout=20,
    )


# ----- لایهٔ اتصال: خواندن‌ها هم‌زمان روی چند اتصال، نوشتن‌ها پشت یک قفل و روی یک اتصال -----
# نوشتن‌ها مثل قبل پشت‌سرهم انجام می‌شن (رفتار تراکنش‌ها عوض نمی‌شه)؛
# فقط خواندن‌های ساده (SELECT) می‌تونن هم‌زمان باشن.
DB_READ_CONNS = 4
_wconn = None
_wlock = threading.RLock()
_read_pool = queue.LifoQueue()
_read_created = 0
_read_create_lock = threading.Lock()
DB_EXEC = ThreadPoolExecutor(max_workers=DB_READ_CONNS + 2, thread_name_prefix="db")


async def run_db(fn, *args, **kwargs):
    """تابع دیتابیسی (sync) رو توی یک thread اجرا می‌کنه تا حلقهٔ اصلی ربات منتظر دیتابیس نمونه."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(DB_EXEC, functools.partial(fn, *args, **kwargs))


def _close_quiet(c):
    try:
        c.close()
    except Exception:
        pass


def tx(work):
    """work(cur) رو داخل یک تراکنش نوشتنی اجرا می‌کنه (پشت قفل). اگه اتصال قطع شده بود، یک بار دوباره وصل می‌شه."""
    global _wconn
    with _wlock:
        for attempt in (1, 2):
            try:
                if _wconn is None:
                    _wconn = _connect()
                cur = _wconn.cursor()
                result = work(cur)
                _wconn.commit()
                return result
            except Exception:
                if _wconn is not None:
                    _close_quiet(_wconn)
                _wconn = None
                if attempt == 2:
                    raise


def _read_tx(work):
    """تراکنش فقط‌خواندنی روی یکی از اتصال‌های استخر؛ هم‌زمان با بقیهٔ خواندن‌ها."""
    global _read_created
    conn = None
    try:
        conn = _read_pool.get_nowait()
    except queue.Empty:
        with _read_create_lock:
            if _read_created < DB_READ_CONNS:
                _read_created += 1
                try:
                    conn = _connect()
                except Exception:
                    _read_created -= 1
                    raise
        if conn is None:
            conn = _read_pool.get(timeout=30)
    for attempt in (1, 2):
        try:
            cur = conn.cursor()
            result = work(cur)
            conn.commit()
            _read_pool.put(conn)
            return result
        except Exception:
            _close_quiet(conn)
            if attempt == 2:
                with _read_create_lock:
                    _read_created -= 1
                raise
            conn = _connect()


def _is_read_sql(sql):
    u = sql.lstrip().upper()
    return u.startswith("SELECT") and "FOR UPDATE" not in u and "NEXTVAL" not in u


def _rows(cur):
    if cur.description is None:
        return []
    cols = [d[0].decode() if isinstance(d[0], bytes) else d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def q_one(sql, params=()):
    def work(cur):
        cur.execute(sql, params)
        rows = _rows(cur)
        return rows[0] if rows else None

    return _read_tx(work) if _is_read_sql(sql) else tx(work)


def q_all(sql, params=()):
    def work(cur):
        cur.execute(sql, params)
        return _rows(cur)

    return _read_tx(work) if _is_read_sql(sql) else tx(work)


def q_exec(sql, params=()):
    def work(cur):
        cur.execute(sql, params)
        return cur.rowcount

    return tx(work)


def init_db():
    q_exec(
        """
        CREATE TABLE IF NOT EXISTS invoices (
            invoice_no BIGINT PRIMARY KEY,
            user_id BIGINT NOT NULL,
            model TEXT NOT NULL,
            qty BIGINT NOT NULL,
            unit_price BIGINT NOT NULL,
            total BIGINT NOT NULL,
            status TEXT NOT NULL,
            full_name TEXT,
            phone TEXT,
            address TEXT,
            postal TEXT,
            emergency TEXT,
            created_at TIMESTAMPTZ DEFAULT now()
        )
        """
    )
    q_exec(
        "CREATE TABLE IF NOT EXISTS wallets ("
        "user_id BIGINT PRIMARY KEY, balance BIGINT NOT NULL DEFAULT 0)"
    )
    q_exec(
        "CREATE TABLE IF NOT EXISTS users (\n"
        "user_id BIGINT PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT now())"
    )
    q_exec(
        "CREATE TABLE IF NOT EXISTS topups (id SERIAL PRIMARY KEY, user_id BIGINT NOT NULL,"
        " amount BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',"
        " created_at TIMESTAMPTZ DEFAULT now())"
    )
    q_exec(
        "CREATE TABLE IF NOT EXISTS kept_msgs ("
        "chat_id BIGINT NOT NULL, msg_id BIGINT NOT NULL, PRIMARY KEY (chat_id, msg_id))"
    )
    q_exec(
        "CREATE TABLE IF NOT EXISTS screen_msgs ("
        "chat_id BIGINT NOT NULL, msg_id BIGINT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
        "PRIMARY KEY (chat_id, msg_id))"
    )
    try:
        q_exec("DELETE FROM screen_msgs WHERE created_at < now() - interval '3 days'")
    except Exception:
        log.exception("screen_msgs cleanup failed")
    q_exec(
        "CREATE TABLE IF NOT EXISTS fsm ("
        "k TEXT PRIMARY KEY, state TEXT, data TEXT NOT NULL DEFAULT '{}')"
    )
    q_exec(
        "CREATE TABLE IF NOT EXISTS club_members ("
        "user_id BIGINT PRIMARY KEY, phone TEXT NOT NULL, joined_at TIMESTAMPTZ DEFAULT now())"
    )
    q_exec(
        "ALTER TABLE invoices ADD COLUMN IF NOT EXISTS discount_percent BIGINT NOT NULL DEFAULT 0"
    )
    q_exec(
        "ALTER TABLE invoices ADD COLUMN IF NOT EXISTS reached_payment BOOLEAN NOT NULL DEFAULT FALSE"
    )
    # شمارندهٔ ترتیب ثبت: فاکتور جدیدتر همیشه seq بزرگ‌تر داره (برای مرتب‌سازی مطمئن)
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS seq BIGSERIAL")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS landline TEXT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS tracking_code TEXT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS tracking_at TIMESTAMPTZ")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS tracking_by_name TEXT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS ready_msg_id BIGINT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS print_msg_ids TEXT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS club_msg_id BIGINT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS printed BOOLEAN NOT NULL DEFAULT FALSE")
    # وضعیت آماده‌سازی: new -> preparing -> done
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS prep_status TEXT NOT NULL DEFAULT 'new'")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS prep_by BIGINT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS prep_by_name TEXT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS prep_done_at TIMESTAMPTZ")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS prep_started_at TIMESTAMPTZ")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS pay_amount BIGINT")
    q_exec(
        "CREATE TABLE IF NOT EXISTS bank_sms ("
        " id SERIAL PRIMARY KEY, body_hash TEXT, amount BIGINT, invoice_no BIGINT,"
        " received_at TIMESTAMPTZ DEFAULT now())"
    )
    # موجودی انبار: هر مدل یک ردیف. ردیف نداشتن = بدون محدودیت
    q_exec("CREATE TABLE IF NOT EXISTS stock (model TEXT PRIMARY KEY, qty BIGINT NOT NULL DEFAULT 0)")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS stock_at TIMESTAMPTZ")
    # برای گزارش درآمد: زمان پرداخت، روش پرداخت، و آخرین یادآوری فاکتور نیمه‌تمام
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS paid_at TIMESTAMPTZ")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS pay_method TEXT")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMPTZ")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS cashback BIGINT NOT NULL DEFAULT 0")
    q_exec("ALTER TABLE invoices ADD COLUMN IF NOT EXISTS club_member BOOLEAN NOT NULL DEFAULT FALSE")
    q_exec("ALTER TABLE stock ADD COLUMN IF NOT EXISTS members_only_until TIMESTAMPTZ")
    # سبد خرید: اقلام اضافه (مدل‌های دیگه) برای یک فاکتور؛ مدل و تعداد اصلی توی خود فاکتور می‌مونه
    q_exec(
        "CREATE TABLE IF NOT EXISTS invoice_items ("
        "invoice_no BIGINT NOT NULL, model TEXT NOT NULL, qty BIGINT NOT NULL, PRIMARY KEY (invoice_no, model))"
    )
    # لحظهٔ پرداخت: ثبت زمان + (برای خرید تکی با تعداد کافی) واریز درصدی از مبلغ به کیف پول، فقط یک بار
    q_exec(
        "CREATE OR REPLACE FUNCTION trg_set_paid_at() RETURNS trigger AS $$ "
        "BEGIN "
        "IF NEW.status = 'paid' AND OLD.status IS DISTINCT FROM 'paid' THEN "
        "NEW.paid_at := now(); "
        f"IF (NEW.qty + COALESCE((SELECT SUM(qty) FROM invoice_items WHERE invoice_no = NEW.invoice_no), 0)) >= {CASHBACK_MIN_QTY} AND LEFT(NEW.model, 5) <> 'bulk_' AND COALESCE(NEW.cashback, 0) = 0 THEN "
        f"NEW.cashback := (NEW.total * (CASE WHEN NEW.club_member THEN {CLUB_CASHBACK_PERCENT} ELSE {CASHBACK_PERCENT} END)) / 100; "
        "IF NEW.cashback > 0 THEN "
        "INSERT INTO wallets (user_id, balance) VALUES (NEW.user_id, NEW.cashback) "
        "ON CONFLICT (user_id) DO UPDATE SET balance = wallets.balance + EXCLUDED.balance; "
        "END IF; "
        "END IF; "
        "END IF; "
        "RETURN NEW; "
        "END; $$ LANGUAGE plpgsql"
    )
    q_exec("DROP TRIGGER IF EXISTS trg_paid_at ON invoices")
    q_exec(
        "CREATE TRIGGER trg_paid_at BEFORE UPDATE OF status ON invoices "
        "FOR EACH ROW EXECUTE FUNCTION trg_set_paid_at()"
    )
    # ایندکس‌ها: کوئری‌های پرتکرار (فاکتورهای کاربر، بررسی مهلت، گزارش‌ها، تطبیق پیامک بانک) رو سریع می‌کنن.
    # اگه یکی‌شون ساخته نشد، ربات بالا میاد و فقط همون یکی بی‌ایندکس می‌مونه.
    for _idx in (
        "CREATE INDEX IF NOT EXISTS idx_invoices_user_seq ON invoices (user_id, seq DESC)",
        "CREATE INDEX IF NOT EXISTS idx_invoices_status_created ON invoices (status, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_invoices_paid_at ON invoices (paid_at) WHERE status = 'paid'",
        "CREATE INDEX IF NOT EXISTS idx_invoices_prep_done ON invoices (prep_done_at) WHERE prep_status = 'done'",
        "CREATE INDEX IF NOT EXISTS idx_invoices_pay_amount ON invoices (pay_amount) WHERE pay_amount IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_invoices_stock ON invoices (status, stock_at) WHERE stock_at IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_bank_sms_invoice ON bank_sms (invoice_no)",
        "CREATE INDEX IF NOT EXISTS idx_bank_sms_hash ON bank_sms (body_hash, received_at)",
        "CREATE INDEX IF NOT EXISTS idx_topups_status_created ON topups (status, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_topups_user ON topups (user_id)",
    ):
        try:
            q_exec(_idx)
        except Exception:
            log.exception("index creation failed: %s", _idx)
    # فاکتورهای پرداخت‌شدهٔ قدیمی (قبل از این آپدیت) زمان پرداختشون تقریباً = زمان ساخت فاکتور
    q_exec("UPDATE invoices SET paid_at = created_at WHERE status = 'paid' AND paid_at IS NULL")


init_db()


def get_member(user_id):
    return q_one("SELECT user_id, phone FROM club_members WHERE user_id = %s", (user_id,))


def save_member(user_id, phone):
    q_exec(
        "INSERT INTO club_members (user_id, phone) VALUES (%s, %s)"
        " ON CONFLICT (user_id) DO UPDATE SET phone = EXCLUDED.phone",
        (user_id, phone),
    )


def create_invoice(user_id, key, qty, discount=0):
    """فاکتور می‌سازه و همون لحظه تعداد رو براش قفل می‌کنه (INVOICE_DEADLINE_MIN دقیقه).
    برمی‌گردونه (شمارهٔ فاکتور, None)؛ اگه موجودی کم بود (None, موجودی فعلی) و هیچ چیزی ساخته یا لغو نمی‌شه."""
    unit = MODELS[key][1] * 1000
    total = unit * qty * (100 - discount) // 100

    def work(cur):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (STOCK_LOCK,))
        # فاکتور بازِ قبلیِ همین مشتری با ساخت فاکتور جدید لغو می‌شه، پس موجودی رو نگه نمی‌داره
        left = _stock_left(cur, stock_base(key), 0, user_id)
        if left is not None and left < qty:
            return None, left
        # همیشه فقط آخرین فاکتور فعاله؛ فاکتورهای نیمه‌تمام قبلی لغو می‌شن (توی «فاکتورهای من» هستن)
        cur.execute(
            "UPDATE invoices SET status = 'cancelled'"
            " WHERE user_id = %s AND status IN ('pending', 'awaiting_receipt')",
            (user_id,),
        )
        for _ in range(50):
            no = random.randint(100000, 999999)
            cur.execute(
                "INSERT INTO invoices"
                " (invoice_no, user_id, model, qty, unit_price, total, status, discount_percent, created_at, stock_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp(), clock_timestamp())"
                " ON CONFLICT (invoice_no) DO NOTHING",
                (no, user_id, key, qty, unit, total, "pending", discount),
            )
            if cur.rowcount == 1:
                return no, None
        raise RuntimeError("could not create invoice")

    return tx(work)


def invoice_expired(no):
    """True = فاکتور باز بوده و مهلتش تموم شده (فاکتوری که پیامک بانکش رسیده حساب نمی‌شه)."""
    row = q_one(
        "SELECT (status IN ('pending', 'awaiting_receipt') AND stock_at IS NOT NULL"
        f" AND stock_at <= now() - interval '{int(INVOICE_DEADLINE_MIN)} minutes'"
        " AND NOT EXISTS (SELECT 1 FROM bank_sms s WHERE s.invoice_no = invoices.invoice_no)) AS exp"
        " FROM invoices WHERE invoice_no = %s",
        (no,),
    )
    return bool(row and row["exp"])


def reactivate_invoice(no, user_id, unit, total, discount):
    """فاکتور لغوشده/منقضی رو دوباره فعال می‌کنه، موجودی رو دوباره قفل می‌کنه و مهلت از اول شروع می‌شه.
    برمی‌گردونه ('ok', None) | ('short', موجودی فعلی) | ('gone', None)."""

    def work(cur):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (STOCK_LOCK,))
        cur.execute("SELECT model, qty FROM invoices WHERE invoice_no = %s AND user_id = %s", (no, user_id))
        r = cur.fetchone()
        if r is None:
            return "gone", None
        left = _stock_left(cur, stock_base(r[0]), no, user_id)
        if left is not None and left < int(r[1]):
            return "short", left
        cur.execute(
            "UPDATE invoices SET status = 'cancelled'"
            " WHERE user_id = %s AND invoice_no <> %s AND status IN ('pending', 'awaiting_receipt')",
            (user_id, no),
        )
        cur.execute(
            "UPDATE invoices SET status = 'pending', unit_price = %s, total = %s, discount_percent = %s,"
            " stock_at = clock_timestamp() WHERE invoice_no = %s",
            (unit, total, discount, no),
        )
        return "ok", None

    return tx(work)


PAY_SURCHARGE_MIN = 100  # تومن
PAY_SURCHARGE_MAX = 10000
PAY_SURCHARGE_STEP = 50


PAY_AMOUNT_LOCK = 7002


def assign_pay_amount(inv):
    """مبلغ یکتای واریز کارت‌به‌کارت: مبلغ فاکتور + ۱۰۰، ۱۵۰، ۲۰۰ ... تومن.
    تا وقتی فاکتور بازه، هیچ فاکتور باز دیگه‌ای همین مبلغ رو نداره. اگه قبلاً گرفته باشه، همون می‌مونه.
    کل کار توی یک تراکنش با قفل انجام می‌شه تا دو مشتری هم‌زمان مبلغ یکسان نگیرن."""
    no, total = inv["invoice_no"], int(inv["total"])

    def work(cur):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (PAY_AMOUNT_LOCK,))
        cur.execute(
            "SELECT pay_amount FROM invoices WHERE invoice_no <> %s AND pay_amount IS NOT NULL"
            " AND status IN ('awaiting_receipt', 'reviewing')"
            " AND created_at > now() - interval '48 hours'",
            (no,),
        )
        used = {int(r[0]) for r in cur.fetchall()}
        cur_amt = inv.get("pay_amount")
        if cur_amt:
            cur_amt = int(cur_amt)
            extra = cur_amt - total
            if (
                PAY_SURCHARGE_MIN <= extra <= PAY_SURCHARGE_MAX
                and extra % PAY_SURCHARGE_STEP == 0
                and cur_amt not in used
            ):
                return cur_amt
        for extra in range(PAY_SURCHARGE_MIN, PAY_SURCHARGE_MAX + 1, PAY_SURCHARGE_STEP):
            if total + extra not in used:
                cur.execute("UPDATE invoices SET pay_amount = %s WHERE invoice_no = %s", (total + extra, no))
                return total + extra
        return total  # خیلی بعید: همه مبلغ‌ها پر بودن

    return tx(work)


def get_invoice(no):
    if no is None or not (0 < no < 10**12):
        return None
    inv = q_one("SELECT * FROM invoices WHERE invoice_no = %s", (no,))
    if inv is not None:
        inv["items"] = [
            (r["model"], int(r["qty"]))
            for r in q_all("SELECT model, qty FROM invoice_items WHERE invoice_no = %s ORDER BY model", (no,))
        ]
    return inv


def set_status(no, status):
    q_exec("UPDATE invoices SET status = %s WHERE invoice_no = %s", (status, no))


def mark_club(no, status):
    """عضو فعال بودن مشتری رو موقع ساخت فاکتور ثبت می‌کنه تا کش‌بک ۷٪ درست حساب بشه."""
    q_exec("UPDATE invoices SET club_member = %s WHERE invoice_no = %s", (status == "active", no))


def early_until(key):
    """اگه این مدل الان «فقط برای اعضا» باشه، زمان پایان دورهٔ اعضا؛ وگرنه None."""
    row = q_one(
        "SELECT members_only_until FROM stock WHERE model = %s AND members_only_until > now()",
        (stock_base(key),),
    )
    return row["members_only_until"] if row else None


def active_holds():
    return q_all("SELECT model, members_only_until FROM stock WHERE members_only_until > now() ORDER BY model")


def set_field(no, field, value):
    assert field in CUSTOMER_FIELDS
    q_exec(f"UPDATE invoices SET {field} = %s WHERE invoice_no = %s", (value, no))


def cancel_if_pending(no, user_id):
    """فاکتور همین کاربر رو برمی‌گردونه (دیگه لغو نمی‌کنه؛ فاکتور نیمه‌کاره می‌مونه تا بعداً تکمیل بشه)."""
    inv = get_invoice(no)
    if inv is None or inv["user_id"] != user_id:
        return None
    return inv


# فاکتور «نصفه‌مونده» = آخرین فاکتور مشتری، اگه تا صفحهٔ پرداخت رفته و تموم نشده (۱۴ روز اخیر)
OPEN_SQL = (
    "status IN ('pending', 'awaiting_receipt')"
    " AND (reached_payment OR status = 'awaiting_receipt')"
    " AND created_at > now() - interval '14 days'"
)


def mark_payment(no):
    q_exec("UPDATE invoices SET reached_payment = TRUE WHERE invoice_no = %s", (no,))


def latest_open_invoice(user_id):
    """شمارهٔ آخرین فاکتور مشتری، فقط اگه نیمه‌تمام باشه؛ وگرنه None.
    فاکتوری که بعد از رسیدن به صفحهٔ پرداخت به‌خاطر تموم شدن مهلت لغو شده هم نیمه‌تمام حساب می‌شه
    (مشتری با «فعال کردن مجدد» می‌تونه ادامه‌اش بده)."""
    row = q_one(
        "SELECT invoice_no, (" + OPEN_SQL + ") AS is_open,"
        " (status = 'cancelled' AND reached_payment AND created_at > now() - interval '14 days') AS expired_open"
        " FROM invoices"
        " WHERE user_id = %s ORDER BY created_at DESC, seq DESC LIMIT 1",
        (user_id,),
    )
    return row["invoice_no"] if row and (row["is_open"] or row["expired_open"]) else None


def own_invoice(no, user_id, statuses=PAYABLE):
    """فاکتورِ معتبرِ همین کاربر (یا None)."""
    try:
        inv = get_invoice(int(no))
    except (TypeError, ValueError):
        return None
    if inv is None or inv["user_id"] != user_id or inv["status"] not in statuses:
        return None
    return inv


def get_balance(user_id):
    row = q_one("SELECT balance FROM wallets WHERE user_id = %s", (user_id,))
    return row["balance"] if row else 0


def add_credit(user_id, amount):
    def work(cur):
        cur.execute(
            "INSERT INTO wallets (user_id, balance) VALUES (%s, 0) ON CONFLICT (user_id) DO NOTHING",
            (user_id,),
        )
        cur.execute(
            "UPDATE wallets SET balance = balance + %s WHERE user_id = %s", (amount, user_id)
        )
        cur.execute("SELECT balance FROM wallets WHERE user_id = %s", (user_id,))
        return cur.fetchone()[0]

    return tx(work)


# ---------------------------------------------------------------- موجودی انبار
# موجودی هر مدل = (عددی که ادمین داده) منهای فاکتورهایی که ازش برداشتن:
#   پرداخت‌شده / در حال بررسی فیش  → همیشه کم می‌شن
#   فاکتور باز (در انتظار / منتظر فیش) → از لحظهٔ ساخت فاکتور INVOICE_DEADLINE_MIN دقیقه رزرو می‌مونن
# فاکتور لغو یا ردشده خودکار آزاد می‌شه. مدل‌های عمده از موجودی همون مدل تکی کم می‌کنن.
STOCK_MODELS = ("pro", "promax", "premium")
# مهلت درخواست شارژ کیف پول (دقیقه)
PAY_DEADLINE_MIN = 10
# مهلت فاکتور (دقیقه): از لحظهٔ ساخت فاکتور تا ارسال فیش. توی این مدت تعداد سفارش براش قفله؛
# بعدش فاکتور لغو و موجودی آزاد می‌شه. بعد از ارسال فیش دیگه مهلتی نیست و فاکتور تا تأیید می‌مونه.
INVOICE_DEADLINE_MIN = 20
STOCK_LOCK = 7001

_COND = (
    " AND i.invoice_no <> %s AND i.stock_at IS NOT NULL"
    " AND NOT (i.user_id = %s AND i.status IN ('pending', 'awaiting_receipt'))"
    " AND (i.status IN ('reviewing', 'paid')"
    f" OR (i.status IN ('pending', 'awaiting_receipt') AND i.stock_at > now() - interval '{int(INVOICE_DEADLINE_MIN)} minutes'))"
)
_USED_SQL = "SELECT COALESCE(SUM(i.qty), 0) FROM invoices i WHERE REPLACE(i.model, 'bulk_', '') = %s" + _COND
_USED_ITEMS_SQL = (
    "SELECT COALESCE(SUM(it.qty), 0) FROM invoice_items it JOIN invoices i ON i.invoice_no = it.invoice_no"
    " WHERE it.model = %s" + _COND
)


def stock_base(key):
    return str(key).removeprefix("bulk_")


def _stock_row(cur, base):
    cur.execute("SELECT qty FROM stock WHERE model = %s", (base,))
    r = cur.fetchone()
    return None if r is None else int(r[0])


def _stock_used(cur, base, exclude=0, exclude_user=0):
    cur.execute(_USED_SQL, (base, exclude, exclude_user))
    used = int(cur.fetchone()[0])
    cur.execute(_USED_ITEMS_SQL, (base, exclude, exclude_user))
    return used + int(cur.fetchone()[0])


def _stock_left(cur, base, exclude=0, exclude_user=0):
    """exclude: شمارهٔ فاکتوری که حساب نشه | exclude_user: فاکتورهای بازِ این مشتری حساب نشن (با ساخت فاکتور جدید لغو می‌شن)."""
    qty = _stock_row(cur, base)
    if qty is None:
        return None
    return max(0, qty - _stock_used(cur, base, exclude, exclude_user))


def stock_available(key, exclude=0, exclude_user=0):
    """None = برای این مدل محدودیتی ست نشده؛ وگرنه موجودی فعلی (۰ یا بیشتر)."""
    return tx(lambda cur: _stock_left(cur, stock_base(key), exclude, exclude_user))


def _reserve_in_tx(cur, no):
    """اگه موجودی کافی باشه برای این فاکتور رزروش می‌کنه (داخل تراکنش، با قفل)."""
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (STOCK_LOCK,))
    cur.execute(
        "SELECT model, qty, stock_at IS NULL,"
        f" (stock_at IS NULL OR stock_at > now() - interval '{int(INVOICE_DEADLINE_MIN)} minutes')"
        " FROM invoices WHERE invoice_no = %s",
        (no,),
    )
    r = cur.fetchone()
    if r is None or not r[3]:  # فاکتور نیست یا مهلتش تموم شده
        return False
    left = _stock_left(cur, stock_base(r[0]), no)
    if left is not None and left < int(r[1]):
        return False
    cur.execute("SELECT model, qty FROM invoice_items WHERE invoice_no = %s", (no,))
    for m, q in cur.fetchall():
        l2 = _stock_left(cur, stock_base(m), no)
        if l2 is not None and l2 < int(q):
            return False
    if r[2]:  # فاکتور قدیمی که از اول رزرو نشده بود؛ ساعت مهلتش از همین لحظه شروع می‌شه
        cur.execute("UPDATE invoices SET stock_at = now() WHERE invoice_no = %s", (no,))
    return True


def reserve_stock(no):
    return tx(lambda cur: _reserve_in_tx(cur, no))


def deadline_info(inv):
    """(ثانیهٔ باقی‌مانده, ساعت پایان مهلت به وقت تهران) یا None اگه فاکتور مهلت نداره."""
    t0 = inv.get("stock_at")
    if not t0 or inv.get("status") not in PAYABLE:
        return None
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=timezone.utc)
    end = t0.astimezone(timezone.utc) + timedelta(minutes=INVOICE_DEADLINE_MIN)
    left = int((end - datetime.now(timezone.utc)).total_seconds())
    return max(0, left), jtime(end)


def deadline_text(inv, full=False, left=True, clock=True):
    """خط(های) مهلت فاکتور؛ زمان باقی‌مانده لحظهٔ ساخته‌شدن همین پیام رو نشون می‌ده (از ساخت فاکتور کم می‌شه)."""
    d = deadline_info(inv)
    if d is None:
        return ""
    left_s, clock_s = d
    m, sec = divmod(left_s, 60)
    out = ""
    if full:
        out += "🔒 تعداد سفارش شما تا پایان مهلت برای شما رزرو شده.\n"
    if left:
        out += f"⏳ زمان باقی‌مانده: <b>{m:02d}:{sec:02d}</b>\n"
    if clock:
        out += f"⏰ مهلت پرداخت تا ساعت {clock_s}\n"
    return out


def expired_notice(r):
    """پیام لغو فاکتور بعد از تموم شدن مهلت (r: invoice_no, model, qty)."""
    name = MODELS.get(r["model"], (r["model"],))[0]
    text = (
        f"⏰ مهلت {fa(INVOICE_DEADLINE_MIN)} دقیقه‌ای فاکتور <code>{r['invoice_no']}</code> تموم شد و سفارش شما لغو شد.\n"
        f"📦 {name} × {fa(r['qty'])}\n"
        "تعداد رزروشده برای سایر مشتری‌ها آزاد شد.\n\n"
        "اگه هنوز می‌خوای سفارشت رو ثبت کنی، «فعال کردن مجدد فاکتور» رو بزن (موجودی دوباره چک می‌شه).\n"
        "اگه مبلغ رو واریز کردی، حتماً با پشتیبانی تماس بگیر."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="♻️ فعال کردن مجدد فاکتور", callback_data=f"resume:{r['invoice_no']}")],
            [InlineKeyboardButton(text="📋 فاکتورهای من", callback_data="myinv:0")],
            [InlineKeyboardButton(text="📞 پشتیبانی", url=SUPPORT_URL)],
            menu_kb().inline_keyboard[0],
        ]
    )
    return text, kb


async def stock_refusal(target, key, asked, left):
    """ساخت/فعال‌سازی فاکتور به‌خاطر موجودی انجام نشد؛ صفحهٔ مناسب رو نشون می‌ده."""
    if left < (BULK_MIN_QTY if is_bulk(key) else 1):
        await send(target, soldout_text(key, left), soldout_kb(key))
    else:
        await send(target, stock_offer_text(key, asked, left), stock_offer_kb(key, left))


def stock_offer_text(key, asked, avail):
    """موجودی کمتر از تعداد درخواستیه: فاکتور خودکار صادر نمی‌شه؛ اول از مشتری می‌پرسیم."""
    return (
        "⚠️ <b>موجودی کافی نیست</b>\n"
        f"{LINE}\n"
        f"📦 {MODELS[key][0]}\n"
        f"🔢 تعداد درخواستی شما: {fa(asked)} عدد\n"
        f"✅ تعداد موجود فعلی: <b>{fa(avail)} عدد</b>\n"
        f"{LINE}\n"
        f"اگه مایل باشین، فاکتور رو برای {fa(avail)} عدد صادر کنم؟\n\n"
        "🙏 واقعاً متأسفم بابت این موضوع، ولی به‌زودی بار جدید شارژ می‌شه و از طریق اینستاگرام و کلاب ویهانی اطلاع‌رسانی می‌شه."
    )


def stock_offer_kb(key, avail, no=None):
    """no=None: هنوز فاکتوری ساخته نشده (مرحلهٔ انتخاب تعداد)؛ وگرنه فاکتور منتظر پرداخت."""
    yes = InlineKeyboardButton(
        text=f"✅ بله، فاکتور برای {avail} عدد",
        callback_data=f"qtyfit:{key}:{avail}" if no is None else f"invfit:{no}:{avail}",
    )
    back = nav_row(f"model:{key}") if no is None else nav_row(f"invback:{no}", f"invmain:{no}")
    return InlineKeyboardMarkup(inline_keyboard=[[yes], back])


def soldout_text(key, avail=0):
    name = MODELS[key][0]
    if is_bulk(key) and avail:
        body = (
            f"موجودی فعلی {fa(avail)} عدد است و حداقل سفارش عمده {fa(BULK_MIN_QTY)} عدد می‌باشد.\n"
            "می‌تونی از «خرید تکی» تا سقف موجودی سفارش بدی."
        )
    else:
        body = "موجودی این مدل فعلاً تموم شده."
    return (
        f"😔 <b>{name}</b>\n{LINE}\n{body}\n\n"
        "🙏 واقعاً متأسفم بابت این موضوع، ولی به‌زودی بار جدید شارژ می‌شه و از طریق اینستاگرام و کلاب ویهانی اطلاع‌رسانی می‌شه."
    )


def soldout_kb(key):
    return InlineKeyboardMarkup(inline_keyboard=[nav_row("buy_bulk" if is_bulk(key) else "buy_single")])


def stock_check(no):
    """('ok', inv) | ('expired', inv) | ('soldout', inv) | ('short', (inv, avail)).
    موجودی کمتر از تعداد فاکتور بود، فاکتور دست نمی‌خوره؛ تصمیم با مشتریه."""
    inv = get_invoice(no)
    if invoice_expired(no):
        set_status(no, "cancelled")
        return "expired", inv
    notes = _trim_items(no) if inv.get("items") else []
    if notes:
        inv = get_invoice(no)
    avail = stock_available(inv["model"], exclude=no)
    if avail is None or avail >= inv["qty"]:
        inv["_notes"] = notes
        return "ok", inv
    if avail < (BULK_MIN_QTY if is_bulk(inv["model"]) else 1):
        set_status(no, "cancelled")
        return "soldout", inv
    return "short", (inv, avail)


def fit_invoice_qty(no, n):
    """تعداد فاکتور رو (با تأیید مشتری) به n کم می‌کنه."""
    inv = get_invoice(no)
    q_exec("UPDATE invoices SET qty = %s WHERE invoice_no = %s", (n, no))
    tx(lambda cur: _recalc_in_tx(cur, no))
    return get_invoice(no)


def _recalc_in_tx(cur, no):
    """مبلغ فاکتور رو از مدل اصلی + اقلام سبد دوباره حساب می‌کنه."""
    cur.execute("SELECT unit_price, qty, discount_percent FROM invoices WHERE invoice_no = %s", (no,))
    u, q, d = cur.fetchone()
    gross = int(u) * int(q)
    cur.execute("SELECT model, qty FROM invoice_items WHERE invoice_no = %s", (no,))
    gross += sum(MODELS[m][1] * 1000 * int(c) for m, c in cur.fetchall() if m in MODELS)
    total = gross * (100 - int(d or 0)) // 100
    cur.execute("UPDATE invoices SET total = %s, pay_amount = NULL WHERE invoice_no = %s", (total, no))
    return total


def _trim_items(no):
    """اقلام سبدی که موجودیشون کم شده رو کم/حذف می‌کنه؛ لیست توضیحات رو برمی‌گردونه."""
    notes = []

    def work(cur):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (STOCK_LOCK,))
        cur.execute("SELECT model, qty FROM invoice_items WHERE invoice_no = %s", (no,))
        for m, q in cur.fetchall():
            left = _stock_left(cur, stock_base(m), no)
            if left is not None and left < int(q):
                if left <= 0:
                    cur.execute("DELETE FROM invoice_items WHERE invoice_no = %s AND model = %s", (no, m))
                    notes.append(f"• {MODELS[m][0]}: تموم شده بود و از سبد حذف شد")
                else:
                    cur.execute("UPDATE invoice_items SET qty = %s WHERE invoice_no = %s AND model = %s", (left, no, m))
                    notes.append(f"• {MODELS[m][0]}: فقط {left} عدد موجود بود")
        if notes:
            _recalc_in_tx(cur, no)

    tx(work)
    return notes


def add_cart_item(no, user_id, key):
    """یک عدد از مدل key به فاکتور باز اضافه می‌کنه. ('ok', None) | ('short', موجودی) | ('gone', None)"""
    if key not in MODELS or is_bulk(key):
        return "gone", None

    def work(cur):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (STOCK_LOCK,))
        cur.execute("SELECT model, qty, status, user_id FROM invoices WHERE invoice_no = %s", (no,))
        r = cur.fetchone()
        if r is None or int(r[3]) != int(user_id) or r[2] != "pending" or is_bulk(r[0]):
            return "gone", None
        if key == r[0]:
            have = int(r[1])
        else:
            cur.execute("SELECT qty FROM invoice_items WHERE invoice_no = %s AND model = %s", (no, key))
            x = cur.fetchone()
            have = int(x[0]) if x else 0
        left = _stock_left(cur, stock_base(key), no, user_id)
        if left is not None and left < have + 1:
            return "short", left
        if key == r[0]:
            cur.execute("UPDATE invoices SET qty = qty + 1 WHERE invoice_no = %s", (no,))
        else:
            cur.execute(
                "INSERT INTO invoice_items (invoice_no, model, qty) VALUES (%s, %s, 1)"
                " ON CONFLICT (invoice_no, model) DO UPDATE SET qty = invoice_items.qty + 1",
                (no, key),
            )
        cur.execute("UPDATE invoices SET stock_at = clock_timestamp() WHERE invoice_no = %s", (no,))
        _recalc_in_tx(cur, no)
        return "ok", None

    return tx(work)


def clear_cart_items(no, user_id):
    def work(cur):
        cur.execute("SELECT user_id, status FROM invoices WHERE invoice_no = %s", (no,))
        r = cur.fetchone()
        if r is None or int(r[0]) != int(user_id) or r[1] != "pending":
            return False
        cur.execute("DELETE FROM invoice_items WHERE invoice_no = %s", (no,))
        _recalc_in_tx(cur, no)
        return True

    return tx(work)


def copy_cart_items(old_no, new_no):
    q_exec(
        "INSERT INTO invoice_items (invoice_no, model, qty)"
        " SELECT %s, model, qty FROM invoice_items WHERE invoice_no = %s ON CONFLICT DO NOTHING",
        (new_no, old_no),
    )
    tx(lambda cur: _recalc_in_tx(cur, new_no))


async def show_payment(target, no, prefix="", only_if_changed=False):
    """صفحهٔ روش پرداخت؛ قبلش موجودی چک می‌شه.
    اگه موجودی کمتر از تعداد فاکتور باشه، پیشنهاد کم‌کردن تعداد نشون داده می‌شه (خودکار عوض نمی‌شه) و False برمی‌گرده.
    only_if_changed=True: اگه مشکلی نبود فقط True برمی‌گردونه و صفحه رو دوباره نمی‌فرسته."""
    state_, payload = (await run_db(stock_check, no))
    if state_ == "expired":
        text, kb = expired_notice(payload)
        await send(target, text, kb)
        return False
    if state_ == "soldout":
        key = payload["model"]
        await send(target, soldout_text(key, (await run_db(stock_available, key)) or 0), soldout_kb(key))
        return False
    if state_ == "short":
        inv, avail = payload
        await send(target, stock_offer_text(inv["model"], inv["qty"], avail), stock_offer_kb(inv["model"], avail, no))
        return False
    inv = payload
    if inv.get("_notes"):
        prefix += "⚠️ موجودی بعضی اقلام کم شده بود و سبد به‌روز شد:\n" + "\n".join(inv["_notes"]) + "\n\n"
    if only_if_changed:
        return True
    balance = await run_db(get_balance, inv["user_id"])
    await send(target, prefix + payment_text(inv, balance), (await run_db(payment_kb, no)))
    return True


def pay_with_wallet(no, user_id, total):
    """True = پرداخت شد | False = موجودی کیف پول کافی نیست | "nostock" = موجودی انبار کافی نیست."""
    def work(cur):
        if not _reserve_in_tx(cur, no):
            return "nostock"
        cur.execute(
            "UPDATE wallets SET balance = balance - %s WHERE user_id = %s AND balance >= %s",
            (total, user_id, total),
        )
        if cur.rowcount != 1:
            return False
        cur.execute("UPDATE invoices SET status = 'paid', pay_method = 'wallet' WHERE invoice_no = %s", (no,))
        return True

    return tx(work)


# ---------------------------------------------------------------- ابزارها
FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
EN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa(n):
    """عدد با جداکنندهٔ هزارگان، با ارقام انگلیسی (برای همهٔ پیام‌ها)."""
    return f"{n:,}"


def fa_p(n):
    """ارقام فارسی؛ فقط برای صفحهٔ «انتخاب نوع محصول»."""
    return f"{n:,}".replace(",", "٬").translate(FA_DIGITS)


def en(text):
    """اعداد فارسی → انگلیسی (برای صفحه‌های کارت‌به‌کارت که بانک‌ها اعداد انگلیسی رو قبول می‌کنن)."""
    return text.translate(EN_DIGITS).replace("٬", ",")


def to_int(text):
    text = text.strip().translate(EN_DIGITS)
    return int(text) if text.isdigit() else None


def product_block_text(inv):
    ls = inv_lines(inv)
    if len(ls) == 1:
        name = MODELS.get(inv["model"], (inv["model"],))[0]
        return (
            f"📦 محصول: <b>{name}</b>\n"
            f"🎨 رنگ: <b>سفید</b>\n"
            f"💎 قیمت واحد: {fa(inv['unit_price'] // 1000)} هزار تومن\n"
            f"🔢 تعداد: {fa(inv['qty'])} عدد\n"
        )
    out = "🛒 <b>اقلام سبد:</b>\n"
    for k, q in ls:
        price = MODELS[k][1] if k in MODELS else int(inv["unit_price"]) // 1000
        out += f"• {MODELS.get(k, (k,))[0]} × {fa(q)} = {fa(price * q)} هزار تومن\n"
    return out + f"🎨 رنگ همه: <b>سفید</b>\n🔢 جمع: {fa(inv_total_qty(inv))} عدد\n"


def invoice_text(inv, fresh=False):
    product_block = product_block_text(inv)
    pct = inv.get("discount_percent") or 0
    discount_line = ""
    if pct:
        saved = inv_gross(inv) - inv["total"]
        discount_line = f"👑 تخفیف باشگاه ({fa(pct)}%): {fa(saved)} تومن\n"
    return (
        f"🧾 <b>فاکتور سفارش</b>\n"
        f"{LINE}\n"
        f"🔖 شناسه فاکتور: <code>{inv['invoice_no']}</code>\n"
        f"{product_block}"
        f"{discount_line}"
        f"{LINE}\n"
        f"🚚 {'هزینه ارسال رایگان' if ship_free(inv) else 'هزینه ارسال پس‌کرایه و به عهدهٔ خریدار'}\n"
        f"💰 <b>جمع کل: {fa(inv['total'])} تومن</b>\n"
        f"{tier_hint(inv)}"
        f"📌 وضعیت: {STATUS.get(inv['status'], inv['status'])}\n"
        + (f"📮 کد پیگیری پست: <code>{escape(inv['tracking_code'])}</code>\n" if inv.get("tracking_code") else "")
        + deadline_text(inv, full=True, clock=False)
        + f"{LINE}"
    ) + (FRESH_NOTE if fresh else "")


def order_details(inv, bank=False):
    name = MODELS.get(inv["model"], (inv["model"],))[0]
    return (
        f"🔖 فاکتور: <code>{inv['invoice_no']}</code>\n"
        f"📦 {item_summary(inv)} — رنگ سفید\n"
        f"💰 مبلغ: <b>{fa(inv['total'])} تومن</b>\n"
        + (f"💳 مبلغ واریزی تعیین‌شده: <b>{fa(inv['pay_amount'])} تومن</b>\n" if bank and inv.get("pay_amount") else "")
        + (f"👑 عضو باشگاه VIP ({fa(inv['discount_percent'])}% تخفیف)\n" if inv.get("discount_percent") else "")
        + f"{LINE}\n"
        f"👤 {escape(inv['full_name'] or '—')}\n"
        f"📞 {escape(inv['phone'] or '—')}\n"
        + (f"☎️ ثابت: {escape(inv.get('landline') or '—')}\n" if is_bulk(inv["model"]) else "")
        + f"📍 {escape(inv['address'] or '—')}\n"
        f"📮 کدپستی: {escape(inv['postal'] or '—')}\n"
        f"🆘 اضطراری: {escape(inv['emergency'] or '—')}\n"
        f"🆔 آیدی تلگرام: <code>{inv['user_id']}</code>"
    )


async def show(call, text, kb):
    """پیام فعلی رو ویرایش می‌کنه؛ اگه عکس بود حذفش می‌کنه و پیام تازه می‌فرسته."""
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" in str(e):
            return
        try:
            await call.message.delete()
        except Exception:
            pass
        await call.message.answer(text, reply_markup=kb)


async def send(target, text, kb):
    if isinstance(target, CallbackQuery):
        await show(target, text, kb)
    else:
        await target.answer(text, reply_markup=kb)


# ---------------------------------------------------------------- دکمه‌ها
class Order(StatesGroup):
    waiting_custom_qty = State()
    waiting_track = State()


class Club(StatesGroup):
    contact = State()


class Checkout(StatesGroup):
    name = State()
    phone = State()
    landline = State()
    address = State()
    postal = State()
    emergency = State()
    receipt = State()


def menu_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")]]
    )


def nav_row(back_to, main_cb="main"):
    return [
        InlineKeyboardButton(text="🔙 بازگشت به مرحله قبل", callback_data=back_to),
        InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data=main_cb),
    ]


def main_menu(uid=None):
    open_rows = []
    if uid:
        try:
            has_open = latest_open_invoice(uid) is not None
        except Exception:
            has_open = False
        if has_open:
            open_rows = [
                [InlineKeyboardButton(text="🚨 فاکتور نیمه‌تمام دارین", callback_data="openinv:0")]
            ]
    admin_rows = []
    if uid and ADMIN_ID and uid == ADMIN_ID:
        admin_rows = [
            [InlineKeyboardButton(text="📦 افزودن موجودی (ادمین)", callback_data="stk:menu")],
            [InlineKeyboardButton(text="✏️ اصلاح کد پیگیری (ادمین)", callback_data="fixtrack:start")],
        ]
    return InlineKeyboardMarkup(
        inline_keyboard=open_rows
        + [
            [
                InlineKeyboardButton(text="🛍 خرید تکی", callback_data="buy_single"),
                InlineKeyboardButton(text="📦 خرید عمده", callback_data="buy_bulk"),
            ],
            [InlineKeyboardButton(text="🏠 پرداخت درب منزل", callback_data="cod_home")],
            [InlineKeyboardButton(text="💰 کیف پول", callback_data="wallet")],
            [InlineKeyboardButton(text=CLUB_BTN, callback_data="vip_club")],
            [InlineKeyboardButton(text="🎉 جشنواره‌ها و کمپین‌های فروش", callback_data="campaigns")],
            [
                InlineKeyboardButton(text="🧾 آخرین فاکتور موفق", callback_data="lastinv"),
                InlineKeyboardButton(text="📋 فاکتورهای من", callback_data="myinv:0"),
            ],
            [InlineKeyboardButton(text="🔍 پیگیری سفارش", callback_data="track")],
            [InlineKeyboardButton(text="🎁 دریافت نمونه کار رایگان", callback_data="free_sample")],
            [InlineKeyboardButton(text="🤝 همکاری در فروش", callback_data="partnership")],
            [
                InlineKeyboardButton(text="❓ سوالات متداول", callback_data="faq"),
                InlineKeyboardButton(text="📞 پشتیبانی", url=SUPPORT_URL),
            ],
        ]
        + admin_rows
    )


def models_menu(bulk=False):
    rows = [
        [InlineKeyboardButton(text=f"{name} | {fa_p(price)} هزار تومن", callback_data=f"model:{key}")]
        for key, (name, price) in MODELS.items()
        if is_bulk(key) == bulk
    ]
    rows.append(nav_row("main"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def qty_menu(key):
    bulk = is_bulk(key)
    quick = (6, 9, 12) if bulk else (1, 2, 3)
    rows = [
        [InlineKeyboardButton(text=f"{n} عدد", callback_data=f"qty:{key}:{n}")]
        for n in quick
    ]
    rows.append([InlineKeyboardButton(text="✏️ انتخاب تعداد دلخواه", callback_data=f"qty_custom:{key}")])
    rows.append(nav_row("buy_bulk" if bulk else "buy_single"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


FREE_SHIP_MIN_TOTAL_TXT = "۲٫۷ میلیون"
TIERS_TEXT = (
    "🎁 <b>هرچی سبدت پرتر، سودت بیشتر!</b>\n"
    f"{LINE}\n"
    f"🚚 سفارش بالای {FREE_SHIP_MIN_TOTAL_TXT} تومن ← <b>ارسال رایگان!</b>\n"
    f"💰 ۳ عدد و بیشتر ← <b>{fa(CASHBACK_PERCENT)}٪ مبلغ خرید برمی‌گرده توی کیف پولت!</b>\n"
    f"👑 اعضای کلاب ویهانی: <b>{fa(CLUB_CASHBACK_PERCENT)}٪</b> برمی‌گرده!\n"
    f"{LINE}\n"
)


def _units_for_free(price_k):
    return -(-FREE_SHIP_MIN_TOTAL // (price_k * 1000))


def tier_hint(inv):
    """راهنمای ساده زیر فاکتور: چقدر مونده تا ارسال رایگان / مبلغ کش‌بک (فقط اطلاع‌رسانی)."""
    if is_bulk(inv["model"]) or inv.get("status") not in ("pending", "awaiting_receipt"):
        return ""
    q, total = inv_total_qty(inv), int(inv["total"])
    out = ""
    if total < FREE_SHIP_MIN_TOTAL:
        left = FREE_SHIP_MIN_TOTAL - total
        singles = [(k, v) for k, v in MODELS.items() if not is_bulk(k)]
        fit = [(p, n) for k, (n, p) in singles if p * 1000 >= left]
        if fit:
            p, n = min(fit)
            out += f"💡 با اضافه کردن یه {n} دیگه، ارسال رایگان می‌شه! 🚚\n"
        else:
            out += f"💡 با {fa(left)} تومن خرید بیشتر، ارسال رایگان می‌شه! 🚚\n"
    if q < CASHBACK_MIN_QTY:
        out += f"💰 از ۳ عدد، {fa(CASHBACK_PERCENT)}٪ (اعضای کلاب {fa(CLUB_CASHBACK_PERCENT)}٪) به کیف پولت برمی‌گرده.\n"
    else:
        pct = CLUB_CASHBACK_PERCENT if inv.get("club_member") else CASHBACK_PERCENT
        out += f"🎁 بعد از تأیید پرداخت، <b>{fa(total * pct // 100)} تومن</b> ({fa(pct)}٪) به کیف پولت برمی‌گرده!\n"
    return out


def qty_text(key, avail=None):
    name, price = MODELS[key]
    return (
        f"{'📦' if is_bulk(key) else '🛍'} <b>{name}</b>\n"
        f"{LINE}\n"
        f"💎 قیمت واحد: {fa(price)} هزار تومن\n"
        f"{LINE}\n"
        + (f"⚠️ حداقل سفارش عمده: {fa(BULK_MIN_QTY)} عدد\n{LINE}\n" if is_bulk(key) else TIERS_TEXT
           + f"✨ برای ارسال رایگان با همین مدل: {fa(_units_for_free(price))} عدد (یا ترکیب با مدل‌های دیگه)\n{LINE}\n")
        + (f"📦 موجودی انبار: <b>{fa(avail)} عدد</b>\n{LINE}\n" if avail is not None else "")
        + "🔢 چند عدد نیاز داری؟\n"
        "تعداد سفارش رو از گزینه‌های زیر انتخاب کن:"
    )


def invoice_kb(no, inv=None):
    rows = [[InlineKeyboardButton(text="✅ ادامه خرید", callback_data=f"ask:name:{no}")]]
    if inv is None or not is_bulk(inv["model"]):
        rows.append([InlineKeyboardButton(text="🛒 افزودن مدل دیگه به سبد", callback_data=f"addm:{no}")])
    rows.append(nav_row(f"invback:{no}", f"invmain:{no}"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def inv_view(no, fresh=True):
    inv = await run_db(get_invoice, no)
    return invoice_text(inv, fresh=fresh), invoice_kb(no, inv)


def cart_kb(no, inv):
    rows = []
    for k, (name, price) in MODELS.items():
        if not is_bulk(k):
            rows.append([InlineKeyboardButton(text=f"➕ {name} | {fa(price)} هزار تومن", callback_data=f"addi:{no}:{k}")])
    if inv.get("items"):
        rows.append([InlineKeyboardButton(text="🗑 خالی کردن اقلام اضافه", callback_data=f"addclr:{no}")])
    rows.append([InlineKeyboardButton(text="✅ ادامه خرید", callback_data=f"ask:name:{no}")])
    rows.append([InlineKeyboardButton(text="↩️ برگشت به فاکتور", callback_data=f"invshow:{no}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


CART_HEAD = "🛒 <b>سبد خرید</b>\nهر بار روی یه مدل بزنی، یکی به سبدت اضافه می‌شه.\n\n"


MAIN_TEXT = "سلام، به ربات ما خوش اومدی 👋\nلطفاً یکی از گزینه‌های زیر رو انتخاب کن:"
COLOR_NOTE = "🎨 <b>نکته:</b> تمام مدل‌ها در حال حاضر فقط به‌صورت <b>تک‌رنگ سفید</b> قابل سفارش هستن."
MODELS_TEXT = f"🛍 <b>خرید تکی</b>\n{COLOR_NOTE}\n\nلطفاً مدل مورد نظرت رو انتخاب کن:"
BULK_MODELS_TEXT = f"📦 <b>خرید عمده</b>\n{COLOR_NOTE}\n\nلطفاً مدل مورد نظرت رو انتخاب کن:"
INVALID_TEXT = "این فاکتور دیگه معتبر نیست. لطفاً از منوی اصلی دوباره شروع کن."


# ---------------------------------------------------------------- بررسی آنی عضویت باشگاه
_last_club_err = 0.0


async def club_status(bot, user_id):
    """'none' = عضو نیست | 'active' = عضو کانال | 'left' = ثبت‌نام کرده ولی از کانال خارج شده | 'error' = بررسی ممکن نشد"""
    global _last_club_err
    registered = (await run_db(get_member, user_id)) is not None
    try:
        if not CLUB_CHAT_ID:
            raise RuntimeError("CLUB_CHAT_ID is not set")
        m = await bot.get_chat_member(CLUB_CHAT_ID, user_id)
        if m.status in ("creator", "administrator", "member"):
            return "active"
        if m.status == "restricted" and getattr(m, "is_member", False):
            return "active"
        return "left" if registered else "none"
    except TelegramBadRequest as e:
        if "user not found" in str(e).lower() or "participant_id_invalid" in str(e).lower():
            return "left" if registered else "none"
        err = e
    except Exception as e:
        err = e
    # خطا: حداکثر ساعتی یک بار به ادمین خبر بده
    now = asyncio.get_event_loop().time()
    if ADMIN_ID and now - _last_club_err > 3600:
        _last_club_err = now
        try:
            with keeping():
                await bot.send_message(
                    ADMIN_ID,
                    f"⚠️ بررسی عضویت کانال باشگاه ناموفق بود:\n<code>{escape(str(err))}</code>\n"
                    "مطمئن شو ربات ادمین کانال هست و CLUB_CHAT_ID درسته.",
                )
        except Exception:
            pass
    return "error"


async def club_discount(bot, user_id, key=None):
    """(درصد تخفیف، وضعیت) رو برمی‌گردونه؛ تخفیف فقط برای عضو فعال کانال. خرید عمده تخفیف نداره."""
    if key is not None and is_bulk(key):
        return 0, "none"
    status = await club_status(bot, user_id)
    return (CLUB_DISCOUNT if status == "active" else 0), status


async def club_left_notice(message, status):
    if status == "left":
        await message.answer(CLUB_LEFT_TEXT, reply_markup=club_kb())


# ---------------------------------------------------------------- منو و خرید
@dp.message(CommandStart())
async def start(message: Message, state: FSMContext, command: CommandObject = None):
    await state.clear()
    try:
        (await run_db(touch_user, message.from_user.id))
    except Exception:
        log.exception("touch_user failed")
    await sweep(message.bot, message.chat.id, message.message_id)
    arg = ((command.args if command else "") or "").strip()
    if re.fullmatch(r"inv_\d{6}", arg):  # از QR روی فاکتور
        inv = await run_db(get_invoice, int(arg[4:]))
        if inv is not None and inv["user_id"] == message.from_user.id and inv["status"] in ("paid", "reviewing"):
            await message.answer(track_invoice_text(inv), reply_markup=track_invoice_kb(inv, False))
            return
        await message.answer("❌ این فاکتور مربوط به حساب تلگرام شما نیست.\nبرای پیگیری سفارش خودت از منوی «پیگیری سفارش» استفاده کن.")
    await message.answer(MAIN_TEXT, reply_markup=(await run_db(main_menu, message.from_user.id)))


# ---------------------------------------------------------------- دستورهای اسلشی (منوی همبرگری)
# مشتری: فقط /start. ادمین (پیوی) و گروه پرسنل: دستورهای گزارش.
# درآمد (پولی) فقط برای ادمین و فقط توی پیوی؛ هیچ‌وقت توی گروه نمایش داده نمی‌شه.
USER_COMMANDS = [
    BotCommand(command="start", description="🏠 منوی اصلی"),
]
STAFF_COMMANDS = [
    BotCommand(command="stock", description="📦 موجودی فعلی"),
    BotCommand(command="sales_1", description="📈 گزارش فروش امروز"),
    BotCommand(command="sales_7", description="📈 گزارش فروش 7 روز گذشته"),
    BotCommand(command="sales_30", description="📈 گزارش فروش 30 روز گذشته"),
    BotCommand(command="unpaid", description="🛒 فاکتورهای نیمه‌تمام امروز"),
    BotCommand(command="unpaid_7", description="🛒 فاکتورهای نیمه‌تمام 7 روز گذشته"),
    BotCommand(command="staff_1", description="👥 کارکرد پرسنل امروز"),
    BotCommand(command="staff_7", description="👥 کارکرد پرسنل 7 روز گذشته"),
    BotCommand(command="staff_30", description="👥 کارکرد پرسنل 30 روز گذشته"),
]
INCOME_COMMANDS = [
    BotCommand(command="income_1", description="💰 درآمد روز گذشته"),
    BotCommand(command="income_7", description="💰 درآمد 7 روز گذشته"),
    BotCommand(command="income_14", description="💰 درآمد 14 روز گذشته"),
    BotCommand(command="income_30", description="💰 درآمد 30 روز گذشته"),
]
STAFF_CMDS = {c.command for c in STAFF_COMMANDS}


async def _cmd_reset(message, state):
    """مثل /start: وضعیت قبلی پاک می‌شه و پیام‌های قدیمی چت تمیز می‌شن."""
    await state.clear()
    try:
        (await run_db(touch_user, message.from_user.id))
    except Exception:
        log.exception("touch_user failed")
    await sweep(message.bot, message.chat.id, message.message_id)


# ---------------------------------------------------------------- گزارش‌ها (ادمین + گروه پرسنل)
def _is_admin_msg(message):
    return bool(ADMIN_ID) and message.from_user is not None and message.from_user.id == ADMIN_ID


def _staff_allowed(message):
    """ادمین (هرجا) یا هر عضو گروه پرسنل (فقط توی همون گروه)."""
    if _is_admin_msg(message):
        return True
    return message.chat.id in (staff_chats() | ({READY_CHAT_ID} if READY_CHAT_ID else set()))


def _today_start():
    """شروع امروز (ساعت ۰۰ به وقت تهران) به UTC."""
    now_t = datetime.now(timezone.utc) + _TEHRAN
    return now_t.replace(hour=0, minute=0, second=0, microsecond=0) - _TEHRAN


def _days_start(days):
    """n روز گذشته = امروز + (n-1) روز قبلش، از ساعت ۰۰ تهران."""
    return _today_start() - timedelta(days=days - 1)


def _period_title(days):
    return "امروز" if days == 1 else f"{fa(days)} روز گذشته"


def _short_jdate(dt):
    jy, jm, jd = to_jalali(dt.year, dt.month, dt.day)
    return f"{jm:02d}/{jd:02d}"


def _pct(cur, prev):
    if prev <= 0:
        return "🆕" if cur > 0 else "—"
    ch = round((cur - prev) * 100 / prev)
    return f"{'▲' if ch >= 0 else '▼'} {fa(abs(ch))}%"


def _bar(v, top):
    if top <= 0 or v <= 0:
        return "▁"
    return "▇" * max(1, round(10 * v / top))


def _model_name(base):
    return MODELS.get(base, (base,))[0]


@dp.message(Command("stock"))
async def stock_cmd(message: Message, state: FSMContext):
    if not _staff_allowed(message):
        return
    if message.chat.type == "private":
        await state.clear()
    await message.answer((await run_db(stock_report, )))


# ---- گزارش فروش (بدون مبلغ؛ مبلغ‌ها فقط توی /income_*)
def sales_report_text(days):
    now_utc = datetime.now(timezone.utc)
    since = _days_start(days)
    prev_since = since - timedelta(days=days)
    rows = q_all(
        "SELECT REPLACE(model, 'bulk_', '') AS base, (LEFT(model, 5) = 'bulk_') AS bulk, "
        "COUNT(*) AS orders, COALESCE(SUM(qty), 0) AS units FROM invoices "
        "WHERE status = 'paid' AND paid_at >= %s GROUP BY 1, 2",
        (since,),
    )
    prev = q_one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(qty), 0) AS units FROM invoices "
        "WHERE status = 'paid' AND paid_at >= %s AND paid_at < %s",
        (prev_since, now_utc - timedelta(days=days)),
    )
    waiting = q_one(
        "SELECT COUNT(*) AS n FROM invoices WHERE status = 'paid' AND prep_status IN ('new', 'preparing')"
    )
    title = _period_title(days)
    lines = [f"📈 <b>گزارش فروش — {title}</b>", f"📅 {jdate(since)} تا {jdate(now_utc)}", LINE]
    if not rows:
        lines.append("برای این بازه هنوز فروشی ثبت نشده.")
    else:
        orders = sum(int(r["orders"]) for r in rows)
        units = sum(int(r["units"]) for r in rows)
        singles = sum(int(r["orders"]) for r in rows if not r["bulk"])
        bulks = orders - singles
        lines += [
            f"🧾 سفارش پرداخت‌شده: <b>{fa(orders)}</b>  ({_pct(orders, int(prev['n']))})",
            f"📦 تعداد کل محصول: <b>{fa(units)}</b> عدد  ({_pct(units, int(prev['units']))})",
            f"🛍 تکی: {fa(singles)} سفارش  |  📦 عمده: {fa(bulks)} سفارش",
            f"🧮 میانگین هر سفارش: {fa(round(units / orders, 1))} عدد",
            LINE,
        ]
        by_model = {}
        for r in rows:
            m = by_model.setdefault(r["base"], {"s_o": 0, "s_u": 0, "b_o": 0, "b_u": 0})
            k = "b" if r["bulk"] else "s"
            m[k + "_o"] += int(r["orders"])
            m[k + "_u"] += int(r["units"])
        ranked = sorted(by_model.items(), key=lambda kv: -(kv[1]["s_u"] + kv[1]["b_u"]))
        for base, m in ranked:
            lines.append(f"<b>{_model_name(base)}</b> — {fa(m['s_u'] + m['b_u'])} عدد")
            if m["s_o"]:
                lines.append(f"   🛍 تکی: {fa(m['s_o'])} سفارش ({fa(m['s_u'])} عدد)")
            if m["b_o"]:
                lines.append(f"   📦 عمده: {fa(m['b_o'])} سفارش ({fa(m['b_u'])} عدد)")
        top_base, top_m = ranked[0]
        lines += [LINE, f"🏆 پرفروش‌ترین: {_model_name(top_base)} ({fa(top_m['s_u'] + top_m['b_u'])} عدد)"]
    lines.append(f"⏳ سفارش‌های آماده‌نشده الان: <b>{fa(int((waiting or {}).get('n') or 0))}</b>")
    if days > 1:
        lines.append("ℹ️ درصدها نسبت به همین‌قدر روزِ قبلشه.")
    else:
        lines.append("ℹ️ درصد نسبت به دیروز تا همین ساعته.")
    return "\n".join(lines)


# ---- گزارش کارکرد پرسنل (هر نفر یک پیام جدا)
def _kind_label(bulk, qty, n):
    if bulk:
        return f"📦 {fa(n)} سفارش {fa(qty)} عددی عمده"
    if qty == 1:
        return f"🛍 {fa(n)} سفارش تک‌عددی"
    return f"🛍 {fa(n)} سفارش {fa(qty)} عددی"


def staff_messages(days):
    now_utc = datetime.now(timezone.utc)
    since = _days_start(days)
    per = q_all(
        "SELECT prep_by, MAX(prep_by_name) AS name, COUNT(*) AS orders, COALESCE(SUM(qty), 0) AS units, "
        "AVG(EXTRACT(EPOCH FROM (prep_done_at - prep_started_at))) FILTER (WHERE prep_started_at IS NOT NULL) AS avg_sec, "
        "MIN(EXTRACT(EPOCH FROM (prep_done_at - prep_started_at))) FILTER (WHERE prep_started_at IS NOT NULL) AS min_sec "
        "FROM invoices WHERE prep_status = 'done' AND prep_done_at >= %s AND prep_by IS NOT NULL "
        "GROUP BY prep_by ORDER BY orders DESC, units DESC",
        (since,),
    )
    kinds = q_all(
        "SELECT prep_by, (LEFT(model, 5) = 'bulk_') AS bulk, qty, COUNT(*) AS n FROM invoices "
        "WHERE prep_status = 'done' AND prep_done_at >= %s AND prep_by IS NOT NULL "
        "GROUP BY prep_by, 2, qty ORDER BY 2, qty",
        (since,),
    )
    left = q_one("SELECT COUNT(*) AS n FROM invoices WHERE status = 'paid' AND prep_status IN ('new', 'preparing')")
    head = f"👥 <b>گزارش کارکرد پرسنل — {_period_title(days)}</b>\n📅 {jdate(since)} تا {jdate(now_utc)}"
    if not per:
        return [head + f"\n{LINE}\nبرای این بازه هنوز سفارشی آماده ارسال ثبت نشده.\n⏳ آماده‌نشده الان: {fa(int((left or {}).get('n') or 0))}"]
    total_orders = sum(int(r["orders"]) for r in per)
    total_units = sum(int(r["units"]) for r in per)
    msgs = [head]
    medals = ["🥇", "🥈", "🥉"]
    for i, r in enumerate(per):
        icon = medals[i] if i < 3 else "👤"
        lines = [f"{icon} <b>{escape(r['name'] or '—')}</b>", LINE]
        for k in kinds:
            if k["prep_by"] == r["prep_by"]:
                lines.append(_kind_label(bool(k["bulk"]), int(k["qty"]), int(k["n"])))
        orders, units = int(r["orders"]), int(r["units"])
        lines += [LINE, f"✅ جمع: <b>{fa(orders)}</b> سفارش — <b>{fa(units)}</b> عدد"]
        if total_orders:
            lines.append(f"📊 سهم از کل تیم: {fa(round(orders * 100 / total_orders))}%")
        if r.get("avg_sec") is not None:
            lines.append(f"⏱ میانگین زمان هر سفارش: {_fa_minutes(float(r['avg_sec']))}")
        if r.get("min_sec") is not None:
            lines.append(f"⚡ سریع‌ترین سفارش: {_fa_minutes(float(r['min_sec']))}")
        msgs.append("\n".join(lines))
    summary = [
        "🏁 <b>جمع‌بندی تیم</b>",
        LINE,
        f"✅ کل سفارش‌های آماده‌شده: <b>{fa(total_orders)}</b> ({fa(total_units)} عدد)",
        f"👥 تعداد پرسنل فعال: {fa(len(per))} نفر",
        f"🌟 نفر اول: {escape(per[0]['name'] or '—')} ({fa(int(per[0]['orders']))} سفارش)",
        f"⏳ آماده‌نشده الان: <b>{fa(int((left or {}).get('n') or 0))}</b>",
    ]
    if days > 1:
        summary.append(f"📆 میانگین روزانهٔ تیم: {fa(round(total_orders / days, 1))} سفارش")
    msgs.append("\n".join(summary))
    return msgs


# ---- فاکتورهای نیمه‌تمام امروز + یادآوری به مشتری
REMIND_GAP_HOURS = 12
REMIND_TEXT = (
    "👋 سلام {name}!\n\n"
    "فاکتور <code>{no}</code> ({model} × {qty} عدد) هنوز نهایی نشده 🛒\n"
    "موجودی محدوده؛ برای اینکه سفارشت از دست نره، روی دکمهٔ زیر بزن و خریدت رو تکمیل کن 👇"
)


def unpaid_today(days=1):
    return q_all(
        "SELECT invoice_no, user_id, model, qty, total, status, full_name, phone, created_at, reminded_at "
        "FROM invoices WHERE " + OPEN_SQL + " AND created_at >= %s ORDER BY created_at DESC",
        (_days_start(days),),
    )


def unpaid_text(rows, money=False, days=1):
    now_utc = datetime.now(timezone.utc)
    if days == 1:
        lines = [f"🛒 <b>فاکتورهای نیمه‌تمام امروز</b> — {jdate(now_utc)}", LINE]
    else:
        lines = [
            f"🛒 <b>فاکتورهای نیمه‌تمام {_period_title(days)}</b>",
            f"📅 {jdate(_days_start(days))} تا {jdate(now_utc)}",
            LINE,
        ]
    if not rows:
        lines.append("فاکتور نیمه‌تمامی نداریم 🎉")
        return "\n".join(lines)
    shown = 0
    for r in rows:
        if sum(len(x) + 1 for x in lines) > 3300:  # محدودیت ۴۰۹۶ کاراکتری تلگرام
            break
        shown += 1
        name = escape(r["full_name"] or "مشتری")
        who = f'<a href="tg://user?id={r["user_id"]}">{name}</a>'
        sent = " 📨" if r.get("reminded_at") else ""
        step = "منتظر فیش" if r["status"] == "awaiting_receipt" else "صفحهٔ پرداخت"
        cash = f"💵 {fa(int(r['total']))} تومن | " if money else ""
        hhmm = jtime(r["created_at"])[:5]
        when = f"ساعت {hhmm}" if days == 1 else f"{jdate(r['created_at'])[5:]} ساعت {hhmm}"
        lines.append(
            f"• {who} — {_model_name(r['model'])} × {fa(int(r['qty']))}\n"
            f"   {cash}{step} | {when}{sent}"
        )
    if shown < len(rows):
        lines.append(f"… و {fa(len(rows) - shown)} مورد دیگه")
    total = sum(int(r["total"]) for r in rows)
    cash = f"  |  💵 ارزش کل: <b>{fa(total)}</b> تومن" if money else ""
    lines += [LINE, f"🧾 تعداد: <b>{fa(len(rows))}</b>{cash}", "📨 = قبلاً یادآوری شده"]
    return "\n".join(lines)


def unpaid_kb(rows, days=1):
    btns = [
        [InlineKeyboardButton(text=f"✉️ یادآوری به همه ({fa(len(rows))})", callback_data=f"remind:all:{days}")]
    ]
    pair = []
    for r in rows[:20]:
        label = (r["full_name"] or f"فاکتور {r['invoice_no']}")[:18]
        pair.append(InlineKeyboardButton(text=f"✉️ {label}", callback_data=f"remind:{r['invoice_no']}"))
        if len(pair) == 2:
            btns.append(pair)
            pair = []
    if pair:
        btns.append(pair)
    return InlineKeyboardMarkup(inline_keyboard=btns)


async def _send_reminder(bot, r):
    text = REMIND_TEXT.format(
        name=escape(r["full_name"] or ""), no=r["invoice_no"], model=_model_name(r["model"]), qty=fa(int(r["qty"]))
    ).replace("سلام !", "سلام!")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🧾 تکمیل خرید", callback_data="openinv:0")]]
    )
    try:
        await bot.send_message(r["user_id"], text, reply_markup=kb)
    except Exception:
        return False
    (await run_db(q_exec, "UPDATE invoices SET reminded_at = now() WHERE invoice_no = %s", (r["invoice_no"],)))
    return True


@dp.callback_query(F.data.startswith("remind:"))
async def remind_cb(call: CallbackQuery):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        await call.answer("⛔️ فقط مدیر می‌تونه پیام بفرسته.", show_alert=True)
        return
    parts = call.data.split(":")
    arg = parts[1]
    days = 7 if arg == "all" and len(parts) > 2 and parts[2] == "7" else 1
    # دکمهٔ تکی از هر دو لیست می‌تونه اومده باشه، پس از لیست ۷ روزه پیداش می‌کنیم
    rows = (await run_db(unpaid_today, days if arg == "all" else 7))
    if arg == "all":
        cutoff = datetime.now(timezone.utc) - timedelta(hours=REMIND_GAP_HOURS)
        todo = [r for r in rows if not r.get("reminded_at") or r["reminded_at"] < cutoff]
        skipped = len(rows) - len(todo)
    else:
        todo = [r for r in rows if str(r["invoice_no"]) == arg]
        skipped = 0
        if not todo:
            await call.answer("این فاکتور دیگه نیمه‌تمام نیست (احتمالاً پرداخت یا لغو شده).", show_alert=True)
            return
    await call.answer("⏳ در حال ارسال...")
    ok = bad = 0
    for r in todo:
        if await _send_reminder(call.bot, r):
            ok += 1
        else:
            bad += 1
        await asyncio.sleep(0.05)
    note = f"📨 یادآوری برای {fa(ok)} مشتری ارسال شد."
    if bad:
        note += f"\n⚠️ {fa(bad)} نفر پیام رو دریافت نکردن (ربات رو بلاک کردن)."
    if skipped:
        note += f"\n⏭ {fa(skipped)} نفر در {fa(REMIND_GAP_HOURS)} ساعت اخیر یادآوری گرفته بودن و رد شدن."
    await call.message.answer(note)


# ---- درآمد (فقط ادمین، فقط پیوی)
def _income_sum(a, b):
    return q_one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(qty), 0) AS units, COALESCE(SUM(total), 0) AS rev, "
        "COALESCE(SUM(unit_price * qty), 0) AS gross, "
        "COUNT(*) FILTER (WHERE m = 'wallet') AS wallet_n, "
        "COALESCE(SUM(total) FILTER (WHERE m = 'wallet'), 0) AS wallet_rev "
        "FROM (SELECT total, qty, unit_price, COALESCE(pay_method, CASE WHEN pay_amount IS NOT NULL "
        "THEN 'card' ELSE 'wallet' END) AS m FROM invoices "
        "WHERE status = 'paid' AND paid_at >= %s AND paid_at < %s) t",
        (a, b),
    )


def income_text(days):
    now_utc = datetime.now(timezone.utc)
    today0 = _today_start()
    if days == 1:  # «روز گذشته» = دیروز (کامل)
        a, b = today0 - timedelta(days=1), today0
        pa, pb = a - timedelta(days=1), a
        title = "دیروز"
        cmp_label = "نسبت به روز قبلش"
    else:
        a, b = _days_start(days), now_utc
        pa, pb = a - timedelta(days=days), now_utc - timedelta(days=days)
        title = f"{fa(days)} روز گذشته"
        cmp_label = f"نسبت به {fa(days)} روز قبلش"
    cur, prev = _income_sum(a, b), _income_sum(pa, pb)
    n, units, rev, gross = int(cur["n"]), int(cur["units"]), int(cur["rev"]), int(cur["gross"])
    lines = [f"💰 <b>درآمد {title}</b>", f"📅 {jdate(a)}" + ("" if days == 1 else f" تا {jdate(now_utc)}"), LINE]
    if n == 0:
        lines.append("در این بازه هنوز فروش پرداخت‌شده‌ای ثبت نشده.")
    else:
        wallet_n, wallet_rev = int(cur["wallet_n"]), int(cur["wallet_rev"])
        lines += [
            f"💵 درآمد کل: <b>{fa(rev)}</b> تومن  ({_pct(rev, int(prev['rev']))})",
            f"🧾 تعداد سفارش: <b>{fa(n)}</b>  ({_pct(n, int(prev['n']))})",
            f"📦 تعداد محصول: <b>{fa(units)}</b> عدد",
            f"🧮 میانگین هر سفارش: {fa(rev // n)} تومن",
            LINE,
            f"💳 کارت‌به‌کارت: {fa(n - wallet_n)} سفارش — {fa(rev - wallet_rev)} تومن",
            f"💰 از کیف پول: {fa(wallet_n)} سفارش — {fa(wallet_rev)} تومن",
        ]
        if gross > rev:
            lines.append(f"🎁 تخفیف باشگاه داده‌شده: {fa(gross - rev)} تومن")
        per_day = {
            r["d"]: (int(r["n"]), int(r["rev"]))
            for r in q_all(
                "SELECT (paid_at AT TIME ZONE 'Asia/Tehran')::date AS d, COUNT(*) AS n, COALESCE(SUM(total), 0) AS rev "
                "FROM invoices WHERE status = 'paid' AND paid_at >= %s AND paid_at < %s GROUP BY 1 ORDER BY 1",
                (a, b),
            )
        }
        if days > 1:
            first = (a + _TEHRAN).date()
            span = [first + timedelta(days=i) for i in range(days)]
            top = max((v[1] for v in per_day.values()), default=0)
            if days <= 14:
                lines += [LINE, "📆 <b>روزانه:</b>"]
                for d in span:
                    v = per_day.get(d, (0, 0))
                    lines.append(f"{_short_jdate(d)}  {_bar(v[1], top)}  {fa(v[1])}")
            best = max(per_day.items(), key=lambda kv: kv[1][1])
            lines += [
                LINE,
                f"🏆 بهترین روز: {_short_jdate(best[0])} با {fa(best[1][1])} تومن ({fa(best[1][0])} سفارش)",
                f"📊 میانگین روزانه: {fa(rev // days)} تومن",
            ]
        models = q_all(
            "SELECT REPLACE(model, 'bulk_', '') AS base, COALESCE(SUM(total), 0) AS rev, COALESCE(SUM(qty), 0) AS units "
            "FROM invoices WHERE status = 'paid' AND paid_at >= %s AND paid_at < %s GROUP BY 1 ORDER BY 2 DESC",
            (a, b),
        )
        lines += [LINE, "🛍 <b>به تفکیک مدل:</b>"]
        for r in models:
            share = round(int(r["rev"]) * 100 / rev) if rev else 0
            lines.append(f"• {_model_name(r['base'])}: {fa(int(r['rev']))} تومن ({fa(int(r['units']))} عدد، {fa(share)}%)")
    if days == 1:
        t = _income_sum(today0, now_utc)
        lines += [LINE, f"☀️ امروز تا همین الان: <b>{fa(int(t['rev']))}</b> تومن ({fa(int(t['n']))} سفارش)"]
    lines += [LINE, f"ℹ️ {cmp_label}" + (" تا همین ساعت." if days != 1 else "."),
              "ℹ️ سفارش‌های کیف پول از اعتبارِ قبلاً شارژشده پرداخت شدن."]
    return "\n".join(lines)


# ---- هندلرها
@dp.message(Command("sales_1", "sales_7", "sales_30"))
async def cmd_sales(message: Message, command: CommandObject, state: FSMContext):
    if not _staff_allowed(message):
        return
    if message.chat.type == "private":
        await state.clear()
    await message.answer((await run_db(sales_report_text, int(command.command.split("_")[1]))))


@dp.message(Command("staff_1", "staff_7", "staff_30"))
async def cmd_staff(message: Message, command: CommandObject, state: FSMContext):
    if not _staff_allowed(message):
        return
    if message.chat.type == "private":
        await state.clear()
    for text in (await run_db(staff_messages, int(command.command.split("_")[1]))):
        await message.answer(text)
        await asyncio.sleep(0.3)


@dp.message(Command("unpaid", "unpaid_7"))
async def cmd_unpaid(message: Message, command: CommandObject, state: FSMContext):
    if not _staff_allowed(message):
        return
    if message.chat.type == "private":
        await state.clear()
    days = 7 if command.command == "unpaid_7" else 1
    rows = (await run_db(unpaid_today, days))
    # مبلغ‌ها و دکمهٔ یادآوری فقط توی چت خصوصی ادمین؛ توی گروه پرسنل فقط لیست ساده
    admin_dm = _is_admin_msg(message) and message.chat.type == "private"
    kb = unpaid_kb(rows, days) if rows and admin_dm else None
    await message.answer(unpaid_text(rows, money=admin_dm, days=days), reply_markup=kb)


@dp.message(Command("income_1", "income_7", "income_14", "income_30"), F.chat.type == "private")
async def cmd_income(message: Message, command: CommandObject, state: FSMContext):
    if not _is_admin_msg(message):
        return
    await state.clear()
    await message.answer((await run_db(income_text, int(command.command.split("_")[1]))))


async def setup_commands(bot):
    """منوی دستورها (دکمهٔ همبرگری) رو توی تلگرام ثبت می‌کنه:
    مشتری ← فقط /start | ادمین (پیوی) ← همه | گروه پرسنل ← گزارش‌ها (بدون درآمد)."""
    try:
        await bot.set_my_commands(USER_COMMANDS, scope=BotCommandScopeDefault())
        if ADMIN_ID:
            await bot.set_my_commands(
                USER_COMMANDS[:1] + STAFF_COMMANDS + INCOME_COMMANDS,
                scope=BotCommandScopeChat(chat_id=ADMIN_ID),
            )
        for _chat in staff_chats():
            await bot.set_my_commands(STAFF_COMMANDS, scope=BotCommandScopeChat(chat_id=_chat))
        if READY_CHAT_ID:
            await bot.set_my_commands(STAFF_COMMANDS, scope=BotCommandScopeChat(chat_id=READY_CHAT_ID))
    except Exception:
        log.exception("set_my_commands failed")


@dp.callback_query(F.data == "main")
async def go_main(call: CallbackQuery, state: FSMContext):
    await state.clear()
    if call.message.chat.id != ADMIN_ID:
        try:
            await run_db(q_exec, "DELETE FROM kept_msgs WHERE chat_id = %s", (call.message.chat.id,))
        except Exception:
            log.exception("kept_msgs cleanup failed")
    await sweep(call.bot, call.message.chat.id, call.message.message_id, call.message.message_id)
    await show(call, MAIN_TEXT, (await run_db(main_menu, call.from_user.id)))
    await call.answer()


@dp.callback_query(F.data == "buy_single")
async def buy_single(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await sweep(call.bot, call.message.chat.id, call.message.message_id, call.message.message_id)
    await show(call, MODELS_TEXT, models_menu())
    await call.answer()


@dp.callback_query(F.data == "buy_bulk")
async def buy_bulk(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await sweep(call.bot, call.message.chat.id, call.message.message_id, call.message.message_id)
    await show(call, BULK_MODELS_TEXT, models_menu(bulk=True))
    await call.answer()


async def early_block(bot, uid, key):
    """اگه مدل توی دورهٔ «فقط اعضا» باشه و مشتری عضو فعال کلاب نباشه، زمان پایان دوره رو برمی‌گردونه."""
    until = await run_db(early_until, key)
    if until is None:
        return None
    if (await club_status(bot, uid)) == "active":
        return None
    return until


def early_text(key, until):
    return (
        f"🔒 <b>{MODELS[key][0]}</b>\n{LINE}\n"
        f"این کمپین الان فقط برای اعضای <b>کلاب ویهانی</b> بازه.\n"
        f"برای همه از ساعت <b>{jtime(until)[:5]}</b> باز می‌شه.\n\n"
        "اگه می‌خوای ۴ ساعت زودتر از بقیه خرید کنی، عضو کلاب شو. 👑"
    )


def early_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=CLUB_BTN, callback_data="vip_club")],
            [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")],
        ]
    )


async def show_qty(call, key):
    """مرحلهٔ تعداد؛ اگه عکس مدل موجود بود، با عکس نشون می‌ده."""
    until = await early_block(call.bot, call.from_user.id, key)
    if until:
        await show(call, early_text(key, until), early_kb())
        return
    avail = (await run_db(stock_available, key, 0, call.from_user.id))
    if avail is not None and avail < (BULK_MIN_QTY if is_bulk(key) else 1):
        await show(call, soldout_text(key, avail), soldout_kb(key))
        return
    path = model_photo(key)
    if path:
        try:
            try:
                await call.message.delete()
            except Exception:
                pass
            msg = await call.message.answer_photo(
                _photo_input(path), caption=qty_text(key, avail), reply_markup=qty_menu(key)
            )
            _remember_photo(path, msg)
            return
        except Exception as e:
            log.exception("show_qty photo failed: %s: %s", type(e).__name__, e)
    await show(call, qty_text(key, avail), qty_menu(key))


@dp.callback_query(F.data.startswith("model:"))
async def choose_model(call: CallbackQuery, state: FSMContext):
    await state.clear()
    key = call.data.split(":", 1)[1]
    await show_qty(call, key)
    await call.answer()


@dp.callback_query(F.data.startswith("qty:"))
async def choose_qty(call: CallbackQuery):
    _, key, qty = call.data.split(":")
    if key not in MODELS or int(qty) < 1 or (is_bulk(key) and int(qty) < BULK_MIN_QTY):
        await call.answer()
        return
    qty = int(qty)
    until = await early_block(call.bot, call.from_user.id, key)
    if until:
        await show(call, early_text(key, until), early_kb())
        await call.answer()
        return
    avail = (await run_db(stock_available, key, 0, call.from_user.id))
    if avail is not None:
        if avail < (BULK_MIN_QTY if is_bulk(key) else 1):
            await show(call, soldout_text(key, avail), soldout_kb(key))
            await call.answer()
            return
        if qty > avail:  # فاکتور خودکار صادر نمی‌شه؛ اول از مشتری می‌پرسیم
            await show(call, stock_offer_text(key, qty, avail), stock_offer_kb(key, avail))
            await call.answer()
            return
    discount, status = await club_discount(call.bot, call.from_user.id, key)
    no, left = (await run_db(create_invoice, call.from_user.id, key, qty, discount))
    if no is not None:
        await run_db(mark_club, no, status)
    if no is None:  # همزمان یکی دیگه موجودی رو گرفت
        await stock_refusal(call, key, qty, left)
        await call.answer()
        return
    await show(call, *(await inv_view(no)))
    await club_left_notice(call.message, status)
    await call.answer()


@dp.callback_query(F.data.startswith("qtyfit:"))
async def accept_stock_offer(call: CallbackQuery):
    """مشتری پیشنهاد «فاکتور برای تعداد موجود» رو قبول کرد."""
    try:
        _, key, n = call.data.split(":")
        n = int(n)
    except ValueError:
        await call.answer()
        return
    if key not in MODELS or n < 1 or (is_bulk(key) and n < BULK_MIN_QTY):
        await call.answer()
        return
    until = await early_block(call.bot, call.from_user.id, key)
    if until:
        await show(call, early_text(key, until), early_kb())
        await call.answer()
        return
    avail = (await run_db(stock_available, key, 0, call.from_user.id))
    if avail is not None:
        if avail < (BULK_MIN_QTY if is_bulk(key) else 1):
            await show(call, soldout_text(key, avail), soldout_kb(key))
            await call.answer()
            return
        if n > avail:  # تو این فاصله موجودی کمتر شده؛ دوباره می‌پرسیم
            await show(call, stock_offer_text(key, n, avail), stock_offer_kb(key, avail))
            await call.answer()
            return
    discount, status = await club_discount(call.bot, call.from_user.id, key)
    no, left = (await run_db(create_invoice, call.from_user.id, key, n, discount))
    if no is not None:
        await run_db(mark_club, no, status)
    if no is None:
        await stock_refusal(call, key, n, left)
        await call.answer()
        return
    await show(call, *(await inv_view(no)))
    await club_left_notice(call.message, status)
    await call.answer()


@dp.callback_query(F.data.startswith("invfit:"))
async def accept_invoice_fit(call: CallbackQuery, state: FSMContext):
    """موجودی بعد از ساخت فاکتور کم شده بود و مشتری کم‌کردن تعداد فاکتور رو قبول کرد."""
    await state.clear()
    try:
        _, no, n = call.data.split(":")
        no, n = int(no), int(n)
    except ValueError:
        await call.answer()
        return
    inv = (await run_db(own_invoice, no, call.from_user.id))
    if inv is None or inv["status"] not in PAYABLE or not (1 <= n < inv["qty"]) or (
        is_bulk(inv["model"]) and n < BULK_MIN_QTY
    ):
        await show(call, INVALID_TEXT, (await run_db(main_menu, call.from_user.id)))
        await call.answer()
        return
    avail = (await run_db(stock_available, inv["model"], no))
    if avail is not None and avail < n:  # موجودی بازم کمتر شده؛ show_payment پیشنهاد تازه می‌ده
        await show_payment(call, no)
        await call.answer()
        return
    await run_db(fit_invoice_qty, no, n)
    await show_payment(call, no, f"✅ فاکتور برای {fa(n)} عدد به‌روز شد.\n\n")
    await call.answer()


@dp.callback_query(F.data.startswith("invback:"))
async def invoice_back(call: CallbackQuery):
    no = int(call.data.split(":", 1)[1])
    inv = (await run_db(cancel_if_pending, no, call.from_user.id))
    if inv is None:
        await call.answer("این فاکتور پیدا نشد.", show_alert=True)
        return
    key = inv["model"]
    await show_qty(call, key)
    await call.answer()


@dp.callback_query(F.data.startswith("invmain:"))
async def invoice_main(call: CallbackQuery, state: FSMContext):
    no = int(call.data.split(":", 1)[1])
    (await run_db(cancel_if_pending, no, call.from_user.id))
    await state.clear()
    await show(call, MAIN_TEXT, (await run_db(main_menu, call.from_user.id)))
    await call.answer()


@dp.callback_query(F.data.startswith("invshow:"))
async def invoice_show(call: CallbackQuery, state: FSMContext):
    await state.clear()
    no = call.data.split(":", 1)[1]
    inv = (await run_db(own_invoice, no, call.from_user.id))
    if inv is None:
        await show(call, INVALID_TEXT, (await run_db(main_menu, call.from_user.id)))
    else:
        await show(call, invoice_text(inv, fresh=True), invoice_kb(inv["invoice_no"], inv))
    await call.answer()


async def _cart_page(call, no, uid, note=""):
    inv = await run_db(own_invoice, no, uid, ("pending",))
    if inv is None or is_bulk(inv["model"]):
        await show(call, INVALID_TEXT, (await run_db(main_menu, uid)))
        return
    await show(call, CART_HEAD + invoice_text(inv, fresh=False), cart_kb(no, inv))


@dp.callback_query(F.data.startswith("addm:"))
async def cart_open(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        no = int(call.data.split(":")[1])
    except (ValueError, IndexError):
        await call.answer()
        return
    await _cart_page(call, no, call.from_user.id)
    await call.answer()


@dp.callback_query(F.data.startswith("addi:"))
async def cart_add(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        _, no, key = call.data.split(":")
        no = int(no)
    except ValueError:
        await call.answer()
        return
    if key not in MODELS or is_bulk(key):
        await call.answer()
        return
    until = await early_block(call.bot, call.from_user.id, key)
    if until:
        await call.answer(f"این مدل تا ساعت {jtime(until)[:5]} فقط برای اعضای کلاب بازه. 👑", show_alert=True)
        return
    res, left = await run_db(add_cart_item, no, call.from_user.id, key)
    if res == "gone":
        await show(call, INVALID_TEXT, (await run_db(main_menu, call.from_user.id)))
        await call.answer()
        return
    if res == "short":
        await call.answer(f"موجودی این مدل بیشتر از این نیست (فقط {left} عدد).", show_alert=True)
        return
    await _cart_page(call, no, call.from_user.id)
    await call.answer("✅ به سبد اضافه شد")


@dp.callback_query(F.data.startswith("addclr:"))
async def cart_clear(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        no = int(call.data.split(":")[1])
    except (ValueError, IndexError):
        await call.answer()
        return
    await run_db(clear_cart_items, no, call.from_user.id)
    await _cart_page(call, no, call.from_user.id)
    await call.answer("🗑 اقلام اضافه حذف شد")


@dp.callback_query(F.data.startswith("qty_custom:"))
async def custom_qty(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":", 1)[1]
    await state.set_state(Order.waiting_custom_qty)
    await state.update_data(model=key)
    kb = InlineKeyboardMarkup(inline_keyboard=[nav_row(f"model:{key}")])
    await show(
        call,
        "✏️ <b>تعداد دلخواه</b>\n"
        f"{LINE}\n"
        "تعداد سفارشت رو به صورت عدد برام بفرست.\n"
        + (f"⚠️ حداقل {fa(BULK_MIN_QTY)} عدد\n📝 مثال: 20" if is_bulk(key) else "📝 مثال: 5"),
        kb,
    )
    await call.answer()


@dp.message(Order.waiting_custom_qty, ~F.text)
async def receive_custom_qty_wrong(message: Message):
    await err(message, "❌ لطفاً تعداد رو فقط به‌صورت عدد (نوشته) بفرست.")


@dp.message(Order.waiting_custom_qty, F.text)
async def receive_custom_qty(message: Message, state: FSMContext):
    raw = message.text.strip().translate(EN_DIGITS)
    qty = to_int(raw)
    if qty is None or qty < 1:
        await err(message, "❌ لطفاً فقط یه عدد صحیح بفرست، مثلاً 5", reply_markup=menu_kb())
        return
    if len(raw) > MAX_QTY_DIGITS:
        await err(message, "❌ این تعداد خیلی زیاده. لطفاً عدد کوچک‌تری بفرست.", reply_markup=menu_kb())
        return
    data = await state.get_data()
    key = data["model"]
    if is_bulk(key) and qty < BULK_MIN_QTY:
        await err(message, f"❌ حداقل سفارش عمده {fa(BULK_MIN_QTY)} عدده. عدد بزرگ‌تری بفرست.", reply_markup=menu_kb())
        return
    await state.clear()
    until = await early_block(message.bot, message.from_user.id, key)
    if until:
        await message.answer(early_text(key, until), reply_markup=early_kb())
        return
    avail = (await run_db(stock_available, key, 0, message.from_user.id))
    if avail is not None:
        if avail < (BULK_MIN_QTY if is_bulk(key) else 1):
            await message.answer(soldout_text(key, avail), reply_markup=soldout_kb(key))
            return
        if qty > avail:  # فاکتور خودکار صادر نمی‌شه؛ اول از مشتری می‌پرسیم
            await message.answer(stock_offer_text(key, qty, avail), reply_markup=stock_offer_kb(key, avail))
            return
    discount, status = await club_discount(message.bot, message.from_user.id, key)
    no, left = (await run_db(create_invoice, message.from_user.id, key, qty, discount))
    if no is not None:
        await run_db(mark_club, no, status)
    if no is None:
        await stock_refusal(message, key, qty, left)
        return
    _t, _k = await inv_view(no)
    await message.answer(_t, reply_markup=_k)
    await club_left_notice(message, status)


# ---------------------------------------------------------------- مشخصات مشتری
STEPS = ["name", "phone", "address", "postal", "emergency"]
STEPS_BULK = ["name", "phone", "landline", "address", "postal", "emergency"]


def steps_for(no):
    try:
        inv = get_invoice(int(no))
    except (TypeError, ValueError):
        inv = None
    return STEPS_BULK if inv and is_bulk(inv["model"]) else STEPS
FIELD = {
    "name": "full_name",
    "phone": "phone",
    "landline": "landline",
    "address": "address",
    "postal": "postal",
    "emergency": "emergency",
}
QUESTIONS = {
    "name": ("👤 <b>نام و نام خانوادگی</b>", "نام و نام خانوادگی گیرنده رو بفرست.", False),
    "phone": ("📞 <b>شماره تلفن</b>", "شماره تماست رو بفرست (مثلاً 09123456789).", False),
    "landline": (
        "☎️ <b>شماره تلفن ثابت</b>",
        "شماره تلفن ثابت (با کد شهر) رو بفرست، مثلاً 02112345678.\n\n"
        "⚠️ مهمه: وقتی موبایلت در دسترس نباشه، پست و باربری از طریق تلفن ثابت باهات هماهنگ می‌کنن "
        "و تحویل سفارش سریع‌تر و بدون دردسر انجام می‌شه. اگه تلفن ثابت نداری، «رد کردن» رو بزن.",
        True,
    ),
    "address": (
        "📍 <b>آدرس دقیق</b>",
        "آدرس کامل پستی رو بفرست (استان، شهر، خیابان، پلاک، واحد).",
        False,
    ),
    "postal": (
        "📮 <b>کد پستی</b> (اختیاری)",
        "کد پستی 10 رقمی رو بفرست، یا «رد کردن» رو بزن.",
        True,
    ),
    "emergency": (
        "🆘 <b>شماره اضطراری</b> (اختیاری)",
        "یه شماره دیگه برای وقتی که در دسترس نیستی (برای تحویل پست) بفرست، یا «رد کردن» رو بزن.",
        True,
    ),
}
STEP_STATES = [getattr(Checkout, s) for s in STEPS_BULK]


def clean_phone(text):
    d = text.strip().translate(EN_DIGITS).replace(" ", "").replace("-", "").lstrip("+")
    return d if d.isdigit() and 10 <= len(d) <= 13 else None


def clean_landline(text):
    d = text.strip().translate(EN_DIGITS).replace(" ", "").replace("-", "")
    return d if d.isdigit() and d.startswith("0") and not d.startswith("09") and 10 <= len(d) <= 11 else None


def validate(step, text):
    """(مقدار، پیام خطا) رو برمی‌گردونه."""
    t = text.replace("\x00", "").strip()
    if step == "name":
        if 3 <= len(t) <= 60 and any(ch.isalpha() for ch in t):
            return t, None
        return None, "❌ لطفاً نام و نام خانوادگی رو کامل و درست بفرست."
    if step == "landline":
        d = clean_landline(t)
        if d:
            return d, None
        return None, "❌ شماره ثابت معتبر نیست. با کد شهر بفرست (مثلاً 02112345678) یا «رد کردن» رو بزن."
    if step in ("phone", "emergency"):
        d = clean_phone(t)
        if d:
            return d, None
        return None, "❌ شماره معتبر نیست. لطفاً شماره رو درست بفرست، مثلاً 09123456789"
    if step == "address":
        if 10 <= len(t) <= 300:
            return t, None
        return None, "❌ آدرس باید کامل‌تر باشه (حداقل 10 و حداکثر 300 حرف)."
    if step == "postal":
        d = t.translate(EN_DIGITS).replace(" ", "").replace("-", "")
        if d.isdigit() and len(d) == 10:
            return d, None
        return None, "❌ کد پستی باید 10 رقم باشه. دوباره بفرست یا «رد کردن» رو بزن."
    return None, "❌ ورودی معتبر نیست."


async def ask_step(target, state, step, no):
    await state.set_state(getattr(Checkout, step))
    await state.update_data(no=no)
    steps = (await run_db(steps_for, no))
    idx = steps.index(step)
    title, hint, optional = QUESTIONS[step]
    text = f"{title}\n{LINE}\n{hint}\n\n" + f"📍 مرحله {fa(idx + 1)} از {fa(len(steps))}"
    back = f"invshow:{no}" if idx == 0 else f"ask:{steps[idx - 1]}:{no}"
    rows = []
    if optional:
        rows.append([InlineKeyboardButton(text="⏭ رد کردن", callback_data=f"skip:{no}")])
    rows.append(nav_row(back, f"invmain:{no}"))
    await send(target, text, InlineKeyboardMarkup(inline_keyboard=rows))


BULK_SHIP_NOTE = "🚚 هزینه ارسال به‌صورت پس‌کرایه و به عهدهٔ خریدار می‌باشد.\n"
FREE_SHIP_NOTE = "🚚 هزینه ارسال رایگان است.\n"


def ship_note(inv):
    return FREE_SHIP_NOTE if ship_free(inv) else BULK_SHIP_NOTE


def wallet_note(inv, balance):
    """موجودی کیف پول مشتری رو زیر مبلغ نشون می‌ده؛ اگه برای این سفارش کافی بود، پیشنهاد پرداخت با کیف پول."""
    if balance is None:
        return ""
    text = f"👛 موجودی کیف پول شما: <b>{balance:,} تومن</b>\n"
    if balance >= int(inv["total"]):
        text += "✅ موجودی کیف پول برای این سفارش کافیه، می‌تونید با کیف پول پرداخت کنید.\n"
    return text


def payment_text(inv, balance=None):
    wn = wallet_note(inv, balance)
    return (
        f"💳 <b>انتخاب نحوه پرداخت</b>\n"
        f"{LINE}\n\n"
        f"🔖 شناسه فاکتور: <code>{inv['invoice_no']}</code>\n\n"
        f"💰 مبلغ قابل پرداخت: <b>{inv['total']:,} تومن</b>\n\n"
        + (deadline_text(inv).replace("\n", "\n\n") if deadline_info(inv) else "")
        + (wn.replace("\n", "\n\n") if wn else "")
        + ship_note(inv).replace("\n", "\n\n")
        + f"{LINE}\n"
        "لطفاً روش پرداخت رو انتخاب کن:"
    )


def payment_kb(no):
    last = steps_for(no)[-1]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 کارت به کارت", callback_data=f"paycard:{no}")],
            [InlineKeyboardButton(text="💰 پرداخت از کیف پول", callback_data=f"paywallet:{no}")],
            nav_row(f"ask:{last}:{no}", f"invmain:{no}"),
        ]
    )


async def after_step(target, state, step, no):
    steps = (await run_db(steps_for, no))
    idx = steps.index(step)
    if idx + 1 < len(steps):
        await ask_step(target, state, steps[idx + 1], no)
        return
    await state.clear()
    (await run_db(mark_payment, no))
    await show_payment(target, no)


@dp.callback_query(F.data.startswith("ask:"))
async def ask_callback(call: CallbackQuery, state: FSMContext):
    _, step, no = call.data.split(":")
    if step not in STEPS_BULK or (await run_db(own_invoice, no, call.from_user.id)) is None or step not in (await run_db(steps_for, no)):
        await show(call, INVALID_TEXT, (await run_db(main_menu, call.from_user.id)))
        await call.answer()
        return
    await ask_step(call, state, step, int(no))
    await call.answer()


@dp.message(StateFilter(*STEP_STATES), F.text)
async def receive_step(message: Message, state: FSMContext):
    cur = await state.get_state()
    step = cur.split(":")[1]
    data = await state.get_data()
    no = data.get("no")
    if no is None or (await run_db(own_invoice, no, message.from_user.id)) is None:
        await state.clear()
        await message.answer(INVALID_TEXT, reply_markup=(await run_db(main_menu, message.from_user.id)))
        return
    value, error = validate(step, message.text)
    if error:
        await err(message, error, reply_markup=menu_kb())
        return
    (await run_db(set_field, no, FIELD[step], value))
    await after_step(message, state, step, no)


@dp.message(StateFilter(*STEP_STATES))
async def receive_step_wrong(message: Message):
    # ویس، عکس، استیکر و... : فقط یه پیام خطای موقت؛ صفحهٔ سؤال سر جاش می‌مونه
    await err(message, "✍️ لطفاً جواب رو فقط به‌صورت متن (نوشته) بفرست.")


@dp.callback_query(F.data.startswith("skip:"))
async def skip_step(call: CallbackQuery, state: FSMContext):
    no = call.data.split(":", 1)[1]
    cur = await state.get_state()
    step = cur.split(":")[1] if cur else None
    if (await run_db(own_invoice, no, call.from_user.id)) is None:
        await show(call, INVALID_TEXT, (await run_db(main_menu, call.from_user.id)))
        await call.answer()
        return
    if step not in ("landline", "postal", "emergency"):
        await call.answer()
        return
    await after_step(call, state, step, int(no))
    await call.answer()


# ---------------------------------------------------------------- پرداخت
@dp.callback_query(F.data.startswith("pay:"))
async def pay_screen(call: CallbackQuery, state: FSMContext):
    await state.clear()
    no = call.data.split(":", 1)[1]
    inv = (await run_db(own_invoice, no, call.from_user.id))
    if inv is None:
        await show(call, INVALID_TEXT, (await run_db(main_menu, call.from_user.id)))
    else:
        (await run_db(mark_payment, inv["invoice_no"]))
        await show_payment(call, inv["invoice_no"])
    await call.answer()


@dp.callback_query(F.data.startswith("paycard:"))
async def pay_card(call: CallbackQuery, state: FSMContext):
    no = call.data.split(":", 1)[1]
    inv = (await run_db(own_invoice, no, call.from_user.id))
    if inv is None:
        await call.answer("این فاکتور دیگه معتبر نیست.", show_alert=True)
        return
    no = inv["invoice_no"]
    if not await show_payment(call, no, only_if_changed=True):
        await call.answer()
        return
    if not (await run_db(reserve_stock, no)):  # یکی همزمان آخرین موجودی رو گرفته
        await show_payment(call, no)
        await call.answer()
        return
    (await run_db(set_status, no, "awaiting_receipt"))
    await state.set_state(Checkout.receipt)
    await state.update_data(no=no)
    pay_amount = (await run_db(assign_pay_amount, inv))
    inv_now = (await run_db(get_invoice, no))
    ship_line = "🎁 رایگان" if ship_free(inv) else "🚚 پس‌کرایه (به عهدهٔ خریدار)"
    caption = en(
        f"💳 شماره کارت {CARD_BANK}:\n"
        f"<b>{CARD_NUMBER}</b>\n"
        f"👤 صاحب حساب: {CARD_OWNER}\n\n"
        "💰 مبلغ قابل پرداخت:\n"
        f"<b>{pay_amount * 10:,} ریال</b>\n"
        "⚠️ (جهت تایید لحظه‌ای رسید توسط ربات، دقیقاً همین مبلغ را واریز کنید)\n\n"
        "📋 اطلاعات سفارش شما:\n\n"
        f"• شماره فاکتور: <code>{no}</code>\n\n"
        f"• هزینه ارسال: {ship_line}\n\n"
        f"{deadline_text(inv_now)}"
        "(بعد از پایان مهلت، در صورت عدم ارسال رسید، فاکتور لغو و اقلام آن به‌صورت خودکار برای سایر مشتریان آزاد می‌گردد)\n\n"
        "📸 لطفاً پس از واریز، تصویر فیش را ارسال کنید."
    )
    rows = []
    if CopyTextButton is not None:
        rows.append(
            [
                InlineKeyboardButton(text="📋 کپی شماره کارت", copy_text=CopyTextButton(text=CARD_NUMBER)),
                InlineKeyboardButton(text="📋 کپی مبلغ", copy_text=CopyTextButton(text=str(pay_amount * 10))),
            ]
        )
    rows.append([InlineKeyboardButton(text="✅ پرداخت کردم | ارسال رسید", callback_data=f"invsend:{no}")])
    rows.append(nav_row(f"pay:{no}", f"invmain:{no}"))
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    try:
        await call.message.delete()
    except Exception:
        pass
    await call.message.answer(caption, reply_markup=kb)
    await call.answer()


@dp.callback_query(F.data.startswith("invsend:"))
async def invoice_send(call: CallbackQuery, state: FSMContext):
    no = call.data.split(":", 1)[1]
    inv = (await run_db(own_invoice, no, call.from_user.id, statuses=("awaiting_receipt",)))
    if inv is None:
        await call.answer("این فاکتور دیگه معتبر نیست.", show_alert=True)
        return
    no = inv["invoice_no"]
    await state.set_state(Checkout.receipt)
    await state.update_data(no=no)
    await show(
        call,
        f"📸 <b>ارسال رسید</b>\n{LINE}\nعکس فیش واریزی (یا متن کامل رسید) رو همین‌جا و بدون هیچ توضیح اضافه‌ای بفرست.",
        InlineKeyboardMarkup(inline_keyboard=[nav_row(f"paycard:{no}", f"invmain:{no}")]),
    )
    await call.answer()


def support_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📞 پشتیبانی", url=SUPPORT_URL)]]
    )


async def send_receipt_to_admin(message, caption, kb=None):
    """فیش (عکس، فایل تصویری یا متن) رو برای مدیر می‌فرسته."""
    bot = message.bot
    if message.photo:
        await bot.send_photo(ADMIN_ID, message.photo[-1].file_id, caption=caption, reply_markup=kb)
    elif message.document:
        await bot.send_document(ADMIN_ID, message.document.file_id, caption=caption, reply_markup=kb)
    else:
        txt = escape((message.text or "")[:700])
        await bot.send_message(ADMIN_ID, f"{caption}\n\n📝 <b>رسید متنی:</b>\n{txt}", reply_markup=kb)


@dp.message(Checkout.receipt, F.photo | F.document | (F.text & ~F.text.startswith("/")))
async def receive_receipt(message: Message, state: FSMContext):
    data = await state.get_data()
    no = data.get("no")
    inv = (await run_db(own_invoice, no, message.from_user.id, statuses=("awaiting_receipt",))) if no else None
    if inv is None:
        await state.clear()
        await message.answer(INVALID_TEXT, reply_markup=(await run_db(main_menu, message.from_user.id)))
        return
    if not ADMIN_ID:
        await err(message, "⚠️ مشکل فنی پیش اومد. لطفاً با پشتیبانی تماس بگیر.")
        return
    if message.document and not (message.document.mime_type or "").lower().startswith("image/"):
        await err(message, "📸 لطفاً فیش رو به صورت عکس یا اسکرین‌شات بفرست.", reply_markup=support_kb())
        return
    if message.text and (len(message.text.strip()) < 6 or not re.search(r"[\d۰-۹]", message.text)):
        await err(message, "🧾 لطفاً عکس فیش یا متن کامل رسید (شامل مبلغ و ساعت یا شماره پیگیری) رو بفرست.")
        return

    (await run_db(set_status, no, "reviewing"))
    uname = message.from_user.username
    caption = (
        f"🧾 <b>فیش جدید برای بررسی</b>\n{LINE}\n"
        + order_details((await run_db(get_invoice, no)), bank=True)
        + (f"\n🔗 @{escape(uname)}" if uname else "")
    )
    (await run_db(q_exec, "UPDATE invoices SET stock_at = COALESCE(stock_at, now()) WHERE invoice_no = %s", (no,)))
    left = (await run_db(stock_available, inv["model"], exclude=no))
    if left is not None and left < inv["qty"]:
        caption += "\n\n⚠️ <b>هشدار موجودی:</b> موجودی ثبت‌شده برای این مدل کمتر از تعداد این سفارشه (رزرو منقضی شده بود)."
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ تایید", callback_data=f"adm:ok:{no}"),
                InlineKeyboardButton(text="❌ رد", callback_data=f"adm:no:{no}"),
            ]
        ]
    )
    if (await run_db(q_one, "SELECT 1 AS x FROM bank_sms WHERE invoice_no = %s", (no,))):
        # پیامک بانک قبلاً رسیده: فیش برای بایگانی به مدیر می‌ره و سفارش همین‌جا تأیید می‌شه
        note = "\n\n✅ <b>تأیید خودکار (مطابقت با پیامک بانک)</b>"
        try:
            with keeping():
                await send_receipt_to_admin(message, caption + note)
        except Exception:
            pass
        await state.clear()
        if await auto_approve(message.bot, no, notify_admin=False):
            return
    try:
        with keeping():  # پیام فیش توی چت ادمین پاک نشه
            await send_receipt_to_admin(message, caption, kb)
    except Exception:
        (await run_db(set_status, no, "awaiting_receipt"))
        await err(message, "⚠️ ارسال فیش انجام نشد. لطفاً دوباره بفرست یا با پشتیبانی تماس بگیر.")
        return
    await state.clear()
    await message.answer(
        "✅ فیش شما دریافت شد و در حال بررسیه.\nنتیجه همین‌جا بهت اعلام می‌شه.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")]]
        ),
    )


@dp.message(Checkout.receipt)
async def receipt_wrong(message: Message):
    await err(message, "📸 لطفاً عکس فیش واریزی یا متن رسید رو بفرست.", reply_markup=menu_kb())


# ---------------------------------------------------------------- فاکتور تصویری حرفه‌ای
STORE_NAME = "ویهانی"
BRAND_FA = "برند ویهانی"  # زیر عنوان «فاکتور فروش» توی هدر فاکتور
BRAND_EN = "VIHANI"
INVOICE_FONT_DIR = "fonts"
_INV_FONT_CACHE = {}


def _inv_find_font(role):
    """فونت رو بر اساس نام فایل پیدا می‌کنه (بدون حساسیت به حروف بزرگ/کوچک و فاصله)؛
    اول کنار main.py، بعد پوشهٔ جاری، بعد فونت سیستم."""
    base = os.path.dirname(os.path.abspath(__file__))
    dirs = [os.path.join(base, INVOICE_FONT_DIR), os.path.abspath(INVOICE_FONT_DIR), base]
    want = {
        False: lambda n: "hamishe" in n and "bold" not in n,
        True: lambda n: "hamishe" in n and "bold" in n,
        "title": lambda n: "titr" in n and ("rectangle" in n or "line" not in n and "circle" not in n),
        "accent": lambda n: "lotos" in n,
    }[role]
    seen = []
    for d in dirs:
        try:
            files = sorted(os.listdir(d))
        except OSError:
            continue
        for f in files:
            n = f.lower().replace(" ", "").replace("-", "").replace("_", "")
            if n.endswith((".ttf", ".otf")) and want(n):
                return os.path.join(d, f)
        seen.append(f"{d}: {files[:12]}")
    # آخرین تلاش: هر جای پروژه (هر پوشه‌ای) که فونت گذاشته شده باشه
    for root, subdirs, files in os.walk(base):
        subdirs[:] = [x for x in subdirs if x not in (".git", "node_modules", "__pycache__", ".venv", "venv")]
        for f in sorted(files):
            n = f.lower().replace(" ", "").replace("-", "").replace("_", "")
            if n.endswith((".ttf", ".otf")) and want(n):
                return os.path.join(root, f)
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if role is not False else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(p):
            log.warning("invoice font for role %r not found, using fallback. searched: %s", role, " | ".join(seen) or dirs)
            return p
    return None


def _inv_font(size, bold, raqm):
    key = (size, bold, raqm)
    if key in _INV_FONT_CACHE:
        return _INV_FONT_CACHE[key]
    from PIL import ImageFont

    # نقش‌ها: False = متن معمولی | True = متن بولد | "title" = تیتر | "accent" = متن تزئینی
    path = _inv_find_font(bold)
    if path is None:
        raise RuntimeError("invoice font not found (put the font files in the fonts folder next to main.py)")
    engine = ImageFont.Layout.RAQM if raqm else ImageFont.Layout.BASIC
    f = ImageFont.truetype(path, size, layout_engine=engine)
    _INV_FONT_CACHE[key] = f
    return f


def _inv_prep(text, raqm):
    """اگه raqm نباشه، حروف فارسی با کتابخونه‌های arabic_reshaper و bidi شکل می‌گیرن."""
    if raqm:
        return text
    import arabic_reshaper

    try:
        from bidi import get_display
    except ImportError:
        from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


# ---------------------------------------------------------------- QR code (بدون کتابخونهٔ اضافه)
BOT_USERNAME = os.environ.get("BOT_USERNAME", "Vihani_2019Bot").lstrip("@")


def _qr_matrix(text):
    """QR با سطح تصحیح M، حالت بایت، نسخهٔ ۱ تا ۶. خروجی: ماتریس True/False."""
    data = text.encode("utf-8")
    # نسخه: (کل کدوردها، کدورد ECC در هر بلوک، تعداد بلوک، مراکز alignment)
    vers = {1: (26, 10, 1, []), 2: (44, 16, 1, [6, 18]), 3: (70, 26, 1, [6, 22]), 4: (100, 18, 2, [6, 26]),
            5: (134, 24, 2, [6, 30]), 6: (172, 16, 4, [6, 34])}
    ver = next((v for v in sorted(vers) if len(data) <= vers[v][0] - vers[v][1] * vers[v][2] - 2), None)
    if ver is None:
        raise ValueError("QR text too long")
    total, ecc_len, nblocks, align = vers[ver]
    data_cw = total - ecc_len * nblocks
    bits = [0, 1, 0, 0] + [(len(data) >> i) & 1 for i in range(7, -1, -1)]
    for b in data:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, data_cw * 8 - len(bits))
    bits += [0] * (-len(bits) % 8)
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(cw) < data_cw:
        cw.append(pad)
        pad ^= 0xEC ^ 0x11

    def mul(x, y):
        z = 0
        for i in range(7, -1, -1):
            z = (z << 1) ^ ((z >> 7) * 0x11D)
            z ^= ((y >> i) & 1) * x
        return z

    div = [0] * (ecc_len - 1) + [1]
    root = 1
    for _ in range(ecc_len):
        for j in range(ecc_len):
            div[j] = mul(div[j], root)
            if j + 1 < ecc_len:
                div[j] ^= div[j + 1]
        root = mul(root, 2)

    def rs(block):
        res = [0] * ecc_len
        for b in block:
            f = b ^ res.pop(0)
            res.append(0)
            for i, c in enumerate(div):
                res[i] ^= mul(c, f)
        return res

    per = data_cw // nblocks
    blocks = [cw[i * per:(i + 1) * per] for i in range(nblocks)]
    eccs = [rs(b) for b in blocks]
    final = [blk[i] for i in range(per) for blk in blocks] + [e[i] for i in range(ecc_len) for e in eccs]
    allbits = [(c >> i) & 1 for c in final for i in range(7, -1, -1)]

    n = 17 + 4 * ver
    mod = [[False] * n for _ in range(n)]
    fn = [[False] * n for _ in range(n)]

    def setf(x, y, dark):
        if 0 <= x < n and 0 <= y < n:
            mod[y][x] = dark
            fn[y][x] = True

    for i in range(n):
        setf(6, i, i % 2 == 0)
        setf(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                setf(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    for i, cy in enumerate(align):
        for j, cx in enumerate(align):
            if (i == 0 and j == 0) or (i == 0 and j == len(align) - 1) or (i == len(align) - 1 and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    setf(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    for i in range(15):  # جاهای فرمت (بعداً پر می‌شن)
        for (x, y) in ((8, i if i < 6 else i + 1), (n - 1 - i, 8) if i < 8 else (8, n - 15 + i)):
            fn[y][x] = True
    for (x, y) in ((8, 7), (7, 8), (8, 8), (8, n - 8)):
        fn[y][x] = True
    mod[n - 8][8] = True

    k = 0
    right = n - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(n):
            for j in range(2):
                x = right - j
                y = (n - 1 - vert) if ((right + 1) & 2) == 0 else vert
                if not fn[y][x]:
                    mod[y][x] = k < len(allbits) and allbits[k] == 1
                    k += 1
        right -= 2

    conds = [
        lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
        lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
        lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
        lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
    ]

    def with_mask(m):
        g = [row[:] for row in mod]
        for y in range(n):
            for x in range(n):
                if not fn[y][x] and conds[m](x, y):
                    g[y][x] = not g[y][x]
        d = m  # سطح M = 00
        rem = d
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        fb = ((d << 10) | rem) ^ 0x5412

        def bit(i):
            return ((fb >> i) & 1) == 1

        for i in range(6):
            g[i][8] = bit(i)
        g[7][8] = bit(6)
        g[8][8] = bit(7)
        g[8][7] = bit(8)
        for i in range(9, 15):
            g[8][14 - i] = bit(i)
        for i in range(8):
            g[8][n - 1 - i] = bit(i)
        for i in range(8, 15):
            g[n - 15 + i][8] = bit(i)
        g[n - 8][8] = True
        return g

    def penalty(g):
        p = 0
        for rows in (g, [list(c) for c in zip(*g)]):
            for row in rows:
                run = 1
                for i in range(1, n):
                    if row[i] == row[i - 1]:
                        run += 1
                        if run == 5:
                            p += 3
                        elif run > 5:
                            p += 1
                    else:
                        run = 1
        for y in range(n - 1):
            for x in range(n - 1):
                if g[y][x] == g[y][x + 1] == g[y + 1][x] == g[y + 1][x + 1]:
                    p += 3
        pat1, pat2 = "10111010000", "00001011101"  # شبیه الگوی گوشه‌ها (finder) ← جریمه
        for rows in (g, [list(c) for c in zip(*g)]):
            for row in rows:
                line = "".join("1" if v else "0" for v in row)
                p += 40 * (line.count(pat1) + line.count(pat2))
        return p

    return min((with_mask(m) for m in range(8)), key=penalty)


def _qr_image(text, module_px=5, quiet=2):
    """تصویر PIL از QR (مربع سیاه/سفید) با حاشیهٔ سفید."""
    from PIL import Image

    g = _qr_matrix(text)
    n = len(g)
    small = Image.new("1", (n + 2 * quiet, n + 2 * quiet), 1)
    px = small.load()
    for y in range(n):
        for x in range(n):
            if g[y][x]:
                px[x + quiet, y + quiet] = 0
    return small.resize(((n + 2 * quiet) * module_px,) * 2, Image.NEAREST).convert("RGB")


def build_invoice_png(inv, scale=1.0, print_mode=False):
    """فاکتور رو به‌صورت عکس PNG می‌سازه و بایت‌هاش رو برمی‌گردونه.
    print_mode: نسخهٔ کم‌مصرف برای چاپ (بدون رنگ سنگین)؛ scale: بزرگ‌کردن برای کیفیت چاپ."""
    import io
    from PIL import Image, ImageDraw, features

    raqm = bool(features.check("raqm"))
    if not raqm:
        import arabic_reshaper  # noqa: F401  (اگه نصب نباشه همین‌جا خطا می‌ده و فاکتور ساخته نمی‌شه)

    W, PAD = 900, 48
    NAVY, GRAY, INK = (31, 42, 68), (107, 114, 128), (17, 24, 39)
    LINE_C, SOFT, GREEN = (226, 232, 240), (244, 246, 250), (22, 163, 74)
    S, P = scale, print_mode
    HB, HT, HS = ("white", NAVY, GRAY) if P else (NAVY, "white", (203, 213, 225))
    TB, TT = (SOFT, NAVY) if P else (NAVY, "white")
    img = Image.new("RGB", (int(W * S), int(2200 * S)), "white")
    d = ImageDraw.Draw(img)

    def _b(box):
        return [v * S for v in box]

    def RECT(box, fill=None):
        d.rectangle(_b(box), fill=fill)

    def RRECT(box, radius=0, fill=None, outline=None, width=1):
        d.rounded_rectangle(_b(box), radius=radius * S, fill=fill, outline=outline, width=max(1, int(width * S)))

    def LINE(box, fill=None, width=1):
        d.line(_b(box), fill=fill, width=max(1, int(width * S)))

    def F(size, bold=False):
        return _inv_font(size, bold, raqm)

    def T(xy, text, size=24, bold=False, fill=INK, anchor="ra"):
        kw = {"direction": "rtl"} if raqm else {}
        d.text((xy[0] * S, xy[1] * S), _inv_prep(str(text), raqm), font=F(int(size * S), bold), fill=fill, anchor=anchor, **kw)

    def width(text, size=24, bold=False):
        kw = {"direction": "rtl"} if raqm else {}
        return F(int(size * S), bold).getlength(_inv_prep(str(text), raqm), **kw) / S

    def wrap(text, size, max_w):
        words = (text or "—").replace("\n", " ").split()
        lines, cur = [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if cur and width(t, size) > max_w:
                lines.append(cur)
                cur = w
            else:
                cur = t
        if cur:
            lines.append(cur)
        return lines or ["—"]

    R, L = W - PAD, PAD
    name = MODELS.get(inv["model"], (inv["model"],))[0]
    qty = int(inv["qty"])
    unit = int(inv["unit_price"])
    total = int(inv["total"])
    gross = inv_gross(inv)
    discount = max(0, gross - total)
    bulk = is_bulk(inv["model"])

    # ---- هدر
    RECT([0, 0, W, 160], fill=HB)
    if P:
        RECT([0, 158, W, 162], fill=NAVY)
    T((R, 30), "فاکتور فروش", 46, "title", HT)
    # «برند ویهانی | VIHANI» با فونت نازک؛ بخش فارسی با فونت تزئینی مثل قبل، بخش لاتین با فونت معمولی
    # (چون فونت تزئینی ممکنه حروف لاتین نداشته باشه و مربع نشون بده). هر سه تکه روی یک خط پایه‌ان.
    base_y = 122
    brand_x = R - width(BRAND_FA, 26, "accent")
    T((R, base_y), BRAND_FA, 26, "accent", HS, "rs")
    T((brand_x - 14, base_y), "|", 26, False, HS, "rs")
    T((brand_x - 14 - width("|", 26, False) - 14, base_y), BRAND_EN, 26, False, HS, "rs")
    T((L, 40), f"شماره فاکتور: {inv['invoice_no']}", 24, True, HT, "la")
    paid_at = inv.get("paid_at") or inv.get("created_at")
    T((L, 82), f"تاریخ: {jdate(paid_at)}", 22, False, HS, "la")
    T((L, 114), f"ساعت: {jtime(paid_at)[:5]}", 22, False, HS, "la")

    # ---- مهر پرداخت‌شده
    y = 190
    RRECT([L, y, L + 190, y + 52], radius=26, fill=(220, 252, 231), outline=GREEN, width=2)
    T((L + 95, y + 26), "پرداخت شده", 24, True, GREEN, "mm")
    method = inv.get("pay_method") or ("card" if inv.get("pay_amount") else "wallet")
    T((R, y + 26), f"روش پرداخت: {'کیف پول' if method == 'wallet' else 'کارت به کارت'}", 22, False, GRAY, "rm")
    y += 90

    # ---- مشخصات خریدار
    T((R, y), "مشخصات خریدار", 30, True, NAVY)
    y += 46
    LINE([L, y, R, y], fill=LINE_C, width=2)
    y += 18
    # QR پیگیری سفارش: سمت چپِ بخش مشخصات خریدار (اسکن → باز شدن همین سفارش توی ربات)
    qr_w, qr_bottom = 0, y
    try:
        qr_img = _qr_image(f"https://t.me/{BOT_USERNAME}?start=inv_{inv['invoice_no']}", module_px=max(1, int(5 * S)), quiet=2)
        qr_w = qr_img.width / S
        img.paste(qr_img, (int(L * S), int(y * S)))
        T((L + qr_w / 2, y + qr_img.height / S + 2), "اسکن برای پیگیری سفارش", 17, False, GRAY, "ma")
        qr_bottom = y + qr_img.height / S + 32
    except Exception:
        log.exception("invoice QR failed")
    rows = [("نام و نام خانوادگی", inv.get("full_name")), ("شماره تماس", inv.get("phone"))]
    if bulk and inv.get("landline"):
        rows.append(("تلفن ثابت", inv.get("landline")))
    rows.append(("کد پستی", inv.get("postal")))
    for label, val in rows[:2]:
        T((R, y), label, 22, False, GRAY)
        T((R - 220, y - 2), val or "—", 24, False, INK)
        y += 44
    T((R, y), "آدرس", 22, False, GRAY)
    for ln in wrap(inv.get("address") or "—", 24, R - 220 - L - (qr_w + 16 if qr_w else 0)):
        T((R - 220, y - 2), ln, 24, False, INK)
        y += 40
    y += 4
    for label, val in rows[2:]:
        T((R, y), label, 22, False, GRAY)
        T((R - 220, y - 2), val or "—", 24, False, INK)
        y += 44
    y = max(y, qr_bottom)
    y += 18

    # ---- جدول سفارش
    T((R, y), "مشخصات سفارش", 30, True, NAVY)
    y += 46
    RRECT([L, y, R, y + 56], radius=10, fill=SOFT)
    cols = {"p": R - 16, "c": 540, "q": 430, "u": 340, "t": 205}
    for k, label in (("p", "محصول"), ("c", "رنگ"), ("q", "تعداد"), ("u", "قیمت واحد"), ("t", "مبلغ کل")):
        T((cols[k], y + 28), label, 21, True, GRAY, "rm")
    y += 56
    for _i, (_k, _q) in enumerate(inv_lines(inv)):
        _u = unit if _i == 0 else MODELS[_k][1] * 1000
        RECT([L, y + 74, R, y + 76], fill=LINE_C)
        T((cols["p"], y + 38), MODELS.get(_k, (_k,))[0], 24, True, INK, "rm")
        T((cols["c"], y + 38), "سفید", 24, False, INK, "rm")
        T((cols["q"], y + 38), fa(_q), 24, False, INK, "rm")
        T((cols["u"], y + 38), fa(_u), 24, False, INK, "rm")
        T((cols["t"], y + 38), fa(_u * _q), 24, True, INK, "rm")
        y += 100

    # ---- جمع‌بندی (مبالغ به تومن)
    def line(label, value, bold=False, color=INK):
        nonlocal y
        T((R, y), label, 24, bold, GRAY if not bold else INK)
        T((L, y), value, 24, bold, color, "la")
        y += 46

    line("جمع کل اقلام", f"{fa(gross)} تومن")
    if discount:
        line(f"تخفیف باشگاه ({int(inv.get('discount_percent') or 0)}%)", f"- {fa(discount)} تومن", color=GREEN)
    line("هزینه ارسال", "رایگان" if ship_free(inv) else "پس‌کرایه (به عهده خریدار)")
    y += 6
    RRECT([L, y, R, y + 84], radius=14, fill=TB, outline=NAVY if P else None, width=3)
    T((R - 24, y + 42), "مبلغ نهایی پرداختی", 28, True, TT, "rm")
    T((L + 24, y + 42), f"{fa(total)} تومن", 34, True, TT, "lm")
    y += 84 + 24

    # ---- کد پیگیری مرسوله (فقط وقتی ثبت شده باشه): انتهای فاکتور
    track_code = inv.get("tracking_code")
    if track_code:
        RRECT([L, y, R, y + 64], radius=12, fill=SOFT, outline=NAVY if P else None, width=2)
        T((R - 24, y + 32), "کد پیگیری مرسوله", 24, True, INK, "rm")
        T((L + 24, y + 32), str(track_code), 28, True, NAVY, "lm")
        y += 64 + 12
    y += 12

    # ---- پانویس
    LINE([L, y, R, y], fill=LINE_C, width=2)
    y += 26
    T((W // 2, y), "از اعتماد و خرید شما سپاسگزاریم", 28, "accent", NAVY, "ma")
    y += 44
    T((W // 2, y), "پشتیبانی: " + SUPPORT_URL.replace("https://", ""), 20, False, GRAY, "ma")
    y += 70

    out = io.BytesIO()
    img.crop((0, 0, int(W * S), int(y * S))).save(out, "PNG", optimize=True)
    return out.getvalue()


def build_invoice_pdf(inv):
    """نسخهٔ چاپی: یک صفحهٔ A4 سفید و کم‌مصرف برای پرینتر (PDF)."""
    import io
    from PIL import Image, ImageDraw

    png = build_invoice_png(inv, scale=1.6, print_mode=True)
    card = Image.open(io.BytesIO(png)).convert("RGB")
    PW, PH, M = 1654, 2339, 100  # A4 با کیفیت 200 dpi
    box_w, box_h = PW - 2 * M, PH - 2 * M
    if card.width > box_w or card.height > box_h:
        r = min(box_w / card.width, box_h / card.height)
        card = card.resize((int(card.width * r), int(card.height * r)), Image.LANCZOS)
    page = Image.new("RGB", (PW, PH), "white")
    x = (PW - card.width) // 2
    page.paste(card, (x, M))
    ImageDraw.Draw(page).rectangle([x - 2, M - 2, x + card.width + 1, M + card.height + 1], outline=(200, 205, 215), width=2)
    out = io.BytesIO()
    page.save(out, "PDF", resolution=200.0)
    return out.getvalue()


def invoice_caption(no):
    return (
        f"🧾 فاکتور رسمی سفارش {no}\n\n"
        "⚠️ توجه: این فاکتور بعد از رفتن به منوی اصلی از روی صفحه پاک می‌شود.\n"
        "شما از منوی اصلی، گزینهٔ «آخرین فاکتور موفق» مجدداً می‌تونین این فاکتور رو دریافت کنین.\n\n"
        "برای فاکتورهای قدیمی از طریق گزینهٔ «فاکتورهای من» می‌تونین اقدام کنین."
    )


def print_kb(no):
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🖨 چاپ فاکتور", callback_data=f"invprint:{no}")]]
    )


async def invoice_pdf(inv):
    try:
        data = await asyncio.to_thread(build_invoice_pdf, inv)
        return BufferedInputFile(data, filename=f"invoice-{inv['invoice_no']}.pdf")
    except Exception:
        log.exception("invoice pdf failed")
        return None


async def invoice_image(inv):
    """عکس فاکتور برای مشتری؛ اگه ساخته نشد None (و سفارش بدون مشکل ادامه پیدا می‌کنه)."""
    try:
        data = await asyncio.to_thread(build_invoice_png, inv, 2.0)
        return BufferedInputFile(data, filename=f"invoice-{inv['invoice_no']}.png")
    except Exception:
        log.exception("invoice image failed")
        return None


async def send_success(chat_id, no, bot=None, message=None):
    bot = bot or message.bot
    chat_id = chat_id or message.chat.id
    await purge(bot, chat_id)
    text1 = (
        f"سفارش شما با شناسه {no} با موفقیت ثبت شد ✅\n"
        "سفارش شما در حال آماده سازی است🧑‍💻\n"
        "بعد تحویل بسته به پست ، کد پیگیری براتون ارسال میشه📬\n\n"
        "🧾 برای دیدن این فاکتور، از منوی اصلی گزینهٔ «آخرین فاکتور موفق» رو بزنید.\n\n"
        "💡 نکته: بقیهٔ فاکتورها در «فاکتورهای من» موجود و قابل رصد هستن."
    )
    text2 = "تشکر از محبت سلطان 😎"
    m1 = await bot.send_message(chat_id, text1)
    try:
        pic = await invoice_image(await run_db(get_invoice, int(no)))
        if pic is not None:
            with keeping():
                await bot.send_photo(chat_id, pic, caption=invoice_caption(no), reply_markup=print_kb(no))
    except Exception:
        log.exception("invoice photo send failed")
    m2 = await bot.send_message(chat_id, text2, reply_markup=menu_kb())
    # هر پیام قدیمی که توی ردگیری نبود (مثلاً بعد از ری‌استارت ربات) هم جارو بشه
    await sweep_range(bot, chat_id, m2.message_id, {m1.message_id, m2.message_id})


ORDERS_CHAT_ID = int(os.environ.get("ORDERS_CHAT_ID", "0") or 0)  # کانال/گروه پرسنل
BULK_ORDERS_CHAT_ID = int(os.environ.get("BULK_ORDERS_CHAT_ID", "0") or 0)  # گروه آماده‌سازی سفارش‌های عمده
READY_CHAT_ID = int(os.environ.get("READY_CHAT_ID", "0") or 0)  # گروه «آماده ارسال»
POST_TRACK_URL = os.environ.get("POST_TRACK_URL", "https://tracking.post.ir/").strip()  # لینک سایت پیگیری پست برای پیام مشتری


def staff_chats():
    """گروه‌های آماده‌سازی (تکی و عمده)."""
    return {c for c in (ORDERS_CHAT_ID, BULK_ORDERS_CHAT_ID) if c}


def staff_chat_for(inv):
    """سفارش عمده → گروه عمده (اگه تنظیم نشده بود، گروه تکی تا سفارشی گم نشه)؛ سفارش تکی → گروه تکی."""
    if is_bulk(inv["model"]) and BULK_ORDERS_CHAT_ID:
        return BULK_ORDERS_CHAT_ID
    return ORDERS_CHAT_ID


def staff_order_text(inv):
    name, _ = MODELS.get(inv["model"], (inv["model"], 0))
    ship = "ارسال رایگان" if ship_free(inv) else "پس‌کرایه (به عهدهٔ گیرنده)"
    lines = [
        f"📦 <b>سفارش جدید</b> — <code>{inv['invoice_no']}</code>",
        LINE,
        *staff_items_lines(inv),
        f"🎨 رنگ: <b>سفید</b>",
        f"🚚 {ship}",
        LINE,
        f"👤 {escape(inv['full_name'] or '—')}",
        f"📞 {escape(inv['phone'] or '—')}",
    ]
    if inv.get("landline"):
        lines.append(f"☎️ {escape(inv['landline'])}")
    lines.append(f"📍 {escape(inv['address'] or '—')}")
    lines.append(f"📮 کدپستی: {escape(inv['postal'] or '—')}")
    if inv.get("emergency"):
        lines.append(f"🆘 {escape(inv['emergency'])}")
    return "\n".join(lines)


def staff_kb(inv):
    """دکمه‌ها بر اساس وضعیت فعلی آماده‌سازی."""
    no = inv["invoice_no"]
    st = inv.get("prep_status") or "new"
    if st == "new":
        rows = [[InlineKeyboardButton(text="🔒 شروع آماده‌سازی این سفارش", callback_data=f"pstart:{no}")]]
    elif st == "preparing":
        rows = [[
            InlineKeyboardButton(text="✅ آماده ارسال شد", callback_data=f"pdone:{no}"),
            InlineKeyboardButton(text="↩️ رها کردن", callback_data=f"prel:{no}"),
        ]]
    else:
        return None  # تمام‌شده: بدون دکمه
    return InlineKeyboardMarkup(inline_keyboard=rows)


def staff_full_text(inv):
    st = inv.get("prep_status") or "new"
    who = escape(inv.get("prep_by_name") or "—")
    tail = {
        "new": "🟢 <b>آزاد</b> — منتظر برداشتن",
        "preparing": f"🟡 <b>در حال آماده‌سازی توسط {who}</b>",
        "done": f"📦 <b>آماده ارسال</b> — {who}",
    }[st]
    return f"{staff_order_text(inv)}\n{LINE}\n{tail}"


async def post_order_to_staff(bot, no):
    """سفارش تأییدشده رو توی گروه پرسنل می‌فرسته؛ اگه نشد، علتش رو به ادمین می‌گه."""
    problem = None
    inv = (await run_db(get_invoice, int(no)))
    target = staff_chat_for(inv) if inv is not None else ORDERS_CHAT_ID
    if not target:
        problem = "متغیر ORDERS_CHAT_ID توی Render تنظیم نشده."
    else:
        if inv is None:
            return
        try:
            text = staff_full_text(inv)
            path = model_photo(inv["model"])
            if path and len(text) <= 1000:
                try:
                    msg = await bot.send_photo(
                        target, _photo_input(path), caption=text, reply_markup=staff_kb(inv)
                    )
                    _remember_photo(path, msg)
                    return
                except Exception:
                    log.exception("staff photo send failed; falling back to text")
            await bot.send_message(target, text, reply_markup=staff_kb(inv))
            return
        except Exception as e:
            log.exception("post_order_to_staff failed")
            problem = f"{type(e).__name__}: {e}"
    if ADMIN_ID:
        try:
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ سفارش {no} به گروه پرسنل ارسال نشد.\n{problem}",
            )
        except Exception:
            pass


# ---------------------------------------------------------------- کد پیگیری پست (گروه «آماده ارسال»)
TRACK_PROMPT_MARK = "📮 کد پیگیری سفارش #"


def track_kb(no, has_code=False):
    label = "✏️ ویرایش کد پیگیری" if has_code else "📮 ثبت کد پیگیری"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"ptrack:{no}")],
            [InlineKeyboardButton(text="🖨 چاپ فاکتور", callback_data=f"pprint:{no}")],
        ]
    )


def post_track_link(code):
    """لینک سایت پست با کد پیگیری. اگه توی POST_TRACK_URL عبارت {code} باشه همون‌جا جایگزین می‌شه؛
    وگرنه ?id=کد به آخر آدرس اضافه می‌شه."""
    base = POST_TRACK_URL or "https://tracking.post.ir/"
    if "{code}" in base:
        return base.replace("{code}", code)
    return base.rstrip("/") + "/?id=" + code


def track_url_rows(code):
    """دکمه‌های لینک سایت پست + کپی کد پیگیری (برای پیام مشتری و صفحهٔ پیگیری)."""
    rows = [[InlineKeyboardButton(text="🔗 سامانه رهگیری مرسوله", url=post_track_link(code))]]
    if CopyTextButton is not None:
        rows.append([InlineKeyboardButton(text="📋 کپی کد پیگیری", copy_text=CopyTextButton(text=code))])
    return rows


def track_customer_text(inv, code, edited=False):
    head = "📬 کد پیگیری سفارش شما اصلاح شد." if edited else "📬 سفارش شما به پست تحویل داده شد."
    return (
        f"{head}\n"
        f"{LINE}\n"
        f"🔖 شناسه فاکتور: <code>{inv['invoice_no']}</code>\n"
        f"📦 {escape(item_summary(inv))}\n"
        f"📅 تاریخ ثبت: {jdate(inv['created_at'])}\n"
        f"👤 گیرنده: {escape(inv.get('full_name') or '—')}\n"
        f"📍 {escape(inv.get('address') or '—')}\n"
        f"{LINE}\n"
        f"📮 کد پیگیری مرسوله: <code>{escape(code)}</code>\n"
        f"{LINE}\n"
        + (
            f"🎁 {fa(int(inv['cashback']))} تومن ({fa(CLUB_CASHBACK_PERCENT if inv.get('club_member') else CASHBACK_PERCENT)}٪ مبلغ خرید) به کیف پولت برگشت داده شد.\n{LINE}\n"
            if int(inv.get("cashback") or 0) > 0
            else ""
        )
        + "🔗 می‌تونین از طریق لینک زیر برای رهگیری مرسوله استفاده کنین.\n"
        "⚠️ نکته: قبل از باز کردن لینک، فیلترشکن رو خاموش کنید."
    )


@dp.callback_query(F.data.startswith("ptrack:"))
async def track_button(call: CallbackQuery):
    if not READY_CHAT_ID or call.message is None or call.message.chat.id != READY_CHAT_ID:
        await call.answer()
        return
    try:
        no = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer()
        return
    inv = await run_db(get_invoice, no)
    if inv is None or inv["status"] != "paid":
        await call.answer("این سفارش پیدا نشد.", show_alert=True)
        return
    who = escape(call.from_user.full_name or "—")
    mention = f'<a href="tg://user?id={call.from_user.id}">{who}</a>'
    old = f"\nکد فعلی: <code>{escape(inv['tracking_code'])}</code>" if inv.get("tracking_code") else ""
    await call.message.reply(
        f"{TRACK_PROMPT_MARK}{no} {mention}\n"
        f"کد پیگیری پست رو در جواب (ریپلای) همین پیام بنویس.{old}",
        reply_markup=ForceReply(selective=True, input_field_placeholder="کد پیگیری پست"),
    )
    await call.answer()


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.reply_to_message, F.text)
async def track_code_reply(message: Message):
    prompt = message.reply_to_message
    if (
        not READY_CHAT_ID
        or message.chat.id != READY_CHAT_ID
        or not getattr(prompt.from_user, "is_bot", False)
        or not (prompt.text or "").startswith(TRACK_PROMPT_MARK)
    ):
        return
    m = re.match(r"#(\d{6})", (prompt.text or "")[len(TRACK_PROMPT_MARK) - 1 :])
    if not m:
        return
    no = int(m.group(1))
    code = (message.text or "").translate(EN_DIGITS).replace(" ", "").strip()
    if not re.fullmatch(r"[0-9A-Za-z]{8,30}", code):
        await message.reply("❌ کد پیگیری درست نیست (فقط حروف و عدد، بین 8 تا 30 کاراکتر). دوباره ریپلای کن.")
        return
    inv = await run_db(get_invoice, no)
    if inv is None or inv["status"] != "paid":
        await message.reply("❌ این سفارش پیدا نشد.")
        return
    edited = bool(inv.get("tracking_code"))
    await run_db(
        q_exec,
        "UPDATE invoices SET tracking_code = %s, tracking_at = now(), tracking_by_name = %s WHERE invoice_no = %s",
        (code, message.from_user.full_name or "", no),
    )
    sent = True
    try:
        await message.bot.send_message(
            inv["user_id"],
            track_customer_text(inv, code, edited),
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=track_url_rows(code) + [menu_kb().inline_keyboard[0]]
            ),
        )
    except Exception:
        log.exception("tracking code message to customer failed")
        sent = False
    # کد پیگیری مستقیم روی همون پیام «آماده ارسال» ثبت می‌شه (بدون پیام جدید) تا گروه شلوغ نشه
    fresh = (await run_db(get_invoice, no)) or inv
    new_text = ready_order_text(fresh)
    if not sent:
        new_text += "\n⚠️ پیام به مشتری نرسید (احتمالاً ربات رو بلاک کرده)."
    edited_ok = await finalize_shipped(message.bot, fresh)
    if not edited_ok and inv.get("ready_msg_id"):
        for edit_fn, field in (
            (message.bot.edit_message_text, "text"),
            (message.bot.edit_message_caption, "caption"),
        ):
            try:
                await edit_fn(
                    chat_id=READY_CHAT_ID,
                    message_id=inv["ready_msg_id"],
                    reply_markup=track_kb(no, True),
                    **{field: new_text},
                )
                edited_ok = True
                break
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    edited_ok = True
                    break
            except Exception:
                log.exception("editing ready message failed")
    if not edited_ok:
        # پیام اصلی قابل ویرایش نبود (مثلاً پاک شده)؛ مثل قبل یه پیام جدا می‌فرستیم
        try:
            new_msg = await message.bot.send_message(
                READY_CHAT_ID, new_text, reply_markup=track_kb(no, True)
            )
            # شناسهٔ پیام جدید ذخیره می‌شه تا ویرایش‌های بعدی کد روی همین پیام انجام بشه
            await run_db(
                q_exec,
                "UPDATE invoices SET ready_msg_id = %s WHERE invoice_no = %s",
                (new_msg.message_id, no),
            )
        except Exception:
            log.exception("fallback ready message failed")
            try:
                await message.reply(new_text)
            except Exception:
                pass
    for mid in (prompt.message_id, message.message_id):
        try:
            await message.bot.delete_message(READY_CHAT_ID, mid)
        except Exception:
            pass


def ready_order_text(inv):
    """متن سفارش آماده‌شده برای گروه «آماده ارسال»، با مشخصات آماده‌کننده (برای ثبت کارکرد و مسئولیت)."""
    who = escape(inv.get("prep_by_name") or "—")
    if inv.get("prep_by"):
        who = f'<a href="tg://user?id={inv["prep_by"]}">{who}</a>'
    when = ""
    if inv.get("prep_done_at"):
        when = f"\n🕒 {jdate(inv['prep_done_at'])} — {jtime(inv['prep_done_at'])}"
    track = ""
    if inv.get("tracking_code"):
        track = f"\n{LINE}\n📮 کد پیگیری مرسوله: <code>{escape(inv['tracking_code'])}</code>"
    return (
        f"{staff_order_text(inv).replace('سفارش جدید', 'آماده ارسال', 1)}\n{LINE}\n"
        f"👷 آماده‌کننده: <b>{who}</b>{when}{track}"
    )


def club_order_text(inv):
    """متن سفارش ارسال‌شده برای کانال باشگاه: بدون دکمه، بدون تلفن و آدرس مشتری."""
    name, _ = MODELS.get(inv["model"], (inv["model"], 0))
    return (
        f"📦 <b>سفارش ارسال شد</b> — <code>{inv['invoice_no']}</code>\n{LINE}\n"
        f"{chr(10).join(staff_items_lines(inv))}\n"
        f"🎨 رنگ: <b>سفید</b>\n{LINE}\n"
        f"📮 کد پیگیری مرسوله: <code>{escape(inv['tracking_code'])}</code>"
    )


async def finalize_shipped(bot, inv):
    """بعد از ثبت کد پیگیری: سفارش کامل‌شده رو توی کانال باشگاه می‌ذاره و
    پیام سفارش + فایل‌های چاپ فاکتور رو از گروه «آماده ارسال» پاک می‌کنه.
    فقط اگه پست توی کانال موفق بود پاک می‌کنه (که سفارشی گم نشه). True یعنی همه‌چیز انجام شد."""
    if not CLUB_CHAT_ID or not inv.get("tracking_code"):
        return False
    no = inv["invoice_no"]
    text = club_order_text(inv)
    try:
        if inv.get("club_msg_id"):
            try:
                await bot.edit_message_text(chat_id=CLUB_CHAT_ID, message_id=inv["club_msg_id"], text=text)
            except TelegramBadRequest as e:
                if "not modified" not in str(e):
                    raise
        else:
            m = await bot.send_message(CLUB_CHAT_ID, text)
            await run_db(q_exec, "UPDATE invoices SET club_msg_id = %s WHERE invoice_no = %s", (m.message_id, no))
    except Exception as e:
        log.exception("club post failed for %s", no)
        if ADMIN_ID:
            try:
                await bot.send_message(
                    ADMIN_ID,
                    f"⚠️ سفارش {no} توی کانال باشگاه قرار نگرفت (پیام توی گروه آماده ارسال موند).\n"
                    f"{type(e).__name__}: {e}",
                )
            except Exception:
                pass
        return False
    ids = []
    if inv.get("ready_msg_id"):
        ids.append(int(inv["ready_msg_id"]))
    for x in (inv.get("print_msg_ids") or "").split(","):
        if x.strip().isdigit():
            ids.append(int(x))
    for mid in ids:
        try:
            await bot.delete_message(READY_CHAT_ID, mid)
        except Exception:
            log.warning("could not delete message %s in ready group", mid)
    await run_db(
        q_exec,
        "UPDATE invoices SET ready_msg_id = NULL, print_msg_ids = NULL WHERE invoice_no = %s",
        (no,),
    )
    return True


async def post_order_to_ready(bot, inv):
    """سفارش آماده‌شده رو به گروه «آماده ارسال» می‌فرسته. True یعنی با موفقیت رسید."""
    if not READY_CHAT_ID:
        return False
    try:
        text = ready_order_text(inv)
        path = model_photo(inv["model"])
        if path and len(text) <= 1000:
            try:
                msg = await bot.send_photo(
                    READY_CHAT_ID, _photo_input(path), caption=text, reply_markup=track_kb(inv["invoice_no"])
                )
                _remember_photo(path, msg)
                await run_db(q_exec, "UPDATE invoices SET ready_msg_id = %s WHERE invoice_no = %s", (msg.message_id, inv["invoice_no"]))
                return True
            except Exception:
                log.exception("ready photo send failed; falling back to text")
        msg = await bot.send_message(READY_CHAT_ID, text, reply_markup=track_kb(inv["invoice_no"]))
        await run_db(q_exec, "UPDATE invoices SET ready_msg_id = %s WHERE invoice_no = %s", (msg.message_id, inv["invoice_no"]))
        return True
    except Exception as e:
        log.exception("post_order_to_ready failed")
        if ADMIN_ID:
            try:
                await bot.send_message(
                    ADMIN_ID,
                    f"⚠️ سفارش {inv['invoice_no']} به گروه آماده ارسال نرسید و توی گروه پرسنل موند.\n"
                    f"{type(e).__name__}: {e}",
                )
            except Exception:
                pass
        return False


def _prep_update(no, new_status, expect_status, user_id, name, require_owner=False):
    """
    تغییر وضعیت به‌صورت اتمیک: فقط وقتی انجام می‌شه که وضعیت فعلی همون expect_status باشه.
    اگه دو نفر هم‌زمان بزنن، دیتابیس فقط یه UPDATE رو موفق می‌کنه (rowcount=1)، بقیه ۰ می‌گیرن.
    """
    def work(cur):
        sql = "UPDATE invoices SET prep_status = %s"
        params = [new_status]
        if new_status == "preparing":
            sql += ", prep_by = %s, prep_by_name = %s, prep_started_at = now()"
            params += [user_id, name]
        elif new_status == "new":
            sql += ", prep_by = NULL, prep_by_name = NULL, prep_started_at = NULL"
        sql += " WHERE invoice_no = %s AND status = 'paid' AND prep_status = %s"
        params += [no, expect_status]
        if require_owner:
            sql += " AND prep_by = %s"
            params.append(user_id)
        cur.execute(sql, params)
        return cur.rowcount == 1

    return tx(work)


async def _refresh_staff_msg(call, no):
    inv = (await run_db(get_invoice, no))
    if inv is None:
        return
    try:
        if call.message.photo:
            await call.message.edit_caption(caption=staff_full_text(inv), reply_markup=staff_kb(inv))
        else:
            await call.message.edit_text(staff_full_text(inv), reply_markup=staff_kb(inv))
    except TelegramBadRequest:
        pass  # message is not modified


def _staff_ok(call):
    return call.message is not None and call.message.chat.id in staff_chats()


@dp.callback_query(F.data.startswith("pstart:"))
async def prep_start(call: CallbackQuery):
    if not _staff_ok(call):
        await call.answer()
        return
    no = int(call.data.split(":", 1)[1])
    name = call.from_user.full_name or "پرسنل"
    if (await run_db(_prep_update, no, "preparing", "new", call.from_user.id, name)):
        await call.answer("این سفارش برای شما قفل شد ✅")
    else:
        inv = (await run_db(get_invoice, no))
        owner = (inv or {}).get("prep_by_name") or "یکی دیگه"
        await call.answer(f"🔒 این سفارش رو {owner} برداشته؛ سراغ فاکتور دیگه برو.", show_alert=True)
    await _refresh_staff_msg(call, no)


@dp.callback_query(F.data.startswith("pdone:"))
async def prep_done(call: CallbackQuery):
    if not _staff_ok(call):
        await call.answer()
        return
    no = int(call.data.split(":", 1)[1])
    inv = (await run_db(get_invoice, no))
    is_owner = inv is not None and inv.get("prep_by") == call.from_user.id
    if not (is_owner or (ADMIN_ID and call.from_user.id == ADMIN_ID)):
        await call.answer("⛔️ فقط کسی که این سفارش رو برداشته می‌تونه تأیید کنه.", show_alert=True)
        return
    def work(cur):
        cur.execute(
            "UPDATE invoices SET prep_status = 'done', prep_done_at = now()"
            " WHERE invoice_no = %s AND prep_status = 'preparing'",
            (no,),
        )
        return cur.rowcount == 1
    if not (await run_db(tx, work)):
        await call.answer("این سفارش دیگه در حال آماده‌سازی نیست.", show_alert=True)
        await _refresh_staff_msg(call, no)
        return
    await call.answer("📦 ثبت شد: آماده ارسال")
    done_inv = (await run_db(get_invoice, no))
    # اول به گروه «آماده ارسال» می‌فرستیم؛ فقط اگه رسید از گروه پرسنل حذف می‌شه، تا سفارشی گم نشه
    if done_inv is not None and await post_order_to_ready(call.bot, done_inv):
        try:
            await call.message.delete()
            return
        except Exception:
            log.exception("could not delete staff message")
    await _refresh_staff_msg(call, no)


@dp.callback_query(F.data.startswith("prel:"))
async def prep_release(call: CallbackQuery):
    if not _staff_ok(call):
        await call.answer()
        return
    no = int(call.data.split(":", 1)[1])
    inv = (await run_db(get_invoice, no))
    is_owner = inv is not None and inv.get("prep_by") == call.from_user.id
    if not (is_owner or (ADMIN_ID and call.from_user.id == ADMIN_ID)):
        await call.answer("⛔️ فقط کسی که این سفارش رو برداشته می‌تونه رهاش کنه.", show_alert=True)
        return
    def work(cur):
        cur.execute(
            "UPDATE invoices SET prep_status = 'new', prep_by = NULL, prep_by_name = NULL, prep_started_at = NULL"
            " WHERE invoice_no = %s AND prep_status = 'preparing'",
            (no,),
        )
        return cur.rowcount == 1
    (await run_db(tx, work))
    await call.answer("سفارش دوباره آزاد شد")
    await _refresh_staff_msg(call, no)


@dp.callback_query(F.data.startswith("adm:"))
async def admin_decision(call: CallbackQuery):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        await call.answer("⛔️", show_alert=True)
        return
    _, action, no = call.data.split(":")
    inv = (await run_db(get_invoice, int(no)))
    if inv is None or inv["status"] != "reviewing":
        await call.answer("این فیش قبلاً بررسی شده.", show_alert=True)
        return
    old = call.message.html_text or ""
    if action == "ok":
        (await run_db(set_status, inv["invoice_no"], "paid"))
        mark = "✅ <b>تأیید شد</b>"
    else:
        (await run_db(set_status, inv["invoice_no"], "rejected"))
        mark = "❌ <b>رد شد</b>"
    try:
        await call.message.edit_caption(caption=f"{old}\n\n{mark}", reply_markup=None)
    except Exception:
        pass
    if action == "ok":
        # اول گروه پرسنل؛ حتی اگه پیام مشتری نرسه، سفارش گم نشه
        await post_order_to_staff(call.bot, inv["invoice_no"])
    try:
        if action == "ok":
            await send_success(inv["user_id"], inv["invoice_no"], bot=call.bot)
        else:
            await purge(call.bot, inv["user_id"])
            await call.bot.send_message(
                inv["user_id"],
                f"❌ فیش ارسالی برای فاکتور {inv['invoice_no']} تأیید نشد.\n"
                "اگه واریز انجام شده، لطفاً با پشتیبانی در تماس باش.",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="📞 پشتیبانی", url=SUPPORT_URL)],
                        [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")],
                    ]
                ),
            )
    except Exception:
        await call.message.answer("⚠️ پیام به مشتری ارسال نشد (شاید ربات رو بلاک کرده).")
    await call.answer()


@dp.callback_query(F.data.startswith("paywallet:"))
async def pay_wallet(call: CallbackQuery, state: FSMContext):
    no = call.data.split(":", 1)[1]
    inv = (await run_db(own_invoice, no, call.from_user.id))
    if inv is None:
        await call.answer("این فاکتور دیگه معتبر نیست.", show_alert=True)
        return
    no = inv["invoice_no"]
    if not await show_payment(call, no, only_if_changed=True):
        await call.answer()
        return
    balance = (await run_db(get_balance, call.from_user.id))
    paid = False if balance < inv["total"] else (await run_db(pay_with_wallet, no, call.from_user.id, inv["total"]))
    if paid == "nostock":
        await show_payment(call, no)
        await call.answer()
        return
    if not paid:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="💳 کارت به کارت", callback_data=f"paycard:{no}")],
                [InlineKeyboardButton(text="💰 افزایش موجودی", callback_data=f"wallet_add_pay:{no}")],
                nav_row(f"pay:{no}", f"invmain:{no}"),
            ]
        )
        await show(
            call,
            "❌ <b>موجودی کیف پول کافی نیست</b>\n"
            f"{LINE}\n"
            f"💰 موجودی شما: {fa(balance)} تومن\n"
            f"💰 مبلغ فاکتور: {fa(inv['total'])} تومن\n"
            f"{LINE}\n"
            "می‌تونی با کارت به کارت پرداخت کنی.",
            kb,
        )
        await call.answer()
        return
    await state.clear()
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await send_success(None, no, message=call.message)
    await post_order_to_staff(call.bot, no)
    if ADMIN_ID:
        try:
            with keeping():
                await call.bot.send_message(
                    ADMIN_ID,
                    f"🛎 <b>سفارش جدید (پرداخت از کیف پول)</b>\n{LINE}\n" + order_details((await run_db(get_invoice, no))),
                )
        except Exception:
            pass
    await call.answer()


@dp.message(Command("addcredit"))
async def add_credit_cmd(message: Message, command: CommandObject):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    parts = (command.args or "").split()
    uid = to_int(parts[0]) if len(parts) == 2 else None
    amount = to_int(parts[1]) if len(parts) == 2 else None
    if uid is None or amount is None or amount <= 0:
        await err(message, "فرمت: /addcredit آیدی_عددی_مشتری مبلغ_به_تومن\nمثال: /addcredit 123456789 500000")
        return
    balance = (await run_db(add_credit, uid, amount))
    await err(message, f"✅ {fa(amount)} تومن اعتبار اضافه شد.\n💰 موجودی جدید: {fa(balance)} تومن")
    try:
        await message.bot.send_message(uid, f"🎁 {fa(amount)} تومن اعتبار به کیف پولت اضافه شد.")
    except Exception:
        pass


def stock_report():
    lines = ["📦 <b>موجودی انبار</b>", LINE]
    for key in STOCK_MODELS:
        left = stock_available(key)
        lines.append(f"{MODELS[key][0]}: " + ("♾ بدون محدودیت" if left is None else f"<b>{fa(left)}</b> عدد"))
    lines += [
        LINE,
        "ℹ️ مدل‌های عمده از موجودی همون مدل تکی کم می‌کنن.\n"
        f"فاکتورِ باز از لحظهٔ ساخت تا {fa(INVOICE_DEADLINE_MIN)} دقیقه موجودی رو رزرو نگه می‌داره؛ "
        "فاکتورهای در حال بررسی و پرداخت‌شده همیشه کم می‌شن.",
    ]
    return "\n".join(lines)


STOCK_ALIASES = {"پرو": "pro", "پرومکس": "promax", "پرمیوم": "premium"}


def stock_apply(base, n, mode):
    """mode: add = اضافه | sub = کم کردن | set = «از الان n عدد موجوده».
    خروجی: (وضعیت، باقی‌مونده) — وضعیت: ok / unlimited / short"""

    def work(cur):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (STOCK_LOCK,))
        used = _stock_used(cur, base)
        cur_qty = _stock_row(cur, base)
        if mode == "sub":
            if cur_qty is None:
                return "unlimited", None
            left = max(0, cur_qty - used)
            if n > left:
                return "short", left
            new = cur_qty - n
        elif mode == "add":
            new = (used if cur_qty is None else max(cur_qty, used)) + n
        else:
            new = used + n
        cur.execute(
            "INSERT INTO stock (model, qty) VALUES (%s, %s)"
            " ON CONFLICT (model) DO UPDATE SET qty = EXCLUDED.qty",
            (base, new),
        )
        return "ok", new - used

    return tx(work)


# ---- پنل ساده: /stock رو بزن، مدل رو انتخاب کن، فقط عدد بفرست
class StockAdd(StatesGroup):
    qty = State()


def stock_models_kb():
    rows = [[InlineKeyboardButton(text=MODELS[k][0], callback_data=f"stk:{k}")] for k in STOCK_MODELS]
    rows.append(menu_kb().inline_keyboard[0])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.startswith("stk:"))
async def stock_pick(call: CallbackQuery, state: FSMContext):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        await call.answer()
        return
    key = call.data.split(":", 1)[1]
    if key == "menu":
        await state.clear()
        await show(call, (await run_db(stock_report, )) + "\n\n👇 مدلی که می‌خوای موجودیش رو تغییر بدی انتخاب کن:", stock_models_kb())
        await call.answer()
        return
    if key not in STOCK_MODELS:
        await call.answer()
        return
    await state.set_state(StockAdd.qty)
    await state.update_data(stock_model=key)
    await call.message.answer(
        f"📦 <b>{MODELS[key][0]}</b>\n"
        f"{LINE}\n"
        "تعداد جدید رو بفرست:\n\n"
        "➕ فقط عدد = اضافه به موجودی\n"
        "مثال: <code>50</code>\n\n"
        "➖ عدد و بعدش down = کم کردن از موجودی\n"
        "مثال: <code>50 down</code>\n\n"
        "(برای انصراف دوباره /stock رو بزن)"
    )
    await call.answer()


@dp.message(StockAdd.qty)
async def stock_qty(message: Message, state: FSMContext):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    m = re.fullmatch(r"\s*([0-9۰-۹٠-٩]+)\s*(down|dn|کم)?\s*", (message.text or "").lower())
    n = to_int(m.group(1)) if m else None
    if n is None or n < 1 or n > 1_000_000:
        await err(message, "فقط عدد بفرست؛ مثلاً 50 برای اضافه کردن یا 50 down برای کم کردن")
        return
    data = await state.get_data()
    base = data.get("stock_model")
    if base not in STOCK_MODELS:
        await state.clear()
        return
    status, left = (await run_db(stock_apply, base, n, "sub" if m.group(2) else "add"))
    if status == "unlimited":
        await err(message, "این مدل الان «بدون محدودیت» هست و چیزی برای کم کردن نداره. اول با یه عدد ساده موجودیش رو تعیین کن.")
        return
    if status == "short":
        await err(message, f"فقط {left} عدد موجودی داره؛ بیشتر از این نمی‌شه کم کرد.")
        return
    await state.clear()
    await message.answer((await run_db(stock_report, )), reply_markup=stock_models_kb())


# ---------------------------------------------------------------- کیف پول
WALLET_MIN = 50_000  # تومن
WALLET_MAX = 10_000_000


class Wallet(StatesGroup):
    amount = State()
    receipt = State()


def touch_user(uid):
    q_exec(
        "INSERT INTO users (user_id, created_at)"
        " VALUES (%s, COALESCE((SELECT MIN(created_at) FROM invoices WHERE user_id = %s), now()))"
        " ON CONFLICT (user_id) DO NOTHING",
        (uid, uid),
    )


def create_topup(uid, amount):
    row = q_one("INSERT INTO topups (user_id, amount) VALUES (%s, %s) RETURNING id", (uid, amount))
    return row["id"]


def topup_get(tid, uid, statuses):
    try:
        row = q_one("SELECT * FROM topups WHERE id = %s", (int(tid),))
    except (TypeError, ValueError):
        return None
    if row is None or row["user_id"] != uid or row["status"] not in statuses:
        return None
    return row


def wallet_text(user, status):
    uid = user.id
    touch_user(uid)
    since = q_one("SELECT created_at FROM users WHERE user_id = %s", (uid,))
    member = get_member(uid)
    paid = q_one("SELECT COUNT(*) AS n FROM invoices WHERE user_id = %s AND status = 'paid'", (uid,))
    now = datetime.now(timezone.utc)
    phone = escape(member["phone"]) if member else "🔴 ارسال نشده است 🔴"
    group = "👑 عضو باشگاه VIP" if status == "active" else "عادی"
    return (
        f"🗂 <b>اطلاعات حساب کاربری شما:</b>\n"
        f"{LINE}\n"
        f"🆔 شناسه کاربری: <code>{uid}</code>\n"
        f"👤 نام: {escape(user.full_name or '—')}\n"
        f"📞 شماره تماس: {phone}\n"
        f"🕒 زمان ثبت نام: {jdate(since['created_at'])} {jtime(since['created_at'])}\n"
        f"💰 موجودی: <b>{fa(get_balance(uid))} تومان</b>\n"
        f"🛍 تعداد سفارش‌های پرداخت‌شده: {fa(int(paid['n']))} عدد\n"
        f"👑 گروه کاربری: {group}\n"
        f"{LINE}\n"
        f"📅 {jdate(now)} → ⏰ {jtime(now)}"
    )


def wallet_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🎁 کد هدیه", callback_data="walletgift"),
                InlineKeyboardButton(text="💰 افزایش موجودی", callback_data="wallet_add"),
            ],
            [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")],
        ]
    )


def wallet_back_kb(to="wallet"):
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="↩️ بازگشت", callback_data=to)]]
    )


@dp.callback_query(F.data == "wallet")
async def wallet_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    status = await club_status(call.bot, call.from_user.id)
    await show(call, (await run_db(wallet_text, call.from_user, status)), wallet_kb())
    await call.answer()


@dp.callback_query((F.data == "wallet_add") | F.data.startswith("wallet_add_pay"))
async def wallet_add(call: CallbackQuery, state: FSMContext):
    back = "wallet"
    if call.data.startswith("wallet_add_pay:"):
        no = call.data.split(":", 1)[1]
        if no.isdigit():
            back = f"pay:{no}"
    await state.set_state(Wallet.amount)
    await state.update_data(back=back)
    await show(
        call,
        "💵 <b>مبلغ را به تومان وارد کنید:</b>\n"
        f"✅ حداقل مبلغ {fa(WALLET_MIN)} و حداکثر مبلغ {fa(WALLET_MAX)} تومان می‌باشد",
        wallet_back_kb(back),
    )
    await call.answer()


@dp.message(Wallet.amount, F.text)
async def wallet_receive_amount(message: Message, state: FSMContext):
    back = (await state.get_data()).get("back", "wallet")
    raw = message.text.strip().translate(EN_DIGITS)
    for ch in ",٬، ":
        raw = raw.replace(ch, "")
    amount = to_int(raw) if len(raw) <= 12 else None
    if amount is None:
        await err(message, "❌ لطفاً فقط مبلغ رو به‌صورت عدد بفرست، مثلاً 1000000", reply_markup=wallet_back_kb(back))
        return
    if not (WALLET_MIN <= amount <= WALLET_MAX):
        await err(
            message,
            f"❌ مبلغ باید بین {fa(WALLET_MIN)} تا {fa(WALLET_MAX)} تومان باشه.",
            reply_markup=wallet_back_kb(back),
        )
        return
    tid = (await run_db(create_topup, message.from_user.id, amount))
    await state.clear()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 کارت به کارت", callback_data=f"wcard:{tid}")],
            [InlineKeyboardButton(text="❌ بستن لیست", callback_data="wallet")],
        ]
    )
    await message.answer(
        f"💵 <b>روش پرداخت خود را انتخاب نمایید</b>\n💰 مبلغ: <b>{fa(amount)} تومان</b>",
        reply_markup=kb,
    )


@dp.message(Wallet.amount)
async def wallet_amount_wrong(message: Message, state: FSMContext):
    back = (await state.get_data()).get("back", "wallet")
    await err(message, "❌ لطفاً مبلغ رو به‌صورت عدد بفرست.", reply_markup=wallet_back_kb(back))


@dp.callback_query(F.data.startswith("wcard:"))
async def wallet_card(call: CallbackQuery, state: FSMContext):
    await state.clear()
    t = (await run_db(topup_get, call.data.split(":", 1)[1], call.from_user.id, ("pending", "awaiting_receipt")))
    if t is None:
        await call.answer("این درخواست دیگه معتبر نیست.", show_alert=True)
        return
    amount = int(t["amount"])
    text = en(
        "💳 <b>پرداخت از طریق کارت به کارت</b>\n\n"
        "لطفاً مبلغ زیر رو دقیقاً به کارت زیر واریز کن:\n\n"
        f"🏦 بانک: {CARD_BANK}\n"
        f"👤 به نام: <b>{CARD_OWNER}</b>\n"
        f"💳 شماره کارت:\n{CARD_NUMBER}\n\n"
        f"💰 مبلغ: <b>{amount * 10:,} ریال</b>\n\n"
        "بعد از واریز، روی «ارسال رسید» بزن و عکس فیش رو بفرست.\n"
        f"⏳ مهلت واریز و ارسال فیش: {PAY_DEADLINE_MIN} دقیقه — بعد از اتمام مهلت، درخواست شارژ لغو می‌شه.\n"
        "✅ بعد از ارسال فیش دیگه محدودیت زمانی نداری."
    )
    rows = []
    if CopyTextButton is not None:
        rows.append(
            [
                InlineKeyboardButton(text="📋 کپی شماره کارت", copy_text=CopyTextButton(text=CARD_NUMBER)),
                InlineKeyboardButton(text="📋 کپی مبلغ", copy_text=CopyTextButton(text=str(amount * 10))),
            ]
        )
    rows.append([InlineKeyboardButton(text="✅ پرداخت کردم | ارسال رسید", callback_data=f"wsend:{t['id']}")])
    rows.append([InlineKeyboardButton(text="↩️ بازگشت", callback_data="wallet")])
    await show(call, text, InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data.startswith("wsend:"))
async def wallet_send(call: CallbackQuery, state: FSMContext):
    t = (await run_db(topup_get, call.data.split(":", 1)[1], call.from_user.id, ("pending", "awaiting_receipt")))
    if t is None:
        await call.answer("این درخواست دیگه معتبر نیست.", show_alert=True)
        return
    (await run_db(q_exec, "UPDATE topups SET status = 'awaiting_receipt' WHERE id = %s AND status = 'pending'", (t["id"],)))
    await state.set_state(Wallet.receipt)
    await state.update_data(topup=t["id"])
    await show(
        call,
        f"📸 <b>ارسال رسید</b>\n{LINE}\nعکس فیش واریزی (یا متن کامل رسید) رو همین‌جا بفرست.",
        wallet_back_kb(f"wcard:{t['id']}"),
    )
    await call.answer()


@dp.message(Wallet.receipt, F.photo | F.document | (F.text & ~F.text.startswith("/")))
async def wallet_receipt(message: Message, state: FSMContext):
    data = await state.get_data()
    t = (await run_db(topup_get, data.get("topup"), message.from_user.id, ("awaiting_receipt",)))
    if t is None:
        await state.clear()
        await message.answer(INVALID_TEXT, reply_markup=(await run_db(main_menu, message.from_user.id)))
        return
    if not ADMIN_ID:
        await err(message, "⚠️ مشکل فنی پیش اومد. لطفاً با پشتیبانی تماس بگیر.")
        return
    if message.document and not (message.document.mime_type or "").lower().startswith("image/"):
        await err(message, "📸 لطفاً فیش رو به صورت عکس یا اسکرین‌شات بفرست.", reply_markup=support_kb())
        return
    if message.text and (len(message.text.strip()) < 6 or not re.search(r"[\d۰-۹]", message.text)):
        await err(message, "🧾 لطفاً عکس فیش یا متن کامل رسید (شامل مبلغ و ساعت یا شماره پیگیری) رو بفرست.")
        return
    if (await run_db(q_exec, "UPDATE topups SET status = 'reviewing' WHERE id = %s AND status = 'awaiting_receipt'", (t["id"],))) != 1:
        await state.clear()
        return
    uname = message.from_user.username
    caption = (
        f"💰 <b>فیش افزایش موجودی</b>\n{LINE}\n"
        f"🔖 شناسه درخواست: <code>{t['id']}</code>\n"
        f"💰 مبلغ: <b>{fa(int(t['amount']))} تومان</b>\n"
        f"👤 {escape(message.from_user.full_name or '—')}\n"
        f"🆔 آیدی تلگرام: <code>{message.from_user.id}</code>"
        + (f"\n🔗 @{escape(uname)}" if uname else "")
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ تایید", callback_data=f"wadm:ok:{t['id']}"),
                InlineKeyboardButton(text="❌ رد", callback_data=f"wadm:no:{t['id']}"),
            ]
        ]
    )
    try:
        with keeping():
            await send_receipt_to_admin(message, caption, kb)
    except Exception:
        (await run_db(q_exec, "UPDATE topups SET status = 'awaiting_receipt' WHERE id = %s", (t["id"],)))
        await err(message, "⚠️ ارسال فیش انجام نشد. لطفاً دوباره بفرست یا با پشتیبانی تماس بگیر.")
        return
    await state.clear()
    await message.answer(
        "✅ فیش شما دریافت شد و در حال بررسیه.\nنتیجه همین‌جا بهت اعلام می‌شه.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="💰 کیف پول", callback_data="wallet")],
                [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")],
            ]
        ),
    )


@dp.message(Wallet.receipt)
async def wallet_receipt_wrong(message: Message):
    await err(message, "📸 لطفاً عکس فیش واریزی یا متن رسید رو بفرست.", reply_markup=wallet_back_kb())


@dp.callback_query(F.data.startswith("wadm:"))
async def wallet_admin(call: CallbackQuery):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        await call.answer("⛔️", show_alert=True)
        return
    _, action, tid = call.data.split(":")
    t = (await run_db(q_one, "SELECT * FROM topups WHERE id = %s", (int(tid),)))
    new = "paid" if action == "ok" else "rejected"
    if t is None or (await run_db(q_exec, 
        "UPDATE topups SET status = %s WHERE id = %s AND status = 'reviewing'", (new, t["id"])
    )) != 1:
        await call.answer("این فیش قبلاً بررسی شده.", show_alert=True)
        return
    uid, amount = t["user_id"], int(t["amount"])
    balance = (await run_db(add_credit, uid, amount)) if action == "ok" else None
    mark = "✅ <b>تأیید شد</b>" if action == "ok" else "❌ <b>رد شد</b>"
    old = call.message.html_text or ""
    try:
        await call.message.edit_caption(caption=f"{old}\n\n{mark}", reply_markup=None)
    except Exception:
        try:
            await call.message.edit_text(f"{old}\n\n{mark}", reply_markup=None)
        except Exception:
            pass
    try:
        await purge(call.bot, uid)
        if action == "ok":
            text = f"✅ مبلغ {fa(amount)} تومان به کیف پولت اضافه شد.\n💰 موجودی جدید: <b>{fa(balance)} تومان</b>"
        else:
            text = (
                f"❌ فیش ارسالی برای افزایش موجودی ({fa(amount)} تومان) تأیید نشد.\n"
                "اگه واریز انجام شده، لطفاً با پشتیبانی در تماس باش."
            )
        await call.bot.send_message(
            uid,
            text,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="💰 کیف پول", callback_data="wallet")],
                    [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="main")],
                ]
            ),
        )
    except Exception:
        await call.message.answer("⚠️ پیام به مشتری ارسال نشد (شاید ربات رو بلاک کرده).")
    await call.answer()


# ---------------------------------------------------------------- باشگاه مشتریان
def club_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👑 ورود به کانال کلاب ویهانی", url=CLUB_URL)],
            [InlineKeyboardButton(text="🏠 منوی اصلی", callback_data="main")],
        ]
    )


def club_welcome_text():
    return CLUB_TEXT


def norm_contact_phone(raw):
    d = (raw or "").translate(EN_DIGITS).replace("+", "").replace(" ", "").replace("-", "")
    if d.startswith("98") and len(d) == 12:
        d = "0" + d[2:]
    return d


@dp.callback_query(F.data == "vip_club")
async def vip_club(call: CallbackQuery, state: FSMContext):
    await state.clear()
    if (await run_db(get_member, call.from_user.id)):
        await show(call, club_welcome_text(), club_kb())
        await call.answer()
        return
    await state.set_state(Club.contact)
    try:
        await call.message.delete()
    except Exception:
        pass
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=CLUB_SHARE_BTN, request_contact=True)],
            [KeyboardButton(text=CLUB_CANCEL_BTN)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await call.message.answer(
        f"💎 <b>{CLUB_BTN}</b>\n{LINE}\n"
        "برای عضویت، با دکمهٔ پایین شمارهٔ موبایل خودت رو بفرست.",
        reply_markup=kb,
    )
    await call.answer()


@dp.message(Club.contact, F.contact)
async def club_receive_contact(message: Message, state: FSMContext):
    c = message.contact
    if c.user_id != message.from_user.id:
        await err(message, "❌ فقط شمارهٔ خودت قابل قبوله. لطفاً با دکمهٔ «ارسال شماره من» بفرست.")
        return
    phone = norm_contact_phone(c.phone_number)
    if not phone:
        await err(message, "❌ شماره معتبر نبود. دوباره تلاش کن.")
        return
    (await run_db(save_member, message.from_user.id, phone))
    await state.clear()
    await message.answer("✅ شمارهٔ شما ثبت شد.", reply_markup=ReplyKeyboardRemove())
    await message.answer(club_welcome_text(), reply_markup=club_kb())


@dp.message(Club.contact, F.text == CLUB_CANCEL_BTN)
async def club_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("باشه 👌", reply_markup=ReplyKeyboardRemove())
    await message.answer(MAIN_TEXT, reply_markup=(await run_db(main_menu, message.from_user.id)))


@dp.message(Club.contact)
async def club_wrong_input(message: Message):
    await err(message, "📱 لطفاً با دکمهٔ «ارسال شماره من» شمارهٔ خودت رو بفرست.")


@dp.callback_query(F.data == "campaigns")
async def campaigns(call: CallbackQuery, state: FSMContext):
    await state.clear()
    status = await club_status(call.bot, call.from_user.id)
    if status == "active":
        text = CAMPAIGNS_TEXT
        holds = await run_db(active_holds)
        if holds:
            text += "\n\n🔥 <b>همین الان فقط برای اعضا:</b>\n" + "\n".join(
                f"• {MODELS[h['model']][0]} — برای بقیه از ساعت {jtime(h['members_only_until'])[:5]}"
                for h in holds
                if h["model"] in MODELS
            )
        await show(call, text, InlineKeyboardMarkup(inline_keyboard=[nav_row("main")]))
    elif status == "left":
        await show(call, CLUB_LEFT_TEXT, club_kb())
    elif status == "none":
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=CLUB_BTN, callback_data="vip_club")],
                nav_row("main"),
            ]
        )
        await show(
            call,
            "🔥 <b>می‌خوای همیشه یه قدم جلوتر از بقیه باشی؟</b>\n"
            "اعضای کلاب ویهانی ۴ ساعت زودتر از همه به موجودی کمپین‌ها دسترسی دارن و از خرید ۳ عدد به بالا "
            "۵٪ مبلغ به کیف پولشون برمی‌گرده. 👑\n"
            "برای عضویت، دکمهٔ زیر رو بزن.",
            kb,
        )
    else:
        await show(
            call,
            "⚠️ الان امکان بررسی عضویت نیست. کمی بعد دوباره امتحان کن.",
            InlineKeyboardMarkup(inline_keyboard=[nav_row("main")]),
        )
    await call.answer()


# ---------------------------------------------------------------- پیگیری
TRACK_LIST_SQL = (
    "SELECT invoice_no, model, qty, status, prep_status, tracking_code, created_at FROM invoices"
    " WHERE user_id = %s AND status IN ('paid', 'reviewing') ORDER BY created_at DESC, seq DESC LIMIT 10"
)


def track_stage_lines(inv):
    """مراحل سفارش با ✅ (انجام شد) / 🟡 (الان) / ⚪ (بعداً)."""
    bulk = is_bulk(inv["model"])
    team = "تیم سفارش‌های عمده" if bulk else "تیم سفارش‌های تکی"
    if inv["status"] == "reviewing":
        cur = 0
    elif inv.get("tracking_code"):
        cur = 4
    elif inv.get("prep_status") == "done":
        cur = 3
    elif inv.get("prep_status") == "preparing":
        cur = 2
    else:
        cur = 1
    labels = [
        "پرداخت و تأیید فیش",
        f"در صف آماده‌سازی ({team})",
        "در حال آماده‌سازی و بسته‌بندی",
        "آماده ارسال به پست",
        "تحویل پست شد",
    ]
    lines = []
    for i, label in enumerate(labels):
        icon = "✅" if i < cur or (i == cur == 4) else ("🟡" if i == cur else "⚪")
        lines.append(f"{icon} {label}")
    return lines


def track_invoice_text(inv):
    name = MODELS.get(inv["model"], (inv["model"],))[0]
    lines = [
        "🔍 <b>پیگیری سفارش</b>",
        LINE,
        f"🔖 شناسه فاکتور: <code>{inv['invoice_no']}</code>",
        f"📦 {item_summary(inv)} — رنگ سفید",
        f"📅 تاریخ ثبت: {jdate(inv['created_at'])}",
        f"👤 {escape(inv['full_name'] or '—')}",
        f"📍 {escape(inv['address'] or '—')}",
        LINE,
        *track_stage_lines(inv),
    ]
    if inv.get("tracking_code"):
        # کد پیگیری آخرین گزینهٔ لیست مراحله، درست زیر «تحویل پست شد»
        lines.append(f"📮 کد پیگیری مرسوله: <code>{escape(inv['tracking_code'])}</code>")
    return "\n".join(lines)


def track_invoice_kb(inv, multi):
    # این صفحه فقط برای اطلاع مشتری از وضعیت سفارشه؛ دکمهٔ لینک/کپی نداره
    return InlineKeyboardMarkup(inline_keyboard=[nav_row("track" if multi else "main")])


@dp.callback_query(F.data == "track")
async def track(call: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await run_db(q_all, TRACK_LIST_SQL, (call.from_user.id,))
    if not rows:
        await show(
            call,
            "🔍 <b>پیگیری سفارش</b>\n"
            f"{LINE}\n"
            "هنوز سفارش پرداخت‌شده‌ای نداری.",
            InlineKeyboardMarkup(inline_keyboard=[nav_row("main")]),
        )
        await call.answer()
        return
    if len(rows) == 1:
        inv = await run_db(get_invoice, rows[0]["invoice_no"])
        await show(call, track_invoice_text(inv), track_invoice_kb(inv, False))
        await call.answer()
        return
    kb_rows = []
    for r in rows:
        name = MODELS.get(r["model"], (r["model"],))[0]
        mark = "📮" if r.get("tracking_code") else ("📦" if r.get("prep_status") == "done" else "🧑‍💻")
        kb_rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark} {name} × {fa(r['qty'])} | {short_jdate(r['created_at'])} | {r['invoice_no']}",
                    callback_data=f"trk:{r['invoice_no']}",
                )
            ]
        )
    kb_rows.append(nav_row("main"))
    await show(
        call,
        "🔍 <b>پیگیری سفارش</b>\n"
        f"{LINE}\n"
        "کدوم سفارش رو می‌خوای پیگیری کنی؟ 👇\n"
        "📮 تحویل پست شده | 📦 آماده ارسال | 🧑‍💻 در حال آماده‌سازی",
        InlineKeyboardMarkup(inline_keyboard=kb_rows),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("trk:"))
async def track_one(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        no = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer()
        return
    inv = await run_db(get_invoice, no)
    if inv is None or inv["user_id"] != call.from_user.id or inv["status"] not in ("paid", "reviewing"):
        await call.answer("این سفارش پیدا نشد.", show_alert=True)
        return
    n = await run_db(q_one, "SELECT COUNT(*) AS n FROM invoices WHERE user_id = %s AND status IN ('paid', 'reviewing')", (call.from_user.id,))
    await show(call, track_invoice_text(inv), track_invoice_kb(inv, int(n["n"]) > 1))
    await call.answer()


# ---------------------------------------------------------------- آخرین فاکتور موفق
VPN_NOTE = "⚠️ نکته: برای دسترسی به سامانه رهگیری، فیلترشکن خود را خاموش کنید."


def ship_stage_label(inv):
    if inv.get("tracking_code"):
        return "📮 تحویل پست شد"
    if inv.get("prep_status") == "done":
        return "📦 آماده ارسال به پست"
    if inv.get("prep_status") == "preparing":
        return "🧑‍💻 در حال آماده‌سازی و بسته‌بندی"
    return "⏳ در صف آماده‌سازی"


@dp.callback_query(F.data == "lastinv")
async def last_paid_invoice(call: CallbackQuery, state: FSMContext):
    """آخرین فاکتور پرداخت‌شدهٔ مشتری با همهٔ مشخصات."""
    await state.clear()
    row = await run_db(
        q_one,
        "SELECT invoice_no FROM invoices WHERE user_id = %s AND status = 'paid'"
        " ORDER BY paid_at DESC NULLS LAST, created_at DESC, seq DESC LIMIT 1",
        (call.from_user.id,),
    )
    inv = await run_db(get_invoice, row["invoice_no"]) if row else None
    if inv is None:
        await show(
            call,
            "🧾 <b>آخرین فاکتور موفق</b>\n"
            f"{LINE}\n"
            "شما هیچ سفارش موفقی ثبت نکردین.\n"
            "لطفاً یک سفارش ثبت کنین 🛍",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="🛍 خرید تکی", callback_data="buy_single"),
                        InlineKeyboardButton(text="📦 خرید عمده", callback_data="buy_bulk"),
                    ],
                    menu_kb().inline_keyboard[0],
                ]
            ),
        )
        await call.answer()
        return
    text = (
        invoice_text(inv)
        + f"\n📅 تاریخ ثبت: {jdate(inv['created_at'])}"
        + f"\n🚚 وضعیت ارسال: {ship_stage_label(inv)}"
        + f"\n{LINE}"
        + f"\n👤 گیرنده: {escape(inv['full_name'] or '—')}"
        + f"\n📞 شماره تماس: {escape(inv['phone'] or '—')}"
        + f"\n📍 آدرس: {escape(inv['address'] or '—')}"
        + f"\n📮 کدپستی: {escape(inv['postal'] or '—')}"
        + (f"\n{LINE}\n{VPN_NOTE}" if inv.get("tracking_code") else "")
    )
    rows = []
    if inv.get("tracking_code"):
        rows += track_url_rows(inv["tracking_code"])
    rows.append([InlineKeyboardButton(text="🖼 دریافت تصویر فاکتور", callback_data=f"invpic:{inv['invoice_no']}")])
    if inv["model"] in MODELS:
        rows.append([InlineKeyboardButton(text="🔁 سفارش مجدد", callback_data=f"reorder:{inv['invoice_no']}:l")])
    rows.append([InlineKeyboardButton(text="📋 فاکتورهای من", callback_data="myinv:0")])
    rows.append(menu_kb().inline_keyboard[0])
    await show(call, text, InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data.startswith("invpic:"))
async def invoice_pic_cb(call: CallbackQuery):
    """تصویر فاکتور پرداخت‌شده رو دوباره می‌فرسته."""
    inv = await run_db(own_invoice, call.data.split(":", 1)[1], call.from_user.id, ("paid",))
    if inv is None:
        await call.answer("این فاکتور پیدا نشد.", show_alert=True)
        return
    await call.answer("⏳ در حال ساخت فاکتور...")
    pic = await invoice_image(inv)
    if pic is None:
        await call.message.answer("⚠️ ساخت تصویر فاکتور الان ممکن نیست. با پشتیبانی تماس بگیر.", reply_markup=support_kb())
        return
    with keeping():
        await call.message.answer_photo(pic, caption=invoice_caption(inv["invoice_no"]), reply_markup=print_kb(inv["invoice_no"]))


@dp.callback_query(F.data.startswith(("invprint:", "pprint:")))
async def invoice_print_cb(call: CallbackQuery):
    """نسخهٔ چاپی (PDF) فاکتور رو می‌فرسته. مشتری فقط فاکتور خودش؛ مدیر و گروه پرسنل هر فاکتور پرداخت‌شده."""
    prefix, _, raw = call.data.partition(":")
    try:
        inv = await run_db(get_invoice, int(raw))
    except ValueError:
        inv = None
    uid = call.from_user.id
    is_admin = bool(ADMIN_ID) and uid == ADMIN_ID
    if prefix == "pprint":
        chat = call.message.chat.id if call.message else 0
        allowed = chat in staff_chats() or (READY_CHAT_ID and chat == READY_CHAT_ID)
    else:
        allowed = inv is not None and (inv["user_id"] == uid or is_admin)
    if inv is None or inv["status"] != "paid" or not allowed:
        await call.answer("این فاکتور پیدا نشد.", show_alert=True)
        return
    await call.answer("⏳ در حال آماده‌سازی نسخهٔ چاپی...")
    pdf = await invoice_pdf(inv)
    if pdf is None:
        await call.message.answer("⚠️ ساخت نسخهٔ چاپی الان ممکن نیست. با پشتیبانی تماس بگیر.", reply_markup=support_kb())
        return
    caption = (
        f"🖨 نسخهٔ چاپی فاکتور {inv['invoice_no']}\n"
        f"👤 {escape(inv['full_name'] or '—')} — {escape(item_summary(inv))}\n"
        "فایل رو باز کنین و روی کاغذ A4 چاپ بگیرین."
    )
    is_private = call.message.chat.type == "private"
    kw = {}
    if not is_private:
        # توی گروه، فایل ریپلای به پیام همون سفارش می‌ره تا با یه کلیک بشه به سفارش رسید
        if ReplyParameters is not None:
            kw["reply_parameters"] = ReplyParameters(
                message_id=call.message.message_id, allow_sending_without_message=True
            )
        else:
            kw["reply_to_message_id"] = call.message.message_id
    with keeping():
        sent_doc = await call.bot.send_document(
            call.message.chat.id,
            pdf,
            caption=caption,
            reply_markup=menu_kb() if is_private else None,
            **kw,
        )
    if prefix == "pprint" and not is_private:
        # شناسهٔ فایل چاپ ذخیره می‌شه تا بعد از ارسال سفارش از گروه پاک بشه
        try:
            old = inv.get("print_msg_ids") or ""
            await run_db(
                q_exec,
                "UPDATE invoices SET print_msg_ids = %s WHERE invoice_no = %s",
                ((old + "," if old else "") + str(sent_doc.message_id), inv["invoice_no"]),
            )
        except Exception:
            log.exception("saving print message id failed")


# ---------------------------------------------------------------- فاکتورهای من
def to_jalali(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + g_d_m[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def jdate(dt):
    """تاریخ شمسی (به وقت تهران) مثل ۱۴۰۵/۰۸/۰۹"""
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc) + timedelta(hours=3, minutes=30)
    jy, jm, jd = to_jalali(dt.year, dt.month, dt.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def jtime(dt):
    """ساعت (به وقت تهران) مثل ۱۹:۰۵:۱۷"""
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc) + timedelta(hours=3, minutes=30)
    return dt.strftime("%H:%M:%S")


MYINV_PER_PAGE = 8
SHORT_STATUS = {
    "pending": "🟠 در انتظار",
    "awaiting_receipt": "🟡 منتظر فیش",
    "reviewing": "🔵 در بررسی",
    "paid": "🟢 پرداخت شد",
    "rejected": "⛔ رد شد",
    "cancelled": "🔴 لغو شد",
}


def my_invoices(user_id, only_open=False):
    extra = f" AND {OPEN_SQL}" if only_open else ""
    return q_all(
        "SELECT invoice_no, total, status, created_at FROM invoices"
        f" WHERE user_id = %s{extra} ORDER BY created_at DESC, seq DESC LIMIT 200",
        (user_id,),
    )


def short_jdate(dt):
    return jdate(dt)[2:]  # ۱۴۰۵/۰۸/۰۹ -> ۰۵/۰۸/۰۹


KIND_TITLES = {
    "paid": "✅ <b>فاکتورهای پرداخت‌شده</b>",
    "cancelled": "🔴 <b>فاکتورهای لغوشده</b>",
    "open": "📝 <b>فاکتورهای نیمه‌تمام</b>",
}
KIND_ACTIONS = {
    "paid": ("🔁 سفارش مجدد", "reorder"),
    "cancelled": ("♻️ فعال کردن فاکتور و پرداخت", "resume"),
    "open": ("✅ ادامه خرید", "resume"),
}
KIND_EMPTY = {
    "paid": "فاکتور پرداخت‌شده‌ای نداری.",
    "cancelled": "فاکتور لغوشده‌ای نداری.",
    "open": "فاکتور نیمه‌تمامی نداری.",
}
FILTERED_PER_PAGE = 8


def _kind_match(kind, status):
    if kind == "paid":
        return status == "paid"
    if kind == "cancelled":
        return status == "cancelled"
    if kind == "open":
        return status in PAYABLE
    return True


def myinv_page(user_id, page, kind=None):
    """kind: None = همهٔ فاکتورها | paid / cancelled / open = فقط همون دسته (با دکمهٔ اقدام زیر هر فاکتور)."""
    all_rows = my_invoices(user_id)
    rows = [r for r in all_rows if _kind_match(kind, r["status"])]
    if not rows:
        text = (
            (KIND_TITLES[kind] if kind else "📋 <b>فاکتورهای من</b>")
            + f"\n{LINE}\n"
            + (KIND_EMPTY[kind] if kind else "هنوز فاکتوری ثبت نکردی.\nبرای شروع از منوی اصلی «خرید تکی» رو بزن.")
        )
        back = [[InlineKeyboardButton(text="🔙 فاکتورهای من", callback_data="myinv:0")]] if kind else []
        return text, InlineKeyboardMarkup(inline_keyboard=back + [menu_kb().inline_keyboard[0]])
    per = FILTERED_PER_PAGE if kind else MYINV_PER_PAGE
    pages = (len(rows) + per - 1) // per
    page = max(0, min(page, pages - 1))
    chunk = rows[page * per : (page + 1) * per]
    if kind:
        title = KIND_TITLES[kind]
        legend = ""
        hint = "👇 برای دیدن فاکتور و ادامهٔ اون، روی هر ردیف بزن."
    else:
        title = "📋 <b>لیست فاکتورها</b>"
        legend = "🟢 پرداخت شده\n🔴 لغو شده\n🟠 در انتظار پرداخت\n🔵 فیش در حال بررسی\n\n"
        hint = "👇 یکی از دسته‌ها رو بزن، یا روی هر ردیف بزن تا فاکتور رو ببینی."
    text = (
        f"{title}\n"
        f"{LINE}\n"
        f"{legend}"
        f"{hint}"
        + (f"\n📄 صفحهٔ {fa(page + 1)} از {fa(pages)}" if pages > 1 else "")
    )
    kb_rows = []
    if not kind:
        cnt = {k: sum(1 for r in all_rows if _kind_match(k, r["status"])) for k in KIND_TITLES}
        kb_rows.append(
            [
                InlineKeyboardButton(text=f"✅ پرداخت شده ({cnt['paid']})", callback_data="myf:paid:0"),
                InlineKeyboardButton(text=f"🔴 لغو شده ({cnt['cancelled']})", callback_data="myf:cancelled:0"),
                InlineKeyboardButton(text=f"📝 نیمه‌تمام ({cnt['open']})", callback_data="myf:open:0"),
            ]
        )
    kb_rows.append(
        [
            InlineKeyboardButton(text="📌 وضعیت", callback_data="noop"),
            InlineKeyboardButton(text="💰 مبلغ", callback_data="noop"),
            InlineKeyboardButton(text="📅 تاریخ", callback_data="noop"),
            InlineKeyboardButton(text="🆔 شناسه", callback_data="noop"),
        ]
    )
    for r in chunk:
        cb = f"myinv_show:{r['invoice_no']}:{page}" + (f":{kind}" if kind else "")
        kb_rows.append(
            [
                InlineKeyboardButton(text=SHORT_STATUS.get(r["status"], r["status"]), callback_data=cb),
                InlineKeyboardButton(text=fa(r["total"]), callback_data=cb),
                InlineKeyboardButton(text=short_jdate(r["created_at"]), callback_data=cb),
                InlineKeyboardButton(text=str(r["invoice_no"]), callback_data=cb),
            ]
        )
    base = f"myf:{kind}" if kind else "myinv"
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ قبلی", callback_data=f"{base}:{page - 1}"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text="بعدی ➡️", callback_data=f"{base}:{page + 1}"))
    if nav:
        kb_rows.append(nav)
    if kind:
        kb_rows.append([InlineKeyboardButton(text="🔙 فاکتورهای من", callback_data="myinv:0")])
    kb_rows.append(menu_kb().inline_keyboard[0])
    return text, InlineKeyboardMarkup(inline_keyboard=kb_rows)


@dp.callback_query(F.data == "noop")
async def noop(call: CallbackQuery):
    await call.answer()


@dp.callback_query(F.data.startswith("myinv:"))
async def my_invoices_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        page = int(call.data.split(":", 1)[1])
    except ValueError:
        page = 0
    text, kb = (await run_db(myinv_page, call.from_user.id, page))
    await show(call, text, kb)
    await call.answer()


@dp.callback_query(F.data.startswith("myf:"))
async def my_invoices_filtered(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        _, kind, page = call.data.split(":")
        page = int(page)
    except ValueError:
        await call.answer()
        return
    if kind not in KIND_TITLES:
        await call.answer()
        return
    text, kb = (await run_db(myinv_page, call.from_user.id, page, kind))
    await show(call, text, kb)
    await call.answer()


@dp.callback_query(F.data.startswith("openinv:"))
async def open_invoice_cb(call: CallbackQuery, state: FSMContext):
    """آخرین فاکتور نیمه‌تمام مشتری رو مستقیم باز می‌کنه."""
    await state.clear()
    no = (await run_db(latest_open_invoice, call.from_user.id))
    if no is None:
        await show(call, MAIN_TEXT, (await run_db(main_menu, call.from_user.id)))
        await call.answer("فاکتور نیمه‌تمامی نداری.")
        return
    await show_invoice_detail(call, no, 0, back_cb="main", back_label="🔙 بازگشت به منوی اصلی")


@dp.callback_query(F.data.startswith("myinv_show:"))
async def my_invoice_detail(call: CallbackQuery):
    parts = call.data.split(":")
    try:
        no, page = int(parts[1]), int(parts[2])
    except (ValueError, IndexError):
        await call.answer()
        return
    kind = parts[3] if len(parts) > 3 and parts[3] in KIND_TITLES else None
    await show_invoice_detail(call, no, page, kind)


async def show_invoice_detail(call, no, page, kind=None, back_cb=None, back_label=None):
    inv = (await run_db(get_invoice, no))
    if inv is None or inv["user_id"] != call.from_user.id:
        await call.answer("فاکتور پیدا نشد.", show_alert=True)
        return
    extra = f"\n📅 تاریخ ثبت: {jdate(inv['created_at'])}"
    rows = []
    if inv["status"] in PAYABLE or inv["status"] == "cancelled":
        rows.append(
            [
                InlineKeyboardButton(
                    text="✅ ادامه خرید" if inv["status"] in PAYABLE else "♻️ فعال کردن فاکتور و پرداخت",
                    callback_data=f"resume:{no}",
                )
            ]
        )
        extra += (
            "\n⏳ این سفارش هنوز نهایی نشده."
            if inv["status"] in PAYABLE
            else "\n🔴 این فاکتور لغو شده؛ اگه هنوز همین سفارش رو می‌خوای، «فعال کردن فاکتور و پرداخت» رو بزن "
            "(مبلغ با قیمت روز محاسبه می‌شه)."
        )
    elif inv["status"] == "paid":
        extra += "\n📬 کد رهگیری پست بعد از ارسال سفارش برات فرستاده می‌شه."
        rows.append([InlineKeyboardButton(text="🔁 سفارش مجدد", callback_data=f"reorder:{no}:{page}:{kind or ''}")])
    elif inv["status"] == "reviewing":
        extra += "\n⏳ فیش دریافت شده و منتظر تأیید هست."
    elif inv["status"] == "rejected":
        rows.append([InlineKeyboardButton(text="📞 پشتیبانی", url=SUPPORT_URL)])
    if back_cb is None:
        back_cb = f"myf:{kind}:{page}" if kind else f"myinv:{page}"
        back_label = "🔙 فاکتورهای من" if not kind else "🔙 بازگشت به لیست"
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_cb)])
    if back_cb != "main":
        rows.append(menu_kb().inline_keyboard[0])
    await show(call, invoice_text(inv) + extra, InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data.startswith("resume:"))
async def resume_invoice(call: CallbackQuery, state: FSMContext):
    """فاکتور نیمه‌تمام یا لغوشده رو دوباره فعال می‌کنه و مشتری رو به مرحلهٔ بعدی می‌بره."""
    await state.clear()
    try:
        no = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer()
        return
    inv = (await run_db(get_invoice, no))
    if inv is None or inv["user_id"] != call.from_user.id or (
        inv["status"] not in PAYABLE and inv["status"] != "cancelled"
    ) or inv["model"] not in MODELS:
        await call.answer("این فاکتور قابل ادامه نیست.", show_alert=True)
        return
    notice = ""
    expired_now = inv["status"] in PAYABLE and (await run_db(invoice_expired, no))
    if inv["status"] == "cancelled" or expired_now:
        # فاکتور لغوشده/منقضی با قیمت روز و تخفیف فعلی باشگاه دوباره محاسبه می‌شه و مهلتش از اول شروع می‌شه
        old_total = inv["total"]
        discount, club_st = await club_discount(call.bot, call.from_user.id, inv["model"])
        unit = MODELS[inv["model"]][1] * 1000
        total = (unit * inv["qty"] + sum(MODELS[k][1] * 1000 * q for k, q in (inv.get("items") or []) if k in MODELS)) * (100 - discount) // 100
        res, left = (await run_db(reactivate_invoice, no, call.from_user.id, unit, total, discount))
        if res == "ok":
            await run_db(mark_club, no, club_st)
        if res == "short":
            await stock_refusal(call, inv["model"], inv["qty"], left)
            await call.answer()
            return
        if res != "ok":
            await call.answer("این فاکتور قابل ادامه نیست.", show_alert=True)
            return
        if total != old_total:
            notice = f"♻️ قیمت‌ها به‌روز شد (مبلغ قبلی: {fa(old_total)} تومن)\n\n"
    else:
        # فاکتور زنده: ساعت مهلتش ادامه پیدا می‌کنه؛ همیشه فقط یک فاکتور فعال داریم
        (await run_db(q_exec,
            "UPDATE invoices SET status = 'cancelled'"
            " WHERE user_id = %s AND invoice_no <> %s AND status IN ('pending', 'awaiting_receipt')",
            (call.from_user.id, no),
        ))
    inv = (await run_db(get_invoice, no))
    if inv["full_name"] and inv["phone"] and inv["address"]:
        (await run_db(mark_payment, no))
        await show_payment(call, no, notice)
    else:
        await ask_step(call, state, "name", no)
    await call.answer()


def _reorder_source(call, no):
    inv = get_invoice(no)
    if inv is None or inv["user_id"] != call.from_user.id or inv["status"] != "paid" or inv["model"] not in MODELS:
        return None
    return inv


async def _reorder_create(call, inv):
    discount, status = await club_discount(call.bot, call.from_user.id, inv["model"])
    new_no, left = (await run_db(create_invoice, call.from_user.id, inv["model"], inv["qty"], discount))
    if new_no is not None:
        await run_db(mark_club, new_no, status)
    if new_no is None:
        await stock_refusal(call, inv["model"], inv["qty"], left)
        return None
    for field in CUSTOMER_FIELDS:
        if inv.get(field):
            (await run_db(set_field, new_no, field, inv[field]))
    if inv.get("items"):
        await run_db(copy_cart_items, inv["invoice_no"], new_no)
    return new_no


@dp.callback_query(F.data.startswith("reorder:"))
async def reorder(call: CallbackQuery, state: FSMContext):
    """قبل از ساخت فاکتور جدید، آدرس و شمارهٔ قبلی رو برای تأیید نشون می‌ده."""
    await state.clear()
    parts = call.data.split(":")
    try:
        no = int(parts[1])
    except (ValueError, IndexError):
        await call.answer()
        return
    if len(parts) > 2 and parts[2] == "l":
        back_cb, back_label = "lastinv", "🔙 آخرین فاکتور موفق"
    else:
        pg = parts[2] if len(parts) > 2 and parts[2].isdigit() else "0"
        kd = parts[3] if len(parts) > 3 and parts[3] in KIND_TITLES else ""
        back_cb, back_label = f"myinv_show:{no}:{pg}" + (f":{kd}" if kd else ""), "🔙 فاکتور قبلی"
    inv = (await run_db(_reorder_source, call, no))
    if inv is None:
        await call.answer("این فاکتور قابل سفارش مجدد نیست.", show_alert=True)
        return
    name = MODELS[inv["model"]][0]
    text = (
        "🔁 <b>سفارش مجدد</b>\n"
        f"{LINE}\n"
        f"📦 {item_summary(inv)} — رنگ سفید\n"
        f"{LINE}\n"
        "⚠️ <b>قبل از پرداخت، مشخصات ارسال رو چک کن:</b>\n\n"
        f"👤 {escape(inv['full_name'] or '—')}\n"
        f"📞 {escape(inv['phone'] or '—')}\n"
        + (f"☎️ ثابت: {escape(inv.get('landline') or '—')}\n" if is_bulk(inv["model"]) else "")
        + f"📍 {escape(inv['address'] or '—')}\n"
        f"📮 کدپستی: {escape(inv['postal'] or '—')}\n"
        f"🆘 اضطراری: {escape(inv['emergency'] or '—')}\n"
        f"{LINE}\n"
        "اگه آدرس یا شماره‌ات عوض شده، «ویرایش مشخصات» رو بزن."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ درسته، ادامه پرداخت", callback_data=f"reorder_ok:{no}")],
            [InlineKeyboardButton(text="✏️ ویرایش مشخصات", callback_data=f"reorder_edit:{no}")],
            [InlineKeyboardButton(text=back_label, callback_data=back_cb)],
            menu_kb().inline_keyboard[0],
        ]
    )
    await show(call, text, kb)
    await call.answer()


@dp.callback_query(F.data.startswith("reorder_ok:"))
async def reorder_ok(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        no = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer()
        return
    inv = (await run_db(_reorder_source, call, no))
    if inv is None:
        await call.answer("این فاکتور قابل سفارش مجدد نیست.", show_alert=True)
        return
    new_no = await _reorder_create(call, inv)
    if new_no is None:
        await call.answer()
        return
    (await run_db(mark_payment, new_no))
    await show_payment(call, new_no)
    await call.answer()


@dp.callback_query(F.data.startswith("reorder_edit:"))
async def reorder_edit(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        no = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer()
        return
    inv = (await run_db(_reorder_source, call, no))
    if inv is None:
        await call.answer("این فاکتور قابل سفارش مجدد نیست.", show_alert=True)
        return
    new_no = await _reorder_create(call, inv)
    if new_no is None:
        await call.answer()
        return
    await ask_step(call, state, "name", new_no)
    await call.answer()


@dp.callback_query(F.data.in_({"free_sample", "partnership", "faq", "cod_home", "walletgift"}))
async def placeholder(call: CallbackQuery):
    await call.answer("این بخش به‌زودی فعال می‌شه 🙏", show_alert=True)


# ---------------------------------------------------------------- عکس خارج از مرحله فیش
@dp.message(StateFilter(None), F.chat.type == "private", F.photo | F.document)
async def stray_photo(message: Message):
    await message.answer(
        "⌛️ این مرحله منقضی شده. لطفاً از منوی اصلی دوباره فاکتور رو باز کن و روی «کارت به کارت» بزن.",
        reply_markup=(await run_db(main_menu, message.from_user.id)),
    )


async def apply_track_fix(bot, by_name, no, code):
    """اصلاح/ثبت کد پیگیری یک فاکتور (برای دستور /track و دکمهٔ ادمین). برمی‌گردونه (موفق؟، متن پیام)."""
    if not re.fullmatch(r"[0-9A-Za-z]{8,30}", code):
        return False, "❌ کد پیگیری درست نیست (فقط حروف و عدد، بین 8 تا 30 کاراکتر)."
    inv = await run_db(get_invoice, no)
    if inv is None or inv["status"] != "paid":
        return False, "❌ این فاکتور پیدا نشد یا پرداخت نشده."
    dup = await run_db(
        q_one, "SELECT invoice_no FROM invoices WHERE tracking_code = %s AND invoice_no <> %s", (code, no)
    )
    if dup:
        return False, f"❌ این کد قبلاً برای فاکتور {dup['invoice_no']} ثبت شده."
    edited = bool(inv.get("tracking_code"))
    await run_db(
        q_exec,
        "UPDATE invoices SET tracking_code = %s, tracking_at = now(), tracking_by_name = %s WHERE invoice_no = %s",
        (code, by_name or "", no),
    )
    sent = True
    try:
        await bot.send_message(
            inv["user_id"],
            track_customer_text(inv, code, edited),
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=track_url_rows(code) + [menu_kb().inline_keyboard[0]]
            ),
        )
    except Exception:
        log.exception("fix track: message to customer failed")
        sent = False
    fresh = (await run_db(get_invoice, no)) or inv
    club_ok = await finalize_shipped(bot, fresh)
    out = [f"✅ کد پیگیری فاکتور {no} {'اصلاح' if edited else 'ثبت'} شد."]
    out.append("📨 پیام به مشتری رفت." if sent else "⚠️ پیام به مشتری نرسید (احتمالاً ربات رو بلاک کرده).")
    out.append("📢 کانال باشگاه به‌روز شد." if club_ok else "⚠️ کانال باشگاه به‌روز نشد (CLUB_CHAT_ID یا دسترسی ربات رو چک کن).")
    return True, "\n".join(out)


class FixTrack(StatesGroup):
    invoice = State()
    code = State()


@dp.callback_query(F.data == "fixtrack:start")
async def fixtrack_start(call: CallbackQuery, state: FSMContext):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        await call.answer()
        return
    await state.clear()
    await state.set_state(FixTrack.invoice)
    await call.message.answer(
        "✏️ <b>اصلاح کد پیگیری</b>\n"
        f"{LINE}\n"
        "شمارهٔ فاکتور (۶ رقمی) رو بفرست.\n"
        "برای انصراف: /cancel"
    )
    await call.answer()


@dp.message(FixTrack.invoice)
async def fixtrack_invoice(message: Message, state: FSMContext):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    txt = (message.text or "").translate(EN_DIGITS).strip()
    if txt == "/cancel":
        await state.clear()
        await message.answer("انصراف داده شد.")
        return
    if not txt.isdigit():
        await message.answer("❌ فقط شمارهٔ فاکتور رو بفرست (مثلاً 257515).")
        return
    inv = await run_db(get_invoice, int(txt))
    if inv is None or inv["status"] != "paid":
        await message.answer("❌ این فاکتور پیدا نشد یا پرداخت نشده. دوباره بفرست یا /cancel بزن.")
        return
    await state.update_data(fix_no=int(txt))
    await state.set_state(FixTrack.code)
    cur = inv.get("tracking_code")
    await message.answer(
        f"👤 {escape(inv['full_name'] or '—')} — فاکتور <code>{inv['invoice_no']}</code>\n"
        + (f"کد فعلی: <code>{escape(cur)}</code>\n" if cur else "این سفارش هنوز کد پیگیری نداره.\n")
        + "\nکد پیگیری درست رو بفرست:"
    )


@dp.message(FixTrack.code)
async def fixtrack_code(message: Message, state: FSMContext):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    txt = (message.text or "").translate(EN_DIGITS).replace(" ", "").strip()
    if txt == "/cancel":
        await state.clear()
        await message.answer("انصراف داده شد.")
        return
    data = await state.get_data()
    no = data.get("fix_no")
    if not no:
        await state.clear()
        return
    ok, text = await apply_track_fix(message.bot, message.from_user.full_name, no, txt)
    if ok:
        await state.clear()
    else:
        text += "\nدوباره بفرست یا /cancel بزن."
    await message.answer(text)


@dp.message(Command("drop"))
async def drop_cmd(message: Message):
    """فقط مدیر: /drop مدل تعداد [ساعت] — موجودی رو اضافه می‌کنه و برای چند ساعت فقط به اعضای کلاب نشون می‌ده.
    /drop مدل off — دورهٔ ویژهٔ اعضا رو همین الان تموم می‌کنه."""
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split()
    usage = (
        "فرمت:\n<code>/drop pro 50 4</code> — ۵۰ عدد پرو اضافه شه و ۴ ساعت فقط اعضا ببینن\n"
        "<code>/drop pro 50</code> — همین با ساعت پیش‌فرض (۴)\n"
        "<code>/drop pro off</code> — پایان دورهٔ اعضا\n"
        "مدل‌ها: pro / promax / premium"
    )
    if len(parts) < 3:
        await message.answer(usage, parse_mode="HTML")
        return
    base = STOCK_ALIASES.get(parts[1]) or parts[1].lower()
    if base not in STOCK_MODELS:
        await message.answer("❌ مدل درست نیست.\n" + usage, parse_mode="HTML")
        return
    if parts[2].lower() == "off":
        await run_db(q_exec, "UPDATE stock SET members_only_until = NULL WHERE model = %s", (base,))
        await message.answer(f"✅ دورهٔ ویژهٔ اعضا برای {MODELS[base][0]} تموم شد؛ از الان برای همه بازه.")
        return
    n = to_int(parts[2].translate(EN_DIGITS))
    hours = CLUB_EARLY_HOURS
    if len(parts) >= 4:
        h = to_int(parts[3].translate(EN_DIGITS))
        hours = h if h else 0
    if n is None or n < 1 or n > 1_000_000 or not (1 <= hours <= 72):
        await message.answer("❌ تعداد یا ساعت درست نیست.\n" + usage, parse_mode="HTML")
        return
    status, left = await run_db(stock_apply, base, n, "add")
    if status == "unlimited":
        status, left = await run_db(stock_apply, base, n, "set")
    if status != "ok":
        await message.answer("❌ موجودی تغییر نکرد؛ چیزی ثبت نشد.")
        return
    await run_db(
        q_exec,
        "UPDATE stock SET members_only_until = now() + (%s || ' hours')::interval WHERE model = %s",
        (str(hours), base),
    )
    until = await run_db(early_until, base)
    await message.answer(
        f"✅ {fa(n)} عدد {MODELS[base][0]} اضافه شد (موجودی فعلی: {fa(left)}).\n"
        f"🔒 تا ساعت {jtime(until)[:5]} فقط اعضای کلاب می‌تونن بخرن؛ بعدش برای همه بازه.\n"
        "حالا توی کانال کلاب خبر کمپین رو بذار. 📢"
    )


@dp.message(Command("track"))
async def fix_track_cmd(message: Message):
    """فقط مدیر: /track شماره_فاکتور کد_جدید"""
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split()
    if len(parts) != 3 or not parts[1].translate(EN_DIGITS).isdigit():
        await message.answer("فرمت درست:\n<code>/track 257515 کد_پیگیری</code>", parse_mode="HTML")
        return
    ok, text = await apply_track_fix(
        message.bot, message.from_user.full_name, int(parts[1].translate(EN_DIGITS)), parts[2].translate(EN_DIGITS).strip()
    )
    await message.answer(text)


@dp.message(Command("clubtest"))
async def club_test(message: Message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    lines = [f"CLUB_CHAT_ID = {CLUB_CHAT_ID}"]
    if not CLUB_CHAT_ID:
        lines.append("❌ متغیر CLUB_CHAT_ID توی Render ست نشده (یا صفره).")
    else:
        me = await message.bot.get_me()
        for label, uid in (("ربات", me.id), ("تو", message.from_user.id)):
            try:
                m = await message.bot.get_chat_member(CLUB_CHAT_ID, uid)
                lines.append(f"{label}: {m.status}")
            except Exception as e:
                lines.append(f"{label}: ❌ {type(e).__name__}: {e}")
        lines.append(f"نتیجهٔ نهایی: {await club_status(message.bot, message.from_user.id)}")
    await message.answer("<pre>" + escape("\n".join(lines)) + "</pre>")


@dp.message(Command("staffreport"))
async def staffreport_cmd(message: Message):
    """فقط مدیر: گزارش کامل پرسنل با انتخاب بازه. اگه توی گروه زده بشه، گزارش به پیوی مدیر می‌ره."""
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    text = (await run_db(staff_report_text, "1", detail=True))
    if message.chat.type == "private":
        await message.answer(text, reply_markup=report_kb())
        return
    try:
        await message.bot.send_message(ADMIN_ID, text, reply_markup=report_kb())
        await message.answer("📩 گزارش به پیوی مدیر ارسال شد.")
    except Exception:
        await message.answer("ابتدا ربات رو تو چت خصوصی استارت کن (/start) تا گزارش رو برات بفرستم.")


@dp.callback_query(F.data.startswith("srep:"))
async def staffreport_cb(call: CallbackQuery):
    if not ADMIN_ID or call.from_user.id != ADMIN_ID:
        await call.answer()
        return
    period = call.data.split(":", 1)[1]
    try:
        await call.message.edit_text((await run_db(staff_report_text, period, detail=True)), reply_markup=report_kb())
    except TelegramBadRequest:
        pass  # message is not modified
    await call.answer()


@dp.message(Command("groupid"))
async def groupid(message: Message):
    """ادمین توی گروه پرسنل /groupid بزنه، آیدی گروه رو برای ORDERS_CHAT_ID می‌گیره."""
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    await message.answer(f"آیدی این چت:\n<code>{message.chat.id}</code>")


@dp.message(Command("staffcheck"))
async def staffcheck(message: Message):
    """فقط ادمین، فقط توی چت خصوصی: تست ارسال به گروه پرسنل."""
    if message.chat.type != "private" or not ADMIN_ID or message.from_user.id != ADMIN_ID:
        return
    if not ORDERS_CHAT_ID:
        await message.answer("❌ ORDERS_CHAT_ID توی Render تنظیم نشده.")
        return
    try:
        await message.bot.send_message(ORDERS_CHAT_ID, "✅ تست اتصال به گروه پرسنل")
        await message.answer(f"✅ ارسال به گروه پرسنل موفق بود (آیدی: {ORDERS_CHAT_ID}).")
    except Exception as e:
        await message.answer(f"❌ ارسال به گروه پرسنل نشد:\n{type(e).__name__}: {e}")
    if not BULK_ORDERS_CHAT_ID:
        await message.answer("ℹ️ BULK_ORDERS_CHAT_ID تنظیم نشده؛ سفارش‌های عمده هم توی گروه پرسنل (تکی) میان.")
    else:
        try:
            await message.bot.send_message(BULK_ORDERS_CHAT_ID, "✅ تست اتصال به گروه آماده‌سازی عمده")
            await message.answer(f"✅ ارسال به گروه عمده موفق بود (آیدی: {BULK_ORDERS_CHAT_ID}).")
        except Exception as e:
            await message.answer(f"❌ ارسال به گروه عمده نشد:\n{type(e).__name__}: {e}")
    if not READY_CHAT_ID:
        await message.answer("❌ READY_CHAT_ID توی Render تنظیم نشده.")
        return
    try:
        await message.bot.send_message(READY_CHAT_ID, "✅ تست اتصال به گروه آماده ارسال")
        await message.answer(f"✅ ارسال به گروه آماده ارسال موفق بود (آیدی: {READY_CHAT_ID}).")
    except Exception as e:
        await message.answer(f"❌ ارسال به گروه آماده ارسال نشد:\n{type(e).__name__}: {e}")


import ready_scan

ready_scan.register(
    dp,
    dict(
        READY_CHAT_ID=READY_CHAT_ID,
        run_db=run_db,
        q_all=q_all,
        q_one=q_one,
        q_exec=q_exec,
        get_invoice=get_invoice,
        ready_order_text=ready_order_text,
        track_kb=track_kb,
        track_customer_text=track_customer_text,
        track_url_rows=track_url_rows,
        menu_kb=menu_kb,
        finalize=finalize_shipped,
    ),
)


@dp.message()
async def fallback(message: Message):
    await message.answer("برای ادامه از دکمه‌های زیر استفاده کن 👇", reply_markup=(await run_db(main_menu, message.from_user.id)))


# ---------------------------------------------------------------- اجرا
SMS_KEY = os.environ.get("SMS_KEY", "")
_bot_ref = {}
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def sms_norm(text):
    """حروف عربی (ي ك) رو فارسی می‌کنه و عددهای فارسی/عربی رو لاتین."""
    return text.replace("ي", "ی").replace("ك", "ک").translate(_DIGITS)


def sms_is_deposit(text):
    text = sms_norm(text)
    t = text.lower()
    if "برداشت" in text and "واریز" not in text:
        return False
    return "واریز" in text or "deposit" in t or bool(re.search(r"\+\s*[\d٬,۰-۹]{4,}|[\d٬,۰-۹]{4,}\s*\+", text))


def sms_amounts(text):
    t = sms_norm(text)
    t = t.split("مانده")[0]  # عدد موجودی حساب نباید با مبلغ فاکتور قاطی بشه
    t = re.sub(r"(?<=\d)[,٬،](?=\d)", "", t)
    return {int(x) for x in re.findall(r"\d{4,}", t)}


def find_invoices_for_sms(text):
    """فاکتورهای بازی که مبلغ واریزی‌شون (تومن) با یکی از عددهای پیامک (ریال ÷ ۱۰) برابره."""
    # مبلغ پیامک بانک به ریاله؛ مبلغ فاکتورها تومنه
    cands = {n // 10 for n in sms_amounts(text) if n % 10 == 0}
    if not cands:
        return []
    return q_all(
        "SELECT invoice_no, status, pay_amount FROM invoices WHERE pay_amount = ANY(%s)"
        " AND status IN ('awaiting_receipt', 'reviewing') AND created_at > now() - interval '48 hours'",
        (list(cands),),
    )


async def auto_approve(bot, no, notify_admin=True):
    """تأیید خودکار فیش: فقط اگه فاکتور هنوز «در حال بررسی» باشه (فقط یک بار)."""
    if (await run_db(q_exec, "UPDATE invoices SET status = 'paid' WHERE invoice_no = %s AND status = 'reviewing'", (no,))) != 1:
        return False
    inv = (await run_db(get_invoice, no))
    try:
        await post_order_to_staff(bot, no)
    except Exception:
        log.exception("auto_approve: post_order_to_staff failed")
    try:
        await send_success(inv["user_id"], no, bot=bot)
    except Exception:
        if ADMIN_ID:
            try:
                await bot.send_message(ADMIN_ID, f"⚠️ فاکتور {no} تأیید شد ولی پیام به مشتری ارسال نشد.")
            except Exception:
                pass
    if notify_admin and ADMIN_ID:
        try:
            await bot.send_message(
                ADMIN_ID,
                f"✅ فاکتور <code>{no}</code> خودکار تأیید شد (مطابقت با پیامک بانک)\n"
                f"💳 {fa(inv['pay_amount'] or inv['total'])} تومن",
            )
        except Exception:
            pass
    return True


async def process_bank_sms(bot, text):
    if not sms_is_deposit(text):
        return "ignored"
    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if (await run_db(q_one, "SELECT 1 AS x FROM bank_sms WHERE body_hash = %s AND received_at > now() - interval '10 minutes'", (h,))):
        return "duplicate"
    rows = (await run_db(find_invoices_for_sms, text))
    if len(rows) != 1:
        (await run_db(q_exec, "INSERT INTO bank_sms (body_hash, amount, invoice_no) VALUES (%s, NULL, NULL)", (h,)))
        if len(rows) > 1 and ADMIN_ID:
            nos = "، ".join(str(r["invoice_no"]) for r in rows)
            try:
                await bot.send_message(ADMIN_ID, f"⚠️ یه پیامک واریز با چند فاکتور مطابقت داشت ({nos}). دستی بررسی کن.")
            except Exception:
                pass
        return "no match" if not rows else "ambiguous"
    r = rows[0]
    (await run_db(q_exec, 
        "INSERT INTO bank_sms (body_hash, amount, invoice_no) VALUES (%s, %s, %s)",
        (h, r["pay_amount"], r["invoice_no"]),
    ))
    if r["status"] == "reviewing":
        await auto_approve(bot, r["invoice_no"])
        return "approved"
    return "waiting for receipt"


async def sms_hook(request):
    if not SMS_KEY:
        return web.Response(status=503, text="disabled")
    key = request.query.get("key") or request.headers.get("X-Key", "")
    if not secrets.compare_digest(key, SMS_KEY):
        return web.Response(status=403, text="forbidden")
    raw = (await request.text()) or ""
    text = raw
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            text = next((str(data[k]) for k in ("text", "message", "body", "sms", "content", "msg") if data.get(k)), raw)
    except Exception:
        try:
            from urllib.parse import parse_qs

            qs = parse_qs(raw)
            text = next((qs[k][0] for k in ("text", "message", "body", "sms", "content", "msg") if qs.get(k)), raw)
        except Exception:
            text = raw
    bot = _bot_ref.get("bot")
    if not text.strip() or bot is None:
        return web.Response(text="empty")
    try:
        result = await process_bank_sms(bot, text)
    except Exception:
        log.exception("process_bank_sms failed")
        return web.Response(status=500, text="error")
    return web.Response(text=result)


async def health(request):
    return web.Response(text="OK")


STAFF_REPORT_HOUR = 17  # ساعت ۱۷ به وقت ایران
_TEHRAN = timedelta(hours=3, minutes=30)


REPORT_PERIODS = {
    "1": "امروز",
    "3": "3 روز اخیر",
    "7": "7 روز اخیر",
    "25": "25 روز اخیر",
    "all": "از ابتدا",
}


def _fa_minutes(sec):
    m = max(1, round(sec / 60))
    if m >= 60:
        return f"{fa(m // 60)} ساعت و {fa(m % 60)} دقیقه"
    return f"{fa(m)} دقیقه"


def staff_report_text(period="1", detail=False):
    """گزارش پرسنل: هر نفر چند سفارش آماده ارسال کرده (+ میانگین زمان آماده‌سازی)."""
    now_utc = datetime.now(timezone.utc)
    now_t = now_utc + _TEHRAN
    if period == "all":
        since = datetime(2000, 1, 1, tzinfo=timezone.utc)
    else:
        if period not in REPORT_PERIODS:
            period = "1"
        # n روز اخیر = از ساعت ۰۰ به وقت تهران، (n-1) روز قبل تا الان
        since = (
            now_t.replace(hour=0, minute=0, second=0, microsecond=0)
            - _TEHRAN
            - timedelta(days=int(period) - 1)
        )
    rows = q_all(
        "SELECT prep_by, MAX(prep_by_name) AS name, COUNT(*) AS orders, COALESCE(SUM(qty), 0) AS units, "
        "AVG(EXTRACT(EPOCH FROM (prep_done_at - prep_started_at))) "
        "FILTER (WHERE prep_started_at IS NOT NULL) AS avg_sec "
        "FROM invoices WHERE prep_status = 'done' AND prep_done_at >= %s AND prep_by IS NOT NULL "
        "GROUP BY prep_by ORDER BY orders DESC, units DESC",
        (since,),
    )
    left = q_one(
        "SELECT COUNT(*) AS n FROM invoices WHERE status = 'paid' AND prep_status IN ('new', 'preparing')"
    )
    title = REPORT_PERIODS[period]
    lines = [f"📊 <b>گزارش آماده‌سازی — {title}</b> ({jdate(now_utc)})", LINE]
    if not rows:
        lines.append("برای این بازه هنوز سفارشی آماده ارسال ثبت نشده.")
    else:
        medals = ["🥇", "🥈", "🥉"]
        for i, r in enumerate(rows):
            icon = medals[i] if i < len(medals) else "▫️"
            line = f"{icon} {escape(r['name'] or '—')}: <b>{fa(int(r['orders']))}</b> سفارش ({fa(int(r['units']))} عدد)"
            if detail and r.get("avg_sec") is not None:
                line += f"\n    ⏱ میانگین زمان هر سفارش: {_fa_minutes(float(r['avg_sec']))}"
            lines.append(line)
        lines += [
            LINE,
            f"✅ جمع کل: <b>{fa(sum(int(r['orders']) for r in rows))}</b> سفارش "
            f"({fa(sum(int(r['units']) for r in rows))} عدد)",
        ]
    lines.append(f"⏳ سفارش‌های آماده‌نشده: <b>{fa(int((left or {}).get('n') or 0))}</b>")
    if detail:
        busy = q_all(
            "SELECT invoice_no, prep_by_name, prep_started_at FROM invoices "
            "WHERE prep_status = 'preparing' ORDER BY prep_started_at NULLS LAST"
        )
        if busy:
            lines += [LINE, "🟡 <b>همین الان در حال آماده‌سازی:</b>"]
            for r in busy:
                t = r.get("prep_started_at")
                age = f" — {_fa_minutes((now_utc - t).total_seconds())} است" if t else ""
                lines.append(f"• {escape(r['prep_by_name'] or '—')}: <code>{r['invoice_no']}</code>{age}")
    return "\n".join(lines)


def report_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="1 روز", callback_data="srep:1"),
                InlineKeyboardButton(text="3 روز", callback_data="srep:3"),
            ],
            [
                InlineKeyboardButton(text="7 روز", callback_data="srep:7"),
                InlineKeyboardButton(text="25 روز", callback_data="srep:25"),
            ],
            [InlineKeyboardButton(text="از ابتدا", callback_data="srep:all")],
        ]
    )


def expire_overdue():
    """فاکتورهای منتظر فیش و درخواست‌های شارژ که مهلتشون تموم شده لغو می‌شن.
    فاکتوری که فیشش ارسال شده (در حال بررسی) یا پیامک بانکش رسیده، دست نمی‌خوره."""
    mins = int(PAY_DEADLINE_MIN)
    imins = int(INVOICE_DEADLINE_MIN)
    invs = q_all(
        "UPDATE invoices SET status = 'cancelled' WHERE status IN ('pending', 'awaiting_receipt')"
        f" AND stock_at IS NOT NULL AND stock_at < now() - interval '{imins} minutes'"
        " AND NOT EXISTS (SELECT 1 FROM bank_sms s WHERE s.invoice_no = invoices.invoice_no)"
        " RETURNING invoice_no, user_id, model, qty"
    )
    # درخواست شارژی که مشتری «پرداخت کردم» زده خبر می‌گیره؛ ردیف‌های رهاشده (pending) بی‌صدا لغو می‌شن
    tops = q_all(
        "UPDATE topups SET status = 'cancelled' WHERE status = 'awaiting_receipt'"
        f" AND created_at < now() - interval '{mins} minutes'"
        " RETURNING id, user_id, amount"
    )
    q_exec(
        "UPDATE topups SET status = 'cancelled' WHERE status = 'pending'"
        f" AND created_at < now() - interval '{mins} minutes'"
    )
    return invs, tops


# آخرین باری که مشتری/کاربری با ربات کار کرده؛ تا وقتی کسی کار نکرده، فاکتور تازه‌ای هم ساخته نشده،
# پس لازم نیست هر دقیقه دیتابیس رو بیدار نگه داریم (سهمیهٔ ساعت پردازشی Neon حفظ می‌شه).
_last_activity = time.monotonic()
EXPIRE_IDLE_SEC = (max(int(PAY_DEADLINE_MIN), int(INVOICE_DEADLINE_MIN)) + 5) * 60


async def mark_activity(handler, event, data):
    global _last_activity
    _last_activity = time.monotonic()
    return await handler(event, data)


async def expire_loop(bot):
    while True:
        await asyncio.sleep(60)
        if time.monotonic() - _last_activity > EXPIRE_IDLE_SEC:
            continue
        try:
            invs, tops = (await run_db(expire_overdue, ))
        except Exception:
            log.exception("expire_overdue failed")
            continue
        for r in invs:
            try:
                text, kb = expired_notice(r)
                await bot.send_message(r["user_id"], text, reply_markup=kb)
            except Exception:
                pass
            await asyncio.sleep(0.05)
        for r in tops:
            try:
                await bot.send_message(
                    r["user_id"],
                    f"⏰ مهلت پرداخت درخواست شارژ {en(fa(int(r['amount'])))} تومن تموم شد و درخواست لغو شد.\n"
                    "اگه مبلغ رو واریز کردی، حتماً با پشتیبانی تماس بگیر.",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[
                            [InlineKeyboardButton(text="💰 کیف پول", callback_data="wallet")],
                            [InlineKeyboardButton(text="📞 پشتیبانی", url=SUPPORT_URL)],
                        ]
                    ),
                )
            except Exception:
                pass
            await asyncio.sleep(0.05)


async def staff_report_loop(bot):
    """هر روز ساعت ۱۷ به وقت ایران گزارش رو توی گروه آماده ارسال (اگه تنظیم نبود، گروه پرسنل) می‌فرسته."""
    while True:
        now_t = datetime.now(timezone.utc) + _TEHRAN
        target = now_t.replace(hour=STAFF_REPORT_HOUR, minute=0, second=0, microsecond=0)
        if target <= now_t:
            target += timedelta(days=1)
        await asyncio.sleep((target - now_t).total_seconds())
        try:
            report_chat = READY_CHAT_ID or ORDERS_CHAT_ID
            if report_chat:
                await bot.send_message(report_chat, (await run_db(staff_report_text, )))
        except Exception as e:
            log.exception("staff report failed")
            if ADMIN_ID:
                try:
                    await bot.send_message(ADMIN_ID, f"⚠️ گزارش روزانه پرسنل ارسال نشد.\n{type(e).__name__}: {e}")
                except Exception:
                    pass
        await asyncio.sleep(60)


async def run_web():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_post("/sms", sms_hook)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", "10000"))
    await web.TCPSite(runner, "0.0.0.0", port).start()


async def keep_alive():
    # هر ۱۰ دقیقه به آدرس خود سرویس سر می‌زنه تا Render ربات رو نخوابونه
    url = os.environ.get("RENDER_EXTERNAL_URL")
    if not url:
        return
    async with aiohttp.ClientSession() as session:
        while True:
            await asyncio.sleep(600)
            try:
                async with session.get(url) as resp:
                    await resp.read()
            except Exception:
                pass


async def main():
    await run_web()
    asyncio.create_task(keep_alive())
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(TrackRequests())
    _bot_ref["bot"] = bot
    try:
        global BOT_USERNAME
        BOT_USERNAME = (await bot.get_me()).username or BOT_USERNAME
    except Exception:
        log.exception("get_me failed")
    await setup_commands(bot)
    asyncio.create_task(staff_report_loop(bot))
    asyncio.create_task(expire_loop(bot))
    dp.message.outer_middleware(mark_activity)
    dp.callback_query.outer_middleware(mark_activity)
    dp.message.outer_middleware(GroupGuard())
    dp.callback_query.outer_middleware(GroupGuard())
    dp.message.middleware(Clean())
    dp.callback_query.middleware(Clean())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
