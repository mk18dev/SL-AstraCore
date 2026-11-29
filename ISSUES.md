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
| Graph / language resolution | importهای Go، Rust، Java، C#، C/C++، Ruby و PHP با قاعدهٔ هر ecosystem حل می‌شوند؛ headingهای Markdown مفهوم و `[[wiki link]]`ها edge می‌سازند |
| Import resolver | حفظ ambiguity برای مقصدهای چندگانه |
| Graph / Storage | گراف و backendهای پایدار با تست‌های تراکنش و دسترسی |
| Context | ranking، retrieval مبتنی بر سورس و سقف بودجهٔ تخمینی |
| Dashboard / API | احراز هویت bearer، محدودسازی مسیر repository و SSE احرازشده |
| Model provider | ورود API Key از داشبورد و اتصال OpenAI-compatible |
| AI review | ساخت context و بررسی پیشنهاد؛ بدون اعمال خودکار فایل |
| Security | bind محلی پیش‌فرض، هدرهای امنیتی، CodeQL و pip-audit در CI |
| Packaging | ساخت و نصب wheel بیرون از سورس + Docker smoke test |
| Coverage | گیت ۹۴٪ statement و ۸۸٪ branch؛ آخرین اندازه‌گیری ۹۵٫۷٪ / ۹۰٫۹٪ |
| Retrieval quality | مجموعهٔ gold با ۹ پرسش؛ MRR ۰٫۹۴ و top-1 ۰٫۸۹، گیت روی ۰٫۸۰ / ۰٫۷۰ |
| Browser UI | تست Playwright روی Chromium واقعی در job مستقل CI |
| Repo registry | فهرست repositoryها در `runtime.db` پایدار است و با process جدید از دست نمی‌رود |

## گیت‌های آخرین اجرای کامل

- ۸۷۰ تست موفق و ۵ اسکیپ‌شده روی ویندوز با Playwright نصب‌شده؛ job ماتریسی CI که `ui` را deselect می‌کند ۸۶۹ تست موفق و ۵ اسکیپ دارد
- ماتریس CI: ۹ از ۹ سبز (Ubuntu، macOS، Windows × Python 3.11، 3.12 و 3.13)
- Ruff: بدون خطا
- mypy: بدون خطا روی ۱۰۵ فایل
- Coverage (branch): ۶۱۵۷ از ۶۳۵۰ statement معادل ۹۵٫۷٪ و ۱۵۵۷ از ۱۷۱۲ arc معادل ۹۰٫۹٪
- Ground truth گراف: ۱۰ corpus زبانی؛ symbolها، شماره خط، importهای ثبت‌شده، edgeهای `IMPORTS` حل‌شده و `BELONGS_TO` با مقایسهٔ برابری
- Benchmark KPI با `STRICT_KPI=1`: batch ۱۰۰ گره ۰٫۰۴ ثانیه، ۱۰۰ درج تکی ۰٫۸۰ ثانیه، context روی ۵۰ فایل ۰٫۱۰ ثانیه، pipeline روی ۱۰ فایل ۰٫۱۵ ثانیه
- Retrieval gold set: MRR ۰٫۹۴۴ و top-1 ۰٫۸۸۹ روی ۹ پرسش
- Docker build/smoke، CodeQL و dependency audit: در CI سبز
- CI required gate: سبز — اجرای
  [#46267048251](https://github.com/mk18dev/SL-AstraCore/actions/runs/46267048251)
  روی commit `168d809` (هر ۱۵ job، شامل job مرورگر واقعی و Python 3.13)

## موارد باز

| # | مورد | اولویت | وضعیت / دلیل |
|---|---|---:|---|
| R1 | فعال‌سازی Branch Protection روی main | P0 | تنظیم GitHub است، نه فایل workflow؛ اتصال فعلی فقط خواندن این تنظیمات را می‌دهد. دستور دقیق در docs/BRANCH_PROTECTION.md ثبت شده |
| R2 | رمزنگاری API Key در حالت ذخیره‌شده | P1 | فعلاً plaintext با محدودیت مجوز فایل است؛ باید OS keyring یا راهکار امن و قابل‌اتکا برای هر سه سیستم‌عامل بررسی و پیاده‌سازی شود |
| R3 | TLS و RBAC داخلی | P1 | محصول local-first و تک‌کاربره است؛ برای استقرار چندکاربره باید threat model و احراز هویت جداگانه طراحی شود |
| R4 | Providerهای native و streaming | P2 | فعلاً فقط OpenAI-compatible chat completions پیاده شده |
| R5 | Tokenizer واقعی هر مدل | P2 | بودجه با estimator محافظه‌کارانهٔ UTF-8 محاسبه می‌شود؛ تعداد token دقیق هر provider تضمین نمی‌شود |
| R6 | بنچمارک مجدد performance | P1 | انجام شد: روی همین commit با `STRICT_KPI=1` دوباره اندازه‌گیری شد و هر ۷ سنجه پاس شد. اعداد در جدول بالاست |
| R7 | ماتریس صحت parser و graph relation به تفکیک زبان | P1 | انجام شد: برای ده زبان fixture ground-truth ساخته شد و symbolها، شماره خط، importهای ثبت‌شده، edgeهای حل‌شده و containment با برابری سنجیده می‌شوند. دو شکاف واقعی که همین fixture نشان داد بسته شد (حل import برای هفت ecosystem، و ورود heading و `[[wiki link]]` به گراف). مرزهای باقی‌مانده (method به‌صورت FUNCTION، پکیج چندفایلی Go، namespace غیریکتا) در README به‌عنوان محدودیت مستند شده‌اند |
| R8 | انتشار روی PyPI | P2 | workflow آماده است (`release.yml` + trusted publishing) اما تنظیم سمت PyPI انجام نشده: آزاد بودن نام توزیع، ثبت pending publisher و ساخت environment `pypi` در GitHub. گام‌ها در docs/PUBLISHING.md آمده و فقط با دسترسی مالک حساب انجام‌شدنی است |

## نکات امنیتی مهم

- فایل تنظیمات Provider شامل API Key است و رمزنگاری‌شده نیست؛ آن را commit یا share نکن.
- اجرای مستقیم dashboard روی loopback است؛ Docker داخل container روی همهٔ interfaceها bind می‌کند.
- Docker را بدون reverse proxy دارای TLS و firewall روی شبکهٔ غیرقابل‌اعتماد publish نکن.
- خروجی مدل پیشنهاد است؛ بررسی و اعمال آن دو مرحلهٔ مستقل‌اند.

## مرز استقرار

هیچ deployment یا اتصال Vercel انجام نشده است. این مورد تا اجازهٔ صریح جداگانه خارج از scope باقی می‌ماند.
