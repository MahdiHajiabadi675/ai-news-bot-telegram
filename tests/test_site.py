"""تست ساخت وب‌سایت ایستا (بدون شبکه)."""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "site"))
import build  # noqa: E402

passed = 0


def check(name, cond):
    global passed
    if not cond:
        raise AssertionError(f"FAILED: {name}")
    passed += 1
    print(f"  ok - {name}")


print("Jalali date:")
check("نوروز ۱۴۰۵", build.to_jalali(2026, 3, 21) == (1405, 1, 1))
check("۳ آذر ۱۴۰۵", build.to_jalali(2026, 11, 24) == (1405, 9, 3))
check("نوروز ۱۴۰۴", build.to_jalali(2025, 3, 21) == (1404, 1, 1))
check("کبیسه: ۲۹ اسفند ۱۳۹۹", build.to_jalali(2021, 3, 20) == (1399, 12, 30))
check("fa_date فارسی", build.fa_date("2026-11-24T10:00:00Z") == "۳ آذر ۱۴۰۵")
check("fa_date نامعتبر → خالی", build.fa_date("garbage") == "")

print("Prepare items:")
raw = [
    {"id": "a1", "title": "خبر <b>اول</b>", "summary": "خلاصه", "source": "S", "link": "https://e.com/1", "category": "research",
     "published_at": "2026-11-23T10:00:00Z", "tags": ["AI", "a b!"], "message_id": 7},
    {"id": "a1", "title": "خبر تکراری‌شناسه", "link": "javascript:alert(1)", "category": "../evil", "published_at": "2026-11-24T10:00:00Z"},
    {"id": "", "title": "بدون شناسه", "link": "https://e.com/3", "published_at": "2026-11-22T10:00:00Z"},
    {"title": ""},
    "junk",
    {"id": "x/../../y", "title": "شناسهٔ خطرناک", "published_at": "2026-11-21T10:00:00Z"},
]
items = build.prepare_items(raw)
slugs = [i["slug"] for i in items]
check("بدون‌عنوان و غیر dict حذف می‌شود", len(items) == 4)
check("slug یکتا", len(set(slugs)) == 4 and "a1" in slugs and "a1-2" in slugs)
check("slug فقط نویسه‌های امن", all(__import__("re").fullmatch(r"[A-Za-z0-9_-]+", s) for s in slugs))
check("مرتب‌سازی جدید به قدیم", items[0]["published_at"] >= items[-1]["published_at"])
check("لینک غیر http حذف می‌شود", any(i["link"] == "" for i in items))
check("دستهٔ مخرب پاک‌سازی می‌شود", all("/" not in i["category"] and "." not in i["category"] for i in items))

print("Build:")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "dist"
    n = build.build(items, out, "https://u.github.io/repo", "اخبار", "https://t.me/chan")
    check("تعداد خبر", n == 4)
    for f in ("index.html", "404.html", "search.json", "sitemap.xml", "robots.txt", ".nojekyll", "archive/1.html", "c/research.html"):
        check(f"فایل {f}", (out / f).exists())
    check("صفحهٔ هر خبر", all((out / "p" / f"{s}.html").exists() for s in slugs))
    post = (out / "p" / "a1.html").read_text(encoding="utf-8")
    check("XSS: عنوان escape می‌شود", "<b>اول</b>" not in post and "&lt;b&gt;" in post)
    check("لینک منبع و rel=nofollow", 'href="https://e.com/1"' in post and "nofollow" in post)
    check("لینک پست کانال", "https://t.me/chan/7" in post)
    check("JSON-LD معتبر", '"@type": "NewsArticle"' in post)
    check("canonical", 'rel="canonical" href="https://u.github.io/repo/p/a1.html"' in post)
    check("لینک‌های داخلی نسبی (کار روی /repo/)", 'href="../index.html"' in post and 'href="/' not in post.replace('href="//', ""))
    bad = (out / "p" / "a1-2.html").read_text(encoding="utf-8")
    check("لینک خطرناک در صفحه نیست", "javascript:" not in bad)
    idx = (out / "index.html").read_text(encoding="utf-8")
    check("صفحهٔ اصلی: جست‌وجو و فهرست", 'id="q"' in idx and "p/a1.html" in idx and "عضویت در کانال" in idx)
    sm = (out / "sitemap.xml").read_text(encoding="utf-8")
    check("sitemap: همهٔ صفحه‌ها و آدرس کامل", "https://u.github.io/repo/p/a1.html" in sm and "https://u.github.io/repo/</loc>" in sm)
    check("robots: sitemap", "Sitemap: https://u.github.io/repo/sitemap.xml" in (out / "robots.txt").read_text())
    sj = json.loads((out / "search.json").read_text(encoding="utf-8"))
    check("search.json: فیلدهای لازم", len(sj) == 4 and all({"s", "h", "t", "q", "d", "c"} <= set(x) for x in sj))
    check("search.json: یکسان‌سازی ی/ک", build.norm_search("كتاب ي") == "کتاب ی")

