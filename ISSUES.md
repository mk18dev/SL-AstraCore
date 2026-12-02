# SL-AstraCore — ایرادات و وضعیت واقعی

آخرین بررسی محلی: ۲۰۲۶-۱۲-۰۱

Baseline تأییدشدهٔ فعلی: commit `cda370f` با اجرای سبز
[#46755297919](https://github.com/mk18dev/SL-AstraCore/actions/runs/46755297919)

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
| Context | ranking، retrieval مبتنی بر سورس، بودجهٔ token دقیق در صورت نصب tiktoken و گزارش نام شمارنده |
| Dashboard / API | احراز هویت bearer، محدودسازی مسیر repository و SSE احرازشده |
| Model provider | ورود API Key از داشبورد، ذخیرهٔ محافظت‌شده (keyring/DPAPI/فایل 0600) و اتصال OpenAI-compatible با streaming |
| AI review | ساخت context و بررسی پیشنهاد؛ بدون اعمال خودکار فایل |
| Security | bind محلی پیش‌فرض، هدرهای امنیتی، سه نقش توکنی (admin/operator/read-only)، CodeQL و pip-audit در CI |
| Packaging | ساخت و نصب wheel بیرون از سورس + Docker smoke test |
| Coverage | گیت ۹۴٪ statement و ۸۸٪ branch؛ آخرین اندازه‌گیری ۹۵٫۲٪ / ۹۰٫۷٪ |
| Retrieval quality | مجموعهٔ gold با ۹ پرسش؛ MRR ۰٫۹۴ و top-1 ۰٫۸۹، گیت روی ۰٫۸۰ / ۰٫۷۰ |
| Browser UI | هشت تست Playwright روی هر سه موتور Chromium، Firefox و WebKit (۲۴ اجرا): دادهٔ زنده، عدم کلیپ، میان‌برها، streaming پنل AI، ذخیرهٔ تنظیمات مدل با گزارش محل نگهداری کلید، تغییر پروتکل provider، ماتریس ۴ عرض × ۲ تم و یک audit واقعی axe (صفر تخلف در ۶ حالت) |
| Repo registry | فهرست repositoryها در `runtime.db` پایدار است و با process جدید از دست نمی‌رود |

## گیت‌های آخرین اجرای کامل

- ۹۴۳ تست موفق و ۶ اسکیپ‌شده در اجرای کامل غیر-UI روی ویندوز (فایل بنچمارک جدا اجرا می‌شود)؛ ۲۴ اجرای تست مرورگر واقعی (۸ تست × ۳ موتور Chromium/Firefox/WebKit) جداگانه در همان ماشین پاس شد
- ماتریس CI: ۹ از ۹ سلول سبز (Ubuntu، macOS، Windows × Python 3.11، 3.12 و 3.13) و ۱۷ از ۱۷ job سبز در [run 46974725898](https://github.com/mk18dev/SL-AstraCore/actions/runs/46974725898) روی commit `72f49f1`
- Ruff: بدون خطا
- mypy: بدون خطا روی ۱۰۷ فایل (ویندوز و `--platform linux`)
- Coverage (branch): ۶۶۳۱ از ۶۸۷۸ statement معادل ۹۵٫۲٪ و ۱۷۰۱ از ۱۸۷۶ arc معادل ۹۰٫۷٪
- Ground truth گراف: ۱۰ corpus زبانی؛ symbolها، شماره خط، importهای ثبت‌شده، edgeهای `IMPORTS` حل‌شده و `BELONGS_TO` با مقایسهٔ برابری
- Benchmark KPI با `STRICT_KPI=1`: batch ۱۰۰ گره ۰٫۰۵۷ ثانیه، ۱۰۰ درج تکی ۱٫۰۸ ثانیه، context روی ۵۰ فایل ۰٫۱۲۶ ثانیه (سرد) و ۰٫۰۶ ثانیه (گرم)، pipeline روی ۱۰ فایل ۰٫۲۵۶ ثانیه
- Retrieval gold set: MRR ۰٫۹۴۴ و top-1 ۰٫۸۸۹ روی ۹ پرسش
- Docker build/smoke، CodeQL و dependency audit: در CI سبز
- CI required gate: سبز — اجرای
  [#46974725898](https://github.com/mk18dev/SL-AstraCore/actions/runs/46974725898)
  روی commit `72f49f1` (هر ۱۷ job، شامل سه موتور مرورگر و Python 3.13)

## فهرست موارد و وضعیت نهایی

| # | مورد | اولویت | وضعیت / دلیل |
|---|---|---:|---|
| R1 | فعال‌سازی Branch Protection روی main | P0 | انجام شد: روی `main` فعال و با خواندن API تأیید شد — force-push و حذف branch بسته‌اند، required status check روی «CI required gate» روشن شد، `strict` خاموش است و enforce_admins خاموش می‌ماند تا push مستقیم (جریان فعلی تک‌نگهدارنده) کار می‌کند. جزئیات در docs/BRANCH_PROTECTION.md |
| R2 | رمزنگاری API Key در حالت ذخیره‌شده | P1 | انجام شد: astra/secrets.py کلید را با keyring سیستمی یا Windows DPAPI محافظت می‌کند و اگر هیچ‌کدام نبود فایل 0600 می‌نویسد؛ providers.json نسخهٔ ۲ با فیلد scheme ذخیره و نسخهٔ ۱ خودکار مهاجرت می‌شود و public_view مقدار key_at_rest را گزارش می‌کند |
| R3 | TLS و RBAC داخلی | P1 | انجام شد: TLS اختیاری با `--tls-cert`/`--tls-key` در CLI؛ `astra/auth.py` سه نقش (admin با `ASTRA_TOKEN`، operator با `ASTRA_OPERATOR_TOKEN`، read-only با `ASTRA_READONLY_TOKEN`) را با `hmac.compare_digest` تطبیق می‌دهد و middleware برای نقش ناکافی `403` برمی‌گرداند. حساب کاربری/جلسهٔ چندکاربره همچنان خارج از scope محصول local-first است |
| R4 | Providerهای native و streaming | P2 | انجام شد: astra/providers.py سه پروتکل را native می‌شناسد — OpenAI-compatible، Anthropic Messages و Gemini — هرکدام با endpoint، هدر احراز هویت و شکل پاسخ خودش؛ streaming با سقف ۴MiB، `POST /api/agent/stream` رویدادهای context/delta/review، و پنل AI تدریجی در مرورگر واقعی. تست‌های `tests/test_provider_protocols.py` و `tests/test_provider_streaming.py` هر سه مسیر را پوشش می‌دهند |
| R5 | Tokenizer واقعی هر مدل | P2 | انجام شد: اگر tiktoken نصب باشد شمارش دقیق مدل استفاده می‌شود؛ در غیر این صورت تخمین محافظه‌کارانه و نام شمارنده در metadata پک (`token_estimator`) گزارش می‌شود |
| R6 | بنچمارک مجدد performance | P1 | انجام شد: روی همین commit با `STRICT_KPI=1` دوباره اندازه‌گیری شد و هر ۷ سنجه پاس شد. اعداد در جدول بالاست |
| R7 | ماتریس صحت parser و graph relation به تفکیک زبان | P1 | انجام شد: برای ده زبان fixture ground-truth ساخته شد و symbolها، شماره خط، importهای ثبت‌شده، edgeهای حل‌شده و containment با برابری سنجیده می‌شوند. دو شکاف واقعی که همین fixture نشان داد بسته شد (حل import برای هفت ecosystem، و ورود heading و `[[wiki link]]` به گراف). مرزهای باقی‌مانده (method به‌صورت FUNCTION، پکیج چندفایلی Go، namespace غیریکتا) در README به‌عنوان محدودیت مستند شده‌اند |
| R8 | انتشار روی PyPI | P2 | نام به `sl-astracore` تغییر کرد (بررسی ۲۰۲۶-۱۲-۰۳: `astra` و `astra-core` گرفته، `sl-astracore` آزاد) و یک تست نام را pin می‌کند. انتشار واقعی هنوز انجام نشده: ثبت pending publisher و environment `pypi` در حساب PyPI/GitHub تو لازم است (docs/PUBLISHING.md) |

## نکات امنیتی مهم

- کلید Provider با keyring سیستمی یا Windows DPAPI محافظت می‌شود؛ اگر هیچ‌کدام در دسترس نباشد فایل با مجوز 0600 نوشته می‌شود. باز هم آن را commit یا share نکن.
- اجرای مستقیم dashboard روی loopback است؛ Docker داخل container روی همهٔ interfaceها bind می‌کند.
- Docker را بدون reverse proxy دارای TLS و firewall روی شبکهٔ غیرقابل‌اعتماد publish نکن.
- خروجی مدل پیشنهاد است؛ بررسی و اعمال آن دو مرحلهٔ مستقل‌اند.

## مرز استقرار

هیچ deployment یا اتصال Vercel انجام نشده است. این مورد تا اجازهٔ صریح جداگانه خارج از scope باقی می‌ماند.
