# clip_film.py — клип целиком одной ролью: сетка под дубль модели, два плоских файла, конвейер кадр → видео (22.12.2026).
#
# Зачем. Codex 21.12.2026 снял полный 4-минутный клип «Oscar» за два часа (съёмка всего клипа — 14 минут,
# ≈2 700 кр. Kie). Полный путь ClipMaker тот же клип вёл бы сутки (замер <проект>: 24,9 ч, из них работа машины
# 4,6 ч): время уходит не на генерацию, а на передачи между ролями и остановки перед каждой партией. Админ 22.12.2026
# попросил разобрать Codex, «чтоб, может быть, мы оптимизировали свои процессы в клипмейкере», и принял план
# <проект>/PLAN-BYSTRYJ-KLIP.md словами «Да, по плану».
#
# Что взято у Codex: сценарий и промпты двумя плоскими файлами; сетка «план = половина дубля модели» (дубль 8 с при
# 128 BPM = 16 долей = два плана по 8 долей, планы двух дублей чередуются A B A B — так Codex и монтировал); параллельные
# заказы; монтаж формулой по сетке. Что оставлено своё, потому что этого Codex не хватило: разбор каждого кадра до видео
# с отдельной проверкой лица по эталону (у Codex Павел в разных планах разный) и проверка повторов (у Codex дальний план
# дважды подряд, финальный крупный трижды). Деньги держат те же гейты, что везде: смета с «да» Админа (budget.json),
# предполёт на каждую партию (потолок, баланс, разобранные кадры), сверка первого кадра после каждой партии.
#
#   grid      заготовка story.txt по сетке такта: планы по половине дубля, источники парами
#   init      story.txt + scenes.txt → shotlist.json, project.json, якоря; гейты script, density, prompts, lang; повторы
#   check     повторы: источник сверх длины дубля, одинаковые промпты, похожие кадры
#   frames    кадры параллельно (frames.js по частям), --key — только трудные и опорные (до «да»)
#   review    разбор кадра: пять видов + лицо по эталону у кадров с героем
#   sheet     лист всех кадров одной картинкой
#   board     раскадровка HTML: трек, планы под музыкой, смета
#   estimate  смета; с --approve "слова Админа" пишет budget.json
#   shoot     видео партиями: предполёт → video.js → книга расходов → сверка; --probe — только трудные
#   assemble  монтаж по сетке: точное число кадров на план, звук трека
#
# Файлы (папка проекта/film/):
#   story.txt   шапка «# ключ: значение» (form, lyric_relation, change, reality, miracle), затем по строке на план:
#               S01 | раздел | доли | источник | крупность | ракурс | движение | якоря | что в кадре | свет | зачем
#               «что в кадре» и «свет» — по-английски (машинный слой, gate_lang), «зачем» — по-русски.
#   scenes.txt  шапка: «# ref имя person|object: путь или https», «# model:», «# resolution:», «# aspect:», «# take:»,
#               «# style:», «# must:», «# neg:»; затем по строке на источник (один дубль модели):
#               A01 | якоря через запятую | кадр (англ.) | движение (англ.) | hard
#   Править только эти два файла; project.json и shotlist.json — производные, init их переписывает.
import argparse
import base64
import html
import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import clip_ledger
import motion_cost
import motion_prices

lib.setup_io()
SCRIPTS = Path(__file__).resolve().parent
STORY_COLS = ("id", "section", "beats", "src", "size", "angle", "movement", "anchors", "content", "light", "note")
SCENE_COLS = ("id", "refs", "frame", "motion", "flags")
CHECK_KINDS = ("light", "camera", "color", "physics", "composition")
KIND_RU = {"light": "свет", "camera": "камера", "color": "цвет", "physics": "физика", "composition": "композиция",
           "face": "лицо"}
MIN_REVIEW = 8
SIMILAR_PROMPT = 0.7      # доля общих слов у промптов двух источников, выше — почти тот же кадр
# Расстояние aHash (256 бит) кадров двух источников. Замер на кадрах Codex 22.12.2026: дальний план над рекой, снятый
# дважды (его 15 и 17), — 22; цветочница дважды (16 и 29) — 34; ближайшие разные планы — от 39.
SIMILAR_FRAME = 24        # не дальше — один и тот же план
SIMILAR_FRAME_WARN = 36   # не дальше — похоже, посмотреть глазами


# ── общее ─────────────────────────────────────────────────────────────────────────────────────────
def _q(p):
    return '"' + str(p).replace("\\", "/") + '"'


def _pdir(args):
    return lib.project_dir(args.project)


def _film(pdir):
    return Path(pdir) / "film"


def _grid(pdir):
    p = Path(pdir) / "clip-memory" / "song" / "grid.json"
    if not p.exists():
        lib.fail(f"нет {p}: сначала сетка такта (clip-musicologist). Без неё планы не на что класть.")
    g = lib.read_json(p)
    for k in ("bpm", "beat", "duration"):
        if not g.get(k):
            lib.fail(f"в grid.json нет {k}: сетка неполная")
    return g


def _split(line, n, where):
    parts = [p.strip() for p in line.split("|")]
    if len(parts) < n - 1 or len(parts) > n:
        lib.fail(f"{where}: {len(parts)} колонок, нужно {n} (последняя необязательна): «{line[:80]}»")
    return parts + [""] * (n - len(parts))


def read_story(pdir):
    p = _film(pdir) / "story.txt"
    if not p.exists():
        lib.fail(f"нет {p}: заготовку даёт python clip_film.py grid --project …")
    head, shots = {}, []
    for i, raw in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = re.match(r"#\s*([\w_]+)\s*:\s*(.*)$", line)
            if m:
                head[m.group(1).lower()] = m.group(2).strip()
            continue
        c = dict(zip(STORY_COLS, _split(line, len(STORY_COLS), f"story.txt:{i}")))
        try:
            c["beats"] = int(c["beats"])
        except ValueError:
            lib.fail(f"story.txt:{i}: доли «{c['beats']}» — нужно целое число")
        c["anchors"] = [a.strip() for a in c["anchors"].split(",") if a.strip()]
        shots.append(c)
    if not shots:
        lib.fail("story.txt: нет ни одного плана")
    return head, shots


