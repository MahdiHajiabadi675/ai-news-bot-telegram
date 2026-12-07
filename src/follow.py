"""
🔔 هشدار موضوعی — کاربر با `/follow کلمه` در Worker یک عبارت را دنبال می‌کند و وقتی خبری
دربارهٔ آن در کانال منتشر شد، یک پیام خصوصی می‌گیرد (رایگان؛ Bot API).

KV `follows`: {"u": {chat_id: {"t": [عبارت...], "at", "d", "n"}}, "w": {...}}
  d/n = روز و تعداد پیام‌های امروز (این ماژول می‌نویسد). w را Worker می‌نویسد.

سقف‌ها: FOLLOW_MAX_DM_PER_DAY برای هر نفر، FOLLOW_MAX_DM_PER_RUN برای هر اجرا؛
چند خبر هم‌زمان = یک پیام (دایجست). بلاک‌کردن ربات → حذف خودکار دنبال‌کردن‌ها.
یک نوشتن KV در هر اجرا (فقط اگر چیزی عوض شده)، با بازخوانی تازه قبل از نوشتن
تا دنبال‌کردن‌های هم‌زمانِ Worker گم نشوند. این ماژول هیچ‌وقت exception نمی‌دهد.
"""
import re
import time

from . import bot, cloudflare_kv, views
from .config import (
    DRY_RUN, FOLLOW_ENABLED, FOLLOW_ITEMS_PER_DM, FOLLOW_MAX_DM_PER_DAY, FOLLOW_MAX_DM_PER_RUN,
)
from .formatting import clip, escape_html, safe_link

KEY = "follows"
SEND_GAP_SECONDS = 0.1
_sleep = time.sleep


def norm(raw) -> str:
    """نرمال‌سازی عبارت/متن — باید دقیقاً با normFollowTerm در worker/index.js هماهنگ بماند."""
    s = str(raw or "").lower()
    s = re.sub(r"[‌‎‏]", " ", s)
    s = s.replace("ي", "ی").replace("ك", "ک")
    s = re.sub(r"^#+", "", s)
    s = s.replace("_", " ")
    s = re.sub(r"[^\w\s+.\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:30]


def haystack(item) -> str:
    tags = " ".join(str(t) for t in (item.get("hashtags") or []))
    parts = [item.get("title_fa"), item.get("summary_fa"), item.get("title"), tags, item.get("source")]
    # متن کامل را (بدون برش ۳۰ کاراکتری norm) نرمال می‌کنیم
    text = " ".join(str(p) for p in parts if p)
    text = text.lower()
    text = re.sub(r"[‌‎‏]", " ", text).replace("ي", "ی").replace("ك", "ک").replace("_", " ")
    text = re.sub(r"[^\w\s+.\-]", " ", text)
    return " " + re.sub(r"\s+", " ", text).strip() + " "


def matches(term: str, hay: str) -> bool:
    term = norm(term)
    if len(term) < 2:
        return False
    if re.fullmatch(r"[a-z0-9 +.\-]+", term):
        return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", hay) is not None
    return term in hay


def _normalize(raw) -> dict:
    f = raw if isinstance(raw, dict) else {}
    if not isinstance(f.get("u"), dict):
        f["u"] = {}
    return f


def _terms(user) -> list:
    t = user.get("t") if isinstance(user, dict) else None
    return [x for x in (t or []) if isinstance(x, str) and len(x) >= 2][:10]


def _message(matched) -> str:
    """matched: [(entry, term)] — حداکثر FOLLOW_ITEMS_PER_DM خبر."""
    shown = matched[:FOLLOW_ITEMS_PER_DM]
    if len(shown) == 1:
        head = f"🔔 خبر تازه دربارهٔ «{escape_html(shown[0][1])}»"
    else:
        head = "🔔 خبرهای تازه از موضوع‌های دنبال‌شدهٔ تو"
    lines = [head, ""]
    for entry, term in shown:
        title = escape_html(clip(entry.get("title_fa") or entry.get("title") or "خبر AI", 140))
        link = views.channel_post_link(entry.get("message_id")) or safe_link(entry.get("link"))
        lines.append(f"• <a href=\"{link}\">{title}</a>" if link else f"• {title}")
        if len(shown) > 1:
            lines.append(f"  <i>({escape_html(term)})</i>")
    extra = len(matched) - len(shown)
    if extra > 0:
        lines.append(f"\n… و {extra} خبر دیگر در کانال")
    lines.append("\n<i>توقف: /unfollow</i>")
    return "\n".join(lines)


def notify(entries, state, today) -> dict:
    """بعد از انتشار صدا زده می‌شود. شمارنده‌ها در state (بدون نوشتن KV اضافه) ثبت می‌شوند."""
    stats = {"sent": 0, "failed": 0, "removed": 0}
    try:
        if not FOLLOW_ENABLED or state.get("follow_enabled") is False or not entries:
            return stats
        follows = _normalize(cloudflare_kv.get(KEY, {}))
        if not follows["u"]:
            return stats

        hays = [(e, haystack(e)) for e in entries if isinstance(e, dict)]
        updates, removed = {}, set()
        budget = FOLLOW_MAX_DM_PER_RUN
        stop = False
        for chat_id, user in list(follows["u"].items()):
            if stop or budget <= 0:
                break
            terms = _terms(user)
            if not terms:
                continue
            matched, seen = [], set()
            for entry, hay in hays:
                for term in terms:
                    if matches(term, hay):
                        if id(entry) not in seen:
                            seen.add(id(entry))
                            matched.append((entry, term))
                        break
            if not matched:
                continue
            used = int(user.get("n") or 0) if user.get("d") == today else 0
            if used >= FOLLOW_MAX_DM_PER_DAY:
                continue
            result = bot.send_message(chat_id, _message(matched))
            budget -= 1
            if result and result.get("ok"):
                updates[chat_id] = (today, used + 1)
                stats["sent"] += 1
            else:
                code = (result or {}).get("error_code")
                if code in (400, 403):
                    # ربات بلاک شده/حساب حذف شده/چت پیدا نشد → دیگر تلاش نکن
                    removed.add(chat_id)
                    stats["removed"] += 1
                else:
                    stats["failed"] += 1
                    if code == 429:
                        stop = True
            _sleep(SEND_GAP_SECONDS)

        if (updates or removed) and not DRY_RUN:
            fresh = _normalize(cloudflare_kv.get(KEY, {}))
            for chat_id, (d, n) in updates.items():
                if chat_id in fresh["u"] and isinstance(fresh["u"][chat_id], dict):
                    fresh["u"][chat_id]["d"] = d
                    fresh["u"][chat_id]["n"] = n
            for chat_id in removed:
                fresh["u"].pop(chat_id, None)
            if not cloudflare_kv.put(KEY, fresh):
                print("[FOLLOW] could not save counters")

        if state.get("follow_date") != today:
            state["follow_date"] = today
            state["follow_sent"] = 0
        state["follow_sent"] = int(state.get("follow_sent") or 0) + stats["sent"]
        state["follow_total"] = int(state.get("follow_total") or 0) + stats["sent"]
        state["follow_fail"] = int(state.get("follow_fail") or 0) + stats["failed"]
        state["follow_removed"] = int(state.get("follow_removed") or 0) + stats["removed"]
        if stats["sent"] or stats["removed"]:
            print(f"[FOLLOW] sent={stats['sent']} removed={stats['removed']} failed={stats['failed']}")
    except Exception as e:  # noqa: BLE001
        print(f"[FOLLOW] skipped: {type(e).__name__}")
    return stats
