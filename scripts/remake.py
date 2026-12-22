# remake.py — ремейк по референсу: чужой (или свой) вирусный ролик → наш ролик с тем же устройством.
#
# Зачем. Админ, 22.11.2026, о github.com/nexu-io/openmotion: «проект, который позволяет вирусные ролики …
# похожее делать … нужно, чтобы это стало частью нашего клипмейкера как возможность». OpenMotion (Apache-2.0)
# собирает видео из HTML-кода; у нас движок другой (кадры Kie, движение Grok), поэтому взят не код, а метод:
#   1. прочитать референс целиком: склейки, соседние кадры вокруг каждой смены, речь (их reference-video.md);
#   2. записать, что в ролике держит внимание и что переходит к нам без изменений, а что заменяем
#      (их Motion.md: Keep / Replace / Timing / Materials / Review);
#   3. снять своё, собрать по таймингу оригинала и посмотреть оригинал и наше рядом (их compare).
# Ни строки их кода здесь нет; слова «keep/replace» и порядок шагов — оттуда.
#
#   read      --video <файл|https-ссылка на mp4> --slug <латиница> [--root …] [--no-speech]
#             копия референса, sha256, размер/fps/длина, черновик склеек (ffmpeg scene), листы кадров для глаза,
#             речь (faster-whisper). Пишет <проект>/remake/reference.json и заготовку remake/motion.json
#   check     --project <папка>   гейт разбора: каждый план заполнен, планы покрывают ролик без дыр, у каждого плана
#             есть дубль (take), дубли влезают в длину ролика, права и звук решены. Пишет remake/MOTION.md и маркер
#   order     --project <папка>   из разбора — remake/order.json для быстрой полосы (clip_order.py init --order …)
#   assemble  --project <папка> [--audio трек.mp3 --audio-start 0]   монтаж принятых дублей по таймингу оригинала:
#             final/remake.mp4 и final/compare.mp4 (референс слева, наше справа)
#
# Соцсети отдают ролик не файлом (Instagram — DASH, blob:). Прямые ссылки снимает браузер, рецепт в шапке
# study_reel.py. Скачивание чужого ролика — по «да» Админа (файл, сайт, размер), как и для полки движений.
import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

lib.setup_io()

ROLES = ("hook", "build", "turn", "payoff", "cta")
ROLE_RU = {"hook": "крючок", "build": "разгон", "turn": "поворот", "payoff": "развязка", "cta": "призыв"}
SHOT_FIELDS = ("framing", "camera", "action", "ours")      # без этих полей план не воспроизводится
FIELD_RU = {"framing": "крупность и композиция", "camera": "камера", "action": "что происходит",
            "ours": "что у нас вместо этого"}
MIN_TEXT = 8              # короче — штамп («ок», «как там»), а не разбор; та же мера, что у review в clip_order
SCENE_THR = 0.30          # порог ffmpeg scene: ниже ловит дрожь камеры, выше пропускает склейки в одной гамме
MIN_SHOT = 0.25           # склейки ближе этого — одна вспышка, а не два плана
EDGE_TOL = 0.06           # с, допуск границ плана против длины ролика (полтора кадра на 25 fps)
HOOK_MAX = 3.0            # с: крючок, который начинается позже, это уже не крючок (ролик листают за 1–2 с)
RIGHTS = ("own", "reference")
SOUND = ("own", "silent", "reference")


def _ffmpeg():
    ff = lib.load_config().get("ffmpeg")
    if not ff or not Path(ff).exists():
        lib.fail("в config/paths.json нет рабочего пути к ffmpeg")
    return ff


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(ffmpeg, path):
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True,
                       encoding="utf-8", errors="replace")
    txt = r.stderr or ""
    info = lib.probe_clip(ffmpeg, path)
    if not info:
        lib.fail(f"ролик не читается ffmpeg: {path}")
    f = re.search(r"(\d+(?:\.\d+)?) fps", txt) or re.search(r"(\d+(?:\.\d+)?) tbr", txt)
    info["fps"] = float(f.group(1)) if f else 25.0
    return info


