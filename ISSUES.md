# SL-AstraCore — ایرادات و وضعیت واقعی

آخرین بررسی محلی: ۲۰۲۶-۱۱-۲۹

Baseline منتشرشدهٔ قبلی: commit
`ec7d3b1c7c9835d789037787d07348209d462b0b`

این فایل جایگزین فهرست قدیمی مبتنی بر commit `6040d8e` است. اعداد و
بنچمارک‌های قبلی بدون اجرای مجدد، معیار وضعیت فعلی نیستند.

## موارد پیاده‌سازی‌شده و تأییدشده

| حوزه | وضعیت |
|---|---|
| Unified Runtime / ingestion | مسیر ingestion یکپارچه و checkpoint/manifest پایدار اضافه شده |
| Scanner | ignore rules، شناسه‌های قطعی و incremental state |
| Parser / IR | registry و adapterها با تست چندپلتفرمی و بررسی syntax چندزبانه |
| Import resolver | حفظ ambiguity برای مقصدهای چندگانه |
| Graph / Storage | گراف و backendهای پایدار با تست‌های تراکنش و دسترسی |
| Context | ranking، retrieval مبتنی بر سورس و سقف بودجهٔ تخمینی |
| Dashboard / API | احراز هویت bearer، محدودسازی مسیر repository و SSE احرازشده |
| Model provider | ورود API Key از داشبورد و اتصال OpenAI-compatible |
| AI review | ساخت context و بررسی پیشنهاد؛ بدون اعمال خودکار فایل |
| Security | bind محلی پیش‌فرض، هدرهای امنیتی، CodeQL و pip-audit در CI |
| Packaging | ساخت و نصب wheel بیرون از سورس + Docker smoke test |
| Coverage | گیت ۹۴٪ statement و ۸۸٪ branch؛ آخرین اندازه‌گیری ۹۵٫۷٪ / ۹۰٫۹٪ |
| Repo registry | فهرست repositoryها در `runtime.db` پایدار است و با process جدید از دست نمی‌رود |

## گیت‌های آخرین اجرای کامل

- ۷۴۷ تست موفق و ۵ اسکیپ‌شده (بدون benchmark suite) — محلی
- ماتریس CI: ۶ از ۶ سبز (Ubuntu، macOS، Windows × Python 3.11 و 3.12)
- Ruff: بدون خطا
- mypy: بدون خطا روی ۱۰۱ فایل
- Coverage (branch): ۵۹۷۲ از ۶۱۵۷ statement معادل ۹۵٫۷٪ و ۱۴۶۳ از ۱۶۱۰ arc معادل ۹۰٫۹٪
- Benchmark KPI با `STRICT_KPI=1`: batch ۱۰۰ گره ۰٫۰۴ ثانیه، ۱۰۰ درج تکی ۱٫۱۷ ثانیه، context روی ۵۰ فایل ۰٫۱۲ ثانیه، pipeline روی ۱۰ فایل ۰٫۲۰ ثانیه
- تست مرورگر واقعی (Chromium): ۲۰۷ فایل، ۱۹۲۹ node و ۲۲۵۰ edge؛ star chart رسم شد؛ پنل Parsers مقدار ۱۱ زبان و ۲۲ پسوند را از registry زنده خواند؛ context pack برابر ۵۷۶۸ از ۸۰۰۰ توکن؛ بدون خطای console
- Docker build/smoke، CodeQL و dependency audit: در CI سبز
- CI required gate: سبز — اجرای
  [#46245484486](https://github.com/mk18dev/SL-AstraCore/actions/runs/46245484486)
  روی commit `2e63a50` (هر ۱۱ job)

## موارد باز

| # | مورد | اولویت | وضعیت / دلیل |
|---|---|---:|---|
| R1 | فعال‌سازی Branch Protection روی main | P0 | تنظیم GitHub است، نه فایل workflow؛ اتصال فعلی فقط خواندن این تنظیمات را می‌دهد. دستور دقیق در docs/BRANCH_PROTECTION.md ثبت شده |
| R2 | رمزنگاری API Key در حالت ذخیره‌شده | P1 | فعلاً plaintext با محدودیت مجوز فایل است؛ باید OS keyring یا راهکار امن و قابل‌اتکا برای هر سه سیستم‌عامل بررسی و پیاده‌سازی شود |
| R3 | TLS و RBAC داخلی | P1 | محصول local-first و تک‌کاربره است؛ برای استقرار چندکاربره باید threat model و احراز هویت جداگانه طراحی شود |
| R4 | Providerهای native و streaming | P2 | فعلاً فقط OpenAI-compatible chat completions پیاده شده |
| R5 | Tokenizer واقعی هر مدل | P2 | بودجه با estimator محافظه‌کارانهٔ UTF-8 محاسبه می‌شود؛ تعداد token دقیق هر provider تضمین نمی‌شود |
| R6 | بنچمارک مجدد performance | P1 | عددهای قبلی مربوط به baseline قدیمی‌اند؛ باید روی commit فعلی و fixture ثابت دوباره اندازه‌گیری شوند |
| R7 | ماتریس صحت parser و graph relation به تفکیک زبان | P1 | وجود adapter به‌تنهایی اثبات Call/Reference graph کامل نیست؛ fixture و ground-truth مستقل لازم است |

## نکات امنیتی مهم

- فایل تنظیمات Provider شامل API Key است و رمزنگاری‌شده نیست؛ آن را commit یا share نکن.
- اجرای مستقیم dashboard روی loopback است؛ Docker داخل container روی همهٔ interfaceها bind می‌کند.
- Docker را بدون reverse proxy دارای TLS و firewall روی شبکهٔ غیرقابل‌اعتماد publish نکن.
- خروجی مدل پیشنهاد است؛ بررسی و اعمال آن دو مرحلهٔ مستقل‌اند.

## مرز استقرار

هیچ deployment یا اتصال Vercel انجام نشده است. این مورد تا اجازهٔ صریح جداگانه خارج از scope باقی می‌ماند.
