# bible.py — библия клипа: питч одной книгой с картинками, собранной из файлов проекта.
#
# Админ 11.12.2026 принёс библию чужого клипа как пример «продуманного подхода»; в фазе 1 метод встал
# в шот-лист (R44), здесь — в форму питча. Раньше питч был текстом (reports/pitch.md), и чтобы увидеть
# мир, якоря и кадры, приходилось открывать папки.
#
# Первая страница — лист решения перед «да»: ключевой кадр, этап, смета и разрешение на генерацию, что
# смотреть до «да». Дальше канон (только якоря, которые есть в планах, со статусом приёмки), контактный
# лист и раскадровка по разделам трека, швы парами кадров, проверка комплекта таблицей.
#
# Честность важнее красоты (разбор критика 11.12.2026): каждая картинка подписана, откуда она — принятый
# файл, предварительный, последний вариант на диске без записи о приёмке, общий кадр источника на
# несколько планов, стоп-кадр из снятого дубля. Нет картинки — так и написано. Ничего не придумывается.
#
#   python bible.py --project <папка> [--out <файл.html>] [--max-mb 20]
#
# Результат — один автономный HTML (картинки внутри, без интернета), печатается в PDF из браузера.
# Ничего не генерирует и денег не тратит; стоп-кадры из роликов режет ffmpeg из config/paths.json.
import argparse
import base64
import html
import io
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
E = lambda s: html.escape(str(s if s is not None else ""))
NOTE_FOLD = 400   # длиннее — сворачивается: история версий в note не должна закрывать план


def read(p):
    try:
        return lib.read_json(p)
    except Exception:
        return None


def norm(s):
    return re.sub(r"[-_\s]+", "-", str(s).lower())


class Media:
    """Поиск картинок проекта и их упаковка в data-URI с общим потолком размера книги."""

    def __init__(self, pdir, max_mb):
        self.pdir = Path(pdir)
        self.left = max_mb * 1024 * 1024
        self.cache = {}
        self.skipped = 0
        self.tmp = Path(tempfile.mkdtemp(prefix="clipmaker_bible_"))
        try:
            from PIL import Image
            self.Image = Image
        except Exception:
            self.Image = None
        try:
            ff = Path(lib.load_config().get("ffmpeg", ""))
            self.ffmpeg = str(ff) if ff.is_file() else None
        except Exception:
            self.ffmpeg = None

    def files(self, *dirs):
        for d in dirs:
            root = self.pdir / d
            if root.is_dir():
                for p in root.rglob("*"):
                    if p.is_file() and p.suffix.lower() in IMG_EXT:
                        yield p

    def by_name(self, fname):
        """Файл с таким именем в anchors/ или refs/ (якорь в каноне ссылкой Kie, копия лежит на диске)."""
        for p in self.files("anchors", "refs"):
            if p.name == fname:
                return p
        return None

    def mood(self, limit=12):
        """Картинки настроения: clip-memory/refs/** (образцы Админа, обложка песни) и reports/mood*.

        12.12.2026, «Lima»: Админ сказал «да» библии без единой картинки и отверг замысел,
        увидев якоря, — 36 кр. в брак. Лист решения обязан показать хоть что-то глазами ДО денег."""
        found = list(self.files("clip-memory/refs"))
        rep_dir = self.pdir / "clip-memory" / "reports"
        if rep_dir.is_dir():
            found += [q for q in sorted(rep_dir.iterdir())
                      if q.is_file() and q.suffix.lower() in IMG_EXT and q.stem.lower().startswith("mood")]
        return sorted(set(found), key=lambda q: q.as_posix())[:limit]

    def latest_variant(self, key):
        """Последний вариант якоря на диске: имя = ключ (с - или _) и, может быть, -vN. Самый большой N."""
        k = norm(key)
        best, best_n = None, -1
        for p in self.files("anchors"):
            stem = norm(p.stem)
            m = re.fullmatch(re.escape(k) + r"(?:-v(\d+))?(?:-r\d+)?", stem)
            if m:
                n = int(m.group(1) or 0)
                if n > best_n:
                    best, best_n = p, n
        return best

    def find(self, *cands):
        """Первый существующий файл среди кандидатов: путь от проекта, имя без расширения или URL."""
        for c in cands:
            if not c or not isinstance(c, str):
                continue
            if c.startswith(("http://", "https://")):
                hit = self.by_name(c.rsplit("/", 1)[-1].split("?")[0])
                if hit:
                    return hit
                continue
            p = self.pdir / c
            if p.suffix.lower() in IMG_EXT and p.is_file():
                return p
            for ext in IMG_EXT:
                q = self.pdir / (c + ext)
                if q.is_file():
                    return q
        return None

    def still(self, video, t):
        """Стоп-кадр ролика на секунде t (ffmpeg). Нет ffmpeg или ролика — None."""
        if not (self.ffmpeg and video and Path(video).is_file()):
            return None
        out = self.tmp / f"{Path(video).stem}_{t:.2f}.jpg"
        if not out.exists():
            try:
                subprocess.run([self.ffmpeg, "-y", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(video),
                                "-frames:v", "1", "-q:v", "4", str(out)], capture_output=True, timeout=60)
            except Exception:
                return None
        return out if out.exists() and out.stat().st_size else None

    def uri(self, path, width=640):
        if path is None:
            return None
        key = (str(path), width)
        if key in self.cache:
            return self.cache[key]
        data, mime = None, "image/png"
        if self.Image:
            try:
                im = self.Image.open(path).convert("RGB")
                if im.width > width:
                    im = im.resize((width, max(1, round(im.height * width / im.width))))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=80)
                data, mime = buf.getvalue(), "image/jpeg"
            except Exception:
                data = None
        if data is None:
            data = Path(path).read_bytes()
            mime = "image/jpeg" if Path(path).suffix.lower() in (".jpg", ".jpeg") else "image/png"
        if len(data) > self.left:
            self.skipped += 1
            self.cache[key] = None
            return None
        self.left -= len(data)
        u = f"data:{mime};base64," + base64.b64encode(data).decode()
        self.cache[key] = u
        return u