def detect_cuts(ffmpeg, path, thr=SCENE_THR):
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path), "-vf", f"select='gt(scene,{thr})',showinfo",
                        "-an", "-f", "null", "-"], capture_output=True, encoding="utf-8", errors="replace")
    cuts = []
    for x in re.findall(r"pts_time:([0-9.]+)", r.stderr or ""):
        t = round(float(x), 3)
        if t >= MIN_SHOT and (not cuts or t - cuts[-1] >= MIN_SHOT):
            cuts.append(t)
    return cuts


def _grab(ffmpeg, video, t, n, out_dir, prefix):
    """n кадров подряд с момента t (родная частота). Обзор раз в полсекунды движения не показывает:
    кадры вокруг смены — только подряд (OpenMotion, reference-video.md)."""
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(video),
                    "-frames:v", str(n), "-vf", "scale=-2:360", str(out_dir / f"{prefix}_%02d.png")], check=True)
    return sorted(out_dir.glob(f"{prefix}_*.png"))


def _sheet(pngs, labels, out, cols=8):
    from PIL import Image, ImageDraw
    if not pngs:
        return None
    ims = [Image.open(p).convert("RGB") for p in pngs]
    w, h = ims[0].size
    rows = math.ceil(len(ims) / cols)
    sheet = Image.new("RGB", (w * min(cols, len(ims)), (h + 22) * rows), "black")
    d = ImageDraw.Draw(sheet)
    for i, (im, lab) in enumerate(zip(ims, labels)):
        x, y = (i % cols) * w, (i // cols) * (h + 22)
        sheet.paste(im.resize((w, h)), (x, y + 22))
        d.text((x + 4, y + 4), lab, fill="white")
    sheet.save(out, quality=88)
    return out


def _speech(ffmpeg, video, tmp):
    wav = Path(tmp) / "a.wav"
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vn",
                        "-ar", "16000", "-ac", "1", str(wav)], capture_output=True)
    if r.returncode or not wav.exists():
        return None, "звук не извлёкся"
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None, "faster-whisper не установлен — речь не снята"
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segs, info = model.transcribe(str(wav), language=None, vad_filter=True)
    return {"language": info.language,
            "segments": [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()} for s in segs]}, None


def _remake_dir(pdir):
    return Path(pdir) / "remake"


def _shots_from_cuts(cuts, duration):
    edges = [0.0] + [c for c in cuts if c < duration - MIN_SHOT] + [round(duration, 3)]
    return [{"id": f"R{i + 1:02d}", "start": edges[i], "end": edges[i + 1]} for i in range(len(edges) - 1)]