print("Pagination & empty:")
many = [{"id": f"i{k}", "title": f"خبر {k}", "published_at": f"2026-11-{(k % 28) + 1:02d}T10:00:00Z"} for k in range(120)]
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "d"
    build.build(build.prepare_items(many), out)
    check("۱۲۰ خبر = ۳ صفحهٔ آرشیو", all((out / "archive" / f"{k}.html").exists() for k in (1, 2, 3)) and not (out / "archive" / "4.html").exists())
    check("صفحهٔ اول لینک بعدی دارد", "2.html" in (out / "archive" / "1.html").read_text(encoding="utf-8"))
    check("صفحهٔ اصلی لینک آرشیو کامل دارد", "archive/1.html" in (out / "index.html").read_text(encoding="utf-8"))
    check("بدون base: sitemap ساخته نمی‌شود ولی robots هست", not (out / "sitemap.xml").exists() and (out / "robots.txt").exists())
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "e"
    build.build([], out)
    check("بدون خبر: صفحهٔ اصلی پیام می‌دهد و خطا نمی‌دهد", "هنوز خبری منتشر نشده" in (out / "index.html").read_text(encoding="utf-8"))

print("Permanent archive:")
import archive_sync  # noqa: E402
_mk = lambda i, d, **kw: {"id": i, "title": f"خبر {i}", "summary": "s", "source": "S", "link": "https://e.com/" + i, "category": "research", "published_at": d, "tags": ["AI"], "message_id": 5, **kw}  # noqa: E731
with tempfile.TemporaryDirectory() as tmp:
    dd = Path(tmp) / "data"
    ch = archive_sync.merge([_mk("a", "2026-11-30T10:00:00Z"), _mk("b", "2026-12-01T10:00:00Z"), {"title": "", "published_at": "2026-12-01T10:00:00Z"}, {"id": "z", "title": "بدون تاریخ"}, "junk"], dd)
    check("آرشیو: فایل ماهانه ساخته می‌شود", sorted(ch) == ["2026-11.json", "2026-12.json"] and (dd / "2026-12.json").exists())
    check("آرشیو: بدون‌عنوان/بدون‌تاریخ/غیر dict وارد نمی‌شود", len(archive_sync.load_all(dd)) == 2)
    check("آرشیو: اجرای دوباره بدون تغییر چیزی نمی‌نویسد", archive_sync.merge([_mk("a", "2026-11-30T10:00:00Z")], dd) == [])
    ch = archive_sync.merge([_mk("a", "2026-11-30T10:00:00Z", title="عنوان اصلاح‌شده"), _mk("c", "2026-12-02T10:00:00Z")], dd)
    allx = {x["id"]: x for x in archive_sync.load_all(dd)}
    check("آرشیو: نسخهٔ تازه جایگزین می‌شود و خبر قدیمی می‌ماند", allx["a"]["title"] == "عنوان اصلاح‌شده" and {"a", "b", "c"} == set(allx))
    check("آرشیو: خروجی مرتب جدید به قدیم", [x["id"] for x in archive_sync.load_month(dd / "2026-12.json")] == ["c", "b"])
    (dd / "notes.json").write_text("[]", encoding="utf-8")
    (dd / "2026-13x.json").write_text("[]", encoding="utf-8")
    check("آرشیو: فقط فایل‌های YYYY-MM خوانده می‌شوند", len(archive_sync.load_all(dd)) == 3)
    (dd / "2026-10.json").write_text("{خراب", encoding="utf-8")
    check("آرشیو: فایل خراب بقیه را نمی‌شکند", len(archive_sync.load_all(dd)) == 3)
    bk = Path(tmp) / "backup.json"
    bk.write_text(json.dumps({"format": "ai-news-bot-kv", "version": 1, "keys": {"published": [
        {"id": "old1", "title_fa": "قدیمی", "summary_fa": "خ", "source": "S", "link": "https://e.com/o", "published": True, "published_at": "2026-05-01T08:00:00Z", "hashtags": ["AI"], "message_id": 9},
        {"id": "old2", "title_fa": "حذف‌شده", "published": True, "deleted": True, "published_at": "2026-05-02T08:00:00Z"},
        {"id": "old3", "title_fa": "منتشرنشده", "published": False, "published_at": "2026-05-03T08:00:00Z"}]}}), encoding="utf-8")
    items_bk = [x for x in (archive_sync.from_published(p) for p in json.loads(bk.read_text())["keys"]["published"]) if x]
    check("بکاپ: فقط خبرهای منتشرشدهٔ حذف‌نشده", [x["id"] for x in items_bk] == ["old1"] and items_bk[0]["title"] == "قدیمی" and items_bk[0]["tags"] == ["AI"])
    # ادغام آرشیو + زنده و ساخت سایت
    live = [_mk("c", "2026-12-02T10:00:00Z", title="نسخهٔ زنده"), _mk("d", "2026-12-03T10:00:00Z")]
    merged = build.merge_sources(archive_sync.load_all(dd), live)
    check("ادغام: ۴ خبر یکتا و نسخهٔ زنده برنده", len(merged) == 4 and next(x for x in merged if x["id"] == "c")["title"] == "نسخهٔ زنده")
    out2 = Path(tmp) / "site"
    n2 = build.build(build.prepare_items(merged), out2, "https://u.github.io/repo")
    check("سایت از آرشیو بیش از ۳۰۰ سقف API هم می‌سازد", n2 == 4 and (out2 / "p" / "a.html").exists())