def first_para(md_text, skip=("Редакция", "Сценарист", "Опора", "**English")):
    """Первый содержательный абзац markdown: не заголовок, не служебная строка."""
    for block in re.split(r"\n\s*\n", md_text or ""):
        b = block.strip()
        if not b or b.startswith(("#", "|", ">", "```")) or b.startswith(skip):
            continue
        return re.sub(r"\s*\n\s*", " ", b)
    return ""


def section_para(md_text, title):
    m = re.search(rf"^##\s+{re.escape(title)}\s*$(.*?)(?=^##\s|\Z)", md_text or "", re.M | re.S)
    return first_para(m.group(1)) if m else ""


def human_title(mem):
    """Название песни из заголовка брифа, логлайна или тритмента: «# Бриф · November»."""
    for f in ("00-brief.md", "script/logline.md", "script/treatment.md"):
        p = mem / f
        if not p.exists():
            continue
        head = (p.read_text(encoding="utf-8").splitlines() or [""])[0]
        if head.startswith("#") and "·" in head:
            t = re.split(r"\s+[—(]", head.split("·", 1)[1])[0].strip().strip("«»\"").strip()
            if t:
                return t
    return None


def img(uri, alt, cls="pic"):
    if not uri:
        return f'<div class="{cls} missing">нет картинки</div>'
    return f'<img class="{cls}" src="{uri}" alt="{E(alt)}">'


def chips(items, cls="chip"):
    return "".join(f'<span class="{cls}">{E(i)}</span>' for i in items if i)


def folded(text, cls="small"):
    t = str(text or "").strip()
    if len(t) <= NOTE_FOLD:
        return f'<p class="{cls}">{E(t)}</p>' if t else ""
    return (f'<details class="{cls}"><summary>{E(t[:300])}…</summary><p>{E(t)}</p></details>')


