# clip_ledger.py — бухгалтерская книга студии: сколько реально потрачено.
#
# Почему это отдельный скрипт, а не память роли: генераторы печатают
# «БАЛАНС ДО 412 … потрачено 84 кр.» в консоль и не пишут никуда. Консоль умирает
# вместе с сессией, и через неделю на вопрос «сколько стоил клип» ответа нет.
# Здесь факт расхода фиксируется на диск и переживает всё.
#
# Хранилище — вне репозитория плагина (траты не коммитятся), в папке студии, которую выбирает человек:
#   <studio_dir>\ledger.jsonl   (одна строка = одно событие; почему не AppData — clip_lib.py, 29.12.2026)
#
# Режимы:
#   snapshot                     — снять баланс Kie по API и остаток квоты Grok
#   record --project P --stage frames --before 412 --after 328 --items 14
#   report  [--project P] [--days 30]
#
# Единица правды — не «цена генерации», а ЦЕНА ПРИНЯТОЙ СЕКУНДЫ (R24):
# брак оплачен теми же деньгами, и пока он не учтён, экономика врёт в свою пользу.
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import motion_prices

KIE_CREDIT_URL = "https://api.kie.ai/api/v1/chat/credit"
# Этапы книги, на которых платится видео Kie. Зеркало KIE_VIDEO_STAGES в gate_preflight.py:
# правим обе или ни одной.
KIE_VIDEO_STAGES = {"shoot", "video", "motion", "video_kie"}
UNASSIGNED = "ledger-unassigned.jsonl"   # в личной папке: траты, пока папка студии не выбрана или закрыта


def ledger_path():
    """Книга в папке студии. None — папка не выбрана."""
    d = lib.studio_dir()
    if not d:
        return None
    try:
        d.mkdir(parents=True, exist_ok=True)      # как раньше: папка книги есть, как только путь спросили
    except OSError:
        pass                                      # закрыта на запись — скажет check()
    return d / "ledger.jsonl"


def check():
    """Почему в книгу нельзя писать, или None. Зовётся до платной генерации (gate_preflight), а не после неё:
    29.12.2026 Codex в чате ChatGPT снял партию за 85,5 кр., а книга оказалась ему закрыта на запись."""
    p = ledger_path()
    if p is None:
        return ("папка студии не выбрана: книге расходов негде лежать. Спроси человека, где её держать (обычно "
                "<папка проектов>\\_clipmaker), и запусти: python setup.py --studio <папка>")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with io.open(str(p), "a", encoding="utf-8"):
            pass
    except OSError as e:
        return (f"книга расходов {p} закрыта на запись ({type(e).__name__}). Так бывает в песочнице: чат ChatGPT "
                f"или облако видят только свою папку. Работать там, где открыта папка проектов")
    return None