def read_scenes(pdir):
    p = _film(pdir) / "scenes.txt"
    if not p.exists():
        lib.fail(f"нет {p}: по строке на источник «A01 | якоря | кадр | движение | hard»")
    head, refs, srcs = {}, {}, []
    for i, raw in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = re.match(r"#\s*ref\s+([\w-]+)\s+(person|object)\s*:\s*(.+)$", line, re.I)
            if m:
                refs[m.group(1)] = {"kind": m.group(2).lower(), "src": m.group(3).strip()}
                continue
            if re.match(r"#\s*ref\b", line, re.I):
                lib.fail(f"scenes.txt:{i}: «# ref имя person|object: путь». Место якорем здесь не заводится: "
                         "ему нужны три плана и красота (anchor-brief), это полный путь или ref_library")
            m = re.match(r"#\s*([\w_]+)\s*:\s*(.*)$", line)
            if m:
                head[m.group(1).lower()] = m.group(2).strip()
            continue
        c = dict(zip(SCENE_COLS, _split(line, len(SCENE_COLS), f"scenes.txt:{i}")))
        c["refs"] = [a.strip() for a in c["refs"].split(",") if a.strip()]
        c["hard"] = "hard" in c["flags"].lower()
        srcs.append(c)
    if not srcs:
        lib.fail("scenes.txt: нет ни одного источника")
    return head, refs, srcs


def take_sec(cfg, head):
    return float(head.get("take") or cfg.get("film_take_sec", 8))


def beats_per_take(grid, take):
    """Сколько долей держит один дубль: вниз до кратного 4, чтобы склейки ложились на сильную долю."""
    n = int(math.floor(take * float(grid["bpm"]) / 60.0 + 1e-6))
    return max(4, n - n % 4)


def timeline(grid, shots):
    """[(начало, конец)] в секундах. Первый план берёт и затакт до first_beat, последний — хвост до конца трека."""
    beat, fb, dur = float(grid["beat"]), float(grid.get("first_beat") or 0), float(grid["duration"])
    out, cum = [], 0
    for i, s in enumerate(shots):
        start = 0.0 if i == 0 else fb + cum * beat
        cum += s["beats"]
        end = dur if i == len(shots) - 1 else fb + cum * beat
        out.append((round(start, 4), round(end, 4)))
    return out


def src_use(grid, shots):
    """src → [(индекс плана, секунды плана, смещение внутри дубля)] в порядке монтажа."""
    use, off = defaultdict(list), defaultdict(float)
    for i, (s, (a, b)) in enumerate(zip(shots, timeline(grid, shots))):
        use[s["src"]].append((i, b - a, off[s["src"]]))
        off[s["src"]] += b - a
    return use


def _load_project(pdir):
    pjson = lib.find_project_json(pdir)
    return pjson, lib.read_json(pjson)