def build(pdir, max_mb):
    pdir = Path(pdir)
    mem = pdir / "clip-memory"
    media = Media(pdir, max_mb)
    try:
        project = read(lib.find_project_json(pdir)) or {}
    except SystemExit:
        project = {}
    sl = read(mem / "script" / "shotlist.json") or {}
    grid = read(mem / "song" / "grid.json") or {}
    brief = read(mem / "canon" / "anchor-brief.json") or {}
    budget = read(mem / "reports" / "budget.json") or {}
    acc_file = read(mem / "canon" / "anchors-accepted.json") or {}
    refs = (project.get("canon") or {}).get("refs") or {}
    anchors = {a["name"]: a for a in (brief.get("anchors") or []) if isinstance(a, dict) and a.get("name")}
    shots = [s for s in (sl.get("shots") or []) if isinstance(s, dict) and s.get("enabled", True)]
    sources = sl.get("sources") or {}
    warns = []

    # Приёмка якорей: принятые, предварительные (ждут Админа).
    status = {}
    for r in (acc_file.get("accepted") or []):
        if isinstance(r, dict) and r.get("anchor"):
            status[r["anchor"]] = ("accepted", r)
    for r in (acc_file.get("preliminary_waiting_andrey") or []):
        if isinstance(r, dict) and r.get("anchor"):
            status[r["anchor"]] = ("waiting", r)

    title = human_title(mem) or pdir.name
    logline_md, treat_md = mem / "script" / "logline.md", mem / "script" / "treatment.md"
    logline = (first_para(logline_md.read_text(encoding="utf-8")) if logline_md.exists() else "") \
        or (section_para(treat_md.read_text(encoding="utf-8"), "Логлайн") if treat_md.exists() else "")

    try:
        window = lib.hook_window(grid)
    except ValueError:
        window = None
    beat = float(grid.get("beat") or 0)
    spans = lib.shot_spans(grid, shots, window) if beat else [(None, None, False)] * len(shots)
    events = {e.get("id"): e for e in (grid.get("events") or []) if isinstance(e, dict) and e.get("id")}

    # ── картинки якорей: файл и откуда он ───────────────────────────────────────
    def anchor_pic(key, extra=None):
        st = status.get(key)
        if st:
            p = media.find(st[1].get("file"))
            if p:
                return p, ("✓ принят " + " ".join(x for x in (st[1].get("accepted_by"), st[1].get("accepted_on")) if x)
                           if st[0] == "accepted" else "предварительный — ждёт «да» Админа")
        p = media.find(refs.get(key) if isinstance(refs.get(key), str) else None, extra, f"anchors/{key}")
        if p:
            return p, "файл канона" + (" (приёмка не записана)" if not st else "")
        p = media.latest_variant(key)
        if p:
            return p, f"последний вариант на диске ({p.name}), приёмка не записана"
        return None, "картинки нет на диске" + (" — в каноне только ссылка Kie" if refs.get(key) else "")

    # ── кадр плана: файл и откуда он ───────────────────────────────────────────
    by_src = {}
    for s in shots:
        if s.get("src"):
            by_src.setdefault(s["src"], []).append(s)
    frames = {}
    for i, s in enumerate(shots):
        src = s.get("src")
        p = media.find(f"frames/{s.get('id')}") if src else None
        if p and src and len(by_src.get(src, [])) > 1 and media.find(f"frames/{src}") == p:
            p = None   # кадр с именем плана совпал с кадром источника — дальше подпишем как общий
        if p:
            frames[i] = (p, "кадр плана")
            continue
        p = media.find(f"frames/{src}") if src else media.find(f"frames/{s.get('id')}")
        if p:
            mates = [x.get("id") for x in by_src.get(src, [])] if src else []
            frames[i] = (p, f"стартовый кадр источника {src}, общий для {', '.join(mates)}" if len(mates) > 1
                         else ("стартовый кадр источника " + src if src else "кадр плана"))
            continue
        # кадра нет: hook одним дублем по референсам — стоп-кадр из снятого ролика
        vid = (pdir / "clips" / f"{src}.mp4") if src else None
        if vid is not None and vid.is_file() and beat:
            mates = by_src.get(src, [s])
            off = sum((m.get("beats") or 0) for m in mates[:mates.index(s)]) * beat + (s.get("beats") or 0) * beat / 2
            still = media.still(vid, off)
            if still:
                frames[i] = (still, f"стоп-кадр из дубля {src}.mp4 на ~{off:.1f} с (кадра заранее не было)")
                continue
        frames[i] = (None, f"кадра нет (frames/{src or s.get('id')}.png)")
        warns.append(f"{s.get('id')}: кадра нет")

    def frame_uri(i, w):
        p = frames.get(i, (None, ""))[0]
        return media.uri(p, w) if p else None

    used = []
    for s in shots:
        for a in (s.get("anchors") or []):
            if a not in used:
                used.append(a)
    used_in = {a: [s.get("id") for s in shots if a in (s.get("anchors") or [])] for a in used}
    unused = [k for k in anchors if k not in used_in]

    def mood_strip(pics_):
        if not pics_:
            return ""
        cells = "".join(f'<figure class="mood">{img(media.uri(q, 360), q.name, "thumb")}'
                        f'<figcaption>{E(q.relative_to(pdir).as_posix())}</figcaption></figure>' for q in pics_)
        return f'<h3 class="sec">Настроение — смотреть до «да»</h3><div class="moodrow">{cells}</div>'

    out = []
    # ── 1. Лист решения ─────────────────────────────────────────────────────────
    cover = acc_file.get("cover") if isinstance(acc_file.get("cover"), dict) else {}
    key_frame = media.find(cover.get("frame")) or (frames.get(0) or (None,))[0]
    clips = sorted((pdir / "clips").glob("*.mp4")) if (pdir / "clips").is_dir() else []
    outs = sorted((pdir / "output").glob("*.mp4")) if (pdir / "output").is_dir() else []
    pics = {a: anchor_pic(a, (anchors.get(a) or {}).get("ref") if isinstance((anchors.get(a) or {}).get("ref"), str) else None)
            for a in used}
    n_acc = sum(1 for a in used if (status.get(a) or ("",))[0] == "accepted")
    n_wait = [a for a in used if (status.get(a) or ("",))[0] == "waiting"]
    no_pic = [a for a in used if not pics[a][0]]
    with_frame = sum(1 for i in range(len(shots)) if frames[i][0])
    stage = [("Якоря в планах", f"{len(used)}: принято {n_acc}" + (f", ждут «да» {len(n_wait)}" if n_wait else "")
              + (f", без картинки {len(no_pic)}" if no_pic else "")),
             ("Кадры", f"{with_frame} из {len(shots)} планов"),
             ("Снято роликов (clips/)", str(len(clips))),
             ("Монтаж (output/)", ", ".join(p.name for p in outs[-3:]) or "нет")]
    meta = []
    for k, v in (("Форма", sl.get("form")), ("Отношение к тексту", sl.get("lyric_relation"))):
        if v:
            meta.append((k, v))
    dur = (window or {}).get("length") or grid.get("duration")
    if dur:
        tr = f"{float(dur):.1f} с" + (f" (окно {window['start']:.2f}–{window['end']:.2f} с трека)" if window else "")
        tr += f", {float(grid['bpm']):.1f} BPM" if grid.get("bpm") else ""
        meta.append(("Трек", tr))
    if project.get("platform"):
        meta.append(("Площадка", project.get("platform")))
    meta.append(("Планов", f"{len(shots)}, источников {len(by_src) or len(shots)}"))

    money = []
    if budget:
        verdict = str(budget.get("verdict") or "")
        money.append(("Вердикт сметы", verdict[:400] + ("…" if len(verdict) > 400 else "")))
        if budget.get("total_estimate_usd") is not None:
            money.append(("Итого", f"${budget.get('total_estimate_usd')}"))
        if "generation_allowed" in budget:
            ga = budget.get("generation_allowed")
            money.append(("Генерация разрешена", "да" if ga else "нет"))
            # поле и текст вердикта говорят разное — показать, а не выбирать за Админа
            if ga and re.search(r"generation_allowed\s*=\s*false|«да»[^.]{0,40}нет", verdict + str(budget.get("verdict_ru") or ""), re.I):
                money.append(("⚠ Расхождение", "поле generation_allowed = true, а текст сметы говорит, что «да» нет"))
        if budget.get("ceiling_named_by_andrey") is not None:
            money.append(("Потолок Админа", budget.get("ceiling_named_by_andrey")))
    else:
        money.append(("Смета", "reports/budget.json нет — денег до сметы не тратим"))

    mood = media.mood()
    look = []
    if not mood and not any(pics[a][0] for a in used) and not with_frame:
        look.append("в листе ни одной картинки: «да» дадут на слова. Положить картинки настроения "
                    "(обложку песни, образцы Админа, портреты героев из библиотеки) в clip-memory/refs/ "
                    "и собрать библию заново — до «да», а не после якорей")
        warns.append("нет ни одной картинки до «да»: ни настроения, ни якорей, ни кадров")
    look += [f"смета: {v}" for k, v in money if k.startswith("⚠")]
    look += [f"якорь {a} ждёт «да» Админа" for a in n_wait]
    no_rec = [a for a in used if a not in status and pics[a][0]]
    if no_rec:
        look.append(f"якоря без записи о приёмке (canon/anchors-accepted.json): {', '.join(no_rec)}")
    stills = sum(1 for i in range(len(shots)) if frames[i][1].startswith("стоп-кадр"))
    if stills:
        look.append(f"{stills} планов показаны стоп-кадрами из снятого дубля, а не заказанными кадрами")
    look += [f"источник {k}: сложный — {v.get('hard_ru')}" for k, v in sources.items()
             if isinstance(v, dict) and v.get("hard_ru")]
    look += [f"якорь {a}: {pics[a][1]}" for a in no_pic]
    if with_frame < len(shots):
        look.append(f"{len(shots) - with_frame} планов без кадра")
    out.append(f"""<section class="page cover">
<div class="coverrow"><div class="ctext"><div class="kicker">01 · ЛИСТ РЕШЕНИЯ</div><h1>{E(title)}</h1>
<p class="logline">{E(logline) or '<span class="missing">логлайн не записан (script/logline.md)</span>'}</p>
{f'<p class="change"><b>Что меняется.</b> {E(sl.get("change"))}</p>' if sl.get("change") else ''}</div>
<div class="ckey">{img(media.uri(key_frame, 520), 'ключевой кадр', 'pic') if key_frame else ''}</div></div>
{mood_strip(mood)}
<div class="cols"><div><h3 class="sec">Где стоим</h3><table class="meta">{''.join(f'<tr><th>{E(k)}</th><td>{E(v)}</td></tr>' for k, v in stage + meta)}</table></div>
<div><h3 class="sec">Деньги</h3><table class="meta">{''.join(f'<tr><th>{E(k)}</th><td{" class=warn" if k.startswith("⚠") else ""}>{E(v)}</td></tr>' for k, v in money)}</table>
<h3 class="sec">Смотреть до «да»</h3>{('<ul class="look">' + ''.join(f'<li>{E(x)}</li>' for x in look[:8]) + '</ul>') if look else '<p class="small">Открытых вопросов по комплекту нет.</p>'}</div></div>
</section>""")

    # ── 2. Канон ───────────────────────────────────────────────────────────────
    cards = []
    for key in used:
        a = anchors.get(key, {})
        pic, src_label = pics[key]
        if not pic:
            warns.append(f"якорь {key}: {src_label}")
        sts = ""
        for n, st in enumerate(a.get("states") or []):
            if not isinstance(st, dict):
                continue
            sp = anchor_pic(st["ref"])[0] if st.get("ref") else (pic if n == 0 else None)
            sts += (f'<div class="state">{img(media.uri(sp, 240), st.get("id"), "thumb") if sp else ""}'
                    f'<b>{E(st.get("id"))}</b> <i>{E(st.get("method"))}</i><br>{E(st.get("what_ru"))}</div>')
        cards.append(f"""<div class="anchor">{img(media.uri(pic, 520), key)}
<div class="body"><div class="code">{E(key)} <span>{E(a.get('kind') or '')}</span></div>
<div class="src">{E(src_label)}</div>
<p>{E(a.get('what')) if a else '<span class="missing">нет в anchor-brief.json — только в каноне</span>'}</p>
<p class="small"><b>В планах:</b> {E(', '.join(used_in[key]))}</p>
{folded('Держит: ' + ', '.join(map(str, a['holds']))) if isinstance(a.get('holds'), list) and a.get('holds') else ''}
{f'<div class="states"><div class="sub">Состояния</div>{sts}</div>' if sts else ''}
</div></div>""")
    out.append(f"""<section class="page"><div class="kicker">02 · ВИЗУАЛЬНЫЙ КАНОН</div>
<h2>Кто и где</h2>{''.join(cards) or '<p class="missing">в планах нет якорей</p>'}
{f'<p class="small">В каноне, но ни в одном включённом плане: {E(", ".join(unused))}.</p>' if unused else ''}</section>""")

    # ── 3. Контактный лист и раскадровка ──────────────────────────────────────
    def tm(i):
        st_, en_, _ = spans[i] if i < len(spans) else (None, None, False)
        return f"{st_:.1f}–{en_:.1f} с" if st_ is not None and en_ is not None else f"{shots[i].get('beats')} дол."

    sheet, cur = [], None
    for i, s in enumerate(shots):
        if s.get("section") != cur:
            cur = s.get("section")
            sheet.append(f'<div class="sheetsec">{E(cur)}</div>')
        sheet.append(f'<a class="cell" href="#{E(s.get("id"))}">{img(frame_uri(i, 220), s.get("id"), "thumb")}'
                     f'<span>{E(s.get("id"))} · {E(tm(i))}</span></a>')
    rows, cur = [], None
    for i, s in enumerate(shots):
        if s.get("section") != cur:
            cur = s.get("section")
            rows.append(f'<h3 class="sec">{E(cur)}</h3>')
        tags = [s.get("size"), s.get("angle"), s.get("movement")] + (["→ " + str(s["dir"])] if s.get("dir") else [])
        hit = s.get("hit")
        hit_txt = ""
        if hit is not None:
            ev = events.get(hit) if not isinstance(hit, (int, float)) else None
            hit_txt = (f'<div class="hit">удар: {E(hit)}' + (f' · {E(ev.get("t"))} с · {E(ev.get("what_ru") or ev.get("kind"))}'
                       if ev else (f' · {hit} с' if isinstance(hit, (int, float)) else '')) + '</div>')
        states = s.get("states") if isinstance(s.get("states"), dict) else {}
        hard = (sources.get(s.get("src")) or {}).get("hard_ru") if s.get("src") else None
        lyric = s.get("lyric") or s.get("line")
        rows.append(f"""<div class="shot{' hard' if hard else ''}" id="{E(s.get('id'))}">
<div class="fcol">{img(frame_uri(i, 420), s.get('id'), 'frame')}<div class="src">{E(frames[i][1])}</div></div>
<div class="body"><div class="code">{E(s.get('id'))} · {E(tm(i))}{f' · src {E(s.get("src"))}' if s.get('src') else ''}</div>
{f'<p class="lyric">«{E(lyric)}»</p>' if lyric else ''}
<div>{chips(tags)}{chips(s.get('anchors') or [], 'chip a')}{chips([f'{k}: {v}' for k, v in states.items()], 'chip st')}</div>
{folded(s.get('note'), 'note')}
{f'<p class="small"><b>Монтаж:</b> {E(s.get("montage_note"))}</p>' if s.get('montage_note') else ''}
{hit_txt}{f'<div class="hardnote">сложный источник: {E(hard)}</div>' if hard else ''}
<details class="prompt"><summary>Что заказано модели</summary><p>{E(s.get('content'))}</p><p>{E(s.get('light'))}</p></details>
</div></div>""")
    out.append(f"""<section class="page"><div class="kicker">03 · РАСКАДРОВКА</div>
<h2>Контактный лист</h2><div class="sheet">{''.join(sheet)}</div>
<h2 style="margin-top:40px">План за планом</h2>{''.join(rows) or '<p class="missing">шот-листа нет</p>'}</section>""")

    # ── 4. Швы и удары ─────────────────────────────────────────────────────────
    idx = {s.get("id"): i for i, s in enumerate(shots)}
    seams = []
    for j in (sl.get("joints") or []):
        if not isinstance(j, dict) or j.get("after") not in idx or idx[j["after"]] + 1 >= len(shots):
            continue
        ia = idx[j["after"]]
        a_, b_ = shots[ia], shots[ia + 1]
        if not (frames[ia][0] and frames[ia + 1][0]):
            warns.append(f"шов после {a_.get('id')}: пару кадров не сверить — кадра нет")
        seams.append(f"""<div class="seam"><div class="pair">{img(frame_uri(ia, 360), a_.get('id'), 'frame')}
<div class="cut">{E(j.get('kind') or 'cut')}</div>{img(frame_uri(ia + 1, 360), b_.get('id'), 'frame')}</div>
<div class="code">{E(a_.get('id'))} → {E(b_.get('id'))} · через {E(j.get('via'))}</div><p>{E(j.get('keep_ru'))}</p></div>""")
    hits = [(s, s.get("hit")) for s in shots if s.get("hit") is not None]
    ev_rows = "".join(
        f"<tr><td>{E(e.get('id'))}</td><td>{E(e.get('t'))}</td><td>{E(e.get('kind'))}</td><td>{E(e.get('what_ru'))}</td>"
        f"<td>{E(', '.join(s.get('id') for s, h in hits if h == e.get('id')) or '—')}</td></tr>" for e in events.values())
    if seams or ev_rows:
        out.append(f"""<section class="page"><div class="kicker">04 · ШВЫ И УДАРЫ</div>
<h2>Что переходит через склейку и как мы это получим</h2>{''.join(seams)}
{f'<h3 class="sec">События трека</h3><table class="grid"><tr><th>id</th><th>с</th><th>вид</th><th>что</th><th>планы</th></tr>{ev_rows}</table>' if ev_rows else ''}
</section>""")

    # ── 5. Проверка комплекта ──────────────────────────────────────────────────
    def mark(i):
        p, lab = frames[i]
        if not p:
            return '<td class="no">—</td>'
        if lab.startswith("стоп-кадр"):
            return '<td title="стоп-кадр из дубля">дубль</td>'
        if "общий" in lab:
            return '<td title="общий кадр источника">общий</td>'
        return '<td class="yes">✓</td>'
    trs = "".join(
        f"<tr><td>{E(s.get('id'))}</td><td>{E(tm(i))}</td>{mark(i)}"
        f"<td>{' '.join((E(a) + ('' if pics.get(a, (None,))[0] else ' ✗')) for a in (s.get('anchors') or [])) or '—'}</td>"
        f"<td>{E(', '.join(f'{k}:{v}' for k, v in (s.get('states') or {}).items())) if isinstance(s.get('states'), dict) else ''}</td>"
        f"<td>{E(s.get('hit') if s.get('hit') is not None else '')}</td></tr>" for i, s in enumerate(shots))
    gates = [(n, (pdir / ".gates" / f"{n}-ok.json").exists()) for n in ("script", "density", "prompts")]
    r44 = "" if (seams or ev_rows or any(s.get("states") or s.get("dir") for s in shots)) else \
        '<p class="small">Швы, состояния и удары в этом проекте не записаны: поля появились 11.12.2026 (R44).</p>'
    out.append(f"""<section class="page"><div class="kicker">05 · ПРОВЕРКА КОМПЛЕКТА</div>
<h2>План × кадр × якоря</h2>{r44}
<p class="small">Гейты: {' · '.join(f'{n} {"✓" if ok else "—"}' for n, ok in gates)}. ✗ у якоря — картинки нет на диске.</p>
<table class="grid"><tr><th>план</th><th>время</th><th>кадр</th><th>якоря</th><th>состояния</th><th>удар</th></tr>{trs}</table>
{('<ul class="warns">' + ''.join(f'<li>{E(w)}</li>' for w in warns[:40]) + (f'<li>… и ещё {len(warns) - 40}</li>' if len(warns) > 40 else '') + '</ul>') if warns else ''}
</section>""")

    page = f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>{E(title)} · библия клипа</title><style>{CSS}</style></head><body>
