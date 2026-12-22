# gate_conformance.py — ролик обязан быть ТЕМ, что заказано (R14 → код, R31).
#
# Дыра, ради которой написан: приёмка (clip-guardian) смотрела КАЧЕСТВО картинки
# и не сверяла кадр со СЦЕНОЙ. В прогоне Alpha 33 ролика получили
# accept, а на монтажном столе выяснилось, что 23 из 27 источников содержат не ту
# сцену. Деньги уже потрачены, реверс-приём возвращения воды потерян.
#
# Проверяет две вещи:
#   A. МАШИНА — первый кадр clips/<src>.mp4 против входной картинки frames/<src>.png.
#      Съёмка идёт строго image-to-video (clips-bnb.js: attachImage(frames/<id>.png)),
#      значит первый кадр ролика обязан совпадать со своим кадром. Не совпал —
#      мост сохранил чужой файл (лента прошлых генераций, R14) или перепутал имена.
#      Отпечаток: 16x16 полутон → aHash 256 бит → расстояние Хэмминга. Без зависимостей,
#      только ffmpeg (ffprobe на машине нет, R22).
#      Модели из paths.json → conformance_redraw перерисовывают первый кадр: им, кроме
#      порога, есть второй путь — допуск пошире И большой отрыв от всех прочих картинок.
#   B. БУХГАЛТЕРИЯ — у каждого accept в clips/verdicts.json есть scene_ok: true
#      и непустой reason. Вердикт без причины не воспроизводится и не спорится.
#
# Плюс контактный лист: заказанный кадр | первый кадр ролика | середина, подпись —
# id сцены и что заказано. Человек на приёмке видит ПАРУ, а не один ролик.
#
#   python gate_conformance.py --project <папка> [--sheet] [--threshold 12] [--verdicts-optional]
#
# --verdicts-optional — проверка после партии: вердиктов ещё нет, и ролики есть не у всех
# источников. Неснятые перечисляются. Маркер монтажа этот прогон не пишет никогда: он
# сверяет только кадр, а монтаж открывает приёмка.
# Итоговый прогон (без флага) при успехе пишет маркер .gates/conformance-ok.json: ролики
# сверены, в вердиктах есть accept, а ролик, который машина не сверяла (no_compare), принят
# своим accept. Провал — exit 2. Любой прогон сначала снимает прежний маркер: он выдаётся
# только тем, что проверено сейчас.
import argparse
import io
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

HASH_W = 16          # 16x16 = 256 бит отпечатка
NEAR = 12            # ≤ NEAR — тот же кадр (замер прогона: свои 1..4, чужие 22..129)
FAR_HINT = 25        # выше — точно другая картинка, ниже — смотреть глазами
COPY_DIST = 4        # две картинки frames/ — одна и та же (копия, пересжатие): отпечаток ≤ 4 бит
COPY_DIFF = 3.0      # и средняя разница яркости 16x16 ≤ 3 из 255
PICTURES = (".png", ".jpg", ".jpeg", ".webp")

def _run(cmd, binary=False):
    return subprocess.run(cmd, capture_output=True, text=not binary,
                          encoding=None if binary else "utf-8",
                          errors=None if binary else "replace")

