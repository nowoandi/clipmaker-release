# ad_plate.py — плашки рекламного ролика кодом: выгоды, цена «было / стало», оценка, призыв, название (22.12.2026).
#
# Зачем. В рекламной ветке версии 1 текста, логотипа и плашек на экране не было (PIPELINE, «Не сделано в версии 1»).
# Видеомодель буквы и цифры портит: в разборе на Хабре 22.12.2026 («Инфографика и моушн кодом через Claude вместо
# видеомодели») модель написала в слогане «Е» вместо «Э». Цена в кадре, которая расходится с магазином, хуже ролика
# без цены. Поэтому плашки рисует код поверх готового ролика: числа точные, правка цены — перерендер за секунды,
# денег это не стоит. Админ 22.12.2026 на предложение сделать плашки кодом: «Да, делай плашки».
#
# Слова и числа — только из паспорта товара (clip-memory/product/product.json): выгоды — offer.benefit, призыв —
# offer.cta, название — name, цена — блок price, оценка — блок rating. Числа считает gate_product.py теми же
# правилами, что на приёмке (процент вниз, прошедший срок — отказ). Своего текста в плашку не вписать: это и есть
# правило «слова и числа буква в букву равны паспорту» (shared/ads/06-scene-schemes.md, «Что проверять»).
#
# Как рисуется (приёмы из той же статьи, проверены там): страница ad_plate.html задаёт кадр функцией от номера
# кадра, без CSS-таймеров; шрифт — свой файл и загружается до первого кадра; кадры снимаются PNG с прозрачностью
# и ложатся на ролик без хромакея; частота кадров берётся у ролика (у автора 24 против 25 дали дубли кадров).
#
#   python ad_plate.py --project <папка> [--plates clip-memory/script/plates.json] [--video output/x.mp4] [--out имя]
#
# plates.json:
#   {"video": "output/<ролик>.mp4", "locale": "ru", "accent": "#e0322b",
#    "plates": [{"kind": "benefits", "start": 0.8, "end": 3.6, "pos": "top"},
#               {"kind": "price",    "start": 4.0, "end": 7.4, "pos": "bottom"},
#               {"kind": "rating",   "start": 4.0, "end": 7.4, "pos": "top"},
#               {"kind": "cta",      "start": 8.4, "end": 10.0, "pos": "bottom", "button": true},
#               {"kind": "title",    "start": 0.0, "end": 1.8, "pos": "center"},
#               {"kind": "slogan",   "start": 8.4, "end": 10.0, "pos": "top"},
#               {"kind": "logo",     "start": 0.0, "end": 1.8, "pos": "top"}]}
# Логотип — картинка из поля logo паспорта (путь от папки проекта, лучше PNG с прозрачностью), не рисуется заново.
# pos — top, bottom или center внутри безопасных полей площадки (config/platforms.json, профиль проекта; у рекламы
# по умолчанию ads-ozon-wb). Где в кадре товар, скрипт не знает: закрывает ли плашка товар — смотреть на листе.
#
# Проверки до рендера: плашка стоит не меньше 1,5 с и лежит внутри ролика; блок паспорта для неё заполнен и прошёл
# правила gate_product; все знаки текста есть в шрифте. В кадре полного вида: плашка внутри полей, текст не шире
# кадра, плашки не наезжают друг на друга. После: число кадров, размер и частота те же, звук скопирован без
# изменений. Выход: output/<имя>.mp4 и лист output/<имя>.sheet.jpg (кадр полного вида каждой плашки).
import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import gate_product
from gate_assembly import probe

lib.setup_io()
ENGINE = Path(__file__).resolve().parent / "ad_plate.html"
KINDS = ("benefits", "price", "rating", "cta", "title", "slogan", "logo")
MIN_HOLD = 1.5            # надпись стоит не меньше 1,5 с (06-scene-schemes.md, «Что проверять», п. 3)
MAX_BENEFITS = 4          # больше четырёх плашек — схема 3, «Чего избегать»
FONTS = [("segoeuib.ttf", "segoeui.ttf"), ("arialbd.ttf", "arial.ttf")]
LABELS = {
    "ru": {"code": "Промокод", "until": "до", "button": "Купить", "reviews": ("отзыв", "отзыва", "отзывов")},
    "de": {"code": "Code", "until": "bis", "button": "Jetzt kaufen", "reviews": ("Bewertung", "Bewertungen", "Bewertungen")},
}
LOCALE_TAG = {"ru": "ru-RU", "de": "de-DE"}