def _run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# ── grid ──────────────────────────────────────────────────────────────────────────────────────────
def cmd_grid(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    grid = _grid(pdir)
    take = float(args.take or cfg.get("film_take_sec", 8))
    per_take = beats_per_take(grid, take)
    shot_beats = max(4, per_take // 2)
    beat, fb, dur = float(grid["beat"]), float(grid.get("first_beat") or 0), float(grid["duration"])
    total = int(round((dur - fb) / beat))
    sections = grid.get("sections") or []

    def section_at(t):
        for s in sections:
            if float(s.get("start", 0)) <= t < float(s.get("end", 0)):
                return s.get("name")
        return sections[-1].get("name") if sections else "?"

    lens, left = [], total
    while left > 0:
        n = min(shot_beats, left)
        if 0 < left - n < 4:          # хвост короче такта не оставляем отдельным планом
            n = left
        lens.append(n)
        left -= n
    lines = [f"# form: narrative", f"# lyric_relation: illustrate", f"# change: ",
             f"# сетка: {grid['bpm']} BPM, доля {beat:.4f} с; дубль {take:g} с = {per_take} долей, план {shot_beats} долей; "
             f"источники парами: план A, план B, вторая половина A, вторая половина B",
             "# S01 | раздел | доли | источник | крупность | ракурс | движение | якоря | что в кадре (англ.) | "
             "свет (англ.) | зачем"]
    cum = 0
    for i, n in enumerate(lens):
        pair, pos = divmod(i, 4)
        src = f"A{pair * 2 + (pos % 2) + 1:02d}"
        t = 0.0 if i == 0 else fb + cum * beat
        lines.append(f"S{i + 1:02d} | {section_at(t)} | {n} | {src} |  |  |  |  |  |  | ")
        cum += n
    out = _film(pdir) / ("story.txt" if not (_film(pdir) / "story.txt").exists() else "story.grid.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    n_src = len({ln.split("|")[3].strip() for ln in lines if not ln.startswith("#")})
    first_len = fb + lens[0] * beat
    print(f"── СЕТКА · {pdir.name} " + "─" * 24)
    print(f"  трек {dur:.1f} с, {grid['bpm']} BPM; дубль {take:g} с = {per_take} долей; план {shot_beats} долей "
          f"= {shot_beats * beat:.2f} с")
    print(f"  планов {len(lens)}, источников (дублей) {n_src}")
    if first_len > take:
        print(f"  ВНИМАНИЕ: первый план с затактом {first_len:.2f} с длиннее дубля {take:g} с — сократи ему доли")
    lib.ok(f"заготовка: {out}. Заполнить колонки; источники можно переставлять, длина источника — не больше дубля.")
    return 0


# ── проверки повторов ─────────────────────────────────────────────────────────────────────────────
def _words(text):
    return {w for w in re.findall(r"[a-zа-яё]{4,}", (text or "").lower())}


def repeat_problems(pdir, grid, shots, srcs, take, cfg, frames=True):
    """(красные, предупреждения). Красное — то, что не смонтировать или что точно повтор."""
    errors, warns = [], []
    by_src = {s["id"]: s for s in srcs}
    for src, uses in src_use(grid, shots).items():
        if src not in by_src:
            errors.append(f"источник {src} назван в story.txt, но его нет в scenes.txt")
            continue
        need = sum(u[1] for u in uses)
        if need > take + 0.05:
            errors.append(f"источник {src}: планы {', '.join(shots[u[0]]['id'] for u in uses)} забирают {need:.2f} с, "
                          f"а дубль {take:g} с — монтировать нечего")
    unused = [s["id"] for s in srcs if s["id"] not in {sh["src"] for sh in shots}]
    if unused:
        warns.append(f"источники без планов (выключены, не снимаются): {', '.join(unused)}")
    for i, a in enumerate(srcs):
        for b in srcs[i + 1:]:
            wa, wb = _words(a["frame"]), _words(b["frame"])
            if wa and wb:
                j = len(wa & wb) / len(wa | wb)
                if j >= 0.95:
                    errors.append(f"источники {a['id']} и {b['id']}: кадр описан одинаково — это один план дважды")
                elif j >= SIMILAR_PROMPT:
                    warns.append(f"источники {a['id']} и {b['id']}: кадры описаны почти одинаково ({j:.0%} общих слов)")
    if frames:
        import gate_conformance
        ff = cfg.get("ffmpeg")
        hashes = {}
        for s in srcs:
            fp = Path(pdir) / "frames" / f"{s['id']}.png"
            if ff and fp.exists():
                h = gate_conformance.ahash(ff, str(fp))
                if h is not None:
                    hashes[s["id"]] = h
        ids = list(hashes)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                d = gate_conformance.hamming(hashes[a], hashes[b])
                if d <= SIMILAR_FRAME:
                    errors.append(f"кадры {a} и {b} почти одинаковы (aHash {d}) — второй план того же вида, "
                                  "переписать один из кадров (у Codex дальний план над рекой шёл дважды). "
                                  "Повтор задуман (рамка клипа) — сказать Админу, а не снимать молча")
                elif d <= SIMILAR_FRAME_WARN:
                    warns.append(f"кадры {a} и {b} похожи (aHash {d}) — посмотреть рядом, не один ли это план")
    return errors, warns


def cmd_check(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    grid = _grid(pdir)
    _, shots = read_story(pdir)
    head, _, srcs = read_scenes(pdir)
    errors, warns = repeat_problems(pdir, grid, shots, srcs, take_sec(cfg, head), cfg)
    for w in warns:
        print(f"[~] {w}")
    if errors:
        print("ПОВТОРЫ:", file=sys.stderr)
        for e in errors:
            print(f"  · {e}", file=sys.stderr)
        raise SystemExit(2)
    lib.ok(f"повторов нет: {len(shots)} планов, {len(srcs)} источников")
    return 0


# ── init ──────────────────────────────────────────────────────────────────────────────────────────
def cmd_init(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    grid = _grid(pdir)
    shead, shots = read_story(pdir)
    head, refs, srcs = read_scenes(pdir)
    pjson, project = _load_project(pdir)
    take = take_sec(cfg, head)
    model = head.get("model") or "grok-imagine-video-1-5-preview"
    res = head.get("resolution")
    if not res:
        lib.fail("в шапке scenes.txt нет «# resolution: 720p» или «1080p». Разрешение решает цену вдвое — "
                 "назвать явно (смета печатает обе цены).")
    try:
        if motion_prices.lookup(cfg, model, take, res) is None:
            lib.fail(f"модели {model} нет в motion_prices (config/paths.json): цену не посчитать")
    except motion_prices.NoPrice as e:
        lib.fail(str(e))
    long_msg = motion_prices.too_long(cfg, model, take)
    if long_msg:
        lib.fail(long_msg)
    ids = [s["id"] for s in shots]
    dup = [k for k, n in Counter(ids).items() if n > 1]
    if dup:
        lib.fail(f"story.txt: повторяются id планов {', '.join(dup)}")
    sids = [s["id"] for s in srcs]
    dup = [k for k, n in Counter(sids).items() if n > 1]
    if dup:
        lib.fail(f"scenes.txt: повторяются id источников {', '.join(dup)}")
    for s in srcs:
        if not s["frame"] or not s["motion"]:
            lib.fail(f"scenes.txt {s['id']}: нужны кадр и движение")
        miss = [r for r in s["refs"] if r not in refs and r not in ((project.get("canon") or {}).get("refs") or {})]
        if miss:
            lib.fail(f"scenes.txt {s['id']}: якоря {', '.join(miss)} не объявлены строкой «# ref имя person|object: путь»")

    # якоря: заливка в Kie бесплатна; повторно не заливаем тот же файл
    import clip_order
    canon = project.setdefault("canon", {})
    canon_refs = canon.setdefault("refs", {})
    film_meta = project.setdefault("film", {})
    uploaded = film_meta.setdefault("refs_sha1", {})
    base = _film(pdir)
    for name, r in refs.items():
        src = r["src"]
        if src.startswith(("http://", "https://")):
            canon_refs[name] = src
            continue
        path = Path(src) if Path(src).is_absolute() else base / src
        if not path.exists():
            lib.fail(f"якорь {name}: нет файла {path}")
        sha = lib.file_sha1(path)
        if uploaded.get(name) == sha and canon_refs.get(name):
            continue
        canon_refs[name] = clip_order.upload_ref(cfg, path, f"{pdir.name}-{name}")
        uploaded[name] = sha
        print(f"  якорь {name}: залит в Kie")
    for k in ("style", "must", "neg"):
        if head.get(k):
            canon[k] = [head[k]] if k == "must" else head[k]
    canon.setdefault("silence", [])

    mem = Path(pdir) / "clip-memory"
    brief_p = mem / "canon" / "anchor-brief.json"
    brief_p.parent.mkdir(parents=True, exist_ok=True)
    brief = lib.read_json(brief_p) if brief_p.exists() else {}
    if brief and not brief.get("_film"):
        print("  anchor-brief.json написан не этим скриптом — оставлен как есть")
    else:
        lib.write_json(brief_p, {"_film": True, "_comment": "из шапки film/scenes.txt (clip_film.py init); править там",
                                 "anchors": [{"name": n, "id": n, "kind": r["kind"], "ref": r["src"]}
                                             for n, r in refs.items()]})

    hero = [n for n, r in refs.items() if r["kind"] == "person"]
    tl = timeline(grid, shots)
    sl_shots = []
    for s, (a, b) in zip(shots, tl):
        sh = {k: s[k] for k in ("id", "section", "beats", "src", "size", "angle", "movement", "anchors",
                                "content", "light", "note")}
        if not sh["anchors"]:
            sh["anchors_free"] = True
        sl_shots.append(sh)
    used_src = {s["src"] for s in shots}
    sources = {s["id"]: {"desc": s["frame"][:160], "shots": [x["id"] for x in shots if x["src"] == s["id"]]}
               for s in srcs if s["id"] in used_src}
    sl = {"project": project.get("project"), "form": shead.get("form", ""),
          "lyric_relation": shead.get("lyric_relation", ""), "change": shead.get("change", ""),
          "shots": sl_shots, "sources": sources, "_film": "из film/story.txt (clip_film.py init); править там"}
    for k in ("reality", "miracle"):
        if shead.get(k):
            sl[k] = shead[k]
    (mem / "script").mkdir(parents=True, exist_ok=True)
    lib.write_json(mem / "script" / "shotlist.json", sl)

    first_t = {}
    for s, (a, b) in zip(shots, tl):
        first_t.setdefault(s["src"], (a, b))
    scenes = []
    for s in srcs:
        t = first_t.get(s["id"], (0, take))
        scenes.append({"id": s["id"], "block": 1, "t": [round(t[0], 2), round(t[0] + take, 2)], "cut": 0,
                       "enabled": s["id"] in used_src, "refs": s["refs"], "scene": s["frame"], "motion": s["motion"],
                       "duration": int(take) if float(take).is_integer() else take,
                       **({"hard": True} if s["hard"] else {})})
    project["scenes"] = scenes
    aspect = head.get("aspect") or "16:9"
    w, h = (1920, 1080) if aspect == "16:9" else (1080, 1920) if aspect == "9:16" else (1080, 1080)
    project.setdefault("image", {})["aspect_ratio"] = aspect
    project["video"] = {**(project.get("video") or {}), "provider": "api", "model": model, "resolution": res,
                        "duration": int(take) if float(take).is_integer() else take, "aspect_ratio": aspect}
    project["render"] = {**(project.get("render") or {}), "width": w, "height": h, "fps": 24}
    project["song"] = {**(project.get("song") or {}), "duration": float(grid["duration"]), "bpm": grid["bpm"],
                       "beat": grid["beat"], "first_beat": grid.get("first_beat", 0)}
    film_meta.update({"mode": "film", "take_sec": take, "hero": hero, "updated": date.today().isoformat()})
    lib.write_json(pjson, project)
    lib.log_decision(pdir, "project-mode", pdir.name, "film", "клип целиком одной ролью (clip_film.py)",
                     ["full", "order"], "clip_film init")

    print(f"── FILM · {pdir.name} " + "─" * 26)
    print(f"  планов {len(shots)}, источников {len(srcs)} (снимаются {len(used_src)}), дубль {take:g} с, "
          f"{model} {res} {aspect}; герои: {', '.join(hero) or '—'}")
    bad = False
    # Эталонов мало, как у Codex (герои, места словами), — гейт плотности скажет «монотонно». Это решение
    # сценария, а не обход: причина пишется в шапку scenes.txt «# sparse_ok: …» и уходит в маркер гейта.
    sparse = ["--sparse-ok", head["sparse_ok"]] if head.get("sparse_ok") else []
    for gate, extra in (("gate_script.py", []), ("gate_density.py", sparse), ("gate_prompts.py", []),
                        ("gate_lang.py", [])):
        code, out = _run([sys.executable, str(SCRIPTS / gate), "--project", str(pdir)] + extra)
        last = [l for l in out.strip().splitlines() if l.strip()]
        print(f"  {gate}: " + (last[-1] if last else "(пусто)"))
        if code:
            bad = True
            print(out, file=sys.stderr)
    errors, warns = repeat_problems(pdir, grid, shots, srcs, take, cfg)
    for w_ in warns:
        print(f"  [~] {w_}")
    for e in errors:
        print(f"  ПОВТОР: {e}", file=sys.stderr)
    if bad or errors:
        lib.fail("init не прошёл: чинить film/story.txt и film/scenes.txt, затем init заново (гейты не трогать)")
    keys = key_sources(project)
    print("  Дальше:")
    print(f"    1. опорные кадры: python {_q(SCRIPTS / 'clip_film.py')} frames --project {_q(pdir)} --key   "
          f"({', '.join(keys)}; сначала с --dry)")
    print(f"    2. review по каждому, board, estimate — и «да» Админа")
    lib.ok("проект клипа целиком заведён, гейты пройдены")
    return 0


def key_sources(project):
    """Трудные источники и опорные (первый, средний, последний снимаемый) — то, что нужно увидеть до «да»."""
    shot = [s for s in project.get("scenes", []) if s.get("enabled") is not False]
    ids = [s["id"] for s in shot if s.get("hard")]
    if shot:
        for s in (shot[0], shot[len(shot) // 2], shot[-1]):
            if s["id"] not in ids:
                ids.append(s["id"])
    return ids


# ── frames ────────────────────────────────────────────────────────────────────────────────────────
def cmd_frames(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    pjson, project = _load_project(pdir)
    if (project.get("film") or {}).get("mode") != "film":
        lib.fail("это не проект клипа целиком: сначала clip_film.py init")
    enabled = [s["id"] for s in project.get("scenes", []) if s.get("enabled") is not False]
    if args.only:
        ids = [x.strip() for x in args.only.split(",") if x.strip()]
        bad = [x for x in ids if x not in enabled]
        if bad:
            lib.fail(f"--only: нет таких снимаемых источников: {', '.join(bad)}")
    elif args.key:
        ids = key_sources(project)
    else:
        ids = enabled
    todo = [i for i in ids if args.force or not (Path(pdir) / "frames" / f"{i}.png").exists()]
    if not todo:
        lib.ok("все кадры выборки уже есть")
        return 0
    pipeline = str(cfg.get("pipeline") or "")
    if not Path(pipeline, "frames.js").exists():
        lib.fail(f"нет frames.js в {pipeline} (config/paths.json → pipeline)")
    lanes = max(1, min(int(args.parallel or cfg.get("film_parallel", 5)), len(todo)))
    chunks = [todo[i::lanes] for i in range(lanes)]
    fc = float(cfg.get("kie_frame_credits", 6))
    print(f"── КАДРЫ · {len(todo)} шт. ≈ {len(todo) * fc:g} кр., потоков {lanes}" + (" · --dry" if args.dry else ""))

    def one(chunk):
        cmd = ["node", "frames.js", "--project", str(pdir), "--only", ",".join(chunk)]
        if args.force:
            cmd.append("--force")
        if args.dry:
            cmd.append("--dry")
        return chunk, *_run(cmd, cwd=pipeline)

    failed = []
    with ThreadPoolExecutor(lanes) as ex:
        for chunk, code, out in ex.map(one, chunks):
            print(out.strip())
            if code:
                failed += chunk
    missing = [i for i in todo if not args.dry and not (Path(pdir) / "frames" / f"{i}.png").exists()]
    if args.dry:
        lib.ok("промпты напечатаны, ничего не потрачено")
        return 0
    if missing:
        lib.fail(f"кадров нет: {', '.join(missing)}. Повтор: frames --only {','.join(missing)}")
    lib.ok(f"кадры готовы ({len(todo)}). Дальше: sheet и review по каждому — лицо сверяется с эталоном")
    return 0


# ── review / sheet ────────────────────────────────────────────────────────────────────────────────
def hero_of(project, sid):
    hero = set((project.get("film") or {}).get("hero") or [])
    sc = next((s for s in project.get("scenes", []) if s.get("id") == sid), {})
    return [r for r in sc.get("refs") or [] if r in hero]


def cmd_review(args):
    pdir = _pdir(args)
    pjson, project = _load_project(pdir)
    fp = lib.frame_path(pdir, args.scene, project.get("project"))
    if not fp:
        lib.fail(f"нет кадра frames/{args.scene}.png")
    heroes = hero_of(project, args.scene)
    texts = {k: (getattr(args, k) or "").strip() for k in CHECK_KINDS + ("face",)}
    if args.verdict == "accept":
        need = list(CHECK_KINDS) + (["face"] if heroes else [])
        thin = [KIND_RU[k] for k in need if len(texts[k]) < MIN_REVIEW]
        if thin:
            lib.fail(f"принять кадр можно, только описав каждый вид проверки по кадру (от {MIN_REVIEW} знаков): "
                     f"не хватает — {', '.join(thin)}"
                     + (f". В кадре герой ({', '.join(heroes)}): --face — совпало ли лицо с эталоном "
                        f"(линия волос, скулы, полнота, возраст). У Codex лица плавали ровно здесь." if heroes else ""))
    elif not (args.note or "").strip():
        lib.fail("отклонить кадр можно только с причиной (--note)")
    path = Path(pdir).joinpath(*lib.FRAME_REVIEW_FILE)
    doc = lib.read_json(path) if path.exists() else {"frames": {}}
    doc.setdefault("frames", {})
    doc["reviewer"] = args.by
    doc["reviewed_at"] = date.today().isoformat()
    ok = args.verdict == "accept"
    checks = [{"id": k, "kind": k, "ok": ok, "note": texts[k]} for k in CHECK_KINDS]
    if heroes:
        checks.append({"id": "face", "kind": "face", "ok": ok, "note": texts["face"], "refs": heroes})
    doc["frames"][args.scene] = {"sha1": lib.file_sha1(fp), "verdict": args.verdict, "note": args.note or "",
                                 "checks": checks, "seen_by_admin": args.admin_saw or None}
    lib.write_json(path, doc)
    print(f"разбор {args.scene}: {args.verdict}" + (f" · лицо: {texts['face']}" if heroes else ""))
    return 0


def face_problems(pdir, project, ids):
    """Кадр с героем снимается видео, только если в разборе есть принятая проверка лица."""
    path = Path(pdir).joinpath(*lib.FRAME_REVIEW_FILE)
    frames = (lib.read_json(path).get("frames") or {}) if path.exists() else {}
    out = []
    for sid in ids:
        if not hero_of(project, sid):
            continue
        face = [c for c in (frames.get(sid) or {}).get("checks") or [] if c.get("kind") == "face"]
        if not face or not all(c.get("ok") for c in face):
            out.append(f"{sid}: в кадре герой, а принятой проверки лица по эталону нет (clip_film.py review --face)")
    return out


def cmd_sheet(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    pjson, project = _load_project(pdir)
    ids = [s["id"] for s in project.get("scenes", []) if s.get("enabled") is not False
           and (Path(pdir) / "frames" / f"{s['id']}.png").exists()]
    if not ids:
        lib.fail("нет ни одного кадра в frames/")
    cols = min(6, len(ids))
    rows = math.ceil(len(ids) / cols)
    lst = Path(pdir) / "frames" / "_film_sheet.txt"
    lst.write_text("".join(f"file '{(Path(pdir) / 'frames' / (i + '.png')).as_posix()}'\nduration 1\n" for i in ids),
                   encoding="utf-8")
    out = Path(pdir) / "frames" / "_film_sheet.jpg"
    code, log = _run([cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                      "-i", str(lst), "-vf", f"scale=384:216:force_original_aspect_ratio=decrease,"
                      f"pad=384:216:(ow-iw)/2:(oh-ih)/2,tile={cols}x{rows}:padding=4", "-frames:v", "1", str(out)])
    lst.unlink(missing_ok=True)
    if code:
        lib.fail("ffmpeg не собрал лист: " + log[-300:])
    print(f"лист {cols}×{rows} по строкам: {', '.join(ids)}")
    lib.ok(f"{out}")
    return 0


# ── estimate ──────────────────────────────────────────────────────────────────────────────────────
def _estimate(cfg, project, pdir, resolution=None):
    video = project["video"]
    model = video["model"]
    shoot = [s for s in project.get("scenes", []) if s.get("enabled") is not False]
    durs = [lib.scene_seconds(s, video) for s in shoot]
    est = motion_cost.estimate_scenes(cfg, model, durs, 1, resolution or video.get("resolution"))
    missing = [s["id"] for s in shoot if not (Path(pdir) / "frames" / f"{s['id']}.png").exists()]
    fc = float(cfg.get("kie_frame_credits", 6))
    frames = round(len(missing) * fc, 2)
    reserve = float(cfg.get("film_reserve", 1.25))
    video_ceiling = int(math.ceil(est["credits_one_take"] * reserve))
    return {"est": est, "missing": missing, "frames": frames, "video_ceiling": video_ceiling,
            "total": round(frames + est["credits_one_take"], 2), "reserve": reserve, "n": len(shoot)}


def cmd_estimate(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    pjson, project = _load_project(pdir)
    if (project.get("film") or {}).get("mode") != "film":
        lib.fail("это не проект клипа целиком: сначала clip_film.py init")
    video = project["video"]
    try:
        e = _estimate(cfg, project, pdir)
    except motion_prices.NoPrice as ex:
        lib.fail(str(ex))
    est = e["est"]
    import gate_preflight
    names = {pdir.name, str(project.get("project") or ""), str(pdir)} - {""}
    spent = gate_preflight.kie_spent_video(names)
    ceiling = int(args.ceiling) if args.ceiling else int(math.ceil(spent + e["video_ceiling"]))
    usd = lambda c: motion_prices.usd(cfg, c)
    print(f"── СМЕТА КЛИПА · {project.get('project')} " + "─" * 14)
    print(f"  видео   : {e['n']} дублей × {est['credits_per_clip'] or '…'} кр. ({video['model']} {video['resolution']}, "
          f"{video['duration']} с, цена «{est['price_status']}») = {est['credits_one_take']} кр. ≈ ${usd(est['credits_one_take'])}")
    print(f"  кадры   : нет ещё {len(e['missing'])} → {e['frames']} кр.")
    print(f"  итого   : {e['total']} кр. ≈ ${usd(e['total'])}")
    other = "720p" if str(video["resolution"]).lower() == "1080p" else "1080p"
    try:
        o = _estimate(cfg, project, pdir, other)
        print(f"  при {other}: {o['total']} кр. ≈ ${usd(o['total'])}")
    except motion_prices.NoPrice:
        pass
    print(f"  потолок видео: {ceiling} кр. (уже потрачено {spent} + одна съёмка × {e['reserve']:g} на переген и код 500)")
    limit = int(cfg.get("film_max_credits", 3000))
    if ceiling > limit and not args.ceiling:
        lib.fail(f"потолок {ceiling} кр. выше film_max_credits {limit}: сократить дубли или назвать потолок явно "
                 f"--ceiling N вместе с «да» Админа на эту сумму")
    bal, err = clip_ledger.kie_balance(cfg)
    print(f"  баланс Kie: " + (f"{bal} кр." if bal is not None else f"нет данных ({err})"))
    motion_prices.print_compare(cfg, [lib.scene_seconds(s, video) for s in project.get("scenes", [])
                                      if s.get("enabled") is not False],
                                video.get("start"), video["model"], video["resolution"])
    if not args.approve:
        print("Только расчёт: budget.json не записан. «Да» Админа → estimate --approve \"его слова\"")
        return 0
    if bal is None:
        lib.fail("баланс Kie не снят: смета без снимка баланса не пишется")
    if e["missing"]:
        print(f"  ВНИМАНИЕ: кадров ещё нет у {len(e['missing'])}; их расход до съёмки предполёт сочтёт падением баланса. "
              "После кадров — estimate --approve ещё раз (тот же текст «да»), чтобы снимок баланса стал свежим.")
    block = {k: est[k] for k in ("model", "duration", "scenes", "takes_factor", "credits_per_clip", "credits_one_take",
                                 "usd_one_take", "price_status", "price_source")}
    block.update({"ceiling_credits": ceiling, "resolution": video["resolution"]})
    if est["credits_per_sec"] is not None:
        block["credits_per_sec"] = est["credits_per_sec"]
    budget = {"verdict": "OK", "project": project.get("project"), "made_at": date.today().isoformat(), "mode": "film",
              "approved_by": args.approve, "motion": block, "frames_credits": e["frames"],
              "kie_balance": {"credits": float(bal), "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
              "scenes": [s["id"] for s in project["scenes"] if s.get("enabled") is not False],
              "note_ru": "Клип целиком (clip_film.py): смета после «да» Админа; потолок видео = потрачено + съёмка × "
                         "film_reserve. Потолок флагом не снимается: больше — новая смета и новое «да»."}
    lib.write_json(Path(pdir) / "clip-memory" / "reports" / "budget.json", budget)
    lib.ok(f"budget.json: потолок видео {ceiling} кр., «да»: {args.approve}. Дальше frames (остальные), review, shoot --probe")
    return 0


# ── board ─────────────────────────────────────────────────────────────────────────────────────────
def _thumb(cfg, path, width=640):
    tmp = Path(path).with_suffix(".board.jpg")
    code, _ = _run([cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                    "-vf", f"scale={width}:-2", "-q:v", "4", "-frames:v", "1", str(tmp)])
    if code or not tmp.exists():
        return None
    data = base64.b64encode(tmp.read_bytes()).decode("ascii")
    tmp.unlink(missing_ok=True)
    return "data:image/jpeg;base64," + data


def cmd_board(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    pjson, project = _load_project(pdir)
    grid = _grid(pdir)
    _, shots = read_story(pdir)
    tl = timeline(grid, shots)
    by_src = {s["id"]: s for s in project.get("scenes", [])}
    try:
        e = _estimate(cfg, project, pdir)
        alt = "720p" if str(project["video"]["resolution"]).lower() == "1080p" else "1080p"
        try:
            ealt = _estimate(cfg, project, pdir, alt)
        except motion_prices.NoPrice:
            ealt = None
    except motion_prices.NoPrice as ex:
        lib.fail(str(ex))
    thumbs = {}
    for sid in {s["src"] for s in shots}:
        fp = Path(pdir) / "frames" / f"{sid}.png"
        if fp.exists():
            thumbs[sid] = _thumb(cfg, fp)
    song = None
    for cand in [(project.get("song") or {}).get("file") or "", "song.mp3", "song.wav"]:
        if cand and (Path(pdir) / cand).exists():
            song = Path(pdir) / cand
            break
    audio = ""
    if song and song.stat().st_size < 25 * 1024 * 1024:
        mime = "audio/mpeg" if song.suffix.lower() == ".mp3" else "audio/wav"
        audio = f"data:{mime};base64," + base64.b64encode(song.read_bytes()).decode("ascii")
    usd = lambda c: motion_prices.usd(cfg, c)
    v = project["video"]
    cards = []
    for i, (s, (a, b)) in enumerate(zip(shots, tl)):
        sc = by_src.get(s["src"], {})
        img = thumbs.get(s["src"])
        pic = f'<img src="{img}">' if img else f'<div class="noimg">кадра {html.escape(s["src"])} ещё нет</div>'
        hard = ' <b class="hard">трудная</b>' if sc.get("hard") else ""
        cards.append(f'<div class="card" data-a="{a}" data-b="{b}" data-i="{i}">{pic}<div class="t">'
                     f'<b>{html.escape(s["id"])}</b> · {a:.1f}–{b:.1f} с · {html.escape(s["section"])} · {s["beats"]} долей · '
                     f'дубль {html.escape(s["src"])}{hard}<br>{html.escape(s["size"])} {html.escape(s["movement"])} — '
                     f'{html.escape(s["content"])}</div></div>')
    hard = [s["id"] for s in project.get("scenes", []) if s.get("hard")]
    alt_line = (f'при {html.escape(alt)}: {ealt["total"]} кр. ≈ ${usd(ealt["total"])}' if ealt else "")
    page = f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>{html.escape(str(project.get('project')))} · раскадровка</title>
<style>body{{font:15px/1.4 system-ui,sans-serif;margin:0;background:#111;color:#eee}}
header{{position:sticky;top:0;background:#1b1b1b;padding:12px 18px;z-index:2;border-bottom:1px solid #333}}
.big{{display:flex;gap:16px;align-items:flex-start}} .big img{{width:560px;border-radius:6px}}
audio{{width:100%;margin-top:8px}} .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:10px;padding:14px}}
.card{{background:#1d1d1d;border-radius:6px;overflow:hidden;cursor:pointer;border:2px solid transparent}}
.card img{{width:100%;display:block}} .card .t{{padding:6px 8px;font-size:13px}} .card.on{{border-color:#f5b83d}}
.noimg{{aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;color:#777;background:#262626}}
.hard{{color:#f57a3d}} .money b{{color:#f5b83d}}</style></head><body><header>
<div class="big"><img id="big" alt=""><div><h2 style="margin:0 0 6px">{html.escape(str(project.get('project')))}</h2>
<div class="money">Смета: <b>{e['total']} кр. ≈ ${usd(e['total'])}</b> ({html.escape(v['model'])} {html.escape(str(v['resolution']))},
{e['n']} дублей по {html.escape(str(v['duration']))} с; кадров ещё нет {len(e['missing'])}) · {alt_line}<br>
Потолок видео в смете: одна съёмка × {e['reserve']:g}. Трудные сцены (проба видео первой партией): {', '.join(hard) or '—'}</div>
<div id="now" style="margin-top:8px;color:#aaa"></div></div></div>
{f'<audio id="au" controls src="{audio}"></audio>' if audio else '<p>Трека рядом с проектом нет — раскадровка без звука.</p>'}
</header><div class="grid">{''.join(cards)}</div>
<script>const cards=[...document.querySelectorAll('.card')],au=document.getElementById('au'),big=document.getElementById('big'),now=document.getElementById('now');
function show(c){{cards.forEach(x=>x.classList.toggle('on',x===c));const im=c.querySelector('img');big.src=im?im.src:'';now.innerHTML=c.querySelector('.t').innerHTML}}
cards.forEach(c=>c.onclick=()=>{{if(au){{au.currentTime=+c.dataset.a+0.01;au.play()}}show(c)}});
if(au)au.ontimeupdate=()=>{{const t=au.currentTime,c=cards.find(c=>t>=+c.dataset.a&&t<+c.dataset.b);if(c&&!c.classList.contains('on')){{show(c);c.scrollIntoView({{block:'nearest'}})}}}};
if(cards[0])show(cards[0]);</script></body></html>"""
    out = _film(pdir) / "board.html"
    out.write_text(page, encoding="utf-8")
    lib.ok(f"раскадровка: {out} ({out.stat().st_size // 1024} КБ, картинок {len(thumbs)} из {len({s['src'] for s in shots})})")
    return 0


# ── shoot ─────────────────────────────────────────────────────────────────────────────────────────
BAL_RE = re.compile(r"БАЛАНС (ДО|ПОСЛЕ):\s*([\d.]+)")
ERR_RE = re.compile(r"ОШИБКА (\S+):\s*(.*)")


def cmd_shoot(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    pjson, project = _load_project(pdir)
    if (project.get("film") or {}).get("mode") != "film":
        lib.fail("это не проект клипа целиком: сначала clip_film.py init")
    budget_p = Path(pdir) / "clip-memory" / "reports" / "budget.json"
    budget = lib.read_json(budget_p) if budget_p.exists() else {}
    if budget.get("mode") != "film" or not budget.get("approved_by"):
        lib.fail("нет сметы клипа с «да» Админа (budget.json, mode film): clip_film.py estimate --approve \"его слова\"")
    video = project["video"]
    enabled = [s for s in project["scenes"] if s.get("enabled") is not False]
    clips = Path(pdir) / "clips"
    if args.only:
        want = [x.strip() for x in args.only.split(",") if x.strip()]
        pool = [s for s in enabled if s["id"] in want]
    elif args.probe:
        pool = [s for s in enabled if s.get("hard")]
        if not pool:
            lib.fail("трудных источников нет (флаг hard в scenes.txt): проба не нужна, сразу shoot")
    else:
        pool = sorted(enabled, key=lambda s: not s.get("hard"))       # трудные первыми: проба внутри прогона
    todo = [s["id"] for s in pool if not (clips / f"{s['id']}.mp4").exists()]
    if not todo:
        lib.ok("все ролики выборки уже сняты")
        return 0
    faces = face_problems(pdir, project, todo)
    if faces:
        lib.fail("ЛИЦО: видео с кадра героя без сверки лица не снимается — переген кадра 6 кр., ролика "
                 f"{video['duration']} с — в десять раз дороже.\n  · " + "\n  · ".join(faces))
    pipeline = str(cfg.get("pipeline") or "")
    batch_max = int(cfg.get("batch_max", 5))
    lanes = int(args.parallel or cfg.get("film_parallel", 5))
    attempts = Counter()
    queue = list(todo)
    shot_total, wall0 = 0, datetime.now()
    print(f"── СЪЁМКА · {len(todo)} роликов {video['model']} {video['resolution']} {video['duration']} с · "
          f"партии по {batch_max}" + (" · ПРОБА трудных" if args.probe else ""))
    while queue:
        batch, queue = queue[:batch_max], queue[batch_max:]
        only = ",".join(batch)
        for sid in batch:
            attempts[sid] += 1
        code, out = _run([sys.executable, str(SCRIPTS / "gate_preflight.py"), "--project", str(pdir),
                          "--provider", "api", "--only", only])
        if code:
            print(out, file=sys.stderr)
            lib.fail(f"предполёт не пустил партию {only}: прогон остановлен, снято {shot_total}")
        print(f"  предполёт {only}: " + out.strip().splitlines()[-1])
        code, out = _run(["node", "video.js", str(pjson), "--provider", "api", "--only", only,
                          "--parallel", str(min(lanes, len(batch)))], cwd=pipeline)
        bal = dict(BAL_RE.findall(out))
        errs = dict(ERR_RE.findall(out))
        done = [s for s in batch if (clips / f"{s}.mp4").exists()]
        shot_total += len(done)
        print(f"  партия {only}: снято {len(done)}, ошибок {len(errs)}"
              + (f", баланс {bal.get('ДО')} → {bal.get('ПОСЛЕ')}" if bal else ""))
        if bal.get("ДО") and bal.get("ПОСЛЕ") and done:
            _run([sys.executable, str(SCRIPTS / "clip_ledger.py"), "record", "--project", pdir.name, "--stage", "shoot",
                  "--before", bal["ДО"], "--after", bal["ПОСЛЕ"], "--model", video["model"],
                  "--seconds", ",".join(str(lib.scene_seconds(next(x for x in enabled if x["id"] == s), video))
                                        for s in done),
                  "--resolution", str(video["resolution"]), "--note", "clip_film shoot"])
        for sid, msg in errs.items():
            print(f"    {sid}: {msg}")
            # Код 500 у Kie — сбой их стороны, кредиты возвращаются (Codex 21.12: 14 таких, все возвращены). Один повтор.
            if re.search(r"fail:\s*500\b", msg) and attempts[sid] < 2:
                queue.append(sid)
                print(f"    {sid}: код 500, кредиты Kie возвращает — повтор в конце прогона")
        if code == 5:
            print("  ВНИМАНИЕ: ролик не того формата (video.js, выход 5) — оплачен, но не годится; смотреть ниже")
        if done:
            ccode, cout = _run([sys.executable, str(SCRIPTS / "gate_conformance.py"), "--project", str(pdir),
                                "--verdicts-optional"])
            print("  сверка: " + (cout.strip().splitlines()[-1] if cout.strip() else "(пусто)"))
            if ccode:
                print(cout, file=sys.stderr)
                lib.fail("сверка первого кадра не прошла: прогон остановлен до следующей партии. "
                         "Ролик с чужим первым кадром — показать Админу, не перезаказывать молча.")
    left = [s for s in todo if not (clips / f"{s}.mp4").exists()]
    mins = (datetime.now() - wall0).seconds // 60
    if left:
        lib.fail(f"снято {shot_total} за {mins} мин; без ролика остались {', '.join(left)} — причины выше, "
                 "повтор только по слову Админа (R09)")
    lib.ok(f"снято {shot_total} роликов за {mins} мин."
           + (" Проба: посмотреть ролики трудных сцен (лист — gate_conformance --sheet), потом shoot без --probe."
              if args.probe else " Дальше: приёмка clip-guardian (вердикты), gate_conformance, assemble."))
    return 0


# ── assemble ──────────────────────────────────────────────────────────────────────────────────────
def count_frames(ff, path):
    """Число кадров ролика: ffprobe на машине нет (R22), считает ffmpeg копированием потока в никуда."""
    code, log = _run([ff, "-hide_banner", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"])
    m = re.findall(r"frame=\s*(\d+)", log)
    return int(m[-1]) if m else None


def cmd_assemble(args):
    pdir = _pdir(args)
    cfg = lib.load_config()
    pjson, project = _load_project(pdir)
    grid = _grid(pdir)
    _, shots = read_story(pdir)
    ff = cfg["ffmpeg"]
    rend = project.get("render") or {}
    W, H, fps = int(rend.get("width", 1920)), int(rend.get("height", 1080)), int(rend.get("fps", 24))
    tl = timeline(grid, shots)
    edges = [round(a * fps) for a, _ in tl] + [round(tl[-1][1] * fps)]
    work = Path(pdir) / "output" / "film-parts"
    work.mkdir(parents=True, exist_ok=True)
    offs, count = defaultdict(int), defaultdict(int)
    parts = []
    for i, s in enumerate(shots):
        n = edges[i + 1] - edges[i]
        src = Path(pdir) / "clips" / f"{s['src']}.mp4"
        if not src.exists():
            lib.fail(f"{s['id']}: нет ролика clips/{s['src']}.mp4")
        info = lib.probe_clip(ff, src) or {}
        have = int(round(float(info.get("duration") or 0) * fps))
        start = offs[s["src"]]
        if start + n > have:
            lib.fail(f"{s['id']}: из дубля {s['src']} нужно кадры {start}–{start + n}, а в ролике {have}. "
                     "Сократить доли плана в story.txt или дать плану другой источник.")
        offs[s["src"]] += n
        count[s["src"]] += 1
        # Вторая половина того же дубля идёт с лёгким наездом: тот же материал читается новым планом (как у Codex).
        z = 1.0 if count[s["src"]] == 1 else 1.06
        zw, zh = int(round(W * z / 2) * 2), int(round(H * z / 2) * 2)
        part = work / f"{s['id']}.mp4"
        fx = [f"fps={fps}", f"trim=start_frame={start}:end_frame={start + n}", "setpts=PTS-STARTPTS",
              f"scale={zw}:{zh}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={W}:{H}", "setsar=1",
              "format=yuv420p"]
        code, log = _run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-map", "0:v:0", "-an",
                          "-vf", ",".join(fx), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                          "-video_track_timescale", str(fps * 1000), str(part)])
        if code:
            lib.fail(f"{s['id']}: ffmpeg — {log[-300:]}")
        got = count_frames(ff, part)
        if got != n:
            lib.fail(f"{s['id']}: в куске {got} кадров, нужно {n}")
        parts.append((part, n))
    song = Path(pdir) / ((project.get("song") or {}).get("file") or "song.mp3")
    if not song.exists():
        lib.fail(f"нет трека {song}")
    lst = work / "edit.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\nduration {n / fps:.9f}\n" for p, n in parts), encoding="utf-8")
    out = Path(pdir) / "output" / "final.mp4"
    code, log = _run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                      "-i", str(song), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
                      "-shortest", "-movflags", "+faststart", str(out)])
    if code:
        lib.fail("ffmpeg склейка: " + log[-300:])
    print(f"── МОНТАЖ · {len(parts)} планов, {sum(n for _, n in parts)} кадров при {fps} к/с → {out}")
    print(f"  Дальше: python {_q(SCRIPTS / 'gate_assembly.py')} --video {_q(out)} --audio {_q(song)} --expect {W}x{H} --sheet")
    lib.ok("монтаж собран")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Клип целиком одной ролью (по опыту Codex 21.12.2026)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    spec = {
        "grid": cmd_grid, "init": cmd_init, "check": cmd_check, "frames": cmd_frames, "review": cmd_review,
        "sheet": cmd_sheet, "board": cmd_board, "estimate": cmd_estimate, "shoot": cmd_shoot, "assemble": cmd_assemble,
    }
    for name, fn in spec.items():
        q = sub.add_parser(name)
        q.add_argument("--project", default=None)
        q.set_defaults(fn=fn)
        if name == "grid":
            q.add_argument("--take", type=float, default=None, help="длина дубля, с; по умолчанию film_take_sec")
        if name in ("frames", "shoot"):
            q.add_argument("--only", default=None)
            q.add_argument("--parallel", type=int, default=None)
        if name == "frames":
            q.add_argument("--key", action="store_true", help="только трудные и опорные (до «да»)")
            q.add_argument("--dry", action="store_true")
            q.add_argument("--force", action="store_true")
        if name == "shoot":
            q.add_argument("--probe", action="store_true", help="только трудные источники")
        if name == "estimate":
            q.add_argument("--approve", default=None, help="слова Админа, которыми принята смета")
            q.add_argument("--ceiling", type=int, default=None, help="потолок видео, кр. (выше film_max_credits — только так)")
        if name == "review":
            q.add_argument("--scene", required=True)
            q.add_argument("--verdict", choices=("accept", "reject"), default="accept")
            q.add_argument("--note", default="")
            for k in CHECK_KINDS + ("face",):
                q.add_argument(f"--{k}", default="", help=f"{KIND_RU[k]}: одной фразой по этому кадру")
            q.add_argument("--admin-saw", dest="admin_saw", default=None)
            q.add_argument("--by", default="clip-guardian")
    args = ap.parse_args()
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