def cmd_read(args):
    ffmpeg = _ffmpeg()
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", args.slug or ""):
        lib.fail(f"slug «{args.slug}»: нужна латиница, цифры и дефисы (R25)")
    root = Path(args.root or lib.load_config().get("new_project_root") or ".")
    rdir = _remake_dir(root / args.slug)
    if (rdir / "reference.json").exists() and not args.force:
        lib.fail(f"референс уже разобран: {rdir / 'reference.json'}. Заново — --force (motion.json не трогается)")
    rdir.mkdir(parents=True, exist_ok=True)
    src = args.video
    ref = rdir / "reference.mp4"
    if src.startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=180) as r, open(ref, "wb") as f:
            f.write(r.read())
    else:
        if not Path(src).exists():
            lib.fail(f"нет файла: {src}")
        shutil.copy2(src, ref)
    info = probe(ffmpeg, ref)
    dur = info["duration"] or 0
    if dur <= 0:
        lib.fail("у ролика нет длины — не видео или битый файл")
    cuts = detect_cuts(ffmpeg, ref)
    shots = _shots_from_cuts(cuts, dur)
    frame = 1.0 / info["fps"]

    sheets = rdir / "sheets"
    if sheets.exists():
        shutil.rmtree(sheets)
    sheets.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # Обзор: раз в полсекунды — только чтобы ориентироваться, не доказательство движения.
        step = 0.5 if dur <= 40 else dur / 80
        pngs, labs = [], []
        t, i = 0.0, 0
        while t < dur - frame:
            got = _grab(ffmpeg, ref, t, 1, tmp, f"o{i:03d}")
            pngs += got
            labs += [f"{t:.1f}s"] * len(got)
            t += step
            i += 1
        _sheet(pngs, labs, sheets / "overview.jpg", cols=10)
        # Каждая склейка: три кадра до и четыре после, подряд.
        for n, c in enumerate(cuts, 1):
            got = _grab(ffmpeg, ref, c - 3 * frame, 7, tmp, f"c{n:02d}")
            _sheet(got, [f"{c - 3 * frame + k * frame:.2f}s" for k in range(len(got))], sheets / f"cut{n:02d}.jpg", cols=7)
        # Каждый план: начало подряд, середина, конец подряд.
        for s in shots:
            a, b = s["start"], s["end"]
            got = _grab(ffmpeg, ref, a, 3, tmp, f"{s['id']}a") + _grab(ffmpeg, ref, (a + b) / 2, 1, tmp, f"{s['id']}m") \
                + _grab(ffmpeg, ref, max(a, b - 3 * frame), 3, tmp, f"{s['id']}z")
            _sheet(got, [s["id"]] * len(got), sheets / f"{s['id']}.jpg", cols=7)

        speech, why = (None, "речь не снималась (--no-speech)") if args.no_speech or not info["audio"] \
            else _speech(ffmpeg, ref, tmp)
    if not info["audio"]:
        why = "у ролика нет звука"

    data = {"source": src if src.startswith(("http://", "https://")) else str(Path(src).resolve()),
            "sha256": _sha256(ref), "read_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "width": info["width"], "height": info["height"], "fps": info["fps"], "duration": round(dur, 3),
            "audio": info["audio"], "cuts_draft": cuts, "speech": speech, "speech_note": why,
            "method": "ffmpeg scene>0.30 — черновик; склейки внутри одного дубля (jump cut, punch-in) глаз дописывает сам"}
    lib.write_json(rdir / "reference.json", data)

    mpath = rdir / "motion.json"
    if not mpath.exists():
        lib.write_json(mpath, {
            "rights": "", "rights_note": "", "idea": "", "hook": "",
            "sound": {"decision": "", "note": ""},
            "keep": [], "replace": [],
            "shots": [dict(s, role="", framing="", camera="", action="", text="", transition="", ours="", take="")
                      for s in shots],
            "takes": []})
    print(f"референс: {info['width']}x{info['height']}, {info['fps']:g} к/с, {dur:.2f} с, звук {'есть' if info['audio'] else 'нет'}")
    print(f"склеек найдено: {len(cuts)} → планов {len(shots)} (черновик)")
    print(f"речь: {len(speech['segments'])} реплик ({speech['language']})" if speech else f"речь: {why}")
    print(f"листы для глаза: {sheets} (overview.jpg, cutNN.jpg, RNN.jpg)")
    lib.ok(f"референс прочитан: {rdir / 'reference.json'}. Дальше — заполнить {mpath} и check")
    return 0


# ── гейт разбора ────────────────────────────────────────────────────────────────────────────────

def _txt(v):
    return len((v or "").strip()) >= MIN_TEXT


def lay_takes(motion):
    """Где в дубле лежит каждый план: take_in явный или по порядку планов этого дубля."""
    pos = {}
    out = []
    for s in motion.get("shots") or []:
        t = s.get("take")
        ln = round(float(s["end"]) - float(s["start"]), 3)
        tin = float(s["take_in"]) if s.get("take_in") is not None else pos.get(t, 0.0)
        pos[t] = tin + ln
        out.append((s, t, tin, ln))
    return out


