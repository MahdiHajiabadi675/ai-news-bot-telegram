"""🗳 رأی‌گیری موضوع پست آموزشی: مخاطبان با دکمهٔ شیشه‌ای زیر پست کانال رأی می‌دهند؛ برنده = موضوع پست آموزشی بعدی.

جریان:
  • pipeline هر TOPIC_VOTE_DAYS روز یک «دور» باز می‌کند (پست کانال با ۴ گزینه). گزینه‌ها: سوژه‌های
    مخاطبان که ادمین با دکمهٔ «🗳 کاندید رأی» تأیید کرده (/tip) + از فهرست آمادهٔ TOPIC_IDEAS.
  • Worker رأی‌ها را ثبت می‌کند (callback `tv:<دور>:<گزینه>`)؛ هر نفر یک رأی (قابل تغییر) و سقف روزانه دارد.
  • دور که تمام شد: برنده در edu_state.topic_override گذاشته می‌شود و پست آموزشی بعدی دربارهٔ همان است.
    اگر کمتر از TOPIC_VOTE_MIN_VOTES رأی آمده باشد برنده‌ای اعلام نمی‌شود.

بدون مدل؛ هر تغییر دور = یک نوشتن KV (+ یکی برای edu_state هنگام بستن).
"""
import secrets
from datetime import datetime, timedelta

from . import clock, cloudflare_kv
from .bot import edit_message_reply_markup, send_message
from .config import (
    CHANNEL_ID, DISPLAY_TZ_OFFSET_MIN, DRY_RUN, EDU_PUBLISH_HOURS,
    TOPIC_VOTE_DAYS, TOPIC_VOTE_ENABLED, TOPIC_VOTE_HOUR, TOPIC_VOTE_MIN_VOTES,
)
from .formatting import clip, escape_html

KEY = "topic_vote"
EDU_KEY = "edu_state"
SLACK_HOURS = 6
OPTIONS = 4
MAX_CANDIDATES = 3          # حداکثر چند سوژهٔ مخاطب در یک دور؛ بقیه از فهرست آماده پر می‌شود
OVERRIDE_TTL_DAYS = 4       # اگر پست آموزشی ساخته نشد، موضوع برنده بعد از چند روز منقضی می‌شود
OPT_LEN = 60

TOPIC_IDEAS = [
    "نوشتن ایمیل حرفه‌ای با کمک هوش مصنوعی",
    "خلاصه‌کردن مقاله و کتاب با پرامپت درست",
    "یادگیری یک زبان جدید با دستیار هوش مصنوعی",
    "اشکال‌زدایی کد با چت‌بات",
    "ساخت تصویر بهتر: ساختار یک پرامپت تصویری",
    "آماده‌شدن برای مصاحبهٔ شغلی با هوش مصنوعی",
    "تحلیل دادهٔ اکسل با کمک هوش مصنوعی",
    "هوش مصنوعی و تشخیص خبر جعلی",
    "برنامهٔ مطالعه و امتحان با هوش مصنوعی",
    "نوشتن رزومه و نامهٔ انگیزه",
    "هوش مصنوعی برای برنامه‌ریزی سفر",
    "مقایسهٔ مدل‌ها: کدام برای چه کاری بهتر است؟",
    "پرامپت‌نویسی برای ایده‌پردازی و خلاقیت",
    "حریم خصوصی: چه چیزهایی را به چت‌بات نگوییم",
    "ساخت یک دستیار شخصی ساده بدون برنامه‌نویسی",
    "ترجمه و ویرایش متن با کیفیت بالا",
]

_FA = "۰۱۲۳۴۵۶۷۸۹"


def _fa(n) -> str:
    return "".join(_FA[int(c)] if c.isdigit() else c for c in str(n))


def clean_topic(text) -> str:
    return clip(" ".join(str(text or "").split()), OPT_LEN)


def build_markup(rnd: dict) -> dict:
    rows = []
    for i, opt in enumerate(rnd.get("options", [])):
        n = int((rnd.get("votes") or [0] * OPTIONS)[i]) if i < len(rnd.get("votes") or []) else 0
        label = f"{_fa(i + 1)}. {opt['t']}" + (f" · {_fa(n)}" if n else "")
        rows.append([{"text": clip(label, 60), "callback_data": f"tv:{rnd['id']}:{i}"}])
    return {"inline_keyboard": rows}


def format_post(rnd: dict) -> str:
    e = escape_html
    lines = ["🗳 <b>موضوع پست آموزشی بعدی را تو انتخاب کن</b>", "─" * 20, ""]
    for i, opt in enumerate(rnd["options"]):
        mark = " 👥" if opt.get("src") == "tip" else ""
        lines.append(f"{_fa(i + 1)}. {e(opt['t'])}{mark}")
    lines += ["", f"هر نفر یک رأی (قابل تغییر). نتیجه {_fa(TOPIC_VOTE_DAYS)} روز دیگر اعلام می‌شود و پست آموزشی بعدی دربارهٔ موضوع برنده است.",
              "👥 = پیشنهاد مخاطبان (با /tip در ربات هم می‌توانی موضوع پیشنهاد بدهی).", "", "🏷️ #رأی_گیری #آموزش_هوش_مصنوعی"]
    return "\n".join(lines)


def allowed_hours():
    return [h for h in (TOPIC_VOTE_HOUR % 24, (TOPIC_VOTE_HOUR + 1) % 24) if h not in EDU_PUBLISH_HOURS]


def _parse(ts):
    try:
        return datetime.fromisoformat(str(ts).replace("Z", ""))
    except (TypeError, ValueError):
        return None