def gray(ffmpeg, path, seek=None):
    """Кадр как 16x16 полутон, 256 значений яркости. None — кадр не прочитался."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    if seek is not None:
        cmd += ["-ss", f"{seek:.3f}"]
    # -map 0:v:0 — тот же поток, что берёт мост (frame-hash.js): у роликов Grok
    # есть второй поток-обложка (R21), и без явного выбора числа могут разойтись.
    cmd += ["-i", str(path), "-map", "0:v:0", "-frames:v", "1",
            "-vf", f"scale={HASH_W}:{HASH_W}:force_original_aspect_ratio=disable,format=gray",
            "-f", "rawvideo", "-"]
    px = _run(cmd, binary=True).stdout
    n = HASH_W * HASH_W
    if not px or len(px) < n:
        return None
    return list(px[:n])

def bits(px):
    mean = sum(px) / len(px)
    return [1 if v > mean else 0 for v in px]

def ahash(ffmpeg, path, seek=None):
    """Отпечаток кадра: 16x16 полутон, порог по среднему. None — кадр не прочитался."""
    px = gray(ffmpeg, path, seek)
    return None if px is None else bits(px)

def hamming(a, b):
    return sum(1 for x, y in zip(a, b) if x != y)

# ── что с чем сверять ─────────────────────────────────────────────────────────
def ordered_frame(frames_dir, src):
    """Заказанный кадр источника: frames/<src>.png. У дубля <src>_vN своего кадра нет —
    он снят с кадра базы. None — сверять не с чем."""
    for name in (src, re.sub(r"_v\d+$", "", src)):
        png = frames_dir / f"{name}.png"
        if png.exists():
            return png
    return None

def clip_models(clips_dir):
    """src → модель последнего задания Kie. Пишет video.js в clips/tasks.jsonl."""
    models = {}
    log = clips_dir / "tasks.jsonl"
    if log.exists():
        with io.open(log, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    models[str(rec["scene"])] = str(rec["model"])
                except (ValueError, KeyError, TypeError):
                    continue
    return models

def project_scenes(pdir):
    """scenes[] из project*.json; нет файла или он не читается — пусто (сверка идёт по шот-листу)."""
    try:
        return [s for s in (lib.read_json(lib.find_project_json(pdir)).get("scenes") or [])
                if isinstance(s, dict)]
    except (SystemExit, Exception):
        return []

def clip_of(clips_dir, src, scenes):
    """Ролик источника: clips/<src>.mp4. Съёмка кладёт ролик под id сцены, а сцена несёт src:
    если id и src разошлись (R31, повтор 12.12.2026), берётся clips/<id>.mp4 единственной
    включённой сцены с этим src."""
    mp4 = clips_dir / f"{src}.mp4"
    if mp4.exists():
        return mp4
    ids = {str(s.get("id")) for s in scenes
           if s.get("src") == src and s.get("enabled", True) and s.get("id")}
    found = [clips_dir / f"{i}.mp4" for i in sorted(ids) if (clips_dir / f"{i}.mp4").exists()]
    return found[0] if len(found) == 1 else mp4

def frame_pictures(ffmpeg, frames_dir):
    """Все картинки frames/ с подпапками (кадры, дубли, варианты): путь → полутон.
    Варианты своего плана отсеивает redraw_check (same_scene), копии — same_picture."""
    out = {}
    for p in sorted(frames_dir.rglob("*")):
        if p.suffix.lower() in PICTURES and p.is_file():
            px = gray(ffmpeg, p)
            if px:
                out[p.relative_to(frames_dir).as_posix()] = px
    return out

def same_picture(a, b):
    """Копия или пересжатие того же кадра, а не другой кадр той же комнаты."""
    return (hamming(bits(a), bits(b)) <= COPY_DIST
            and sum(abs(x - y) for x, y in zip(a, b)) / len(a) <= COPY_DIFF)

def same_scene(name, src):
    """Картинка того же плана: frames/kie/S02_v2.png, frames/cx/S02_a.png при src S02.
    12.12.2026, «Lima»: варианты своего плана лежали в подпапках на дист 18-43
    от ролика и съедали отрыв — S02 и S04 получили отказ, хотя чужие планы были на 56-63.
    Отрыв меряет путаницу между ПЛАНАМИ; вариант своего плана мешает, только если он ближе своего кадра."""
    base = re.sub(r"_v\d+$", "", src)
    return re.match(rf"^{re.escape(base)}(?:[_.-]|$)", Path(name).stem, re.I) is not None

def redraw_check(h0, own_px, pictures, rule, src=None):
    """Первый кадр, перерисованный моделью. → (почему не годится или "", ближайшая другая (дист, имя)).

    29.11.2026, suno-hook на Kie grok-imagine/image-to-video: свои 24, 21, 15 при
    пороге 12, чужие 95-105. Поднять порог мало: другой дубль того же кадра бывает на дистанции
    6-14, то есть чужой ролик из той же комнаты ложится ближе своего перерисованного. Поэтому
    нужны оба условия: свой не дальше max_dist И любая другая картинка frames/ (кадр, дубль,
    вариант) дальше своего минимум на min_gap. Не с чем считать отрыв — отказ.
    """
    d = hamming(h0, bits(own_px))
    pool = [(hamming(h0, bits(px)), name) for name, px in pictures.items() if not same_picture(px, own_px)]
    # Вариант своего плана соперник только ближе своего кадра: тогда ролик снят с него (старый дубль).
    # Дальше своего — он не путаница планов и отрыв не съедает (12.12.2026, «Lima»).
    mates = [x for x in pool if src and same_scene(x[1], src)]
    closer = min(mates) if mates and min(mates)[0] < d else None
    others = [x for x in pool if not (src and same_scene(x[1], src))]
    nearest = min(others) if others else None
    if d > rule["max_dist"]:
        why = f"дист {d} выше допуска {rule['max_dist']}"
    elif closer:
        why = (f"отрыв мал: frames/{closer[1]} на дист {closer[0]} ближе своего кадра (дист {d}) — "
               f"ролик снят с другого варианта этого плана")
        nearest = closer
    elif nearest is None:
        why = "в frames/ нет ни одной другой картинки, отрыв своего кадра проверить не на чем"
    elif nearest[0] - d < rule["min_gap"]:
        why = (f"отрыв мал: frames/{nearest[1]} на дист {nearest[0]}, "
               f"а нужно не меньше {d + rule['min_gap']}")
    else:
        why = ""
    return why, nearest

def duration(ffmpeg, path):
    import re
    out = _run([ffmpeg, "-hide_banner", "-i", str(path)]).stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", out)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None

# ── контактный лист ───────────────────────────────────────────────────────────
FONT = "C:/Windows/Fonts/consola.ttf"

def _esc_path(p):
    """Путь внутри фильтра ffmpeg: двоеточие диска экранируется (грабля Windows, R22)."""
    return str(p).replace("\\", "/").replace(":", "\\:")

def frame_ratio(pdir):
    """Высота/ширина плитки листа — по render проекта: 16/9 у клипа, 4/3 у рекламы 3:4. Нет проекта —
    16/9, как было до рекламной ветки."""
    try:
        r = lib.read_json(lib.find_project_json(pdir)).get("render") or {}
        w, h = int(r.get("width")), int(r.get("height"))
        if w > 0 and h > 0:
            return h / w
    except (SystemExit, Exception):
        pass
    return 16 / 9

def make_pair(ffmpeg, out_jpg, frame_png, mp4, mid_t, caption, tile_w=280, ratio=16 / 9):
    """Строка листа: ЗАКАЗАНО | первый кадр | середина + подпись латиницей (R25)."""
    txt = out_jpg.with_suffix(".txt")
    with io.open(txt, "w", encoding="utf-8", newline="\n") as f:
        f.write(caption)
    band = 92
    inputs, labels = [], ["ORDERED frame", "SHOT t=0.0", f"SHOT t={mid_t:.1f}"]
    if frame_png and Path(frame_png).exists():
        inputs.append(["-i", str(frame_png)])
    else:
        # Пустая плитка, а не пропуск: строки склеиваются в лист только равной ширины, и одна
        # узкая молча оставляла приёмку без листа — а источнику no_compare решает именно глаз.
        inputs.append(["-f", "lavfi", "-i", "color=c=0x141210:s=64x64:d=1"])
        labels[0] = "NO ORDERED frame"
    inputs.append(["-ss", "0", "-i", str(mp4)])
    inputs.append(["-ss", f"{mid_t:.3f}", "-i", str(mp4)])

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    tile_h = int(tile_w * ratio) // 2 * 2   # плитка по формату проекта; кадр и ролик приходят разной высоты
    chains, names = [], []
    for idx, inp in enumerate(inputs):
        cmd += inp
        # [N:v:0] обязателен: у роликов Grok есть второй поток-обложка (R21).
        chains.append(f"[{idx}:v:0]scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease,"
                      f"pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2:color=0x141210,"
                      f"drawtext=fontfile='{_esc_path(FONT)}':text='{labels[idx]}':"
                      f"x=6:y=6:fontsize=15:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=4"
                      f"[t{idx}]")
        names.append(f"[t{idx}]")
    fc = ";".join(chains) + ";" + "".join(names) + f"hstack=inputs={len(names)}[row];"
    fc += (f"[row]pad=iw:ih+{band}:0:0:color=0x141210,"
           f"drawtext=fontfile='{_esc_path(FONT)}':textfile='{_esc_path(txt)}':"
           f"x=10:y=h-{band}+10:fontsize=17:fontcolor=0xE8E0D6:line_spacing=6[out]")
    cmd += ["-filter_complex", fc, "-map", "[out]", "-frames:v", "1", "-q:v", "3", str(out_jpg)]
    r = _run(cmd)
    try:
        txt.unlink()
    except Exception:
        pass
    return r.returncode == 0 and out_jpg.exists()

def make_pages(ffmpeg, rows, out_dir, per_page=4):
    """Строки клеятся в страницы: столько, сколько влезает в один экран."""
    pages = []
    for p in range(0, len(rows), per_page):
        chunk = rows[p:p + per_page]
        page = out_dir / f"contact-sheet-{p // per_page + 1:02d}.jpg"
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        for r in chunk:
            cmd += ["-i", str(r)]
        if len(chunk) == 1:
            cmd += ["-frames:v", "1", "-q:v", "3", str(page)]
        else:
            fc = "".join(f"[{i}:v]" for i in range(len(chunk))) + f"vstack=inputs={len(chunk)}[o]"
            cmd += ["-filter_complex", fc, "-map", "[o]", "-frames:v", "1", "-q:v", "3", str(page)]
        if _run(cmd).returncode == 0 and page.exists():
            pages.append(page)
    return pages

# ── гейт ──────────────────────────────────────────────────────────────────────
def main():
    lib.setup_io()
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=None)
    ap.add_argument("--sheet", action="store_true", help="нарезать контактный лист заказано/снято")
    ap.add_argument("--threshold", type=int, default=None)
    ap.add_argument("--verdicts-optional", action="store_true",
                    help="только машинная сверка после партии: вердикты не читаются, маркер монтажа не пишется")
    args = ap.parse_args()

    cfg = lib.load_config()
    ffmpeg = cfg["ffmpeg"]
    near = args.threshold if args.threshold is not None else cfg.get("conformance_max_dist", NEAR)
    # Порог, названный руками, — ручной режим: второй путь для перерисованных кадров молчит.
    redraw = {} if args.threshold is not None else (cfg.get("conformance_redraw") or {})

    pdir = lib.project_dir(args.project)
    # Маркер прежней проверки не переживает новую. 29.11.2026: пустая сверка записала его,
    # следующий прогон упал, а маркер остался лежать, и монтаж стоял открытым.
    (Path(pdir) / ".gates" / "conformance-ok.json").unlink(missing_ok=True)
    mem = Path(pdir) / "clip-memory"
    sl_path = mem / "script" / "shotlist.json"
    if not sl_path.exists():
        lib.fail(f"нет {sl_path}: сверять ролик не с чем. Приёмка без шот-листа — это оценка картинки, а не приёмка.")
    sl = lib.read_json(sl_path)
    shots = [s for s in (sl.get("shots") or []) if s.get("enabled", True)]
    sources = sl.get("sources") or {}

    # src → какие кадры сцен на нём стоят
    order = []
    used = {}
    for s in shots:
        src = s.get("src") or s.get("id")
        if src not in used:
            used[src] = []
            order.append(src)
        used[src].append(s)

    clips_dir = Path(pdir) / "clips"
    frames_dir = Path(pdir) / "frames"
    review = clips_dir / "_review"
    ratio = frame_ratio(pdir)
    if args.sheet:
        review.mkdir(parents=True, exist_ok=True)

    # отпечатки всех заказанных кадров — для встречной сверки «а чей это ролик»
    ref, own_px = {}, {}
    for src in order:
        ref[src] = ordered_frame(frames_dir, src)
        if ref[src]:
            px = gray(ffmpeg, ref[src])
            if px:
                own_px[src] = px
    fr_hash = {k: bits(v) for k, v in own_px.items()}
    models = clip_models(clips_dir)
    scenes = project_scenes(pdir)
    pictures = None      # все картинки frames/ — читаются, только если понадобится отрыв

    report, problems, warnings, rows, missing = [], [], [], [], []
    by_eye = []          # ролик есть, машина его не сверяла (no_compare): сверить может только вердикт
    print(f"── СВЕРКА СО СЦЕНОЙ · {len(order)} источников " + "─" * 14)

    for src in order:
        mp4 = clip_of(clips_dir, src, scenes)
        shot_ids = ",".join(s.get("id", "?") for s in used[src])
        rec = {"src": src, "shots": [s.get("id") for s in used[src]]}
        # Источник, который машине сверять не с чем по самому замыслу (кадр делает монтаж,
        # сток, съёмка телефоном), объявляется причиной словами. Молча пропуска нет.
        manual = (sources.get(src) or {}).get("no_compare")
        manual = manual.strip() if isinstance(manual, str) else ""
        if manual:
            rec["status"], rec["reason"] = "manual", manual
            warnings.append(f"{src}: машина не сверяет (no_compare: «{manual}») — решает глаз")
            if not mp4.exists():
                report.append(rec)
                continue
        elif not mp4.exists():
            rec["status"] = "no_clip"
            missing.append(src)
            report.append(rec)
            continue

        h0 = ahash(ffmpeg, mp4, 0)
        if h0 is None:
            problems.append(f"{src}: первый кадр не читается ffmpeg — ролик битый")
            rec["status"] = "unreadable"
            report.append(rec)
            continue

        if manual:
            by_eye.append(src)
        elif src not in own_px:
            rec["status"] = "no_reference"
            problems.append(f"{src}: нет читаемого frames/{src}.png — ролик не с чем сравнить. "
                            f"Положить заказанный кадр под этим именем; если кадра не может быть, "
                            f"записать причину в shotlist.json → sources.{src}.no_compare")
        else:
            d = hamming(h0, fr_hash[src])
            rec["dist"] = d
            if d <= near:
                rec["status"] = "match"
            else:
                model = models.get(src)
                rule, why = redraw.get(model), None
                if rule:
                    if pictures is None:
                        pictures = frame_pictures(ffmpeg, frames_dir)
                    why, nearest = redraw_check(h0, own_px[src], pictures, rule, src)
                if why == "":
                    rec.update(status="match_redraw", model=model,
                               next_dist=nearest[0], next_picture=nearest[1])
                    warnings.append(f"{src}: первый кадр перерисован моделью {model} (дист {d} > {near}), "
                                    f"принят по отрыву: ближайшая другая картинка frames/{nearest[1]} "
                                    f"на дист {nearest[0]}. Пару посмотреть глазами (--sheet)")
                else:
                    best, bd = min(((k, hamming(h0, v)) for k, v in fr_hash.items()), key=lambda x: x[1])
                    rec["status"] = "mismatch"
                    rec["best_match"] = best
                    rec["best_dist"] = bd
                    if bd <= near:
                        who = f"это кадр «{best}» (дист {bd}) — мост сохранил ролик под чужим именем"
                    elif why:
                        rec["redraw_refused"] = why
                        who = f"допуск для перерисованного кадра ({model}) не сработал: {why}"
                    else:
                        who = (f"не совпал ни с одним кадром проекта (ближайший {best}, дист {bd}) — "
                               f"чужой ролик из ленты (R14)")
                    problems.append(f"{src} [{shot_ids}]: первый кадр не совпал со своим "
                                    f"frames/{ref[src].name} (дист {d} > {near}); {who}")

        if args.sheet:
            dur = duration(ffmpeg, mp4) or 10.0
            desc = (sources.get(src) or {}).get("desc") or (used[src][0].get("content") or "")
            head = used[src][0]
            cap = (f"{src}   shots {shot_ids}   {head.get('size','?')} {head.get('angle','?')} "
                   f"{head.get('movement','?')}   water={head.get('water','-')}\n"
                   f"ORDERED: {desc[:110]}\n"
                   f"dist={rec.get('dist','-')} ({rec.get('status')})")
            out_jpg = review / f"{src}.pair.jpg"
            if make_pair(ffmpeg, out_jpg, ref[src], mp4, dur / 2, cap, ratio=ratio):
                rows.append(out_jpg)
        report.append(rec)

    # ── сцены в режиме референсов ─────────────────────────────────────────────
    # 12.12.2026, «Lima»: в монтаж ушёл один ролик HappyWan по референсам
    # (scenes[hw_t01], video_refs), а гейт сверял шесть роликов Grok, которых в монтаже не было.
    # Своего первого кадра у такой сцены нет: сверить её может только accept.
    for sc in scenes:
        sid = str(sc.get("id") or "")
        if not sid or not sc.get("enabled", True) or not sc.get("video_refs") or sid in used:
            continue
        mp4 = clips_dir / f"{sid}.mp4"
        if not mp4.exists():
            warnings.append(f"{sid}: сцена в режиме референсов, ролика clips/{sid}.mp4 ещё нет")
            continue
        report.append({"src": sid, "shots": [], "status": "manual",
                       "reason": "режим референсов: первого кадра у модели нет"})
        by_eye.append(sid)
        warnings.append(f"{sid}: снят по референсам (video_refs), первый кадр машине сверять не с чем — решает accept")

    # ── пустая сверка не сверка ───────────────────────────────────────────────
    # 29.11.2026: src в шот-листе был P1-P3, файлы — S01-S03. Все источники получили no_clip,
    # ничего не сравнивалось, а гейт сказал «OK (0/3), монтаж разрешён».
    count = {s: sum(1 for r in report if r.get("status") == s)
             for s in ("match", "match_redraw", "mismatch", "unreadable", "manual")}
    compared = count["match"] + count["match_redraw"] + count["mismatch"] + count["unreadable"]
    if not order:
        problems.append("в шот-листе нет ни одного включённого кадра: сверять нечего")
    if missing:
        extra = [p.name for p in sorted(clips_dir.glob("*.mp4"))
                 if p.stem not in used and re.sub(r"_v\d+$", "", p.stem) not in used]
        hint = (f" В clips/ лежат ролики без источника: {', '.join(extra)} — src в шот-листе "
                f"должен совпадать с именем файла." if extra else "")
        names = ", ".join(missing)
        if not args.verdicts_optional:
            problems.append(f"{names}: нет clips/<src>.mp4 — источник не с чем сравнить.{hint} Если "
                            f"ролика не будет (кадр делает монтаж), записать причину в sources.<src>.no_compare")
        elif not compared:
            problems.append(f"сверено 0 из {len(order)} источников ({names} без роликов): это не часть "
                            f"партии, а пустая проверка.{hint}")

    # ── половина Б: вердикты без причины ──────────────────────────────────────
    vpath = lib.verdicts_path(pdir)
    accepts = 0
    if not args.verdicts_optional:
        if not vpath.exists():
            problems.append(f"нет {vpath}: приёмка не проходила (R17 — вердикт ставится через панель)")
        else:
            try:
                verdicts = lib.read_json(vpath)
            except Exception as e:
                verdicts = None
                problems.append(f"{vpath} не читается: {e}")
            accepted = set()
            for v in verdicts or []:
                if v.get("verdict") != "accept":
                    continue
                accepts += 1
                name = v.get("clip", "?")
                accepted.add(Path(str(name).replace("\\", "/")).stem)
                if v.get("scene_ok") is not True:
                    problems.append(f"{name}: accept без сверки со сценой "
                                    f"(нет scene_ok: true) — приёмка оценила картинку, не кадр")
                if not (v.get("reason") or "").strip():
                    problems.append(f"{name}: accept без причины (пустой reason) — "
                                    f"вердикт без причины нельзя ни проверить, ни оспорить")
            # 11.12.2026, приёмка «Hotel»: единственный источник снят в режиме референсов
            # (no_compare), вердиктов нет — и гейт написал «Монтаж разрешён» при сверено 0 и
            # accept 0. Файл вердиктов без accept — та же непройденная приёмка, что и без файла,
            # а ролик, который не сверяла машина, без своего accept не сверял никто.
            if verdicts is not None and not accepts:
                problems.append(f"в {vpath.name} нет ни одного accept: приёмка не проходила, монтировать нечего")
            elif verdicts is not None:
                for src in by_eye:
                    if src not in accepted:
                        problems.append(f"{src}: машина этот ролик не сверяла (no_compare), а accept по "
                                        f"{src}.mp4 в {vpath.name} нет — его не сверил никто")

    if args.sheet and rows:
        pages = make_pages(ffmpeg, rows, review)
        for p in pages:
            print(f"  лист : {p}")
        print("  ↑ смотреть глазами: слева заказано, справа снято. Это и есть приёмка сцены.")

    lib.write_json(mem / "reports" / "conformance.json",
                   {"gate": "conformance", "near": near, "redraw": redraw, "sources": report})

    ok_n = count["match"] + count["match_redraw"]
    parts = [f"сошлось: {ok_n} из {len(order)}"]
    if count["match_redraw"]:
        parts.append(f"из них перерисованных по отрыву: {count['match_redraw']}")
    if count["manual"]:
        parts.append(f"без машинной сверки: {count['manual']}")
    if missing:
        parts.append(f"ещё нет ролика: {len(missing)}")
    parts.append(f"accept в вердиктах: {accepts}")
    print("  " + " · ".join(parts))
    for w in warnings:
        print("[~] " + w)

    if problems:
        print("\nГЕЙТ СВЕРКИ СО СЦЕНОЙ не пройден. Монтаж не начинается:", file=sys.stderr)
        for p in problems:
            print("  · " + p, file=sys.stderr)
        print("\nЧинить материал, не скрипт: пересъёмка точечно через новый предполёт (R09),\n"
              "или переименование, если ролик просто лёг под чужим именем.", file=sys.stderr)
        raise SystemExit(2)

    if missing:
        print(f"[~] ЧАСТЬ ПАРТИИ: сверенные сошлись, роликов ещё нет у {', '.join(missing)}. "
              f"Маркер conformance-ok не записан — монтаж остаётся закрыт.")
        return

    tail = f", без машинной сверки {count['manual']} (решает глаз)" if count["manual"] else ""
    if args.verdicts_optional:
        # Этот прогон вердикты не читал. До 11.12.2026 он писал тот же маркер, что итоговый,
        # и после последней партии монтаж открывался без приёмки.
        print(f"[~] ПРОВЕРКА ПОСЛЕ ПАРТИИ: сверка кадра пройдена ({ok_n}/{len(order)}{tail}). Вердикты не "
              f"читались, маркер conformance-ok не записан — монтаж откроет итоговый прогон без "
              f"--verdicts-optional, после приёмки.")
        return

    lib.write_marker(pdir, "conformance-ok.json",
                     {"gate": "conformance", "sources": len(order), "matched": ok_n,
                      "manual": count["manual"], "accepts": accepts})
    lib.ok(f"каждый ролик — та сцена, что заказана ({ok_n}/{len(order)}{tail}), "
           f"у каждого accept есть причина. Монтаж разрешён.")

if __name__ == "__main__":
    main()
