"""🛠 ابزار رایگان هفته: هفته‌ای یک پست معرفی ابزار هوش مصنوعی رایگان (یا با سطح رایگان).

بدون مدل و بدون هزینه: فهرست آمادهٔ TOOLS به‌ترتیب می‌چرخد. فقط یک نوشتن KV در هر پست.
شرایط رایگان سرویس‌ها عوض می‌شود؛ به همین دلیل متن‌ها عمداً عدد و سقف مشخص نمی‌گویند و
زیر هر پست یادآوری هست که شرایط را در سایت ابزار بررسی کنند.

ایمنی: pause، dry-run، TOOL_ENABLED=false و state.tool_enabled=false احترام گذاشته می‌شود؛
با افزودن ساعت‌های پست آموزشی (EDU_PUBLISH_HOURS) هم‌پوشانی ندارد.
"""
from datetime import datetime, timedelta

from . import clock, cloudflare_kv
from .bot import send_message
from .config import (
    CHANNEL_ID, DISPLAY_TZ_OFFSET_MIN, DRY_RUN, EDU_PUBLISH_HOURS,
    TOOL_DAY, TOOL_ENABLED, TOOL_HOUR,
)
from .formatting import escape_html, safe_link

KEY = "tool_state"
MIN_GAP_DAYS = 5   # حتی با تأخیر یا اجرای دستی، دو پست ابزار کمتر از ۵ روز فاصله ندارند

# name, url, what (یک جمله)، use (یک کاربرد عملی)
TOOLS = [
    ("Google AI Studio", "https://aistudio.google.com",
     "محیط وب برای امتحان مدل‌های Gemini و ساختن پرامپت، بدون نصب چیزی.",
     "یک پرامپت را با چند تنظیم مختلف امتحان کن و بهترین نتیجه را نگه دار."),
    ("Hugging Face Spaces", "https://huggingface.co/spaces",
     "هزاران دموی آمادهٔ مدل‌های متن‌باز: تصویر، صدا، ترجمه و غیره.",
     "قبل از نصب هر مدل، دموی آن را همان‌جا امتحان کن."),
    ("NotebookLM", "https://notebooklm.google",
     "منابع خودت (PDF، لینک، متن) را می‌دهی و فقط از روی همان‌ها جواب می‌گیری.",
     "یک مقالهٔ طولانی را بارگذاری کن و از آن خلاصه و سؤال امتحانی بخواه."),
    ("Ollama", "https://ollama.com",
     "اجرای مدل‌های زبانی متن‌باز روی کامپیوتر خودت؛ بدون ارسال داده به اینترنت.",
     "برای متن‌های حساس یا کار آفلاین یک مدل کوچک را محلی اجرا کن."),
    ("LM Studio", "https://lmstudio.ai",
     "برنامهٔ گرافیکی برای دانلود و گپ با مدل‌های محلی، بدون خط فرمان.",
     "اگر با ترمینال راحت نیستی، از اینجا شروع کن."),
    ("OpenRouter", "https://openrouter.ai",
     "یک API برای دسترسی به مدل‌های مختلف؛ بعضی مدل‌ها نسخهٔ رایگان دارند.",
     "پروژهٔ کوچکت را با چند مدل مقایسه کن بدون ثبت‌نام جداگانه در هرکدام."),
    ("Google Colab", "https://colab.research.google.com",
     "دفترچهٔ پایتون روی مرورگر با امکان استفاده از پردازندهٔ گرافیکی (با محدودیت).",
     "آموزش‌های یادگیری ماشین را بدون نصب محیط اجرا کن."),
    ("Kaggle Notebooks", "https://www.kaggle.com/code",
     "دفترچهٔ آنلاین با دیتاست‌های آماده و دسترسی محدود به GPU.",
     "روی یک دیتاست واقعی تمرین کن و کد دیگران را ببین."),
    ("Teachable Machine", "https://teachablemachine.withgoogle.com",
     "در چند دقیقه با وبکم یا عکس‌هایت یک مدل تشخیص تصویر یا صدا آموزش بده.",
     "بهترین راه برای فهمیدن «آموزش مدل» یعنی چه، بدون یک خط کد."),
    ("Open WebUI", "https://openwebui.com",
     "رابط گپ متن‌باز که به مدل‌های محلی (مثل Ollama) وصل می‌شود.",
     "ظاهر چت‌جی‌پی‌تی‌مانند برای مدل‌هایی که خودت اجرا می‌کنی."),
    ("Jan", "https://jan.ai",
     "برنامهٔ متن‌باز دسکتاپ برای گپ با مدل‌های محلی و آفلاین.",
     "یک دستیار شخصی که داده‌ات را بیرون نمی‌فرستد."),
    ("ComfyUI", "https://github.com/comfyanonymous/ComfyUI",
     "رابط گرهی و متن‌باز برای ساخت تصویر با مدل‌های انتشار (Stable Diffusion و مشابه).",
     "برای کنترل دقیق مراحل ساخت تصویر؛ مناسب کسی که می‌خواهد عمیق‌تر شود."),
    ("Whisper", "https://github.com/openai/whisper",
     "مدل متن‌باز تبدیل گفتار به متن با پشتیبانی از ده‌ها زبان.",
     "صوت جلسه یا پادکست را به متن تبدیل کن و بعد از یک دستیار بخواه خلاصه‌اش کند."),
    ("Gradio", "https://www.gradio.app",
     "کتابخانهٔ پایتون برای ساختن دموی وب مدل‌ها در چند خط کد.",
     "مدل خودت را برای دوستانت قابل امتحان کن."),
]

