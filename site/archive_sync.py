#!/usr/bin/env python3
"""آرشیو دائمی اخبار در خود ریپو (رایگان، بدون دیتابیس).

Worker فقط ۳۰۰ خبر آخر را عمومی می‌دهد (و لاگ KV هم سقف ۱۵۰۰ دارد). این اسکریپت (که workflow
`archive.yml` هر ۶ ساعت اجرا می‌کند) خبرها را به فایل‌های ماهانهٔ `archive/data/YYYY-MM.json` اضافه می‌کند
و سایت (`site/build.py`) از همین فایل‌ها می‌سازد؛ یعنی سقف ۳۰۰ برداشته می‌شود.

  python site/archive_sync.py                      # از <SITE_API_URL>/api/news
  python site/archive_sync.py --from-backup f.json # یک‌بار: وارد کردن لاگ published از فایل /backup ربات

ادغام بر پایهٔ شناسهٔ خبر است (نسخهٔ تازه‌تر جای قبلی را می‌گیرد؛ مثلاً بعد از /correct). خبری که بعداً
حذف شود (/undo) در آرشیو می‌ماند. فقط کتابخانهٔ استاندارد پایتون.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import build  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent.parent / "archive" / "data"
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def item_key(it) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]", "", str(it.get("id") or ""))[:40]
    if base:
        return base
    return hashlib.sha1((str(it.get("link") or "") + str(it.get("title") or "")).encode("utf-8")).hexdigest()[:12]


def clean(it) -> dict | None:
    """فرم ذخیره‌شده در آرشیو (همان شکل /api/news?full=1)؛ بدون‌عنوان یا بدون تاریخ معتبر → None."""
    if not isinstance(it, dict) or not str(it.get("title") or "").strip():
        return None
    d = build.parse_dt(it.get("published_at"))
    if not d:
        return None
    return {
        "id": item_key(it),
        "title": build.clip(it.get("title"), 200),
        "summary": build.clip(it.get("summary"), 600),
        "source": build.clip(it.get("source"), 60),
        "link": build.safe_url(it.get("link")),
        "category": re.sub(r"[^a-z_]", "", str(it.get("category") or "other")) or "other",
        "published_at": str(it.get("published_at")),
        "tags": [re.sub(r"[^\w]", "", str(t))[:30] for t in (it.get("tags") or [])[:6] if t],
        "message_id": it.get("message_id") if isinstance(it.get("message_id"), int) else None,
        "trust": build.clip(it.get("trust"), 100),
        "correction": build.clip(it.get("correction"), 300),
    }


def formatting_trust(p) -> str:
    """نشان اعتبار برای ردیف خامِ بکاپ (همان منطق Worker/formatting.py؛ بدون import کردن src)."""
    labels = {"confirmed": "✅ تأییدشده", "likely": "🟡 احتمالی", "rumor": "⚠️ تأییدنشده (شایعه‌نما)"}
    label = labels.get(p.get("confidence"))
    if not label or not p.get("source"):
        return ""
    if p.get("category") == "fast_track":
        basis = "اعلام رسمی"
    elif p.get("confidence") == "confirmed":
        basis = "چند منبع مستقل" if int(p.get("corroborated_by") or 0) >= 2 else "منبع معتبر"
    elif p.get("confidence") == "likely":
        basis = "منبع واحد، هنوز تأیید مستقل نشده"
    else:
        basis = "تأیید رسمی نشده"
    return f"{label} · {basis}"


def from_published(p) -> dict | None:
    """یک ردیف لاگ published (KV/بکاپ) → شکل API."""
    if not isinstance(p, dict) or not p.get("published") or p.get("deleted"):
        return None
    return clean({
        "id": p.get("id") or p.get("hash"),
        "title": p.get("title_fa") or p.get("title"),
        "summary": p.get("summary_fa") or p.get("summary"),
        "source": p.get("source"), "link": p.get("link"), "category": p.get("category"),
        "published_at": p.get("published_at"),
        "tags": p.get("hashtags"),
        "message_id": p.get("message_id"),
        "trust": formatting_trust(p),
        "correction": (p.get("correction") or {}).get("text") if isinstance(p.get("correction"), dict) else "",
    })


def load_month(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def merge(new_items, data_dir: Path = DATA_DIR) -> list:
    """خبرهای تازه را در فایل‌های ماهانه ادغام می‌کند؛ نام فایل‌های تغییرکرده را برمی‌گرداند."""
    by_month = {}
    for raw in new_items or []:
        it = clean(raw)
        if it:
            by_month.setdefault(build.parse_dt(it["published_at"]).strftime("%Y-%m"), []).append(it)
    changed = []
    for month, items in sorted(by_month.items()):
        path = data_dir / f"{month}.json"
        merged = {x["id"]: x for x in (clean(r) for r in load_month(path)) if x}
        for it in items:
            merged[it["id"]] = it
        out = sorted(merged.values(), key=lambda x: (x["published_at"], x["id"]), reverse=True)
        text = json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n"
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        changed.append(path.name)
    return changed


def load_all(data_dir: Path = DATA_DIR) -> list:
    """همهٔ خبرهای آرشیو (برای ساخت سایت)."""
    items = []
    if data_dir.is_dir():
        for p in sorted(data_dir.glob("*.json")):
            if MONTH_RE.match(p.stem):
                items.extend(load_month(p))
    return items


def main(argv) -> int:
    if len(argv) >= 3 and argv[1] == "--from-backup":
        data = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        rows = ((data.get("keys") or {}).get("published")) or []
        items = [x for x in (from_published(p) for p in rows) if x]
        print(f"[ARCHIVE] backup: {len(items)} خبر قابل‌آرشیو از {len(rows)} ردیف")
    else:
        api = os.environ.get("SITE_API_URL", "").strip()
        if not api:
            print("SITE_API_URL تنظیم نشده.", file=sys.stderr)
            return 2
        items = (build.fetch_news(api).get("items")) or []
    changed = merge(items)
    print(f"[ARCHIVE] {len(changed)} فایل تغییر کرد: {', '.join(changed) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