many = [_mk(f"m{k}", f"2026-{(k % 12) + 1:02d}-{(k % 27) + 1:02d}T10:00:00Z") for k in range(1500)]
with tempfile.TemporaryDirectory() as tmp:
    outm = Path(tmp) / "big"
    _old_cap, build.SEARCH_MAX = build.SEARCH_MAX, 100
    try:
        build.build(build.prepare_items(many), outm)
    finally:
        build.SEARCH_MAX = _old_cap
    check("۱۵۰۰ خبر: ۳۰ صفحهٔ آرشیو", (outm / "archive" / "30.html").exists() and not (outm / "archive" / "31.html").exists())
    pg = (outm / "archive" / "15.html").read_text(encoding="utf-8")
    check("صفحه‌بندی پنجره‌ای: اول/آخر/اطراف و سه‌نقطه", 'href="1.html"' in pg and 'href="30.html"' in pg and 'href="16.html"' in pg and "…" in pg and 'href="8.html"' not in pg)
    check("search.json سقف دارد", len(json.loads((outm / "search.json").read_text(encoding="utf-8"))) == 100)
    check("sitemap/ صفحهٔ هر خبر بدون سقف", len(list((outm / "p").glob("*.html"))) == 1500)

print("Site 10b (trust, topics, months, feed, glossary):")
_r = lambda i, d, tags, **kw: {"id": i, "title": f"خبر {i}", "summary": "خلاصه", "source": "S", "link": "https://e.com/" + i, "category": "research", "published_at": d, "tags": tags, **kw}  # noqa: E731
raw10 = [
    _r("a", "2026-12-03T10:00:00Z", ["OpenAI", "ایمنی_AI"], trust="✅ تأییدشده · منبع معتبر", correction="عدد درست <b>۵۰</b> است"),
    _r("b", "2026-12-02T10:00:00Z", ["OpenAI"]),
    _r("c", "2026-11-20T10:00:00Z", ["OpenAI", "نادر"]),
    _r("d", "2026-11-19T10:00:00Z", ["ایمنی_AI"]),
]
it10 = build.prepare_items(raw10)
check("prepare_items: trust و correction حفظ می‌شود", next(x for x in it10 if x["slug"] == "a")["trust"].startswith("✅"))
check("tag_groups: فقط تگ‌های با ≥۳ خبر", set(build.tag_groups(it10)) == {"OpenAI"} and len(build.tag_groups(it10)["OpenAI"]) == 3)
check("month_groups: دو ماه، جدید اول", list(build.month_groups(it10)) == ["2026-12", "2026-11"])
check("month_label: ماه شمسی", build.month_label("2026-12") == "آذر ۱۴۰۵")
check("rfc822", build.rfc822("2026-12-03T10:00:00Z") == "Thu, 03 Dec 2026 10:00:00 +0000")
terms = build.load_glossary()
check("load_glossary: بدون import، ۶۰+ اصطلاح", len(terms) >= 60 and {"e", "f", "d", "x"} <= set(terms[0]))
with tempfile.TemporaryDirectory() as tmp:
    o = Path(tmp) / "s"
    build.build(it10, o, "https://u.github.io/repo", "اخبار", "https://t.me/chan")
    pa = (o / "p" / "a.html").read_text(encoding="utf-8")
    check("پست: نشان اعتبار", "تأییدشده · منبع معتبر" in pa)
    check("پست: اصلاحیه با escape", "اصلاحیه:" in pa and "&lt;b&gt;" in pa and "<b>۵۰</b>" not in pa)
    check("پست: تگِ دارای صفحه لینک می‌شود، تگ نادر نه", 'href="../t/OpenAI.html"' in pa and "ایمنی" in pa and "../t/%D8" not in pa)
    check("صفحهٔ موضوع", (o / "t" / "OpenAI.html").exists() and not (o / "t" / "نادر.html").exists() and "خبر c" in (o / "t" / "OpenAI.html").read_text(encoding="utf-8"))
    check("صفحهٔ ماهانه", "آذر ۱۴۰۵" in (o / "m" / "2026-12.html").read_text(encoding="utf-8") and (o / "m" / "2026-11.html").exists())
    ix = (o / "index.html").read_text(encoding="utf-8")
    check("صفحهٔ اصلی: موضوع‌ها، ماه‌ها، لینک RSS و واژه‌نامه", "t/OpenAI.html" in ix and "m/2026-12.html" in ix and "feed.xml" in ix and "glossary.html" in ix)
    check("کارت: برچسب اصلاح‌شده", "🔴 اصلاح‌شده" in ix)
    fd = (o / "feed.xml").read_text(encoding="utf-8")
    check("feed.xml: معتبر و با لینک کامل", fd.startswith("<?xml") and fd.count("<item>") == 4 and "https://u.github.io/repo/p/a.html" in fd)
    check("glossary.html", (o / "glossary.html").exists() and "واژه‌نامهٔ هوش مصنوعی" in (o / "glossary.html").read_text(encoding="utf-8"))
    sm = (o / "sitemap.xml").read_text(encoding="utf-8")
    check("sitemap: موضوع، ماه و واژه‌نامه", "t/OpenAI.html" in sm and "m/2026-12.html" in sm and "glossary.html" in sm)
    import xml.dom.minidom as _md
    _md.parseString(fd); _md.parseString(sm)
    check("feed و sitemap XML معتبرند", True)
with tempfile.TemporaryDirectory() as tmp:
    o = Path(tmp) / "nb"
    build.build(it10, o)
    check("بدون base: feed ساخته نمی‌شود", not (o / "feed.xml").exists() and "feed.xml" not in (o / "index.html").read_text(encoding="utf-8"))
import archive_sync as _as  # noqa: E402
_c = _as.clean({"id": "z", "title": "t", "published_at": "2026-12-01T00:00:00Z", "trust": "✅ تأییدشده · منبع معتبر", "correction": "اصلاح"})
check("آرشیو: trust/correction ذخیره می‌شود", _c["trust"].startswith("✅") and _c["correction"] == "اصلاح")
_f = _as.from_published({"id": "q", "title_fa": "ت", "published": True, "published_at": "2026-12-01T00:00:00Z", "source": "S", "confidence": "likely", "correction": {"text": "اصلاح"}})
check("بکاپ: نشان اعتبار و اصلاحیه از ردیف خام", "احتمالی" in _f["trust"] and _f["correction"] == "اصلاح")

print("Fetch:")
os.environ.pop("SITE_API_URL", None)
check("بدون SITE_API_URL کد خروج ۲", build.main() == 2)

print(f"\n{passed} تست سایت با موفقیت گذشت ✅")