def problems(motion, reference, cfg):
    p, warn = [], []
    dur = float(reference["duration"])
    if motion.get("rights") not in RIGHTS:
        p.append("rights: own (ролик наш или права есть) или reference (чужой — берём только устройство)")
    if motion.get("rights") == "reference" and not _txt(motion.get("rights_note")):
        p.append("rights_note: чей ролик и что из него НЕ берём (лица, голос, музыку, логотипы, текст)")
    snd = motion.get("sound") or {}
    if snd.get("decision") not in SOUND:
        p.append("sound.decision: own (свой трек), silent или reference (звук оригинала)")
    if snd.get("decision") == "reference" and motion.get("rights") != "own":
        p.append("sound.decision reference у чужого ролика: звук оригинала не наш. Свой трек (own) или silent; "
                 "трендовый звук площадки ставится в её редакторе при публикации")
    for k, ru in (("idea", "на чём держится ролик (одна фраза)"), ("hook", "что происходит в первые 1–2 с")):
        if not _txt(motion.get(k)):
            p.append(f"{k}: {ru}")
    for k, ru in (("keep", "что переходит к нам без изменений"), ("replace", "что заменяем своим")):
        if not [x for x in motion.get(k) or [] if _txt(x)]:
            p.append(f"{k}: хотя бы одна строка — {ru}")

    shots = motion.get("shots") or []
    if not shots:
        p.append("shots пуст")
        return p, warn
    prev = 0.0
    for s in shots:
        sid = s.get("id") or "?"
        try:
            a, b = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            p.append(f"{sid}: нет start/end")
            continue
        if abs(a - prev) > EDGE_TOL:
            p.append(f"{sid}: начинается в {a:.2f} с, а предыдущий кончился в {prev:.2f} — дыра или нахлёст")
        if b - a < MIN_SHOT - 1e-6:
            p.append(f"{sid}: {b - a:.2f} с — короче {MIN_SHOT} с, это вспышка, а не план")
        prev = b
        if s.get("role") not in ROLES:
            p.append(f"{sid}: role — одно из {', '.join(ROLES)}")
        for f in SHOT_FIELDS:
            if not _txt(s.get(f)):
                p.append(f"{sid}: {f} ({FIELD_RU[f]}) не заполнено или короче {MIN_TEXT} знаков")
        if not s.get("take"):
            p.append(f"{sid}: take — каким дублем снимаем (S01…); один дубль может дать несколько планов")
    if abs(prev - dur) > EDGE_TOL:
        p.append(f"планы кончаются в {prev:.2f} с, а ролик длится {dur:.2f} с")
    first = shots[0]
    if first.get("role") != "hook":
        p.append(f"{first.get('id')}: первый план — крючок (role hook)")
    elif float(first.get("end", 0)) > HOOK_MAX + EDGE_TOL and not _txt(first.get("hook_long")):
        warn.append(f"крючок длится {float(first['end']):.1f} с (> {HOOK_MAX:g}): если так в оригинале, "
                    "напиши почему в hook_long")
    bounds = {round(float(s["start"]), 2) for s in shots}
    for c in reference.get("cuts_draft") or []:
        if not any(abs(c - x) <= EDGE_TOL for x in bounds):
            warn.append(f"склейка {c:.2f} с из черновика не стала границей плана — проверь лист кадров")

    takes = {t.get("id"): t for t in motion.get("takes") or []}
    used = set()
    for s, t, tin, ln in lay_takes(motion):
        if not t:
            continue
        used.add(t)
        tk = takes.get(t)
        if not tk:
            p.append(f"{s.get('id')}: дубля {t} нет в takes")
            continue
        d = tk.get("duration") or (cfg.get("remake_take_seconds") or 6)
        if tin + ln > float(d) + EDGE_TOL:
            p.append(f"{s.get('id')}: в дубле {t} нужен отрезок {tin:.2f}–{tin + ln:.2f} с, а дубль {d} с")
    for tid, tk in takes.items():
        if not re.match(r"^S\d{2}$", str(tid)):
            p.append(f"take {tid}: id вида S01 (так их снимает быстрая полоса)")
        if tid not in used:
            p.append(f"take {tid}: ни один план его не использует — лишний ролик за деньги")
        if not _txt(tk.get("motion")):
            p.append(f"take {tid}: motion — текст движения дубля")
        if not _txt(tk.get("scene")) and not tk.get("frame"):
            p.append(f"take {tid}: scene (кадр с нуля) или frame (готовый кадр)")
        if tk.get("duration") is not None and lib.duration_problem(tk["duration"]):
            p.append(f"take {tid}: duration {lib.duration_problem(tk['duration'])}")
    mx = int(cfg.get("order_max_scenes") or 8)
    if len(takes) > mx:
        p.append(f"дублей {len(takes)} при потолке быстрой полосы {mx}: склей планы одного места в один дубль "
                 "(вирусный ролик часто нарезан из двух-трёх дублей)")
    return p, warn