def _in_window(now_utc) -> bool:
    return (now_utc + timedelta(minutes=DISPLAY_TZ_OFFSET_MIN)).hour in allowed_hours()


def pick_options(tips: list, recent_ideas: list):
    """(options, used_tip_ids) — اول سوژه‌های کاندیدشدهٔ مخاطبان، بعد فهرست آماده (بدون تکرار اخیر)."""
    opts, used, seen = [], [], set()
    for t in tips:
        if len(opts) >= MAX_CANDIDATES:
            break
        if isinstance(t, dict) and t.get("status") == "candidate":
            text = clean_topic(t.get("text"))
            if len(text) >= 12 and text not in seen:
                opts.append({"t": text, "src": "tip"})
                used.append(t.get("id"))
                seen.add(text)
    recent = set(recent_ideas or [])
    pool = [x for x in TOPIC_IDEAS if x not in recent and x not in seen] or [x for x in TOPIC_IDEAS if x not in seen]
    start = len(recent) % len(pool) if pool else 0
    for k in range(len(pool)):
        if len(opts) >= OPTIONS:
            break
        opts.append({"t": pool[(start + k) % len(pool)], "src": "idea"})
    return opts[:OPTIONS], used


def winner_of(rnd: dict):
    """(گزینه, رأی, کل) — برنده فقط اگر حداقل TOPIC_VOTE_MIN_VOTES رأی آمده باشد؛ تساوی = گزینهٔ اول."""
    votes = [int(v) for v in (rnd.get("votes") or [])]
    total = sum(votes)
    if not votes or total < TOPIC_VOTE_MIN_VOTES:
        return None, 0, total
    best = max(range(len(votes)), key=lambda i: (votes[i], -i))
    return rnd["options"][best], votes[best], total


def _set_override(topic: str, now_utc) -> None:
    est = cloudflare_kv.get(EDU_KEY, {})
    est = est if isinstance(est, dict) else {}
    est["topic_override"] = {"text": topic, "set_at": now_utc.isoformat() + "Z"}
    cloudflare_kv.put(EDU_KEY, est)


def _close(st: dict, now_utc) -> None:
    rnd = st.get("round") or {}
    opt, n, total = winner_of(rnd)
    if rnd.get("message_id"):
        edit_message_reply_markup(rnd["message_id"], {"inline_keyboard": []})
    if opt:
        _set_override(opt["t"], now_utc)
        send_message(CHANNEL_ID,
                     f"🏆 <b>نتیجهٔ رأی‌گیری</b>\n\n«{escape_html(opt['t'])}» با {_fa(n)} رأی از {_fa(total)} رأی برنده شد.\n"
                     "پست آموزشی بعدی دربارهٔ همین موضوع است. 🎓")
    st["last"] = {"winner": opt["t"] if opt else None, "votes": n, "total": total, "closed_at": now_utc.isoformat() + "Z"}
    st["round"] = None
    print(f"[VOTE] closed: winner={opt['t'][:40] if opt else None} ({n}/{total})")


def _open(st: dict, now_utc) -> bool:
    from . import tips as tips_mod
    opts, used_tips = pick_options(tips_mod.load(), st.get("recent_ideas", []))
    if len(opts) < 2:
        return False
    rnd = {"id": secrets.token_hex(3), "opened_at": now_utc.isoformat() + "Z", "options": opts,
           "votes": [0] * len(opts), "voters": {}, "message_id": None}
    res = send_message(CHANNEL_ID, format_post(rnd), reply_markup=build_markup(rnd))
    if not (res and res.get("ok")):
        print(f"[VOTE] send failed: {res}")
        return False
    rnd["message_id"] = ((res.get("result") or {}).get("message_id")) or None
    st["round"] = rnd
    st["recent_ideas"] = (st.get("recent_ideas", []) + [o["t"] for o in opts if o["src"] == "idea"])[-len(TOPIC_IDEAS) // 2:]
    st["count"] = int(st.get("count", 0) or 0) + 1
    cloudflare_kv.put(KEY, st)  # اول دور را ذخیره کن تا رأی‌ها جا نیفتند
    for tid in used_tips:
        try:
            tips_mod.mark(tid, "used")
        except Exception as e:  # noqa: BLE001
            print(f"[VOTE] tip mark failed: {type(e).__name__}")
    print(f"[VOTE] opened round {rnd['id']} with {len(opts)} options")
    return True


def maybe_run(state: dict, now=None) -> dict:
    if not TOPIC_VOTE_ENABLED or state.get("vote_enabled") is False or state.get("paused") or not CHANNEL_ID or DRY_RUN:
        return state
    now_utc = now or clock.utcnow()
    if not _in_window(now_utc):
        return state
    st = cloudflare_kv.get(KEY, {})
    st = st if isinstance(st, dict) else {}
    rnd = st.get("round")
    if rnd:
        opened = _parse(rnd.get("opened_at"))
        if opened and now_utc - opened < timedelta(days=TOPIC_VOTE_DAYS) - timedelta(hours=SLACK_HOURS):
            return state
        _close(st, now_utc)
        cloudflare_kv.put(KEY, st)
    _open(st, now_utc)
    return state


def override_topic(est: dict, now_utc):
    """موضوع برندهٔ منقضی‌نشده برای edu_post؛ وگرنه None."""
    ov = (est or {}).get("topic_override")
    if not isinstance(ov, dict) or not ov.get("text"):
        return None
    set_at = _parse(ov.get("set_at"))
    if set_at and now_utc - set_at > timedelta(days=OVERRIDE_TTL_DAYS):
        return None
    return clean_topic(ov["text"])
