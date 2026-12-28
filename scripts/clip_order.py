# clip_order.py — быстрая полоса: заказ по готовым входам (31.10.2026).
#
# Зачем. Полный клип идёт цепочкой ролей и занимает часы (<проект>: 24,9 ч). Когда Админ приносит готовые
# референсы и готовый текст движения, цепочка не нужна: 30.10.2026 «Тестовый заказ видео» дошёл до принятого ролика
# за 48 минут, но собирал для гейтов десяток служебных файлов руками и споткнулся на пяти мелочах (формат 1280x720
# вместо 9:16, потолок сметы без кадров-референсов, ключ книги расходов, трека нет, ручное копирование кадров).
# Скрипт делает эту сборку кодом; деньги и приёмка остаются за теми же гейтами и за «да» Админа.
#
#   init      завести проект из одного файла заказа (order.json): референсы, сцены, канон; гейты gate_order и gate_prompts
#   estimate  смета в кредитах и долларах: кадры, которых нет, и ролики с дублями. С --approve "слова Админа" пишет
#             budget.json (без «да» его нет, а без него предполёт не пускает)
#   review    разбор кадра глазами: пять видов проверок, каждый одной фразой, sha1 файла кадра
#   sheet     контактный лист кадров, чтобы человек увидел их разом
#   check     готовые ролики: формат против заказа, первый кадр против заказанного, звук
#   accept    вердикт приёмки по слову Админа (verdicts.json), только после проверки формата
#
# Формат файла заказа (order.json), все пути от папки, где лежит файл или абсолютные:
#   {"name": "Героиня: танец", "slug": "<проект>",
#    "video": {"model": "grok-imagine/image-to-video", "duration": 6, "aspect_ratio": "9:16", "resolution": "720p"},
#    "refs": {"hero": "E:/refs/sheet.jpg"},                          # путь (будет залит в Kie) или https-ссылка
#    "canon": {"must": ["..."], "neg": "...", "style": "..."},          # необязательно, поверх шаблона
#    "scenes": [{"id": "S01", "motion": "...", "frame": "E:/refs/front.png"},                       # готовый кадр
#               {"id": "S02", "scene": "...", "motion": "...", "refs": ["hero"], "ref_only": true},  # кадр с нуля
#               {"id": "S03", "motion": "...", "frame": "E:/refs/next.png", "duration": 10}]}  # свои секунды ролика
# duration сцены (целые секунды) необязательна: нет — берётся video.duration. Цепочка планов 7, 10 и 6 с
# (<проект>, 31.10.2026) заказывается так, а не одной общей длительностью.
#
# Заказ только из кадров (01.11.2026, раунд лица при смене героини): "frames_only": true на верхнем уровне заказа.
# Все сцены тогда кадры-референсы (ref_only ставится сам, повторять не нужно), motion не нужен, видео не заказывается,
# estimate печатает только цену кадров и budget.json не пишет. Дальше в тот же проект добавляются сцены с видео
# (без ref_only), и он становится обычным заказом со сметой.
#    {"name": "...", "slug": "...", "frames_only": true, "scenes": [{"id": "S01", "scene": "..."}, ...]}
import argparse
import base64
import json
import math
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import clip_ledger
import gate_order
import motion_cost
import motion_prices

lib.setup_io()
SCRIPTS = Path(__file__).resolve().parent
KIE_UPLOAD = "https://kieai.redpandaai.co/api/file-base64-upload"
CHECK_KINDS = ("light", "camera", "color", "physics", "composition")
KIND_RU = {"light": "свет", "camera": "камера", "color": "цвет", "physics": "физика", "composition": "композиция"}
MIN_REVIEW = 8          # короче — штамп, а не разбор


def _load(args):
    pdir = lib.project_dir(args.project)
    pjson = lib.find_project_json(pdir, getattr(args, "file", None))
    return pdir, pjson, lib.read_json(pjson), lib.load_config()


def _enabled(project):
    return [s for s in project.get("scenes", []) if s.get("enabled") is not False]


def _pipeline(cfg):
    return str(cfg.get("pipeline") or "<pipeline>").replace("\\", "/")


def _q(p):
    return '"' + str(p).replace("\\", "/") + '"'


