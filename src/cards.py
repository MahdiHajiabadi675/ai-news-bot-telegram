"""🖼 کارت تصویری قابل‌اشتراک برای خبرهای مهم (Pillow؛ کاملاً رایگان و بدون مدل).

برای خبرهای «مهم» (فست‌ترک، یا جذابیت بالا) یک تصویر ۱۰۸۰×۱۳۵۰ می‌سازد و زیر همان پست در کانال
ریپلای می‌کند تا مخاطب بتواند ذخیره/استوری/فوروارد کند.

نکتهٔ فنی: متن فارسی با arabic-reshaper (اتصال حروف) + python-bidi (راست‌به‌چپ) و چیدمان BASIC پیلو
رندر می‌شود؛ این مسیر به libraqm/fribidi سیستم وابسته نیست و روی GitHub Actions هم یکسان کار می‌کند.
فونت Vazirmatn (مجوز SIL OFL) داخل assets/fonts است. ایموجی در این فونت نیست؛ پس در کارت ایموجی نمی‌گذاریم.
"""
import io
import os
import re
import time

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
MARGIN = 84
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

# رنگ‌ها
BG_TOP, BG_BOTTOM = (11, 16, 32), (24, 30, 64)
TEXT = (245, 247, 255)
MUTED = (178, 188, 214)
ACCENT = (96, 165, 250)
BADGE_COLORS = {          # confidence → (پس‌زمینه، متن)
    "confirmed": ((22, 101, 52), (187, 247, 208)),
    "likely": ((133, 77, 14), (254, 240, 138)),
    "rumor": ((127, 29, 29), (254, 202, 202)),
}
BADGE_TEXT = {"confirmed": "تأییدشده", "likely": "احتمالی", "rumor": "تأییدنشده"}

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

try:  # python-bidi نسخهٔ ۰٫۶ API را جابه‌جا کرده است
    from bidi import get_display as _get_display
except ImportError:  # pragma: no cover
    from bidi.algorithm import get_display as _get_display
import arabic_reshaper

_reshaper = arabic_reshaper.ArabicReshaper(configuration={"support_ligatures": True, "delete_harakat": True})
_font_cache = {}


def font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _font_cache:
        name = "Vazirmatn-Bold.ttf" if bold else "Vazirmatn-Regular.ttf"
        _font_cache[key] = ImageFont.truetype(os.path.join(FONT_DIR, name), size, layout_engine=ImageFont.Layout.BASIC)
    return _font_cache[key]


def shape(text: str) -> str:
    """متن منطقی → رشتهٔ بصری قابل‌رسم (حروف متصل و ترتیب راست‌به‌چپ)."""
    # base_dir="R": جمله فارسی است حتی اگر با کلمهٔ لاتین (مثل OpenAI) شروع شود
    return _get_display(_reshaper.reshape(text), base_dir="R")


def clean(text) -> str:
    """حذف ایموجی/نمادهای بدون گلیف، یکنواخت‌کردن فاصله."""
    t = re.sub(r"[\U00010000-\U0010FFFF☀-➿️‍]", "", str(text or ""))
    t = re.sub(r"<[^>]+>", "", t)
    return " ".join(t.split())


def text_width(text: str, f) -> float:
    return f.getlength(shape(text))


def wrap(text: str, f, max_width: int, max_lines: int):
    """شکستن خط روی متن منطقی؛ اگر بیشتر از max_lines شد خط آخر با «…» بریده می‌شود. → (خطوط, بریده‌شد؟)"""
    words = clean(text).split(" ")
    lines, cur = [], ""
    for w in words:
        if not w:
            continue
        trial = f"{cur} {w}".strip()
        if text_width(trial, f) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    truncated = len(lines) > max_lines
    if truncated:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(last + "…", f) > max_width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines, truncated