FOOTER = "ℹ️ شرایط رایگان سرویس‌ها تغییر می‌کند؛ قبل از استفاده در سایتشان بررسی کن. بعضی سرویس‌ها ممکن است در منطقهٔ تو محدودیت دسترسی داشته باشند."


def format_post(idx: int) -> str:
    name, url, what, use = TOOLS[int(idx or 0) % len(TOOLS)]
    e = escape_html
    link = safe_link(url)
    head = f'<a href="{e(link)}">{e(name)}</a>' if link else e(name)
    return "\n".join([
        "🛠 <b>ابزار رایگان هفته</b>",
        "─" * 20,
        "",
        f"<b>{head}</b>",
        e(what),
        "",
        f"💡 <b>کاربرد:</b> {e(use)}",
        "",
        "─" * 20,
        f"<i>{e(FOOTER)}</i>",
        "🏷️ #ابزار_رایگان #هوش_مصنوعی",
    ])


def allowed_hours():
    return [h for h in (TOOL_HOUR % 24, (TOOL_HOUR + 1) % 24) if h not in EDU_PUBLISH_HOURS]


def is_due(st: dict, now_utc, force: bool = False) -> bool:
    if force:
        return True
    loc = now_utc + timedelta(minutes=DISPLAY_TZ_OFFSET_MIN)
    if loc.weekday() != TOOL_DAY % 7 or loc.hour not in allowed_hours():
        return False
    last = st.get("last_at")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(str(last).replace("Z", ""))
    except ValueError:
        return True
    return now_utc - last_dt >= timedelta(days=MIN_GAP_DAYS)


def maybe_post(state: dict, now=None) -> dict:
    if not TOOL_ENABLED or state.get("tool_enabled") is False or state.get("paused") or not CHANNEL_ID:
        return state
    if DRY_RUN:
        return state
    now_utc = now or clock.utcnow()
    st = cloudflare_kv.get(KEY, {})
    st = st if isinstance(st, dict) else {}
    if not is_due(st, now_utc):
        return state
    idx = int(st.get("idx", 0) or 0) % len(TOOLS)
    res = send_message(CHANNEL_ID, format_post(idx))
    if not (res and res.get("ok")):
        print(f"[TOOL] send failed: {res}")
        return state
    st.update({"last_at": now_utc.isoformat() + "Z", "idx": (idx + 1) % len(TOOLS),
               "count": int(st.get("count", 0) or 0) + 1})
    cloudflare_kv.put(KEY, st)
    print(f"[TOOL] posted #{st['count']}: {TOOLS[idx][0]}")
    return state