def upload_ref(cfg, path, name):
    """Залить картинку в Kie (бесплатно) и вернуть публичный URL. Ключ не печатается."""
    key = clip_ledger.kie_key(cfg)
    if not key:
        lib.fail("нет KIE_API_KEY: референс не залить. Дай https-ссылку вместо пути или впиши ключ (python scripts/setup.py покажет куда).")
    raw = Path(path).read_bytes()
    if len(raw) > 10 * 1024 * 1024:
        lib.fail(f"{path}: больше 10 МБ, это предел простой заливки Kie. Сожми картинку.")
    ext = Path(path).suffix.lower().lstrip(".") or "png"
    mime = "image/png" if ext == "png" else "image/jpeg"
    body = json.dumps({"base64Data": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
                       "uploadPath": "images/user-uploads", "fileName": f"{name}.{ext}"}).encode("utf-8")
    req = urllib.request.Request(KIE_UPLOAD, data=body, method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        lib.fail(f"заливка {path} не удалась: {type(e).__name__}: {e}")
    url = (d.get("data") or {}).get("fileUrl") or (d.get("data") or {}).get("downloadUrl")
    if not url:
        lib.fail(f"заливка {path}: в ответе нет URL ({str(d)[:200]})")
    return url


# ── init ──────────────────────────────────────────────────────────────────────────────────────────
def cmd_init(args):
    ofile = Path(args.order)
    if not ofile.exists():
        lib.fail(f"нет файла заказа: {ofile}")
    order = lib.read_json(ofile)
    base = ofile.resolve().parent
    cfg = lib.load_config()
    name, scenes_in = order.get("name"), order.get("scenes") or []
    if not name or not scenes_in:
        lib.fail("в заказе нужны name и scenes (хотя бы одна сцена)")
    slug = order.get("slug") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", slug or ""):
        lib.fail(f"slug «{slug}»: нужна латиница, цифры и дефисы (R25); задай slug в заказе")
    vid = order.get("video") or {}
    dur = float(vid.get("duration") or 6)
    model = vid.get("model") or "grok-imagine/image-to-video"
    frames_only = bool(order.get("frames_only"))
    if frames_only:
        for s in scenes_in:
            if s.get("ref_only") is False:
                lib.fail(f"сцена {s.get('id') or '?'}: ref_only false в заказе frames_only — видео по такому заказу не снимается. "
                         "Сцену с видео добавляют потом, в обычный заказ.")
            s["ref_only"] = True
    # Входы проверяются ДО заведения папки: проект, у которого нет текста движения или кадра, не создаётся.
    # Текст движения нужен только снимаемой сцене: у кадра-референса ролика нет (01.11.2026).
    for s in scenes_in:
        if not s.get("id") or (not s.get("ref_only") and not (s.get("motion") or "").strip()):
            lib.fail(f"сцена {s.get('id') or '?'}: нужны id и motion")
        if s.get("duration") is not None and lib.duration_problem(s["duration"]):
            lib.fail(f"сцена {s['id']}: duration {lib.duration_problem(s['duration'])}")
    # Заранее: цена модели и каждой длительности (проекта и сцен) должна быть в таблице, иначе смету потом не посчитать.
    scene_durs = {float(s["duration"]) for s in scenes_in if s.get("duration") is not None and not s.get("ref_only")}
    try:
        for d in sorted({dur} | scene_durs):
            if motion_prices.lookup(cfg, model, d) is None:
                lib.fail(f"модели {model} нет в motion_prices (config/paths.json): цену не посчитать")
    except motion_prices.NoPrice as e:
        lib.fail(str(e))

    for s in scenes_in:
        if s.get("frame"):
            fp = Path(s["frame"]) if Path(s["frame"]).is_absolute() else base / s["frame"]
            if not fp.exists():
                lib.fail(f"{s['id']}: нет готового кадра {fp}")

    cmd = [sys.executable, str(SCRIPTS / "clip_scaffold.py"), "--name", name, "--slug", slug]
    if args.root:
        cmd += ["--root", args.root]
    if args.platform:
        cmd += ["--platform", args.platform]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        lib.fail("clip_scaffold не отработал:\n" + (r.stdout + r.stderr)[-800:])
    root = Path(args.root or cfg.get("new_project_root") or ".")
    pdir = root / slug
    pjson = lib.find_project_json(pdir)
    project = lib.read_json(pjson)

    refs = {}
    for rname, src in (order.get("refs") or {}).items():
        if str(src).startswith(("http://", "https://")):
            refs[rname] = src
            continue
        path = Path(src) if Path(src).is_absolute() else base / src
        if not path.exists():
            lib.fail(f"референс «{rname}»: нет файла {path}")
        (pdir / "anchors").mkdir(exist_ok=True)
        shutil.copy2(path, pdir / "anchors" / path.name)
        refs[rname] = upload_ref(cfg, path, f"{slug}-{rname}")
        print(f"  референс {rname}: залит в Kie")
    canon = project.setdefault("canon", {})
    canon["refs"] = {**(canon.get("refs") or {}), **refs}
    for k, v in (order.get("canon") or {}).items():
        canon[k] = v

    scenes = []
    for s in scenes_in:
        sid = s.get("id")
        if not sid or (not s.get("ref_only") and not (s.get("motion") or "").strip()):
            lib.fail(f"сцена {sid or '?'}: нужны id и motion")
        sdur = float(s["duration"]) if s.get("duration") is not None else dur
        sc = {"id": sid, "block": 1, "t": [0, sdur], "cut": 0, "enabled": True,
              "refs": list(s.get("refs") or []), "scene": s.get("scene", ""), "motion": (s.get("motion") or "").strip()}
        if s.get("duration") is not None:
            sc["duration"] = int(s["duration"])
        for k in ("video_refs", "canon_mode", "style_override", "neg_add", "ref_only"):
            if s.get(k) is not None:
                sc[k] = s[k]
        if s.get("frame"):
            fp = Path(s["frame"]) if Path(s["frame"]).is_absolute() else base / s["frame"]
            if not fp.exists():
                lib.fail(f"{sid}: нет готового кадра {fp}")
            shutil.copy2(fp, pdir / "frames" / f"{sid}.png")
        scenes.append(sc)
    project["scenes"] = scenes
    project["video"] = {"provider": "api", "resolution": vid.get("resolution") or "720p", "duration": dur,
                        "aspect_ratio": vid.get("aspect_ratio") or "9:16", "model": model,
                        "_comment": "быстрая полоса: только Kie; цена модели — motion_prices (config/paths.json)"}
    project["song"] = {"file": "", "duration": round(sum(sc["t"][1] for sc in scenes), 2),
                       "_comment": "заказ без трека (быстрая полоса): сетки такта нет, плотность и шот-лист не применяются"}
    project["order"] = {"mode": "order", "created": date.today().isoformat(), "source": ofile.name,
                        "_comment": "gate_order.py заменяет гейты плотности и шот-листа; потолки order_max_* в config/paths.json"}
    if frames_only:
        project["order"]["frames_only"] = True
    lib.write_json(pjson, project)

    brief = pdir / "clip-memory" / "00-brief.md"
    brief.write_text(f"# Бриф · {name}\n\nЗаказ по готовым входам (быстрая полоса), файл заказа {ofile.name}. "
                     f"Референсы и текст движения принёс Админ; ресёрча, сценария и раскадровки нет, это не полный клип.\n"
                     + ("Заказ только из кадров (frames_only): видео не заказывается, это раунд лица или лист видов.\n"
                        if frames_only else ""),
                     encoding="utf-8", newline="\n")
    clip_lib_append = pdir / "clip-memory" / "reports" / "decisions.jsonl"
    clip_lib_append.parent.mkdir(parents=True, exist_ok=True)
    with open(clip_lib_append, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "category": "project-mode",
                            "subject": slug, "choice": "order", "reason": "готовые референсы и текст движения от Админа",
                            "rejected": ["full"], "source": "clip_order init"}, ensure_ascii=False) + "\n")

    print(f"── ЗАКАЗ · {slug} " + "─" * 24)
    print(f"  папка   : {pdir}")
    own = [f"{sc['id']} {sc['duration']} с" for sc in scenes if sc.get("duration") is not None]
    print(f"  сцен    : {len(scenes)} · {model} · {dur:g} с · {project['video']['aspect_ratio']}"
          + (f" · свои длительности: {', '.join(own)}" if own else ""))
    for gate, extra in (("gate_order.py", []), ("gate_prompts.py", [])):
        rr = subprocess.run([sys.executable, str(SCRIPTS / gate), "--project", str(pdir)] + extra,
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = (rr.stdout + rr.stderr).strip()
        print(f"  {gate}: " + (out.splitlines()[-1] if out else "(пусто)"))
        if rr.returncode:
            print(out, file=sys.stderr)
            lib.fail(f"{gate} не принял заказ: чини данные в {pjson.name}, затем повтори этот гейт.")
    missing = [s["id"] for s in scenes if not (pdir / "frames" / f"{s['id']}.png").exists()]
    print("  Дальше:")
    if missing:
        print(f"    1. кадры ({', '.join(missing)}): cd {_q(_pipeline(cfg))} && node frames.js --project {_q(pdir)} --dry   (вычитать промпты), затем без --dry")
        print(f"    2. разбор каждого кадра: python clip_order.py review ...   (после того, как кадр посмотрен глазами)")
    else:
        print("    1. кадры уже есть: python clip_order.py sheet --project ... и посмотреть, затем review по каждому")
    if frames_only:
        print(f"    3. цена кадров: python clip_order.py estimate --project {_q(pdir)}   (видео по заказу нет, --approve не нужен)")
    else:
        print(f"    3. смета: python clip_order.py estimate --project {_q(pdir)}   затем с --approve \"слова Админа\"")
    lib.ok(f"проект {slug} заведён; входы приняты gate_order, промпты gate_prompts.")
    return 0


# ── estimate ──────────────────────────────────────────────────────────────────────────────────────
def _shoot_ids(project, only):
    ids = [s["id"] for s in _enabled(project) if not s.get("ref_only")]
    if only:
        want = [x.strip() for x in only.split(",") if x.strip()]
        bad = [x for x in want if x not in ids]
        if bad:
            lib.fail(f"в --only сцены, которых нет среди снимаемых: {', '.join(bad)} (ref_only не снимаются видео)")
        ids = want
    return ids


def cmd_estimate(args):
    pdir, pjson, project, cfg = _load(args)
    if (project.get("order") or {}).get("mode") != "order":
        lib.fail("это не проект быстрой полосы (нет order.mode): смета полного клипа делается директором картины")
    video = project["video"]
    model, dur = video["model"], float(video.get("duration") or 6)
    missing = [s["id"] for s in _enabled(project) if not (pdir / "frames" / f"{s['id']}.png").exists()]
    fc = float(cfg.get("kie_frame_credits", 6))
    print(f"── СМЕТА ЗАКАЗА · {project.get('project')} " + "─" * 14)
    # Заказ только из кадров (раунд лица): видео нет, значит нет ни потолка, ни баланса-снимка, ни budget.json.
    if (project.get("order") or {}).get("frames_only") and not _shoot_ids(project, None):
        frames = [s["id"] for s in _enabled(project)]
        print(f"  заказ только из кадров: видео не заказывается, сметы видео и budget.json нет ({len(frames)} кадров)")
        if missing:
            c = round(len(missing) * fc, 2)
            print(f"  кадры, которых нет  : {', '.join(missing)} → {len(missing)} × {fc:g} = {c:g} кр. ≈ ${motion_prices.usd(cfg, c)}")
            print(f"  Кадры: cd {_q(_pipeline(cfg))} && node frames.js --project {_q(pdir)} --dry   (вычитать промпты), затем без --dry")
        else:
            print(f"  кадры все на месте  : {', '.join(frames)}; генерировать нечего")
            print(f"  Дальше: python clip_order.py sheet --project {_q(pdir)} и показать Админу лист; разбор — review по каждому")
        if args.approve:
            print("  --approve здесь не нужен и не записан: «да» на деньги спрашивается на смете видео, а видео в заказе нет")
        return 0
    if missing:
        c = round(len(missing) * fc, 2)
        print(f"  кадры, которых нет  : {', '.join(missing)} → {len(missing)} × {fc:g} = {c:g} кр. ≈ ${motion_prices.usd(cfg, c)}")
        print("  Смета видео считается ПОСЛЕ кадров: баланс-снимок в ней должен быть позже кадров, иначе предполёт")
        print("  примет их расход за расход видео и остановит партию.")
        print(f"  Кадры: cd {_q(_pipeline(cfg))} && node frames.js --project {_q(pdir)} --dry   (затем без --dry)")
        return 0
    ids = _shoot_ids(project, args.only)
    if not ids:
        lib.fail("нет снимаемых сцен (все помечены ref_only)")
    by_id = {s["id"]: s for s in project.get("scenes", [])}
    durs = [lib.scene_seconds(by_id[i], video) for i in ids]
    mixed = len(set(durs)) > 1
    try:
        est = motion_cost.estimate_scenes(cfg, model, durs, args.takes, video.get("resolution"))
    except motion_prices.NoPrice as e:
        lib.fail(str(e))
    dur = durs[0] if not mixed else None       # одна длительность на все снимаемые сцены партии, иначе None
    names = {pdir.name, str(project.get("project") or ""), str(pdir)} - {""}
    import gate_preflight
    spent = gate_preflight.kie_spent_video(names)
    ceiling = int(math.ceil(spent + est["credits_with_takes"]))
    if args.ceiling is not None:
        if args.ceiling < spent + est["credits_one_take"]:
            lib.fail(f"потолок {args.ceiling} кр. не покрывает даже одну съёмку: уже потрачено {spent}, одна съёмка "
                     f"{est['credits_one_take']}")
        ceiling = int(args.ceiling)
    bal, err = clip_ledger.kie_balance(cfg)
    if mixed:
        print(f"  снимаем             : {', '.join(f'{i} {d:g} с' for i, d in zip(ids, durs))} · {model} · всего {sum(durs):g} с")
        for d_, n_, c_ in est["groups"]:
            print(f"  цена ролика {d_:g} с    : {c_} кр. ≈ ${motion_prices.usd(cfg, c_)}  × {n_}  "
                  f"({est['price_status'] or 'без статуса'})")
    else:
        print(f"  снимаем             : {', '.join(ids)} · {model} · {dur:g} с")
        print(f"  цена ролика         : {est['credits_per_clip']} кр. ≈ ${motion_prices.usd(cfg, est['credits_per_clip'])}  "
              f"({est['price_status'] or 'без статуса'})")
    print(f"  одна съёмка сцен    : {est['credits_one_take']} кр. ≈ ${est['usd_one_take']}")
    print(f"  с дублями ×{est['takes_factor']:g}      : {est['credits_with_takes']} кр. ≈ ${est['usd_with_takes']}")
    print(f"  уже на видео (книга): {spent} кр.")
    print(f"  потолок видео       : {ceiling} кр. ≈ ${motion_prices.usd(cfg, ceiling)}  (потрачено + съёмка с дублями)")
    print(f"  баланс Kie          : " + (f"{bal} кр." if bal is not None else f"нет данных ({err})"))
    if est["price_status"] != "замер":
        print("  ВНИМАНИЕ: цена с прайса, нашим прогоном не проверена (R23)")
    print("─" * 46)
    motion_prices.print_compare(cfg, durs, video.get("start"), model, video.get("resolution"))
    if not args.approve:
        print("Это только расчёт: budget.json не записан, предполёт без него партию не пустит.")
        print("Админ говорит «да» — тогда: python clip_order.py estimate --project ... --approve \"его слова\"")
        return 0
    if bal is None:
        lib.fail(f"баланс Kie не снят ({err}): смета без снимка баланса не пишется")
    block = {k: est[k] for k in ("model", "duration", "scenes", "takes_factor", "credits_per_clip", "credits_one_take",
                                 "usd_one_take", "usd_with_takes", "price_status", "price_source")}
    if mixed:
        block["durations"] = dict(zip(ids, durs))      # цена ролика у каждой сцены своя: credits_per_clip и duration пусты
    block["ceiling_credits"] = ceiling
    if est["credits_per_sec"] is not None:
        block["credits_per_sec"] = est["credits_per_sec"]
    budget = {"verdict": "OK", "project": project.get("project"), "made_at": date.today().isoformat(), "mode": "order",
              "approved_by": args.approve, "motion": block,
              "kie_balance": {"credits": float(bal), "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
              "scenes": ids,
              "note_ru": "Быстрая полоса: смета написана clip_order.py после «да» Админа; потолок = уже потрачено + съёмка с дублями. "
                         "Потолок не снимается флагом: больше — новая смета и новое «да»."}
    lib.write_json(pdir / "clip-memory" / "reports" / "budget.json", budget)
    print(f"budget.json записан: потолок {ceiling} кр., снимок баланса {bal}, «да»: {args.approve}")
    only = ",".join(ids)
    print("Дальше:")
    print(f"  python {_q(SCRIPTS / 'gate_preflight.py')} --project {_q(pdir)} --provider api --only {only}")
    print(f"  cd {_q(_pipeline(cfg))} && node video.js {_q(pjson)} --provider api --only {only}")
    lib.ok("смета принята, предполёт можно запускать")
    return 0


# ── review / sheet ────────────────────────────────────────────────────────────────────────────────
def cmd_review(args):
    pdir, pjson, project, cfg = _load(args)
    fp = lib.frame_path(pdir, args.scene, project.get("project"))
    if not fp:
        lib.fail(f"нет кадра frames/{args.scene}.png")
    texts = {k: (getattr(args, k) or "").strip() for k in CHECK_KINDS}
    if args.verdict == "accept":
        thin = [KIND_RU[k] for k, v in texts.items() if len(v) < MIN_REVIEW]
        if thin:
            lib.fail(f"принять кадр можно, только описав каждый вид проверки по кадру (от {MIN_REVIEW} знаков): "
                     f"не хватает — {', '.join(thin)}. «Всё хорошо» — штамп, а не разбор.")
    elif not (args.note or "").strip():
        lib.fail("отклонить кадр можно только с причиной (--note)")
    path = pdir.joinpath(*lib.FRAME_REVIEW_FILE)
    doc = lib.read_json(path) if path.exists() else {"frames": {}}
    doc.setdefault("frames", {})
    doc["reviewer"] = args.by
    doc["reviewed_at"] = date.today().isoformat()
    checks = [{"id": k, "kind": k, "ok": args.verdict == "accept", "note": texts[k]} for k in CHECK_KINDS]
    if args.people:
        checks.append({"id": "people", "kind": "people", "ok": args.verdict == "accept", "note": args.people})
    doc["frames"][args.scene] = {"sha1": lib.file_sha1(fp), "verdict": args.verdict, "note": args.note or "",
                                 "checks": checks, "seen_by_admin": args.admin_saw or None}
    lib.write_json(path, doc)
    print(f"разбор {args.scene}: {args.verdict}" + (f" · Админ видел: {args.admin_saw}" if args.admin_saw else ""))
    return 0


def cmd_sheet(args):
    pdir, pjson, project, cfg = _load(args)
    ids = [s["id"] for s in _enabled(project) if lib.frame_path(pdir, s["id"], project.get("project"))]
    if not ids:
        lib.fail("нет ни одного кадра в frames/")
    ff = cfg["ffmpeg"]
    out = pdir / "frames" / "_sheet.jpg"
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y"]
    for sid in ids:
        cmd += ["-i", str(lib.frame_path(pdir, sid, project.get("project")))]
    scale = ";".join(f"[{i}:v]scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2[v{i}]"
                     for i in range(len(ids)))
    graph = scale + ";" + "".join(f"[v{i}]" for i in range(len(ids))) + f"hstack=inputs={len(ids)}"
    r = subprocess.run(cmd + ["-filter_complex", graph, "-frames:v", "1", str(out)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        lib.fail("ffmpeg не собрал лист: " + r.stderr[-300:])
    print(f"лист кадров ({', '.join(ids)}): {out}")
    return 0


# ── check / accept ────────────────────────────────────────────────────────────────────────────────
def _clip_files(pdir, cfg, project, only):
    """Ролики проекта; ролики старого video.js из out/<project>/clips pipeline подбираются в clips/ проекта."""
    clips = pdir / "clips"
    clips.mkdir(exist_ok=True)
    legacy = Path(str(cfg.get("pipeline_old") or cfg.get("pipeline") or "")) / "out" / str(project.get("project")) / "clips"
    copied = []
    if legacy.is_dir():
        for p in legacy.glob("S*.mp4"):
            if not (clips / p.name).exists():
                shutil.copy2(p, clips / p.name)
                copied.append(p.name)
    ids = [s["id"] for s in _enabled(project) if not s.get("ref_only")]
    if only:
        ids = [x.strip() for x in only.split(",") if x.strip()]
    return [(sid, clips / f"{sid}.mp4") for sid in ids if (clips / f"{sid}.mp4").exists()], copied


def _ref_images(pdir, rels):
    """Картинки video_refs сцены, которые лежат на диске: [(как записано в сцене, путь)]."""
    found = []
    for rel in rels or []:
        p = Path(str(rel))
        p = p if p.is_absolute() else Path(pdir) / str(rel)
        if p.exists():
            found.append((str(rel).replace("\\", "/"), p))
    return found


def check_clip(cfg, pdir, project, sid, path):
    """Претензии к одному ролику: формат против заказа и первый кадр против заказанного. Пусто — годится.

    Возвращает (претензии, расстояние первого кадра, справки). Одна картинка: первый кадр обязан совпасть
    с кадром сцены, иначе претензия (так ловятся придуманные первые кадры). Сцена с video_refs: Grok
    вправе начать с любой из картинок списка или собрать новую композицию, поэтому расстояние считается
    до кадра сцены и до каждой картинки, берётся минимум, и он идёт справкой, а не стопом.
    31.10.2026, <проект>: принятый ролик со двором в первом кадре стопился об серую студию
    frames/S01.png (dist 98) и требовал --ignore. Минимум там тоже 98 (пустой двор S04 — 102), так что
    справка здесь не отличает верный ролик от придуманного: решает глаз Админа."""
    import gate_conformance
    ff = cfg["ffmpeg"]
    sc = next((s for s in project.get("scenes") or [] if s.get("id") == sid), {})
    video = dict(project.get("video") or {})
    video["duration"] = lib.scene_seconds(sc, video)      # у сцены своя длительность (scene.duration) или общая
    probs = lib.format_problems(video, lib.probe_clip(ff, path))
    notes = []
    multi = bool(sc.get("video_refs"))
    frame = lib.frame_path(pdir, sid, project.get("project"))
    cands = ([(f"кадр сцены frames/{sid}.png", frame)] if frame else []) + (_ref_images(pdir, sc.get("video_refs")) if multi else [])
    if not cands:
        probs.append(f"нет кадра frames/{sid}.png: первый кадр сверить не с чем")
        return probs, None, notes
    first = gate_conformance.ahash(ff, str(path), seek=0)
    dists = []
    for label, p in cands:
        h = gate_conformance.ahash(ff, str(p))
        if first is not None and h is not None:
            dists.append((gate_conformance.hamming(first, h), label))
    if not dists:
        probs.append("первый кадр не прочитан (ffmpeg)")
        return probs, None, notes
    dist, label = min(dists)
    limit = int(cfg.get("conformance_max_dist", 12))
    if not multi:
        if dist > limit:
            probs.append(f"первый кадр ролика не совпал с заказанным: расстояние {dist} при пороге {limit}")
    elif dist <= limit:
        notes.append(f"первый кадр совпал с {label}: расстояние {dist} при пороге {limit}")
    else:
        notes.append(f"первый кадр ближе всего к {label}: расстояние {dist} (порог {limit}); у сцены video_refs, "
                     f"{len(cands)} картинок, начать можно с любой или с новой композиции — не стоп; посмотреть первый кадр глазами")
    return probs, dist, notes


def cmd_check(args):
    pdir, pjson, project, cfg = _load(args)
    files, copied = _clip_files(pdir, cfg, project, args.only)
    if copied:
        print(f"подобрано из pipeline/out в clips/: {', '.join(copied)}")
    if not files:
        lib.fail("нет роликов для проверки (clips/S01.mp4 …)")
    bad = 0
    for sid, path in files:
        probs, dist, notes = check_clip(cfg, pdir, project, sid, path)
        info = lib.probe_clip(cfg["ffmpeg"], path) or {}
        sc = next((s for s in project.get("scenes") or [] if s.get("id") == sid), {})
        ordered = lib.scene_seconds(sc, project.get("video"))
        head = f"{sid}: {info.get('width', '?')}x{info.get('height', '?')}, {info.get('duration') or 0:.2f} с (заказано {ordered:g}), " \
               f"звук {'есть' if info.get('audio') else 'нет'}, первый кадр dist {dist if dist is not None else '?'}"
        if probs:
            bad += 1
            print("НЕ ГОДИТСЯ " + head)
            for p in probs:
                print("    · " + p)
        else:
            print("годится    " + head)
        for n in notes:
            print("    справка: " + n)
    if bad:
        lib.fail(f"{bad} из {len(files)} роликов не прошли проверку (деньги за них уже потрачены: записать в книгу и показать Админу)")
    lib.ok(f"все {len(files)} роликов прошли проверку формата и первого кадра; смотреть глазами и принимать — Админ")
    return 0


def cmd_accept(args):
    pdir, pjson, project, cfg = _load(args)
    path = pdir / "clips" / f"{args.scene}.mp4"
    if not path.exists():
        lib.fail(f"нет ролика {path}")
    if len((args.reason or "").strip()) < MIN_REVIEW or len((args.by or "").strip()) < 3:
        lib.fail("вердикт пишется с причиной (--reason) и словами Админа (--by): вердикт без причины не воспроизводится")
    if args.verdict == "accept":
        probs, _, _ = check_clip(cfg, pdir, project, args.scene, path)
        if probs and not args.ignore:
            lib.fail("принять нельзя, проверка не пройдена:\n  · " + "\n  · ".join(probs)
                     + "\nОсознанно принять несмотря на это: --ignore \"причина\".")
    vp = lib.verdicts_path(pdir)
    items = lib.read_json(vp) if vp.exists() else []
    items = [e for e in items if e.get("clip") != f"{args.scene}.mp4"]
    items.append({"clip": f"{args.scene}.mp4", "scene": args.scene, "verdict": args.verdict,
                  "scene_ok": args.verdict == "accept", "reason": args.reason, "flags": [], "marks": [],
                  "by": "Админ (слова в чате)", "said": args.by, "ignored_problems": args.ignore or None,
                  "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")})
    lib.write_json(vp, items)
    print(f"вердикт {args.scene}: {args.verdict} · {args.by}")
    print(f"Цена принятой секунды: python {_q(SCRIPTS / 'clip_ledger.py')} report --project {pdir.name} --project-dir {_q(pdir)}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Быстрая полоса: заказ по готовым входам")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="завести проект из order.json")
    p.add_argument("--order", required=True)
    p.add_argument("--root", default=None)
    p.add_argument("--platform", default=None)
    p.set_defaults(fn=cmd_init)
    for name, fn in (("estimate", cmd_estimate), ("review", cmd_review), ("sheet", cmd_sheet),
                     ("check", cmd_check), ("accept", cmd_accept)):
        q = sub.add_parser(name)
        q.add_argument("--project", default=None)
        q.add_argument("--file", default=None)
        q.set_defaults(fn=fn)
        if name == "estimate":
            q.add_argument("--only", default=None)
            q.add_argument("--takes", type=float, default=None, help="съёмок на сцену; по умолчанию video_takes_factor")
            q.add_argument("--ceiling", type=int, default=None, help="потолок видео, кр.; по умолчанию потрачено + съёмка с дублями")
            q.add_argument("--approve", default=None, help="слова Админа, которыми принята смета; без них budget.json не пишется")
        if name == "review":
            q.add_argument("--scene", required=True)
            q.add_argument("--verdict", choices=("accept", "reject"), default="accept")
            q.add_argument("--note", default="")
            for k in CHECK_KINDS:
                q.add_argument(f"--{k}", default="", help=f"{KIND_RU[k]}: одной фразой по этому кадру")
            q.add_argument("--people", default="", help="если в кадре люди: поза, касание, вес")
            q.add_argument("--admin-saw", dest="admin_saw", default=None, help="слова Админа, если он кадр видел")
            q.add_argument("--by", default="основной сеанс (не clip-guardian)")
        if name in ("check",):
            q.add_argument("--only", default=None)
        if name == "accept":
            q.add_argument("--scene", required=True)
            q.add_argument("--verdict", choices=("accept", "reject"), default="accept")
            q.add_argument("--reason", required=True)
            q.add_argument("--by", required=True, help="слова Админа, по которым пишется вердикт")
            q.add_argument("--ignore", default=None, help="принять несмотря на претензии проверки (причина словами)")
    args = ap.parse_args()
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