def motion_md(motion, reference):
    L = [f"# MOTION.md — ремейк", "",
         f"Референс: {reference['source']}  ", f"sha256: `{reference['sha256']}`  ",
         f"{reference['width']}x{reference['height']}, {reference['fps']:g} к/с, {reference['duration']:.2f} с", "",
         f"Права: **{motion['rights']}**. {motion.get('rights_note') or ''}", "",
         "## На чём держится", motion["idea"], "", "## Крючок", motion["hook"], "",
         "## Оставляем (keep)"] + [f"- {x}" for x in motion["keep"]] + ["", "## Меняем (replace)"] \
        + [f"- {x}" for x in motion["replace"]] + ["", "## Тайминг", "",
                                                    "| план | с | роль | крупность | камера | что | у нас | дубль |",
                                                    "|---|---|---|---|---|---|---|---|"]
    for s, t, tin, ln in lay_takes(motion):
        L.append(f"| {s['id']} | {float(s['start']):.2f}–{float(s['end']):.2f} | {ROLE_RU.get(s['role'], s['role'])} | "
                 f"{s['framing']} | {s['camera']} | {s['action']} | {s['ours']} | {t} @{tin:.2f} |")
    snd = motion["sound"]
    L += ["", "## Звук", f"{snd['decision']}. {snd.get('note') or ''}", "", "## Дубли"]
    for tk in motion["takes"]:
        L.append(f"- **{tk['id']}** ({tk.get('duration') or 6} с): {tk.get('scene') or tk.get('frame')} — {tk['motion']}")
    L += ["", "## Приёмка", "Смотреть `final/compare.mp4`: крючок, смена планов и финальная пауза — на тех же секундах, "
          "что у оригинала. Похожесть судит человек, не число.", ""]
    return "\n".join(L)


def _load(pdir):
    rdir = _remake_dir(pdir)
    for f in ("reference.json", "motion.json"):
        if not (rdir / f).exists():
            lib.fail(f"нет {rdir / f} — сначала remake.py read")
    return rdir, lib.read_json(rdir / "reference.json"), lib.read_json(rdir / "motion.json")


def cmd_check(args):
    pdir = lib.project_dir(args.project)
    rdir, ref, motion = _load(pdir)
    p, warn = problems(motion, ref, lib.load_config())
    for w in warn:
        print(f"[~] {w}")
    if p:
        lib.fail("разбор не готов:\n  · " + "\n  · ".join(p))
    (rdir / "MOTION.md").write_text(motion_md(motion, ref), encoding="utf-8")
    lib.write_marker(pdir, "remake-ok.json", {"motion_sha1": lib.file_sha1(rdir / "motion.json"),
                                         "shots": len(motion["shots"]), "takes": len(motion["takes"])})
    lib.ok(f"разбор готов: {len(motion['shots'])} планов из {len(motion['takes'])} дублей → {rdir / 'MOTION.md'}")
    return 0


def _aspect(w, h):
    r = w / h
    return "9:16" if r < 0.8 else ("1:1" if r < 1.25 else "16:9")


def cmd_order(args):
    pdir = lib.project_dir(args.project)
    rdir, ref, motion = _load(pdir)
    mk = pdir / ".gates" / "remake-ok.json"
    if not mk.exists() or lib.read_json(mk).get("motion_sha1") != lib.file_sha1(rdir / "motion.json"):
        lib.fail("разбор менялся после check (или check не проходил): сначала remake.py check")
    cfg = lib.load_config()
    order = {"name": args.name or f"Ремейк {pdir.name}", "slug": pdir.name,
             "video": {"model": "grok-imagine/image-to-video", "duration": int(cfg.get("remake_take_seconds") or 6),
                       "aspect_ratio": _aspect(ref["width"], ref["height"]), "resolution": "720p"},
             "refs": motion.get("refs") or {},
             "scenes": []}
    for tk in motion["takes"]:
        sc = {"id": tk["id"], "motion": tk["motion"]}
        for k in ("scene", "frame", "refs", "video_refs", "duration"):
            if tk.get(k):
                sc[k] = tk[k]
        order["scenes"].append(sc)
    out = rdir / "order.json"
    lib.write_json(out, order)
    print(f"заказ: {len(order['scenes'])} дублей, формат {order['video']['aspect_ratio']} (как у референса)")
    print(f"дальше быстрая полоса: python \"{Path(__file__).resolve().parent / 'clip_order.py'}\" init --order \"{out}\"")
    lib.ok(f"заказ записан: {out}")
    return 0


# ── монтаж по таймингу оригинала ─────────────────────────────────────────────────────────────