def fit_title(title: str, max_lines: int = 5):
    """بزرگ‌ترین اندازه‌ای که عنوان در max_lines جا شود (۷۴ تا ۵۲)."""
    for size in (74, 68, 62, 57, 52):
        f = font(size, bold=True)
        lines, trunc = wrap(title, f, W - 2 * MARGIN, max_lines)
        if not trunc:
            return f, lines, size
    f = font(52, bold=True)
    lines, _ = wrap(title, f, W - 2 * MARGIN, max_lines)
    return f, lines, 52


def draw_right(draw, x_right, y, text, f, fill):
    s = shape(text)
    draw.text((x_right - f.getlength(s), y), s, font=f, fill=fill)


def _gradient():
    img = Image.new("RGB", (W, H), BG_TOP)
    px = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        px.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W - 520, -260, W + 260, 520), fill=(37, 99, 235))
    glow = glow.filter(ImageFilter.GaussianBlur(150))
    return Image.blend(img, Image.composite(glow, img, glow.convert("L")), 0.55)


def _pill(draw, x_right, y, text, f, bg, fg, pad_x=26, pad_y=12):
    w = text_width(text, f)
    box_w, box_h = w + 2 * pad_x, f.size + 2 * pad_y
    draw.rounded_rectangle((x_right - box_w, y, x_right, y + box_h), radius=box_h // 2, fill=bg)
    draw_right(draw, x_right - pad_x, y + pad_y - 4, text, f, fg)
    return x_right - box_w - 16, box_h


def render_card(item: dict, brand: str = "", handle: str = "", category_label: str = "") -> bytes:
    """کارت را می‌سازد و PNG برمی‌گرداند. فقط از title_fa/summary_fa/source/confidence استفاده می‌کند."""
    img = _gradient()
    draw = ImageDraw.Draw(img)
    right = W - MARGIN
    y = 96

    # ردیف بالا: برچسب برند + نشان اعتبار + دسته
    f_chip = font(30, bold=True)
    x = right
    if brand:
        x, _ = _pill(draw, x, y, clean(brand), f_chip, (30, 41, 82), (186, 214, 255))
    conf = item.get("confidence")
    if conf in BADGE_COLORS and item.get("source"):
        bg, fg = BADGE_COLORS[conf]
        x, _ = _pill(draw, x, y, BADGE_TEXT[conf], f_chip, bg, fg)
    if category_label:
        _pill(draw, x, y, clean(category_label), f_chip, (51, 65, 105), (226, 232, 240))
    y += 130

    # عنوان
    f_title, lines, size = fit_title(item.get("title_fa") or item.get("title") or "")
    line_h = int(size * 1.55)
    for ln in lines:
        draw_right(draw, right, y, ln, f_title, TEXT)
        y += line_h
    y += 24
    draw.rounded_rectangle((right - 150, y, right, y + 8), radius=4, fill=ACCENT)
    y += 56

    # خلاصه
    f_body = font(40)
    summary = item.get("summary_fa") or item.get("summary") or ""
    room_lines = max(2, min(8, (H - 250 - y) // 66))
    body, _ = wrap(summary, f_body, W - 2 * MARGIN, room_lines)
    for ln in body:
        draw_right(draw, right, y, ln, f_body, MUTED)
        y += 66

    # پایین: منبع و آیدی
    base = H - 118
    draw.line([(MARGIN, base - 26), (W - MARGIN, base - 26)], fill=(60, 72, 120), width=2)
    f_small = font(32)
    if item.get("source"):
        draw_right(draw, right, base, "منبع: " + clean(item["source"]), f_small, MUTED)
    if handle:
        s = clean(handle)
        draw.text((MARGIN, base), s, font=f_small, fill=ACCENT)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ───────────── انتخاب و ارسال ─────────────

CATEGORY_LABELS = {
    "model_release": "انتشار مدل", "benchmark": "ارزیابی و بنچمارک", "funding": "سرمایه‌گذاری",
    "research": "پژوهش", "policy": "قانون‌گذاری", "tool_release": "ابزار جدید", "industry": "صنعت",
}


def is_important(item: dict, min_hot: int) -> bool:
    """خبر مهم: فست‌ترک، ویژه‌شدهٔ ادمین، اهمیت بالا، یا جذابیت ≥ min_hot. خبر ترجمه‌نشده کارت نمی‌گیرد."""
    if item.get("translated") is False or not (item.get("title_fa") or "").strip():
        return False
    return bool(
        item.get("category") == "fast_track"
        or item.get("admin_action") == "featured"
        or item.get("importance") == "high"
        or int(item.get("hot") or 0) >= min_hot
    )


def _handle() -> str:
    from .config import CHANNEL_HANDLE, CHANNEL_ID
    raw = (CHANNEL_HANDLE or "").strip() or str(CHANNEL_ID or "").strip()
    return raw if raw.startswith("@") else ""


_sleep = time.sleep
SEND_GAP_SECONDS = 1.5   # فاصلهٔ بین کارت‌ها: محدودیت ارسال تلگرام در کانال (حدود ۲۰ پیام در دقیقه)


def card_mode(state: dict) -> str:
    """off | important | all — از state (دستور /cards در Worker). پیش‌فرض: important."""
    m = str((state or {}).get("cards_mode") or "important").lower()
    return m if m in ("off", "important", "all") else "important"


def post_cards(entries: list, state: dict, today: str) -> int:
    """برای خبرهای همین اجرا (دارای message_id) کارت می‌سازد و ریپلای می‌کند. هرگز استثنا نمی‌اندازد.
    حالت‌ها (state.cards_mode): off | important (پیش‌فرض) | all. شمارنده در state (بدون نوشتن اضافهٔ KV).
    برمی‌گرداند: تعداد کارت‌های ارسال‌شده."""
    from . import bot
    from .config import (
        CARD_BRAND, CARDS_ALL_MAX_PER_DAY, CARDS_ALL_MAX_PER_RUN, CARDS_ENABLED,
        CARDS_MAX_PER_DAY, CARDS_MAX_PER_RUN, CARDS_MIN_HOT, CHANNEL_ID, DRY_RUN,
    )
    mode = card_mode(state)
    if not CARDS_ENABLED or mode == "off" or state.get("paused") or not CHANNEL_ID or DRY_RUN:
        return 0
    per_day, per_run = (CARDS_ALL_MAX_PER_DAY, CARDS_ALL_MAX_PER_RUN) if mode == "all" else (CARDS_MAX_PER_DAY, CARDS_MAX_PER_RUN)
    if per_day <= 0:
        return 0
    if state.get("card_date") != today:
        state["card_date"], state["card_count"] = today, 0
    sent = 0
    for item in entries:
        if sent >= per_run or int(state.get("card_count", 0)) >= per_day:
            break
        if not item.get("message_id"):
            continue
        if mode == "all":
            if item.get("translated") is False or not (item.get("title_fa") or "").strip():
                continue
        elif not is_important(item, CARDS_MIN_HOT):
            continue
        if sent:
            _sleep(SEND_GAP_SECONDS)
        try:
            png = render_card(item, CARD_BRAND, _handle(), CATEGORY_LABELS.get(item.get("category"), ""))
            res = bot.send_photo_bytes(CHANNEL_ID, png, caption=_caption(), reply_to=item["message_id"])
        except Exception as e:  # noqa: BLE001
            print(f"[CARD] failed: {type(e).__name__}: {str(e)[:100]}")
            state["card_fail"] = int(state.get("card_fail", 0)) + 1
            continue
        if res and res.get("ok"):
            sent += 1
            state["card_count"] = int(state.get("card_count", 0)) + 1
            state["card_total"] = int(state.get("card_total", 0)) + 1
            item["card_message_id"] = (res.get("result") or {}).get("message_id")
            print(f"[CARD] posted ({mode}) for {str(item.get('title_fa', ''))[:40]}")
        else:
            print(f"[CARD] send failed: {res}")
            state["card_fail"] = int(state.get("card_fail", 0)) + 1
    return sent


def _caption() -> str:
    return "🖼 کارت قابل‌اشتراک؛ ذخیره کن و در استوری یا گروه‌هایت بگذار."