def plural(n, forms, lang):
    if lang != "ru":
        return forms[0] if n == 1 else forms[1]
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def find_fonts():
    import subtitles
    for bold, reg in FONTS:
        b, r = subtitles._find_file(bold), subtitles._find_file(reg)
        if b and r:
            return b, r
    lib.fail("нет шрифта с кириллицей и умляутами (Segoe UI или Arial): python subtitles.py --check-fonts")


def missing_chars(font, text):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return None
    f = TTFont(str(font), lazy=True, fontNumber=0)
    cmap = f.getBestCmap() or {}
    f.close()
    return sorted({c for c in text if not c.isspace() and ord(c) not in cmap})


def build_plates(spec, passport, lang, problems, pdir=Path(".")):
    """Плашки с текстом и числами из паспорта. Своего текста нет: всё, что видно в кадре, взято отсюда."""
    lab = LABELS[lang]
    offer = passport.get("offer") or {}
    out = []
    for n, p in enumerate(spec.get("plates") or [], 1):
        kind, tag = p.get("kind"), f"плашка {n} ({p.get('kind')})"
        if kind not in KINDS:
            problems.append(f"{tag}: kind — одно из {', '.join(KINDS)}")
            continue
        extra = set(p) - {"kind", "start", "end", "pos", "button"}
        if extra:
            problems.append(f"{tag}: поля {', '.join(sorted(extra))} не принимаются — текст и числа берутся только из паспорта")
            continue
        try:
            start, end = float(p["start"]), float(p["end"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"{tag}: нужны start и end в секундах")
            continue
        if end - start < MIN_HOLD:
            problems.append(f"{tag}: стоит {end - start:.2f} с, нужно не меньше {MIN_HOLD} с — иначе не успевают прочесть")
        pos = p.get("pos") or ("top" if kind in ("benefits", "rating", "slogan", "logo")
                               else "center" if kind == "title" else "bottom")
        if pos not in ("top", "bottom", "center"):
            problems.append(f"{tag}: pos — top, bottom или center")
        base = {"kind": kind, "start": start, "end": end, "pos": pos}
        if kind == "benefits":
            texts = [t.strip() for t in re.split(r"[;\n]", str(offer.get("benefit") or "")) if t.strip()]
            if not texts:
                problems.append(f"{tag}: offer.benefit в паспорте пуст — выгоды брать неоткуда (через «;», до {MAX_BENEFITS})")
            elif len(texts) > MAX_BENEFITS:
                problems.append(f"{tag}: в offer.benefit {len(texts)} выгод, больше {MAX_BENEFITS} — зритель их не прочтёт")
            out.append({**base, "texts": texts})
        elif kind == "price":
            nums, pp, pw = gate_product.price_numbers(passport.get("price") or {})
            problems += [f"{tag}: {x}" for x in pp]
            for w in pw:
                print(f"  [~] {tag}: {w}")
            if not nums:
                continue
            pr = passport["price"]
            # В заголовке процент; сумма, когда экономия меньше 10 единиц или меньше 10 % (схема 4, «Правила чисел»).
            use_amount = nums["saving"] < 10 or nums["percent"] < 10
            dec = 0 if float(nums["was"]).is_integer() and float(nums["now"]).is_integer() else 2
            code_line = ""
            if str(pr.get("code") or "").strip():
                code_line = f"{lab['code']} {pr['code'].strip()}"
            if str(pr.get("deadline") or "").strip():
                d = gate_product._day(pr["deadline"])
                code_line = (code_line + " · " if code_line else "") + f"{lab['until']} {d.strftime('%d.%m.%Y')}"
            out.append({**base, "was": nums["was"], "now": nums["now"], "saving": nums["saving"],
                        "percent": nums["percent"], "use_amount": use_amount, "decimals": dec,
                        "currency": nums["currency"], "code_line": code_line})
        elif kind == "rating":
            rt = passport.get("rating") or {}
            rp, rw = gate_product.rating_problems(rt)
            problems += [f"{tag}: {x}" for x in rp]
            for w in rw:
                print(f"  [~] {tag}: {w}")
            if rp:
                continue
            raw = str(rt["value"])
            digits = len(raw.split(".")[1]) if "." in raw else 0
            cnt = int(rt["count"])
            out.append({**base, "value": float(rt["value"]), "value_digits": digits,
                        "count": cnt, "count_forms": plural(cnt, lab["reviews"], lang),
                        "platform": str(rt.get("platform") or "").strip()})
        elif kind == "cta":
            text = str(offer.get("cta") or "").strip()
            if not text:
                problems.append(f"{tag}: offer.cta в паспорте пуст — призыв брать неоткуда")
            out.append({**base, "text": text, "button": lab["button"] if p.get("button") else ""})
        elif kind in ("title", "slogan"):
            text = str((passport.get("name") if kind == "title" else offer.get("slogan")) or "").strip()
            if not text:
                problems.append(f"{tag}: {'name' if kind == 'title' else 'offer.slogan'} в паспорте пуст")
            out.append({**base, "kind": "title", "text": text, "label": kind})
        elif kind == "logo":
            rel = str(passport.get("logo") or "").strip()
            path = (pdir / rel) if rel else None
            if not path or not path.is_file():
                problems.append(f"{tag}: поле logo паспорта пусто или файла нет ({rel or '—'}): логотип не рисуется, а берётся файлом")
            elif path.suffix.lower() not in (".png", ".webp", ".jpg", ".jpeg"):
                problems.append(f"{tag}: logo — картинка PNG, WebP или JPEG")
            else:
                out.append({**base, "image": str(path)})
    if not out and not problems:
        problems.append("в plates.json нет ни одной плашки")
    return out


class Stage:
    """Chrome без окна со страницей плашек. Отдаёт только свои файлы, сеть закрыта (как у logo_bang.py)."""

    def __init__(self, cfg, bold, regular, images=()):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            lib.fail("нужен Python-пакет playwright (pip install playwright) и установленный Chrome")
        self.files = {
            "/index.html": ("text/html", ENGINE.read_bytes()),
            "/cfg.js": ("text/javascript", ("window.CFG = " + json.dumps(cfg, ensure_ascii=False) + ";").encode()),
            "/font/bold.ttf": ("font/ttf", Path(bold).read_bytes()),
            "/font/regular.ttf": ("font/ttf", Path(regular).read_bytes()),
        }
        for k, img in enumerate(images):
            ext = Path(img).suffix.lower().lstrip(".")
            self.files[f"/img/{k}.{ext}"] = ("image/" + ("jpeg" if ext == "jpg" else ext), Path(img).read_bytes())
        self.pw = sync_playwright().start()
        try:
            self.browser = self.pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            self.pw.stop()
            lib.fail(f"Chrome не запускается: {str(e)[:300]}")
        self.page = self.browser.new_page(viewport={"width": cfg["w"], "height": cfg["h"]}, device_scale_factor=1)
        self.page.route("**/*", self.serve)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto("http://ad-plate.local/index.html")
        try:
            self.page.wait_for_function("window.ready === true", timeout=60000)
        except Exception:
            self.close()
            lib.fail("страница плашек не запустилась:\n" + "\n".join(self.errors)[:2000])
        problem = self.page.evaluate("window.problem || null")
        if problem or self.errors:
            self.close()
            lib.fail(f"страница плашек: {problem or self.errors}")

    def serve(self, route):
        path = re.sub(r"^https?://[^/]+", "", route.request.url).split("?")[0]
        if path in self.files:
            ctype, body = self.files[path]
            route.fulfill(status=200, content_type=ctype, body=body)
        else:
            route.abort()

    def frame(self, i):
        self.page.evaluate("i => window.renderFrame(i)", i)
        return self.page.screenshot(type="png", omit_background=True)

    def layout(self, i):
        return self.page.evaluate("i => window.layoutProblems(i)", i)

    def close(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()


def count_frames(ff, path):
    r = subprocess.run([ff, "-hide_banner", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.findall(r"frame=\s*(\d+)", r.stderr or "")
    return int(m[-1]) if m else None


def audio_md5(ff, path):
    r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", str(path), "-map", "0:a:0?", "-c", "copy",
                        "-f", "md5", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (r.stdout or "").strip() or None


def main():
    ap = argparse.ArgumentParser(description="Плашки рекламного ролика кодом, слова и числа из паспорта товара")
    ap.add_argument("--project", default=None)
    ap.add_argument("--plates", default=None, help="по умолчанию clip-memory/script/plates.json")
    ap.add_argument("--video", default=None, help="готовый ролик; по умолчанию поле video в plates.json")
    ap.add_argument("--out", default=None, help="имя результата без .mp4; по умолчанию <ролик>-plates")
    a = ap.parse_args()

    pdir = lib.project_dir(a.project)
    cfg = lib.load_config()
    ff = cfg["ffmpeg"]
    spec_p = Path(a.plates) if a.plates else pdir / "clip-memory" / "script" / "plates.json"
    if not spec_p.is_absolute():
        spec_p = pdir / spec_p
    if not spec_p.exists():
        lib.fail(f"нет {spec_p}: какие плашки и когда — формат в шапке ad_plate.py")
    spec = lib.read_json(spec_p)
    pass_p = pdir / "clip-memory" / "product" / "product.json"
    if not pass_p.exists():
        lib.fail(f"нет паспорта товара {pass_p}: слова и числа плашек берутся только оттуда")
    passport = lib.read_json(pass_p)
    video = Path(a.video or spec.get("video") or "")
    if not video.is_absolute():
        video = pdir / video
    if not video.is_file():
        lib.fail(f"нет ролика {video}: плашки кладутся на готовый ролик (ad_assemble.py)")
    lang = str(spec.get("locale") or "ru")
    if lang not in LABELS:
        lib.fail(f"locale «{lang}» — есть {', '.join(LABELS)}")

    dur, res, fps = probe(ff, video)
    if not (dur and res and fps):
        lib.fail(f"ffmpeg не прочитал ролик {video}")
    w, h = res
    n_frames = count_frames(ff, video)
    name, prof, err = lib.project_platform(pdir)
    if err:
        lib.fail(err)
    if not prof:
        name, prof = "ads-ozon-wb", lib.platform_profile("ads-ozon-wb")
    safe = prof.get("safe_zone") or {"top": 0.05, "bottom": 0.1, "side": 0.05}

    problems = []
    plates = build_plates(spec, passport, lang, problems, pdir)
    for p in plates:
        if p["end"] > dur + 0.01 or p["start"] < 0:
            problems.append(f"{p['kind']} {p['start']}–{p['end']} с: вне ролика (0–{dur:.2f} с)")
    if problems:
        print("ПЛАШКИ НЕ ПРИНЯТЫ:", file=sys.stderr)
        for x in problems:
            print("  · " + x, file=sys.stderr)
        lib.fail("чинить паспорт товара или plates.json, не скрипт")

    lab = LABELS[lang]
    currency = next((p["currency"] for p in plates if p["kind"] == "price"), "EUR")
    decimals = next((p["decimals"] for p in plates if p["kind"] == "price"), 2)
    page_plates = []
    for p in plates:
        q = dict(p)
        if p["kind"] == "price":
            q["headline"] = None           # считается ниже в формате площадки
        if p["kind"] == "rating":
            # Разряды как пишет площадка: «1 234» по-русски, «1.234» по-немецки.
            grouped = f"{p['count']:,}".replace(",", "\u00a0" if lang == "ru" else ".")
            q["count_line"] = f"{grouped} {p['count_forms']}" + (f" · {p['platform']}" if p["platform"] else "")
        page_plates.append(q)
    page_cfg = {"w": w, "h": h, "fps": fps, "locale": LOCALE_TAG[lang], "currency": currency, "decimals": decimals,
                "accent": str(spec.get("accent") or "#e0322b"), "safe": safe, "plates": page_plates, "sample": ""}

    bold, regular = find_fonts()
    stage = None
    try:
        stage = Stage({**page_cfg, "plates": []}, bold, regular)
        # Заголовок цены собирается форматом площадки (Intl), чтобы «−20 %» и «−9,90 €» писались как в магазине.
        for q in page_plates:
            if q["kind"] == "price":
                fmt = stage.page.evaluate(
                    "([loc, cur, d, v]) => new Intl.NumberFormat(loc, {style:'currency', currency:cur, "
                    "minimumFractionDigits:d, maximumFractionDigits:d}).format(v)",
                    [LOCALE_TAG[lang], currency, decimals, q["saving"]])
                q["headline"] = "−" + fmt if q["use_amount"] else f"−{q['percent']} %"
        stage.close()
        stage = None
        texts = []
        for q in page_plates:
            texts += [str(v) for k, v in q.items() if k in ("text", "headline", "code_line", "count_line", "button")]
            texts += q.get("texts") or []
        sign = {"EUR": "€", "RUB": "₽", "USD": "$", "GBP": "£", "PLN": "zł"}.get(currency, "")
        sample = " ".join(texts) + " 0123456789,.−%" + sign
        for font in (bold, regular):
            lost = missing_chars(font, sample)
            if lost:
                lib.fail(f"в шрифте {font.name} нет знаков: {' '.join(lost)}")
        page_cfg["sample"] = sample
        images = [p["image"] for p in page_plates if p["kind"] == "logo"]
        for k, q in enumerate(q for q in page_plates if q["kind"] == "logo"):
            q["src"] = f"/img/{k}{Path(q.pop('image')).suffix.lower()}"
        stage = Stage(page_cfg, bold, regular, images)

        lay = []
        for p in plates:
            lay += stage.layout(min(int(round((p["end"] - 0.35) * fps)), n_frames - 1))
        if lay:
            print("ВЁРСТКА:", file=sys.stderr)
            for x in dict.fromkeys(lay):
                print("  · " + x, file=sys.stderr)
            lib.fail("плашка не помещается в кадр с полями: короче текст в паспорте, другой pos или другое время")

        tmp = Path(tempfile.mkdtemp(prefix="ad_plate_"))
        empty = None
        shown = 0
        for i in range(n_frames):
            t = i / fps
            if any(p["start"] <= t < p["end"] for p in plates):
                png = stage.frame(i)
                shown += 1
            else:
                if empty is None:
                    empty = stage.frame(i)
                png = empty
            (tmp / f"f{i:05d}.png").write_bytes(png)
    finally:
        if stage:
            stage.close()

    out = pdir / "output" / f"{a.out or video.stem + '-plates'}.mp4"
    out.parent.mkdir(exist_ok=True)
    r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
                        "-framerate", f"{fps:g}", "-i", str(tmp / "f%05d.png"),
                        "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto:shortest=1,format=yuv420p[v]",
                        "-map", "[v]", "-map", "0:a?", "-c:a", "copy", "-c:v", "libx264", "-crf", "18",
                        "-preset", "medium", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode:
        lib.fail("ffmpeg не наложил плашки: " + (r.stderr or "")[-400:])

    d2, res2, fps2 = probe(ff, out)
    n2 = count_frames(ff, out)
    bad = []
    if res2 != res:
        bad.append(f"размер {res2} вместо {res}")
    if n2 != n_frames:
        bad.append(f"кадров {n2} вместо {n_frames}")
    if fps2 is None or abs(fps2 - fps) > 0.01:
        bad.append(f"частота {fps2} вместо {fps}")
    if audio_md5(ff, video) != audio_md5(ff, out):
        bad.append("звук изменился, а должен быть скопирован как есть")
    if bad:
        lib.fail("ролик с плашками не совпал с исходным: " + "; ".join(bad))

    sheet = out.with_suffix(".sheet.jpg")
    marks = sorted({round(max(0.0, p["end"] - 0.4), 2) for p in plates})    # плашки с одним концом — один кадр
    inputs = []
    for m in marks:
        inputs += ["-ss", f"{m:.3f}", "-i", str(out)]
    graph = "".join(f"[{k}:v]scale=-2:540[t{k}];" for k in range(len(marks)))
    graph += "".join(f"[t{k}]" for k in range(len(marks))) + (f"hstack=inputs={len(marks)}" if len(marks) > 1 else "null")
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y"] + inputs +
                   ["-filter_complex", graph, "-frames:v", "1", str(sheet)], capture_output=True)
    print(f"── ПЛАШКИ · {video.name} → {out.name}")
    print(f"  ролик {w}x{h}, {fps:g} к/с, {n_frames} кадров; плашек {len(plates)}, кадров с плашками {shown}")
    print(f"  площадка {name}: поля верх {safe.get('top')}, низ {safe.get('bottom')}, бока {safe.get('side')}")
    for p in plates:
        what = {"price": lambda: f"{p['was']} → {p['now']} {p['currency']}, −{p['percent']} %",
                "rating": lambda: f"{p['value']} / 5, {p['count']} {p['count_forms']}",
                "benefits": lambda: " · ".join(p["texts"]), "cta": lambda: p["text"],
                "title": lambda: p["text"], "logo": lambda: Path(p.get("image") or p.get("src", "")).name}[p["kind"]]()
        print(f"  {p.get('label', p['kind']):<9}{p['start']:>5.1f}–{p['end']:<5.1f} с {p['pos']:<7}{what}")
    print(f"  лист: {sheet}  ← смотреть глазами: плашка не закрывает товар и этикетку")
    lib.ok("плашки наложены: кадров, размер, частота и звук совпали с исходным роликом")
    return 0


if __name__ == "__main__":
    sys.exit(main())