def cmd_assemble(args):
    ffmpeg = _ffmpeg()
    pdir = lib.project_dir(args.project)
    rdir, ref, motion = _load(pdir)
    clips = pdir / "clips"
    laid = lay_takes(motion)
    missing = sorted({t for _, t, _, _ in laid if not (clips / f"{t}.mp4").exists()})
    if missing:
        lib.fail(f"нет роликов дублей: {', '.join(missing)} (clips/S01.mp4 …)")
    if (motion.get("sound") or {}).get("decision") == "own" and not args.audio:
        lib.fail("в разборе звук own: дай трек --audio <файл> [--audio-start с]")
    vp = lib.verdicts_path(pdir)
    accepted = {e.get("scene") for e in (lib.read_json(vp) if vp.exists() else []) if e.get("scene_ok")}
    draft = sorted({t for _, t, _, _ in laid} - accepted)
    if draft:
        print(f"[~] не приняты: {', '.join(draft)} — это черновой монтаж, не готовый ролик")
    first = lib.probe_clip(ffmpeg, clips / f"{laid[0][1]}.mp4")
    W, H = first["width"] - first["width"] % 2, first["height"] - first["height"] % 2
    fps = 30
    inputs, parts = [], []
    idx = {}
    for s, t, tin, ln in laid:
        if t not in idx:
            idx[t] = len(idx)
            inputs += ["-i", str(clips / f"{t}.mp4")]
        n = len(parts)
        # fps до trim: иначе обрезка по кадрам 24 к/с теряет по кадру на план (замер: 5,40 с вместо 5,50)
        parts.append(f"[{idx[t]}:v]fps={fps},trim=start={tin:.3f}:duration={ln:.3f},setpts=PTS-STARTPTS,"
                     f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[v{n}]")
    fc = ";".join(parts) + ";" + "".join(f"[v{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0[v]"
    total = float(ref["duration"])
    snd = (motion.get("sound") or {}).get("decision")
    amap = []
    if args.audio:
        inputs += ["-ss", f"{args.audio_start:.3f}", "-t", f"{total:.3f}", "-i", args.audio]
        amap = ["-map", f"{len(idx)}:a", "-c:a", "aac", "-b:a", "192k"]
    elif snd == "reference":
        inputs += ["-i", str(rdir / "reference.mp4")]
        amap = ["-map", f"{len(idx)}:a?", "-c:a", "aac", "-b:a", "192k"]
    final = pdir / "final"
    final.mkdir(exist_ok=True)
    out = final / "remake.mp4"
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", fc, "-map", "[v]",
           *amap, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-t", f"{total:.3f}", str(out)]
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        lib.fail("монтаж не собрался:\n" + (r.stderr or "")[-800:])
    # Оригинал и наше рядом, одной высоты, звук нашего ролика (если есть).
    cmp_ = final / "compare.mp4"
    has_a = lib.probe_clip(ffmpeg, out)["audio"]
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(rdir / "reference.mp4"), "-i", str(out),
                        "-filter_complex", f"[0:v]scale=-2:{H},setsar=1,fps={fps}[a];[1:v]setsar=1[b];[a][b]hstack=inputs=2[v]",
                        "-map", "[v]", *(["-map", "1:a", "-c:a", "aac"] if has_a else []),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", f"{total:.3f}", str(cmp_)],
                       capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        lib.fail("сравнение не собралось:\n" + (r.stderr or "")[-800:])
    got = lib.probe_clip(ffmpeg, out)
    print(f"монтаж: {len(laid)} планов из {len(idx)} дублей, {got['duration']:.2f} с при оригинале {total:.2f} с, "
          f"{W}x{H}, звук {'есть' if got['audio'] else 'нет'}")
    lib.ok(f"{out}\n   рядом с оригиналом: {cmp_}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Ремейк по референсу: разбор, гейт, заказ, монтаж по таймингу оригинала")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("read")
    a.add_argument("--video", required=True)
    a.add_argument("--slug", required=True)
    a.add_argument("--root")
    a.add_argument("--no-speech", action="store_true")
    a.add_argument("--force", action="store_true")
    for name in ("check", "order", "assemble"):
        b = sub.add_parser(name)
        b.add_argument("--project", required=True)
        if name == "order":
            b.add_argument("--name")
        if name == "assemble":
            b.add_argument("--audio")
            b.add_argument("--audio-start", type=float, default=0.0)
    args = ap.parse_args()
    return {"read": cmd_read, "check": cmd_check, "order": cmd_order, "assemble": cmd_assemble}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