def append(event):
    """Записать событие. Книга закрыта или не выбрана — строка уходит в личную папку (её подберёт setup.py),
    а если и та закрыта, печатается целиком: потерять факт оплаты хуже, чем оставить его в выводе."""
    event["at"] = int(time.time())
    line = json.dumps(event, ensure_ascii=False)
    p = ledger_path()
    for target in ([p] if p else []) + [lib.user_dir() / UNASSIGNED]:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with io.open(str(target), "a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
        except OSError:
            continue
        if target != p:
            print(f"ВНИМАНИЕ: книга расходов {'не выбрана' if p is None else 'закрыта'}, трата записана в {target}. "
                  f"python setup.py --studio <папка> перенесёт её в книгу", file=sys.stderr)
        return target
    print("КНИГА НЕ ЗАПИСАНА, сохрани строку руками: " + line, file=sys.stderr)
    return None


def read_lines(path):
    out = []
    for line in io.open(str(path), "r", encoding="utf-8-sig"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def merge(target, sources):
    """Слить книги в target: одинаковое событие (все поля совпали) берётся один раз, порядок — по времени.
    Прежняя target остаётся рядом копией .bak-<дата>. Вернуть (добавлено, всего)."""
    target = Path(target)
    have = read_lines(target) if target.exists() else []
    seen = {json.dumps(e, sort_keys=True, ensure_ascii=False) for e in have}
    added = []
    for src in sources:
        for e in read_lines(src):
            k = json.dumps(e, sort_keys=True, ensure_ascii=False)
            if k not in seen:
                seen.add(k)
                added.append(e)
    if not added:
        return 0, len(have)
    rows = sorted(have + added, key=lambda e: e.get("at") or 0)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size:      # пустую (её заводит check()) копировать незачем
        bak = target.with_name(target.name + ".bak-" + time.strftime("%Y-%m-%d-%H%M%S"))
        bak.write_bytes(target.read_bytes())
    tmp = target.with_name(target.name + ".part")
    with io.open(str(tmp), "w", encoding="utf-8", newline="\n") as f:
        for e in rows:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    tmp.replace(target)
    return len(added), len(rows)


def load_events():
    p = ledger_path()
    if not p or not p.exists():
        return []
    out = []
    for line in io.open(str(p), "r", encoding="utf-8-sig"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out

def kie_key(cfg):
    """Ключ читается, но НИКОГДА не печатается — ни в лог, ни в отчёт.

    Порядок тот же, что kieKey() в pipeline/settings.js. Рядом с генераторами ключ не ищется: они в плагине,
    а папка плагина уходит в git и в открытую сборку."""
    for p in [cfg.get("kie_env_file"), str(lib.personal_file(".env"))]:
        if not p:
            continue
        try:
            for line in io.open(p, "r", encoding="utf-8-sig"):
                m = re.match(r"\s*KIE_API_KEY\s*=\s*(.+)", line)
                if m:
                    return m.group(1).strip().strip('"').strip("'")
        except Exception:
            continue
    return (os.environ.get("KIE_API_KEY") or "").strip() or None

def kie_balance(cfg):
    key = kie_key(cfg)
    if not key:
        return None, "KIE_API_KEY не найден (python scripts/setup.py покажет, куда его вписать)"
    req = urllib.request.Request(KIE_CREDIT_URL, headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data.get("data"), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"

def grok_state(cfg):
    """Расход квоты по журналу моста. Журнал — оценка, не факт: право вето у провайдера (R10).

    Процент считает та же lib.grok_quota(), что и предполёт. До 0.8.3 здесь было
    своё окно в 7 суток, и 26.09.2026 книга показывала 18% при 26% у гейта и ~6%
    по журналу после сброса: три счётчика — три числа, и ни одному нельзя верить.
    """
    bridge = Path(cfg.get("grok_bridge", ""))
    log = bridge / "grok-sent-log.json"
    reset = bridge / "grok-reset.json"

    backfilled, total = 0, 0
    if log.exists():
        try:
            rows = lib.read_json(log)
            total = len(rows)
            backfilled = sum(1 for r in rows if str(r.get("id")) == "backfill")
        except Exception:
            pass
    block = None
    if reset.exists():
        try:
            block = lib.read_json(reset)
        except Exception:
            pass
    q = lib.grok_quota(bridge, cfg)
    return {
        "sends_week": q["sends_week"], "entries_total": total, "backfilled": backfilled,
        "spent_pct": q["spent_pct"], "left_pct": q["left_pct"],
        "basis": q["basis"], "notes": q["notes"],
        "reset": block,
    }

def project_yield(pdir, cfg=None):
    """Что получено за деньги: принятые клипы и секунды в сборке.

    accepted_lengths — длины файлов принятых клипов (с), если cfg даёт ffmpeg и каждый принятый вердикт
    назван (`clip`) и читается; иначе None, и секунды считаются как клипы × video.duration проекта.
    01.11.2026 в <проект> планы заказывались на 7, 10 и 6 с при общей длительности проекта 6 с:
    отчёт писал «18 с принятых», а в файлах 23,12 с.
    superseded — ролики прежних съёмок, отложенные в clips/_takes/<версия>/: их вердикты лежат там же и
    в долю брака по вердиктам не попадают."""
    pdir = Path(pdir)
    accepted = rejected = 0
    accepted_names = []
    for vp in (lib.verdicts_path(pdir),):
        if vp.exists():
            try:
                for v in lib.read_json(vp):
                    verdict = str(v.get("verdict", ""))
                    accepted += verdict == "accept"
                    rejected += verdict == "reject"
                    if verdict == "accept" and v.get("clip"):
                        accepted_names.append(str(v["clip"]))
            except Exception:
                pass
    lengths = None
    names = list(dict.fromkeys(accepted_names))
    if cfg and cfg.get("ffmpeg") and accepted and len(names) == accepted:
        got = []
        for n in names:
            p = pdir / "clips" / n
            info = lib.probe_clip(cfg["ffmpeg"], p) if p.exists() else None
            if not info or not info.get("duration"):
                got = None
                break
            got.append(float(info["duration"]))
        lengths = got
    takes_dir = pdir / "clips" / "_takes"
    superseded = len(list(takes_dir.glob("*/S*.mp4"))) if takes_dir.exists() else 0
    clips = len(list((pdir / "clips").glob("S*.mp4"))) if (pdir / "clips").exists() else 0
    frames = len(list((pdir / "frames").glob("*.png"))) if (pdir / "frames").exists() else 0
    seconds = None
    grid = pdir / "clip-memory" / "song" / "grid.json"
    if grid.exists():
        try:
            seconds = float(lib.read_json(grid).get("duration") or 0) or None
        except Exception:
            pass
    return {"accepted": accepted, "rejected": rejected, "clips": clips,
            "frames": frames, "target_seconds": seconds,
            "accepted_lengths": lengths, "accepted_names": names, "superseded": superseded}

def cmd_snapshot(args, cfg):
    bal, err = kie_balance(cfg)
    grok = grok_state(cfg)
    append({"kind": "snapshot", "kie_balance": bal, "kie_error": err,
            "grok": grok, "note": args.note or ""})
    print(f"Kie баланс: {bal if bal is not None else 'нет данных (' + str(err) + ')'}")
    print(f"Grok: потрачено ~{grok['spent_pct']:.0f}% недельной квоты, "
          f"остаток ~{grok['left_pct']:.0f}%, отправок за 7 суток {grok['sends_week']}")
    print(f"  основание: {grok['basis']}")
    for note in grok["notes"]:
        print(f"  ВНИМАНИЕ: {note}")
    if grok["backfilled"]:
        print(f"  ВНИМАНИЕ: {grok['backfilled']} из {grok['entries_total']} записей журнала — "
              f"backfill, то есть проставлены задним числом. Расход Grok сейчас ОЦЕНКА, не факт.")
    if grok["reset"]:
        print(f"  вето провайдера до: {grok['reset'].get('until')} ({grok['reset'].get('note','')})")

def project_key(raw):
    """Ключ проекта в книге = имя папки проекта.

    Предполёт ищет расход видео по именам проекта (папка, имя в project.json, путь), и запись под другим
    ключом (путь, регистр, пусто) молча выпадала из счёта: 30.10.2026 в тестовом заказе ключ книги
    разошёлся с именем проекта. Путь или существующая папка приводятся к имени папки; пустой ключ берётся
    из $CLIP_PROJECT. Что в итоге записано, печатается."""
    cand = (raw or "").strip()
    from_env = False
    if not cand:
        cand = os.environ.get("CLIP_PROJECT", "").strip()
        from_env = bool(cand)
    if not cand:
        return "", ""
    if any(ch in cand for ch in ("/", "\\")) or Path(cand).is_dir():
        # .resolve(): у «.» имя пустое, и расход писался без ключа проекта (10.11.2026, ref_library.py та же ошибка)
        cand = Path(cand.rstrip("/\\")).resolve().name or cand
    return cand, (" (взят из $CLIP_PROJECT)" if from_env else (" (приведён к имени папки)" if cand != (raw or "").strip() else ""))


def norm_key(raw):
    """Ключ проекта для СРАВНЕНИЯ при чтении книги: путь → имя папки, имя остаётся как есть.

    31.10.2026: 7 записей <проект> лежат под ключом-путём с прямыми слэшами, а предполёт и
    report сверяли ключ точно (в предполёте имена собирались с обратными слэшами) и видели 0 кр.
    project_key приводит ключ при записи; старые записи и ключи, введённые руками, читаются через эту
    функцию. $CLIP_PROJECT здесь не читается: пустой ключ в книге остаётся пустым."""
    cand = (raw or "").strip()
    if any(ch in cand for ch in ("/", "\\")):
        cand = PureWindowsPath(cand.rstrip("/\\")).name
    return cand


def parse_seconds(text, items):
    """--seconds: «6» (все ролики партии по 6 с) или «7,10,6» (секунды каждого ролика, по порядку).

    Возвращает (секунды каждого ролика или None, если --seconds не задан; items). Список задаёт число роликов:
    --items можно не писать, а если написан, обязан совпасть (01.11.2026: цепочка планов 7, 10 и 6 с пишется
    одной записью, а не тремя)."""
    if text in (None, ""):
        return None, items
    try:
        each = [float(x) for x in str(text).split(",") if x.strip()]
    except ValueError:
        lib.fail(f"--seconds «{text}»: нужны секунды одного ролика («6») или список по роликам («7,10,6»)")
    if not each or any(x <= 0 for x in each):
        lib.fail(f"--seconds «{text}»: секунды должны быть больше нуля")
    if len(each) > 1:
        if items is not None and items != len(each):
            lib.fail(f"--seconds назвал {len(each)} роликов ({text}), а --items {items}: число должно совпасть")
        return each, len(each)
    return each * (items or 1), items


def project_resolution(raw, model):
    """video.resolution проекта, если --project — папка проекта с той же моделью, иначе None."""
    cand = (raw or "").strip() or os.environ.get("CLIP_PROJECT", "").strip()
    if not cand or not Path(cand).is_dir():
        return None
    try:
        video = lib.read_json(lib.find_project_json(cand)).get("video") or {}
    except (Exception, SystemExit):
        video = {}
    if not model or video.get("model") == model:
        return video.get("resolution")
    return task_resolution(Path(cand), model)


def task_resolution(pdir, model):
    """Разрешение последней задачи этой модели из clips/tasks.jsonl (пишет съёмка Kie).

    12.12.2026, «Lima»: проба HappyWan 720P шла второй моделью проекта, video.model к
    записи в книгу уже вернули на Grok, разрешение не нашлось, и сверка цены взяла 480P (10 кр./с)
    против честных 20 — ложное «ВНИМАНИЕ». Задача модели помнит своё разрешение сама."""
    log = pdir / "clips" / "tasks.jsonl"
    found = None
    if log.exists():
        for line in log.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("model") == model and rec.get("resolution"):
                found = str(rec["resolution"])
    return found


def price_divergence(cfg, model, durations, spent, resolution=None):
    """Предупреждение, если записанный расход расходится с таблицей цен больше чем на 20 %, иначе None.

    resolution — разрешение партии: у HappyWan цена секунды от него зависит (11.12.2026, «Hotel»: запись
    прогона 720P за 740 кр. получила «ВНИМАНИЕ … по таблице 10 кр./с» — сверка брала цену 480P). Разрешение
    не названо, а цена от него зависит — сверять не с чем, предупреждения нет.

    durations — секунды каждого ролика партии. Книга только дописывается, поправить запись нельзя.
    01.11.2026 в <проект> партию из роликов по 10 с записали с --seconds 20 (параметр — секунды
    ОДНОГО ролика): цена секунды вышла 2,25 кр./с при таблице 4,50, и сырая секунда в report стала врать
    навсегда. Сверка стоит копейки, а расхождение честной записи (цена модели сменилась, часть задач
    вернули) её не ломает: это предупреждение, не стоп."""
    expected, tab = 0.0, None
    for d in durations:
        try:
            tab = motion_prices.lookup(cfg, model, d, resolution)
        except motion_prices.NoPrice:
            return None
        if not tab or not tab["credits_per_clip"] or tab["needs_resolution"]:
            return None
        expected += tab["credits_per_clip"]
    if not durations or abs(spent - expected) / expected <= 0.20:
        return None
    implied = spent / sum(durations)
    per_sec = f"{tab['credits_per_sec']:.2f} кр./с" if tab["credits_per_sec"] else "цена за ролик"
    what = (f"по {durations[0]:g} с" if len(set(durations)) == 1
            else f"({' + '.join(f'{d:g}' for d in durations)} с)")
    return (f"ВНИМАНИЕ: {spent:g} кр. на {len(durations)} шт. {what} = {implied:.2f} кр./с, а по таблице цен {model}"
            + (f" для {tab['resolution']}" if tab.get("resolution") else "") + f" "
            f"{per_sec} (ждали ≈{expected:.0f} кр.). Проверь --items (число роликов) и --seconds (секунды ОДНОГО "
            f"ролика или список по роликам). Запись уже в книге, а книга только дописывается: если цифра неверна, "
            f"назови это в --note следующей записи; если верна, цена модели сменилась — внеси её в motion_prices "
            f"(config/paths.json).")


def cmd_record(args, cfg):
    spent = None
    resolution = args.resolution or project_resolution(args.project, args.model)
    key, key_note = project_key(args.project)
    args.project = key or None
    if args.before is not None and args.after is not None:
        spent = round(args.before - args.after, 2)
    # Режим отправок пишется в книгу вместе с их числом: отправки стоят разного
    # (видео ≈1,8% квоты, связка Agent ≈7%), и без режима записанное «5 отправок»
    # потом не перевести в проценты. У событий до 03.10.2026 режима нет — они
    # считаются по grok_pct_per_send, как и считались.
    price = lib.grok_price(cfg)
    mode_key = price.key(args.send_mode)
    each, args.items = parse_seconds(args.seconds, args.items)
    # clip_seconds — средняя длина ролика партии (items × clip_seconds = секунд всего); при разных длинах
    # сами длины лежат в seconds_each.
    mean = (sum(each) / len(each)) if each else None
    event = {"kind": "spend", "project": args.project or "", "stage": args.stage,
             "items": args.items, "kie_before": args.before, "kie_after": args.after,
             "kie_spent": spent, "grok_sends": args.sends,
             "grok_mode": mode_key if args.sends else None,
             "model": args.model, "clip_seconds": mean, "note": args.note or ""}
    if resolution:
        event["resolution"] = str(resolution)
    if each and len(set(each)) > 1:
        event["seconds_each"] = each
    append(event)
    args.seconds = mean
    parts = [f"записано: {args.stage}" + (f" · проект {key}{key_note}" if key else " · БЕЗ ключа проекта")]
    if spent is not None:
        parts.append(f"{spent} кр. Kie на {args.items or '?'} шт.")
        if args.items:
            parts.append(f"({spent / args.items:.1f} кр./шт.)")
        if args.model and args.items and args.seconds:
            parts.append(f"{spent / (args.items * args.seconds):.2f} кр./с, {args.model}")
    if args.sends:
        parts.append(f"{args.sends} отправок Grok, режим {mode_key} "
                     f"(~{args.sends * price(args.send_mode):.1f}% квоты)")
    print(" · ".join(parts))
    # 12.12.2026, «Lima»: дубли 3 и 4 с записали «--items 2 --seconds 7» (всего 7 с), книга
    # поняла «по 7 с» и предупредила о цене, а поправить запись уже нельзя. Как поняты секунды — вслух.
    if each and len(each) > 1 and len(set(each)) == 1:
        print(f"  секунды: по {each[0]:g} с у каждого из {len(each)} роликов, всего {sum(each):g} с. "
              f"Если {each[0]:g} с — сумма или длины разные, нужен список по роликам: --seconds 3,4")
    if spent is not None and args.model and args.items and each:
        warn = price_divergence(cfg, args.model, each, spent, resolution)
        if warn:
            print(warn)

def motion_accepted_line(cfg, d, y, project_dir):
    """R24 для движения: кредиты Kie на видео, делённые на секунды ПРИНЯТЫХ клипов.

    29.10.2026: Grok в Kie подорожал на 50%, а сырая секунда ($0,0225) втрое дешевле принятой
    ($0,051 при браке октября) — пока брак не посчитан в деньгах, экономика врёт в свою пользу.
    Секунды принятого = длины файлов принятых клипов (y["accepted_lengths"]); нет файлов или ffmpeg —
    принятые клипы × video.duration проекта. Мост Kie-кредитов не тратит.

    Вторая строка — деньги на непринятое: видео-расход минус то, что принятые секунды стоили бы по
    таблице цен (config/paths.json → motion_prices, только цена за секунду). Вердикты брака не связаны
    с расходом (отложенные съёмки уходят в clips/_takes вместе со своими вердиктами), поэтому «доля брака
    по вердиктам» может быть 0 % при заметной потере: 01.11.2026 в <проект> 194 кр. на видео,
    принятое стоило ~104 кр. по таблице.
    """
    video_kie = sum(v for k, v in d["stages"].items() if k in KIE_VIDEO_STAGES)
    if not video_kie:
        return None
    try:
        project = lib.read_json(lib.find_project_json(project_dir))
        video = project.get("video") or {}
        duration = float(video.get("duration") or 6)
    except (Exception, SystemExit):
        return "    цена принятой секунды движения: не посчитать — в папке проекта нет project.json"
    if not y["accepted"]:
        return (f"    цена принятой секунды движения: принятых клипов нет, {video_kie:.0f} кр. Kie "
                f"на видео пока без результата")
    lengths = y.get("accepted_lengths")
    if lengths:
        seconds = sum(lengths)
        basis = f"{seconds:.1f} с принятых файлов: " + " + ".join(f"{x:.2f}" for x in lengths)
    else:
        # файлов нет: секунды по заказу; у сцены может быть своя длительность (scene.duration, 01.11.2026)
        by_id = {s.get("id"): s for s in project.get("scenes") or []}
        names = y.get("accepted_names") or []
        own = [lib.scene_seconds(by_id.get(Path(n).stem), video) for n in names] if len(names) == y["accepted"] else []
        if own and len(set(own)) > 1:
            seconds = sum(own)
            basis = f"{seconds:.0f} с принятых по заказу: " + " + ".join(f"{x:g}" for x in own)
        else:
            seconds = (own[0] * y["accepted"]) if own else y["accepted"] * duration
            duration = own[0] if own else duration
            basis = f"{seconds:.0f} с принятых: {y['accepted']} клипов по {duration:g} с"
    per = video_kie / seconds
    line = (f"    цена принятой секунды движения: {per:.2f} кр./с = ${per * motion_prices.usd_per_credit(cfg):.3f} "
            f"({video_kie:.0f} кр. Kie на видео / {basis})")
    try:
        tab = motion_prices.lookup(cfg, video.get("model"), duration, video.get("resolution"))
    except motion_prices.NoPrice:
        tab = None
    if tab and tab.get("credits_per_sec") and not tab.get("needs_resolution"):
        paid = tab["credits_per_sec"] * seconds
        extra = video_kie - paid
        if extra >= 0.1 * video_kie:
            line += (f"\n    на непринятое ≈ {extra:.0f} кр. ({extra / video_kie * 100:.0f}% видео-расхода): принятые секунды "
                     f"стоили бы ≈ {paid:.0f} кр. по таблице ({tab['credits_per_sec']:g} кр./с), остальное ушло на "
                     f"брак и отложенные съёмки; оценка по таблице, не по записям")
    return line

def cmd_report(args, cfg):
    events = load_events()
    since = time.time() - args.days * 24 * 3600 if args.days else 0
    # Ключ отчёта приводится так же, как ключ записи: 11.12.2026 `report --project .` печатал «событий 0»,
    # хотя `record --project .` писал под именем папки (norm_key точку не раскрывает, project_key — да).
    want = norm_key(project_key(args.project)[0]) if args.project else ""
    if args.project and not args.project_dir and Path(args.project).is_dir():
        args.project_dir = args.project       # папка названа — принятое считается в ней, а не в cwd
    spends = [e for e in events if e.get("kind") == "spend" and e.get("at", 0) >= since
              and (not want or norm_key(e.get("project")) == want)]
    print(f"── БУХГАЛТЕРИЯ · событий {len(spends)} за {args.days} дн. " + "─" * 8)
    if not spends:
        print("  пусто. Расход не фиксировался — значит ответа «сколько стоило» нет.")
        print(f"  книга: {ledger_path() or 'не выбрана (python setup.py --studio <папка>)'}")
        return

    price = lib.grok_price(cfg)
    by_project = {}
    for e in spends:
        p = norm_key(e.get("project")) or "(без проекта)"   # путь и имя одного проекта — одна строка отчёта
        d = by_project.setdefault(p, {"kie": 0.0, "sends": 0, "grok_pct": 0.0, "items": 0, "stages": {}})
        d["kie"] += float(e.get("kie_spent") or 0)
        d["sends"] += int(e.get("grok_sends") or 0)
        # Каждое событие — по цене своего режима; у событий без режима она прежняя.
        d["grok_pct"] += int(e.get("grok_sends") or 0) * price(e.get("grok_mode"))
        d["items"] += int(e.get("items") or 0)
        d["stages"][e.get("stage", "?")] = d["stages"].get(e.get("stage", "?"), 0) + float(e.get("kie_spent") or 0)

    total_kie = sum(d["kie"] for d in by_project.values())
    total_sends = sum(d["sends"] for d in by_project.values())
    total_pct = sum(d["grok_pct"] for d in by_project.values())
    for name, d in sorted(by_project.items(), key=lambda kv: -kv[1]["kie"]):
        print(f"\n  {name}")
        print(f"    Kie: {d['kie']:.0f} кр. на {d['items']} генераций"
              + (f" ({d['kie'] / d['items']:.1f} кр./шт.)" if d["items"] else ""))
        print(f"    Grok: {d['sends']} отправок ≈ {d['grok_pct']:.0f}% недельной квоты")
        if d["stages"]:
            print("    по этапам: " + ", ".join(f"{k} {v:.0f}" for k, v in d["stages"].items()))
        if args.project:
            y = project_yield(args.project_dir or ".", cfg)
            print(f"    получено: принято {y['accepted']}, брак {y['rejected']}, "
                  f"кадров {y['frames']}, клипов {y['clips']}")
            # R24: делим на то, что ПРИНЯТО, а не на то, что сгенерировано.
            if y["accepted"] and y["target_seconds"]:
                per_sec = d["kie"] / y["target_seconds"]
                print(f"    цена принятой секунды: {per_sec:.2f} кр./с "
                      f"(при {y['target_seconds']:.0f} с готового клипа)")
            if y["accepted"] + y["rejected"]:
                waste = y["rejected"] / (y["accepted"] + y["rejected"])
                print(f"    доля брака по вердиктам панели: {waste * 100:.0f}% — эти деньги оплачены и выброшены")
            if y["superseded"]:
                print(f"    роликов прежних съёмок в clips/_takes: {y['superseded']}; их вердикты в долю брака "
                      f"не входят, деньги за них видны в строке «на непринятое»")
            line = motion_accepted_line(cfg, d, y, args.project_dir or ".")
            if line:
                print(line)

    # Цена сырой секунды по моделям — по партиям, записанным с --model и --seconds. Видно дрейф
    # прайса: между июлем и октябрём 2026 Grok в Kie вырос с 3 до 4,5 кр./с.
    models = {}
    for e in spends:
        if e.get("model") and e.get("clip_seconds") and e.get("items") and e.get("kie_spent"):
            m = models.setdefault(e["model"], [0.0, 0.0])
            m[0] += float(e["kie_spent"])
            m[1] += float(e["items"]) * float(e["clip_seconds"])
    if models:
        print("\n  движение по моделям (сырая секунда, по записанным партиям):")
        for name, (cr, sec) in sorted(models.items()):
            print(f"    {name}: {cr / sec:.2f} кр./с = ${cr / sec * motion_prices.usd_per_credit(cfg):.4f}/с "
                  f"({cr:.0f} кр. на {sec:.0f} с)")

    print(f"\n  ИТОГО: {total_kie:.0f} кр. Kie · {total_sends} отправок Grok ≈ {total_pct:.0f}% квоты")
    bal, err = kie_balance(cfg)
    if bal is not None:
        print(f"  баланс Kie сейчас: {bal}")
    print(f"  книга: {ledger_path() or 'не выбрана (python setup.py --studio <папка>)'}")

def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Бухгалтерия ClipMaker")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("snapshot", help="снять баланс Kie и остаток квоты Grok")
    s.add_argument("--note", default=None)

    r = sub.add_parser("record", help="записать расход этапа")
    r.add_argument("--project", default=None)
    r.add_argument("--stage", required=True, help="anchors | frames | shoot | retake")
    r.add_argument("--before", type=float, default=None, help="баланс Kie ДО")
    r.add_argument("--after", type=float, default=None, help="баланс Kie ПОСЛЕ")
    r.add_argument("--items", type=int, default=None, help="сколько штук сгенерировано")
    r.add_argument("--sends", type=int, default=None, help="отправок в Grok")
    r.add_argument("--send-mode", default="video",
                   help="режим этих отправок: video | bild | agent (цены — config/paths.json)")
    r.add_argument("--model", default=None,
                   help="модель видео Kie партии (grok-imagine/image-to-video, veo3_lite…): для цены секунды по моделям")
    r.add_argument("--seconds", default=None,
                   help="секунд в ОДНОМ ролике партии («6»); у роликов разной длины список по порядку («7,10,6»), "
                        "тогда --items можно не писать")
    r.add_argument("--resolution", default=None,
                   help="разрешение видео партии (480p, 720p…), если цена модели от него зависит; по умолчанию "
                        "video.resolution проекта, когда --project — его папка")
    r.add_argument("--note", default=None)

    p = sub.add_parser("report", help="сводка расходов и единичная экономика")
    p.add_argument("--project", default=None)
    p.add_argument("--project-dir", default=None, help="папка проекта для подсчёта принятого")
    p.add_argument("--days", type=int, default=30)

    args = ap.parse_args()
    cfg = lib.load_config()
    {"snapshot": cmd_snapshot, "record": cmd_record, "report": cmd_report}[args.cmd](args, cfg)

if __name__ == "__main__":
    main()