<header><span>{E(title).upper()} / БИБЛИЯ КЛИПА</span><span>{date.today().strftime('%d.%m.%Y')}</span></header>
{''.join(out)}
<footer>Собрано bible.py из файлов проекта. Ничего не придумано: чего нет в проекте — того нет и здесь.
Полная смета — clip-memory/reports/budget.json, решения и риски — reports/pitch.md.</footer>
</body></html>"""
    return page, warns, media.skipped, with_frame, len(shots)


CSS = """
:root{--ink:#1d1b18;--soft:#5b564e;--paper:#f6f2ea;--card:#fffdf8;--line:#ddd5c6;--acc:#9a3b26;--ok:#2f6b43}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 Georgia,'Times New Roman',serif}
header{display:flex;justify-content:space-between;padding:14px 40px;border-bottom:1px solid var(--line);
 font:12px/1 'Courier New',monospace;letter-spacing:2px;color:var(--soft);position:sticky;top:0;background:var(--paper);z-index:2}
.page{max-width:1100px;margin:0 auto;padding:48px 40px;border-bottom:1px solid var(--line);page-break-after:always}
.kicker{font:12px 'Courier New',monospace;letter-spacing:3px;color:var(--acc);margin-bottom:10px}
h1{font-size:52px;margin:0 0 18px;line-height:1.05}h2{font-size:30px;margin:0 0 24px}
h3.sec{font:13px 'Courier New',monospace;letter-spacing:2px;text-transform:uppercase;color:var(--acc);
 border-top:2px solid var(--ink);padding-top:8px;margin:28px 0 12px}
.moodrow{display:flex;flex-wrap:wrap;gap:10px;margin:8px 0 16px}.mood{margin:0;width:170px}.mood img{width:170px;height:auto;border-radius:4px}.mood figcaption{font-size:10px;color:#777;word-break:break-all}
.coverrow{display:flex;gap:32px;align-items:flex-start}.ctext{flex:1}.ckey{width:300px;flex:none}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:40px}
.logline{font-size:21px;line-height:1.45}.change{color:var(--soft)}
table.meta{border-collapse:collapse}table.meta th{text-align:left;font-weight:normal;color:var(--soft);
 padding:5px 18px 5px 0;vertical-align:top}table.meta td{padding:5px 0}td.warn{color:var(--acc);font-weight:bold}
.look li{margin-bottom:4px}
.anchor,.shot{display:flex;gap:22px;background:var(--card);border:1px solid var(--line);padding:16px;margin-bottom:14px;break-inside:avoid}
.anchor>.pic,.anchor>img{width:260px;flex:none}.fcol{width:300px;flex:none}
img.pic,img.frame{display:block;width:100%;height:auto;max-height:420px;object-fit:contain;background:#ece5d8;border:1px solid var(--line)}
.missing.pic,.missing.frame{display:flex;align-items:center;justify-content:center;min-height:150px;width:260px;flex:none;
 background:repeating-linear-gradient(45deg,#eee6d8,#eee6d8 8px,#f6f0e6 8px,#f6f0e6 16px);color:var(--soft);font:12px monospace}
.fcol .missing.frame{width:100%}
.src{font:11px 'Courier New',monospace;color:var(--soft);margin:4px 0}
.body{flex:1;min-width:0}.code{font:13px 'Courier New',monospace;color:var(--acc);margin-bottom:4px}.code span{color:var(--soft)}
.small,.note{font-size:13px;color:var(--soft)}p{margin:6px 0}.lyric{font-size:19px;font-style:italic}
details summary{cursor:pointer}details.prompt{font-size:12px;color:var(--soft);margin-top:6px}
.chip{display:inline-block;font:11px 'Courier New',monospace;border:1px solid var(--line);padding:1px 6px;margin:0 4px 4px 0}
.chip.a{border-color:#b9c7b0;background:#eef3ea}.chip.st{border-color:#d8b9a8;background:#f7ebe4}
.states{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.sub{width:100%;font:12px monospace;color:var(--soft)}
img.thumb{width:110px;height:auto;border:1px solid var(--line)}.state{font-size:13px;max-width:240px}
.sheet{display:flex;flex-wrap:wrap;gap:8px}.sheetsec{width:100%;font:12px 'Courier New',monospace;color:var(--acc);
 letter-spacing:2px;text-transform:uppercase;margin-top:10px}.cell{width:120px;font:10px monospace;color:var(--soft);text-decoration:none}
.cell img.thumb,.cell .thumb{width:120px;display:block}.cell .missing.thumb{height:68px;display:flex;align-items:center;
 justify-content:center;background:#eee6d8;font-size:9px}
.hit{font:12px 'Courier New',monospace;color:var(--ok);margin-top:6px}
.shot.hard{border-left:4px solid var(--acc)}.hardnote{font-size:13px;color:var(--acc);margin-top:6px}
.seam{background:var(--card);border:1px solid var(--line);padding:16px;margin-bottom:14px;break-inside:avoid}
.pair{display:flex;align-items:center;gap:10px}.pair .frame{width:46%}.pair .cut{font:12px monospace;color:var(--acc)}
table.grid{border-collapse:collapse;width:100%;font-size:13px}table.grid th,table.grid td{border-bottom:1px solid var(--line);padding:5px;text-align:left}
td.no{color:var(--acc)}td.yes{color:var(--ok)}
.warns{font-size:13px;color:var(--soft)}.missing{color:var(--acc)}
footer{max-width:1100px;margin:0 auto;padding:24px 40px 60px;font-size:12px;color:var(--soft)}
@media print{header{position:static}.page{border:none}details{display:block}}
"""


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=None)
    ap.add_argument("--out", default=None, help="куда писать (по умолчанию clip-memory/reports/bible.html)")
    ap.add_argument("--max-mb", type=float, default=20, help="потолок картинок в книге, МБ")
    args = ap.parse_args()
    pdir = lib.project_dir(args.project)
    if not (Path(pdir) / "clip-memory").exists():
        lib.fail(f"в {pdir} нет clip-memory — это не проект клипа")
    page, warns, skipped, with_frame, n = build(pdir, args.max_mb)
    out = Path(args.out) if args.out else Path(pdir) / "clip-memory" / "reports" / "bible.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"библия: {out} · {out.stat().st_size / 1024 / 1024:.1f} МБ · кадров {with_frame}/{n} · "
          f"пропусков {len(warns)}" + (f" · картинок не влезло в потолок: {skipped}" if skipped else ""))


if __name__ == "__main__":
    main()
