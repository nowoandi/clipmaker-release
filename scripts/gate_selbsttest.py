# gate_selbsttest.py — самопроверка гейтов на синтетических данных.
#
# Зачем. У хука есть hook_guard_selbsttest.py, у гейтов самопроверки не было вовсе: правка
# gate_script.py или gate_assembly.py проверялась только запуском на живом проекте, а он при
# успехе пишет маркер. Эта проверка делает всё во временной папке и ничего не трогает.
#
#   python gate_selbsttest.py
#
# Выход: 0 — все случаи верны; 1 — есть расхождения.
import json
import re
import subprocess
import sys
import os
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

lib.setup_io()
HERE = Path(__file__).resolve().parent
PY = sys.executable

# --- синтетический шот-лист: две крупности, чередуются, сходится с треком -------------------
GRID = {"beat": 0.5, "duration": 8.0, "sections": [{"name": "verse"}]}


def shotlist(form):
    shots = []
    for i in range(1, 5):
        shots.append({
            "id": f"S0{i}", "section": "verse", "beats": 4,
            "size": "WS" if i % 2 else "CU", "angle": "eye",
            "movement": "static" if i % 2 else "push_in_slow",
            "anchors": [], "anchors_free": True,
            "content": "кадр", "light": "окно слева", "note": "зачем",
        })
    return {"form": form, "lyric_relation": "illustrate", "change": "от одиночества к людям",
            "shots": shots}


def make_project(root, form, hero=None):
    mem = root / "clip-memory"
    (mem / "script").mkdir(parents=True)
    (mem / "song").mkdir(parents=True)
    (mem / "script" / "shotlist.json").write_text(
        json.dumps(shotlist(form), ensure_ascii=False), encoding="utf-8")
    (mem / "song" / "grid.json").write_text(json.dumps(GRID), encoding="utf-8")
    (root / "project.json").write_text('{"name": "selbsttest", "canon": {"refs": {}}}',
                                       encoding="utf-8")
    if hero is not None:
        (mem / "script" / "hero.json").write_text(
            json.dumps(hero, ensure_ascii=False), encoding="utf-8")


def run_script(root):
    r = subprocess.run([PY, str(HERE / "gate_script.py"), "--project", str(root)],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


FULL = {"treasure": "поёт на чужом языке", "secret": "ушла из дома", "flaw": "не умеет просить",
        "goal": "дойти до моря"}

# (описание, форма, герой, ожидаемый код, ждать ли предупреждение о герое)
SCRIPT_CASES = [
    ("concept без героя — не касается", "concept", None, 0, False),
    ("narrative без hero.json — предупреждение, не стоп", "narrative", None, 0, True),
    ("hybrid без hero.json — предупреждение, не стоп", "hybrid", None, 0, True),
    ("narrative с полным героем — тишина", "narrative", FULL, 0, False),
    ("narrative, не заполнена цель — предупреждение", "narrative",
     {**FULL, "goal": "  "}, 0, True),
    ("narrative, hero.json не объект — предупреждение", "narrative", ["не", "объект"], 0, True),
    ("performance без героя — не касается", "performance", None, 0, False),
]


def make_video(ffmpeg, path, fps, seconds=3):
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=1080x1920:rate={fps}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   check=True)


def make_audio(ffmpeg, path, seconds=3):
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", str(path)],
                   check=True)


# (описание, fps, ждать ли предупреждение)
FPS_CASES = [
    ("25 fps — норма", 25, False),
    ("30 fps — норма", 30, False),
    ("24 fps — норма", 24, False),
    ("23,976 fps считается 24", 23.976, False),
    ("29,97 fps считается 30", 29.97, False),
    ("50 fps — предупреждение (внешний разбор 08.09.2026)", 50, True),
    ("60 fps — предупреждение", 60, True),
]


# ── Место: три плана и красота (0.8.30) ───────────────────────────────────────────────────────

GOOD_SET = {"planes": {"fore": "размытые листья олеандра по краю", "mid": "стена павильона, скамья",
                       "back": "аллея с фонарями, кроны, луна"},
            "beauty_ru": "тёплый островок света в ночном парке", "palette": ["кремовый", "янтарный", "ночной синий"],
            "story_props": ["закрытый киоск мороженого"]}

PLACE_CASES = [
    # (описание, якорь, ошибок ждём, предупреждений ждём, фраза)
    ("место с тремя планами, красотой, палитрой и реквизитом — чисто",
     {"name": "park", "kind": "place", "set": GOOD_SET}, 0, 0, ""),
    ("голая стена: место без set — четыре претензии",
     {"name": "bench_wall_night", "kind": "place"}, 4, 0, "три глубину"),
    ("место с двумя планами — претензия к back",
     {"name": "p", "kind": "place", "set": {**GOOD_SET, "planes": {"fore": "x", "mid": "y"}}}, 1, 0, "back"),
    ("пять цветов в палитре — претензия", {"name": "p", "kind": "place",
                                          "set": {**GOOD_SET, "palette": list("abcde")}}, 1, 0, "1–3"),
    ("персонаж не проверяется на место", {"name": "heroine", "kind": "person"}, 0, 0, ""),
    ("якорь без kind — предупреждение, не ошибка", {"name": "old"}, 0, 1, "нет kind"),
]


def place_checks():
    res = []
    for desc, anchor, n_err, n_warn, frag in PLACE_CASES:
        errs, warns = lib.place_set_problems({"anchors": [anchor]})
        text = " ".join(errs + warns)
        ok = len(errs) == n_err and len(warns) == n_warn and (frag in text if frag else True)
        res.append((desc, ok, text))
    return res


# ── Регистр реальности (0.8.29) ────────────────────────────────────────────────────────────────

REALITY_CASES = [
    # (описание, поля клипа, поля кадра S01, код, фраза в выводе)
    ("reality не задан — реальный, предупреждение, маркер есть", {}, {}, 0, "reality не задан"),
    ("reality real — тишина", {"reality": "real"}, {}, 0, ""),
    ("reality fantasy без miracle — стоп", {"reality": "fantasy"}, {}, 2, "чудо одно и названо"),
    ("reality fantasy с miracle — проходит", {"reality": "fantasy",
                                             "miracle": "меловое сердце светится и улетает к звёздам"},
     {}, 0, ""),
    ("кадр heightened без miracle у кадра и клипа — стоп", {"reality": "real"},
     {"reality": "heightened"}, 2, "без miracle"),
    ("reality «magic» — стоп, вне словаря", {"reality": "magic"}, {}, 2, "допустимо"),
]


def reality_checks():
    res = []
    for desc, clip, shot, want, frag in REALITY_CASES:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            make_project(root, "concept")
            p = root / "clip-memory" / "script" / "shotlist.json"
            sl = json.loads(p.read_text(encoding="utf-8"))
            sl.update(clip)
            sl["shots"][0].update(shot)
            p.write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
            code, out = run_script(root)
            ok = code == want and (frag.lower() in out.lower() if frag else "reality" not in out)
            if want == 0:
                ok = ok and (root / ".gates" / "script-ok.json").exists()
            res.append((desc, ok, out))
    return res


# ── Швы, состояния, направление, удар (R44, 0.8.59, 11.12.2026) ─────────────────────────────────
# Все поля необязательные: старый шот-лист обязан пройти как прежде (замер до/после на 23 живых проектах —
# 0 расхождений). Синтетика: 4 плана по 4 доли, доля 0,5 с → S01 0–2, S02 2–4, S03 4–6, S04 6–8 с.
SEAM_BRIEF = {"anchors": [
    {"name": "vase", "what": "ваза с цветами",
     "states": [{"id": "intact", "method": "own_ref", "what_ru": "ваза целая"},
                {"id": "broken", "method": "i2i", "ref": "vase_broken", "what_ru": "осколки на полу"}]},
    {"name": "hero", "what": "герой"}]}
BEATS = [i * 0.5 for i in range(16)]
J = lambda after, **kw: {"after": after, "via": "same_take", "keep_ru": "сторона взгляда", **kw}

SEAM_CASES = [
    # (описание, поля клипа, {индекс плана: поля}, поля grid, код, фраза; «!фраза» — фразы быть не должно)
    ("старый шот-лист без новых полей — как прежде", {}, {}, {}, 0, "!шов"),
    ("шов с via и keep_ru — проходит", {"joints": [J("S02", kind="match")]}, {}, {}, 0, "!шов после"),
    ("шов без via — стоп", {"joints": [{"after": "S02", "keep_ru": "рука"}]}, {}, {}, 2, "via"),
    ("шов с kind вне словаря — стоп", {"joints": [J("S02", kind="dissolve")]}, {}, {}, 2, "kind"),
    ("шов после несуществующего плана — стоп", {"joints": [J("S09")]}, {}, {}, 2, "нет в шот-листе"),
    ("шов после последнего плана — стоп", {"joints": [J("S04")]}, {}, {}, 2, "последний план"),
    ("шов без keep_ru — стоп", {"joints": [{"after": "S01", "via": "cutaway"}]}, {}, {}, 2, "keep_ru"),
    ("шов после выключенного плана — предупреждение", {"joints": [J("S04")]},
     {3: {"enabled": False}}, {}, 0, "выключен"),
    ("состояние, которого у якоря нет — стоп", {},
     {0: {"anchors": ["vase"], "states": {"vase": "burnt"}}}, {}, 2, "нет состояния"),
    ("состояние у якоря без списка states — стоп", {},
     {0: {"anchors": ["hero"], "states": {"hero": "wet"}}}, {}, 2, "нет списка states"),
    ("смена состояния без шва — предупреждение", {},
     {0: {"anchors": ["vase"], "states": {"vase": "intact"}},
      2: {"anchors": ["vase"], "states": {"vase": "broken"}}}, {}, 0, "меняет состояние"),
    ("смена состояния через шов — тишина", {"joints": [J("S02", via="shared_ref")]},
     {0: {"anchors": ["vase"], "states": {"vase": "intact"}},
      2: {"anchors": ["vase"], "states": {"vase": "broken"}}}, {}, 0, "!меняет состояние"),
    ("переход внутри плана a>b, дальше b — тишина", {},
     {0: {"anchors": ["vase"], "states": {"vase": "intact>broken"}},
      1: {"anchors": ["vase"], "states": {"vase": "broken"}}}, {}, 0, "!меняет состояние"),
    ("dir вне словаря — стоп", {}, {0: {"dir": "left"}}, {}, 2, "dir"),
    ("разворот движения без шва — предупреждение", {},
     {0: {"dir": "l2r"}, 1: {"dir": "r2l"}}, {}, 0, "развернулось"),
    ("hit на событие без id — стоп", {}, {1: {"hit": "kick_9"}},
     {"events": [{"t": 3.0, "what": "старая форма без id"}]}, 2, "нет события"),
    ("hit секундой внутри плана — тишина", {}, {1: {"hit": 3.0}}, {"beats": BEATS}, 0, "!удар"),
    ("hit событием рядом со старыми events — проходит", {}, {2: {"hit": "drop"}},
     {"beats": BEATS, "events": [{"t": 1.0, "what": "старая"}, {"id": "drop", "t": 5.0, "kind": "drop"}]},
     0, "!удар"),
    ("удар на 0,1 с раньше начала плана — в допуске", {}, {1: {"hit": 1.9}}, {"beats": BEATS}, 0, "!удар"),
    ("удар дальше доли при точной сетке — стоп", {}, {1: {"hit": 6.5}}, {"beats": BEATS}, 2, "вне плана"),
    ("удар вне плана без массива долей — только предупреждение", {}, {1: {"hit": 6.5}}, {}, 0,
     "сетка неточная"),
]


def seam_checks():
    res = []
    for desc, clip, shots, grid_kw, want, frag in SEAM_CASES:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            make_project(root, "concept")
            mem = root / "clip-memory"
            (mem / "canon").mkdir()
            (mem / "canon" / "anchor-brief.json").write_text(json.dumps(SEAM_BRIEF, ensure_ascii=False),
                                                             encoding="utf-8")
            p = mem / "script" / "shotlist.json"
            sl = json.loads(p.read_text(encoding="utf-8"))
            sl.update(clip)
            for i, kw in shots.items():
                sl["shots"][i].update(kw)
                if kw.get("anchors"):
                    sl["shots"][i].pop("anchors_free", None)
            p.write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
            g = dict(GRID, **grid_kw)
            (mem / "song" / "grid.json").write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            code, out = run_script(root)
            low = out.lower()
            hit = (frag[1:].lower() not in low) if frag.startswith("!") else (frag.lower() in low)
            ok = code == want and hit
            if want == 0:
                ok = ok and (root / ".gates" / "script-ok.json").exists()
            res.append((desc, ok, out))
    # Окно hook: удар считается в секундах трека, интервал плана — от начала окна.
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        make_project(root, "concept")
        mem = root / "clip-memory"
        g = {"beat": 0.5, "duration": 30.0, "hook": {"start": 10.0, "end": 18.0},
             "beats": [i * 0.5 for i in range(60)], "sections": [{"name": "verse", "start": 0, "end": 30}]}
        (mem / "song" / "grid.json").write_text(json.dumps(g), encoding="utf-8")
        p = mem / "script" / "shotlist.json"
        for hit, want, desc in ((11.0, 0, "hook: удар 11 с в первом плане окна 10–12 с — проходит"),
                                (15.0, 2, "hook: удар 15 с на первом плане окна — стоп")):
            sl = json.loads(p.read_text(encoding="utf-8"))
            sl["shots"][0]["hit"] = hit
            p.write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
            code, out = run_script(root)
            res.append((desc, code == want, out))
    # Плотность: картинка состояния (states[].ref) — тот же предмет, не новая установка.
    import gate_density
    with tempfile.TemporaryDirectory() as t:
        mem = Path(t) / "clip-memory"
        (mem / "canon").mkdir(parents=True)
        (mem / "canon" / "anchor-brief.json").write_text(json.dumps(SEAM_BRIEF, ensure_ascii=False),
                                                         encoding="utf-8")
        got = gate_density._setups(mem, {"canon": {"refs": {"vase": "u1", "vase_broken": "u2", "hero": "u3"}}})
        res.append(("плотность: картинка состояния не считается новой установкой",
                    got == {"vase", "hero"}, str(sorted(got))))
    return res


# ── Библия клипа (bible.py, 0.8.59) ─────────────────────────────────────────────────────────────
# Книга-питч из файлов проекта: собирается без сети, картинки внутри, пропуски названы, а не скрыты.

def bible_checks():
    res = []
    with tempfile.TemporaryDirectory() as t:
        root = Path(t) / "proj"
        root.mkdir()
        make_project(root, "narrative")
        mem = root / "clip-memory"
        (mem / "canon").mkdir()
        (mem / "canon" / "anchor-brief.json").write_text(json.dumps(SEAM_BRIEF, ensure_ascii=False), encoding="utf-8")
        (mem / "00-brief.md").write_text("# Бриф · Тестовая песня — проба\n", encoding="utf-8")
        p = mem / "script" / "shotlist.json"
        sl = json.loads(p.read_text(encoding="utf-8"))
        sl["joints"] = [{"after": "S01", "via": "shared_ref", "keep_ru": "ваза на столе слева"}]
        for i, anc in ((0, ["vase"]), (1, ["hero"])):
            sl["shots"][i]["anchors"] = anc
            sl["shots"][i].pop("anchors_free", None)
        sl["shots"][2]["src"] = sl["shots"][3]["src"] = "T1"
        sl["shots"][0]["src"], sl["shots"][1]["src"] = "S01", "S02"
        sl["sources"] = {k: {"desc": "d"} for k in ("S01", "S02", "T1")}
        p.write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
        # 12.12.2026, «Lima»: «да» на текст, «нет» на первые картинки — лист без картинок назван
        out0 = Path(t) / "bible0.html"
        run_py("bible.py", "--project", str(root), "--out", str(out0))
        page0 = out0.read_text(encoding="utf-8") if out0.exists() else ""
        res.append(("библия: ни одной картинки — первым пунктом «да дадут на слова»",
                    "«да» дадут на слова" in page0, ""))
        png = None
        try:
            from PIL import Image
            (root / "frames").mkdir()
            (root / "anchors").mkdir()
            Image.new("RGB", (64, 36), (200, 120, 60)).save(root / "frames" / "S01.png")
            Image.new("RGB", (64, 36), (60, 120, 200)).save(root / "frames" / "S02.png")
            Image.new("RGB", (40, 40), (90, 90, 90)).save(root / "anchors" / "vase.png")
            png = True
        except Exception:
            png = False
        out = Path(t) / "bible.html"
        code, txt = run_py("bible.py", "--project", str(root), "--out", str(out))
        page = out.read_text(encoding="utf-8") if out.exists() else ""
        res.append(("библия: собирается, exit 0, файл есть", code == 0 and bool(page), txt))
        res.append(("библия: название песни из брифа, а не имя папки", "Тестовая песня" in page, txt))
        res.append(("библия: все разделы на месте",
                    all(k in page for k in ("ЛИСТ РЕШЕНИЯ", "ВИЗУАЛЬНЫЙ КАНОН", "РАСКАДРОВКА",
                                            "ШВЫ И УДАРЫ", "ПРОВЕРКА КОМПЛЕКТА")), ""))
        res.append(("библия: без сметы — так и сказано, денег до сметы не тратим", "budget.json нет" in page, ""))
        if png:
            res.append(("библия: картинки внутри (data:image), сеть не нужна",
                        "data:image/" in page and 'src="http' not in page, ""))
            res.append(("библия: пропуск назван — кадры 2 из 4, нет картинки якоря hero",
                        "2 из 4" in page and "якорь hero: картинки нет" in page, ""))
            Image.new("RGB", (64, 36), (10, 160, 10)).save(root / "frames" / "T1.png")
            code, txt = run_py("bible.py", "--project", str(root), "--out", str(out))
            page = out.read_text(encoding="utf-8")
            res.append(("библия: один кадр на два плана подписан как общий кадр источника",
                        "общий для S03, S04" in page, txt))
            res.append(("библия: якорь без записи о приёмке назван в «смотреть до да»",
                        "без записи о приёмке" in page and "vase" in page, ""))
            (mem / "refs" / "andrey").mkdir(parents=True)
            Image.new("RGB", (48, 48), (240, 200, 120)).save(mem / "refs" / "andrey" / "mood-1.png")
            code, txt = run_py("bible.py", "--project", str(root), "--out", str(out))
            page = out.read_text(encoding="utf-8")
            res.append(("библия: картинки настроения из clip-memory/refs на листе решения",
                        "Настроение — смотреть до «да»" in page and "refs/andrey/mood-1.png" in page
                        and "дадут на слова" not in page, txt))
        code2, txt2 = run_py("bible.py", "--project", str(Path(t) / "nothing"), "--out", str(Path(t) / "x.html"))
        res.append(("библия: папка без clip-memory — отказ", code2 == 2, txt2))
    return res


# ── Формат hook: ролик под окно трека (12.10.2026) ────────────────────────────────────────────
# Повод — Suno-hook <проект>: 4 плана на 22,41 с при треке 219,96 с, gate_script
# сверял сумму с треком, gate_density требовал норму полного клипа, а без шот-листа писал маркер.
# Синтетика: трек 60 с при 100 BPM (баллада), доля 0,6 с, 4 плана по 4 доли = 9,6 с.

def hook_grid(hook="window", duration=60.0):
    g = {"duration": duration, "bpm": 100.0, "beat": 0.6,
         "sections": [{"name": "verse", "start": 0.0, "end": 20.0},
                      {"name": "chorus", "start": 20.0, "end": 30.0},
                      {"name": "outro", "start": 30.0, "end": duration}]}
    if hook == "window":
        g["hook"] = {"start": 20.0, "end": 29.6}
    elif hook is not None:
        g["hook"] = hook
    return g


def hook_project(root, grid, with_shots=True, section="chorus"):
    mem = root / "clip-memory"
    (mem / "script").mkdir(parents=True)
    (mem / "song").mkdir(parents=True)
    (mem / "song" / "grid.json").write_text(json.dumps(grid), encoding="utf-8")
    if with_shots:
        sl = shotlist("concept")
        for s in sl["shots"]:
            s["section"] = section
        (mem / "script" / "shotlist.json").write_text(json.dumps(sl, ensure_ascii=False),
                                                      encoding="utf-8")
    (root / "project.json").write_text(
        '{"name": "selbsttest", "canon": {"refs": {"wall": "u", "steps": "u"}}}', encoding="utf-8")


def hook_checks():
    res = []

    def rec(desc, ok, detail=""):
        res.append((desc, ok, detail))

    def script(grid, **kw):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            hook_project(root, grid, **kw)
            code, out = run_script(root)
            mk = root / ".gates" / "script-ok.json"
            return code, out, (json.loads(mk.read_text(encoding="utf-8")) if mk.exists() else None)

    def density(grid, **kw):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            hook_project(root, grid, **kw)
            code, out = run_py("gate_density.py", "--project", str(root))
            mk = root / ".gates" / "density-ok.json"
            return code, out, (json.loads(mk.read_text(encoding="utf-8")) if mk.exists() else None)

    code, out, mk = script(hook_grid())
    rec("gate_script: hook 9,6 с в треке 60 с — сумма сверяется с окном, маркер с format=hook",
        code == 0 and mk and mk.get("format") == "hook" and mk.get("window") == [20.0, 29.6], out.strip()[:200])
    code, out, mk = script(hook_grid(hook=None))
    rec("gate_script: тот же шот-лист без окна — полный клип, расхождение с треком, маркера нет",
        code == 2 and "длине трека" in out and mk is None, out.strip()[:200])
    code, out, _ = script({**hook_grid(), "hook": {"start": 20.0, "end": 40.0}})
    rec("gate_script: окно 20 с при 9,6 с долей — отказ с упоминанием окна",
        code == 2 and "окне hook" in out, out.strip()[:200])
    code, out, _ = script(hook_grid(hook={"start": 20.0}))
    rec("gate_script: в окне только start — отказ, а не тихий откат к полному клипу",
        code == 2 and "start и end" in out, out.strip()[:200])
    code, out, _ = script(hook_grid(hook={"start": 55.0, "end": 64.6}))
    rec("gate_script: конец окна за концом трека — отказ", code == 2 and "за концом трека" in out,
        out.strip()[:200])
    code, out, _ = script(hook_grid(), section="verse")
    rec("gate_script: кадр из раздела вне окна — отказ", code == 2 and "не пересекается" in out,
        out.strip()[:200])
    code, out, _ = script(hook_grid(hook={"recommended_start": 20.0, "recommended_end": 29.6}))
    rec("gate_script: подсказки музыковеда без start/end — полный клип и предупреждение",
        code == 2 and "[~]" in out and "hook.start" in out, out.strip()[:200])

    code, out, mk = density(hook_grid())
    rec("gate_density: hook 4 плана — норма считается на окно, проходит без --sparse-ok",
        code == 0 and mk and mk.get("format") == "hook" and not mk.get("sparse_ok")
        and mk.get("shots") == 4, out.strip()[:200])
    code, out, mk = density(hook_grid(hook=None))
    rec("gate_density: те же 4 плана как полный клип на 60 с — отказ по норме, маркера нет",
        code == 2 and "норма" in out and mk is None, out.strip()[:200])
    code, out, mk = density(hook_grid(), with_shots=False)
    rec("gate_density: без шот-листа — код 0, но маркер НЕ пишется (был ложный успех)",
        code == 0 and mk is None and "НЕ записан" in out, out.strip()[:200])
    code, out, mk = density(hook_grid(hook=None, duration=220.0), with_shots=False)
    rec("gate_density: без шот-листа 2 установки на трек 220 с — отказ (нужно 3)",
        code == 2 and mk is None and "установок нужно 3" in out, out.strip()[:200])
    return res


# ── Рекламная ветка (10.10.2026) ──────────────────────────────────────────────────────────────

def run_py(script, *args):
    r = subprocess.run([PY, str(HERE / script), *args], capture_output=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def new_ad(root, patch=None, kind="ad"):
    """Завести проект скаффолдом и (для рекламы) поправить паспорт. Вернуть папку проекта."""
    run_py("clip_scaffold.py", "--name", "Сумка", "--slug", "bag", "--kind", kind, "--root", str(root))
    pdir = root / "bag"
    if patch is not None:
        pp = pdir / "clip-memory" / "product" / "product.json"
        d = json.loads(pp.read_text(encoding="utf-8"))
        d.update(patch)
        pp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return pdir


PASSPORT_OK = {"format": "ad", "platforms": ["wb"], "duration_sec": 8,
               "photos": ["clip-memory/product/photos/a.jpg", "clip-memory/product/photos/b.jpg",
                          "clip-memory/product/photos/c.jpg"],
               "must_match": ["цвет", "пряжка", "ручка"], "must_not_claim": ["натуральная кожа"],
               "offer": {"slogan": "слоган", "hook": "крючок", "benefit": "", "cta": ""}}


def put_photos(pdir):
    for n in ("a.jpg", "b.jpg", "c.jpg"):
        (pdir / "clip-memory" / "product" / "photos" / n).write_bytes(b"\xff\xd8\xff\xd9")


def ad_shot(i, act, sec, size, mv, vis=True, anchors=("product",)):
    return {"id": f"S0{i}", "act": act, "sec": sec, "size": size, "angle": "eye", "movement": mv,
            "anchors": list(anchors), "product_visible": vis, "src": f"N0{i}",
            "content": "сумка", "light": "окно слева", "note": "зачем"}


def write_ad_shotlist(pdir, shots, **kw):
    sl = {"form": "ad", "format": "ad", "duration_sec": 8, "change": "от пустоты к вещи",
          "shots": shots, "sources": {f"N0{i}": {"desc": f"источник {i}"} for i in range(1, 8)}}
    sl.update(kw)
    mem = pdir / "clip-memory"
    (mem / "script").mkdir(parents=True, exist_ok=True)
    (mem / "script" / "shotlist.json").write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
    (mem / "canon").mkdir(parents=True, exist_ok=True)
    (mem / "canon" / "anchor-brief.json").write_text(
        json.dumps({"anchors": [{"name": "product", "kind": "anchor"}]}), encoding="utf-8")


GOOD4 = lambda: [ad_shot(1, "intro", 2, "WS", "static", vis=False), ad_shot(2, "turn", 2, "MS", "push_in_slow"),
                 ad_shot(3, "main", 2.5, "CU", "tracking"), ad_shot(4, "outro", 1.5, "MCU", "static")]


def plate_checks():
    """Плашки кодом (ad_plate.py, 22.12.2026): слова и числа только из паспорта. Без Chrome — сборка плашек."""
    import ad_plate
    res = []

    def rec(desc, ok, detail=""):
        res.append((desc, bool(ok), detail))

    passport = {"name": "Кружка", "offer": {"benefit": "Не протекает; 12 часов", "cta": "Закажите сегодня"},
                "price": {"was": 49.9, "now": 39.9, "currency": "EUR", "code": "WINTER10", "deadline": "2099-01-31", "source": "тест"},
                "rating": {"value": 4.8, "count": 1234, "platform": "Ozon", "source": "https://x", "date": "2026-12-20"}}
    probs = []
    pl = ad_plate.build_plates({"plates": [{"kind": "price", "start": 4, "end": 7.4},
                                           {"kind": "rating", "start": 4, "end": 7.4},
                                           {"kind": "benefits", "start": 1, "end": 3}]}, passport, "ru", probs)
    price = next((p for p in pl if p["kind"] == "price"), {})
    rec("плашка цены: числа из паспорта, процент вниз (49,90 → 39,90 = −20 %), код и срок в строке",
        not probs and price.get("now") == 39.9 and price.get("percent") == 20 and "WINTER10" in price.get("code_line", "")
        and "31.01.2099" in price.get("code_line", ""), str(probs) + str(price))
    rating = next((p for p in pl if p["kind"] == "rating"), {})
    rec("плашка оценки: 4,8 с одной цифрой после запятой, «1234 отзыва»",
        rating.get("value_digits") == 1 and rating.get("count_forms") == "отзыва", str(rating))
    probs = []
    ad_plate.build_plates({"plates": [{"kind": "cta", "start": 8, "end": 9, "text": "Свой текст"}]}, passport, "ru", probs)
    rec("плашка со своим текстом — отказ: текст только из паспорта", any("не принимаются" in p for p in probs), str(probs))
    probs = []
    ad_plate.build_plates({"plates": [{"kind": "price", "start": 4, "end": 5}]}, passport, "ru", probs)
    rec("плашка короче 1,5 с — отказ", any("1.5" in p for p in probs), str(probs))
    probs = []
    old = dict(passport, price=dict(passport["price"], deadline="2020-01-01"))
    ad_plate.build_plates({"plates": [{"kind": "price", "start": 4, "end": 7}]}, old, "ru", probs)
    rec("плашка цены с прошедшим сроком акции — отказ, как у gate_product", any("прошёл" in p for p in probs), str(probs))
    probs = []
    many = dict(passport, offer=dict(passport["offer"], benefit="a; b; c; d; e"))
    ad_plate.build_plates({"plates": [{"kind": "benefits", "start": 1, "end": 3}]}, many, "ru", probs)
    rec("пять выгод — отказ: больше четырёх не прочтут", any("больше 4" in p for p in probs), str(probs))
    rec("падежи числа отзывов: 1 отзыв, 3 отзыва, 11 отзывов, 21 отзыв",
        [ad_plate.plural(n, ad_plate.LABELS["ru"]["reviews"], "ru") for n in (1, 3, 11, 21)]
        == ["отзыв", "отзыва", "отзывов", "отзыв"])
    return res


def ad_checks(ffmpeg):
    """Вернуть список (описание, ok, подробности) по рекламной ветке."""
    res = []

    def rec(desc, ok, detail=""):
        res.append((desc, bool(ok), detail))

    # ── скаффолд ──
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t))
        rec("скаффолд --kind ad: паспорт товара создан", (pdir / "clip-memory/product/product.json").exists())
        rec("скаффолд --kind ad: папки трека нет (у рекламы его нет)", not (pdir / "clip-memory/song").exists())
        rec("скаффолд --kind ad: меню START.bat ведёт в ad-new",
            "ad-new" in (pdir / "START.bat").read_text(encoding="utf-8", errors="replace"))
        rec("скаффолд --kind ad: CLAUDE.md проекта — про рекламу",
            "рекламного ролика" in (pdir / "CLAUDE.md").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as t:
        code, _ = run_py("clip_scaffold.py", "--name", "Сумка", "--kind", "ad", "--root", t, "--track", "x.mp3")
        rec("скаффолд --kind ad с --track — отказ (у рекламы нет трека)", code != 0, f"код {code}")
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), kind="clip")
        rec("скаффолд клипа не затронут: папка трека на месте", (pdir / "clip-memory/song").exists())
        rec("скаффолд клипа не затронут: START.bat ведёт в clip-new",
            "clip-new" in (pdir / "START.bat").read_text(encoding="utf-8", errors="replace"))
        rec("скаффолд клипа не затронут: паспорта товара нет",
            not (pdir / "clip-memory/product").exists())

    # ── gate_product ──
    def gp(patch, photos=True):
        with tempfile.TemporaryDirectory() as t:
            pdir = new_ad(Path(t), patch)
            if photos:
                put_photos(pdir)
            return run_py("gate_product.py", "--project", str(pdir))

    code, out = gp(None)
    rec("гейт товара: свежий пустой паспорт — отказ", code == 2, f"код {code}")
    code, out = gp(PASSPORT_OK)
    rec("гейт товара: полный паспорт — принят", code == 0, out.strip()[:200])
    code, out = gp(PASSPORT_OK, photos=False)
    rec("гейт товара: фото в паспорте есть, файлов нет — отказ", code == 2 and "файла нет" in out)
    code, _ = gp({**PASSPORT_OK, "offer": {"slogan": "", "hook": "", "benefit": "", "cta": ""}})
    rec("гейт товара: для ad без слогана и крючка — отказ", code == 2)
    code, _ = gp({**PASSPORT_OK, "format": "card", "offer": {"slogan": "", "hook": "", "benefit": "", "cta": ""}})
    rec("гейт товара: для card слоган не нужен — принят", code == 0)
    code, _ = gp({**PASSPORT_OK, "format": "video"})
    rec("гейт товара: формат вне card/ad — отказ", code == 2)
    code, _ = gp({**PASSPORT_OK, "platforms": ["myspace"]})
    rec("гейт товара: площадка вне списка — отказ", code == 2)
    code, _ = gp({**PASSPORT_OK, "must_match": []})
    rec("гейт товара: пустой must_match — отказ (приёмке нечего сверять)", code == 2)
    code, out = gp({**PASSPORT_OK, "photos": PASSPORT_OK["photos"][:1]})
    rec("гейт товара: одно фото — принят, но с предупреждением", code == 0 and "[~]" in out)

    # ── цена и оценка: необязательные блоки паспорта (28.11.2026) ──
    import datetime as _dt
    today = _dt.date.today().isoformat()
    price = {"was": 49.90, "currency": "EUR", "deadline": "2099-12-31", "source": "прайс"}
    rating = {"value": 4.8, "count": 1250, "platform": "wb", "source": "https://example.com/item", "date": today}
    code, out = gp({**PASSPORT_OK, "price": {**price, "percent": 40}})
    rec("гейт товара: цена процентом — новая цена и экономия посчитаны из обычной (49.90 → 29.94, 19.96)",
        code == 0 and "стало 29.94 EUR" in out and "экономия 19.96" in out and "сверь с ценой" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "price": {**price, "was": 50, "now": 30.10}})
    rec("гейт товара: цена новой ценой — процент округлён вниз (39,8 → 39)",
        code == 0 and "скидка 39 %" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "price": {**price, "now": 29.90, "percent": 40}})
    rec("гейт товара: скидка задана двумя способами — отказ", code == 2 and "ровно один" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "price": {**price, "now": 59}})
    rec("гейт товара: новая цена не меньше обычной — отказ", code == 2 and "меньше обычной" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "price": {**price, "amount": 10, "deadline": "2020-01-01"}})
    rec("гейт товара: срок акции прошёл — отказ", code == 2 and "уже прошёл" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "price": {**price, "amount": 10, "currency": "евро"}})
    rec("гейт товара: валюта не кодом — отказ", code == 2 and "price.currency" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "rating": rating})
    rec("гейт товара: оценка со ссылкой и датой — принята и названа",
        code == 0 and "Оценка: 4.8 из 5, отзывов 1250" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "rating": {**rating, "source": ""}})
    rec("гейт товара: оценка без ссылки — отказ (обещание, а не факт)",
        code == 2 and "rating.source" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "rating": {**rating, "value": 5.3}})
    rec("гейт товара: оценка больше 5 — отказ", code == 2 and "rating.value" in out, out.strip()[:300])
    code, out = gp({**PASSPORT_OK, "rating": {**rating, "date": "2020-01-01"}})
    rec("гейт товара: старая оценка — принята с предупреждением «сними заново»",
        code == 0 and "сними заново" in out, out.strip()[:300])
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t))
        d = json.loads((pdir / "clip-memory/product/product.json").read_text(encoding="utf-8"))
        rec("паспорт из шаблона: блоки price и rating лежат пустым каркасом",
            d.get("price", {}).get("was", 0) is None and d.get("rating", {}).get("value", 0) is None)

    # ── формат кадра: 3:4 (Админ 10.10.2026) ──
    def project_json(pdir):
        return json.loads(next(pdir.glob("project.*.json")).read_text(encoding="utf-8"))

    def passport_of(pdir):
        return json.loads((pdir / "clip-memory/product/product.json").read_text(encoding="utf-8"))

    import clip_studio
    import gate_conformance

    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t))
        pj = project_json(pdir)
        rec("формат кадра: в паспорте рекламы умолчание 3:4", passport_of(pdir).get("aspect") == "3:4")
        rec("формат кадра: project.json рекламы приведён к 3:4 (кадры, видео, сборка 1080x1440)",
            pj["image"]["aspect_ratio"] == "3:4" and pj["video"]["aspect_ratio"] == "3:4"
            and (pj["render"]["width"], pj["render"]["height"]) == (1080, 1440), str(pj.get("render")))
        rec("формат кадра: CLAUDE.md проекта называет формат",
            "формат кадра: **3:4**" in (pdir / "CLAUDE.md").read_text(encoding="utf-8"))
        rec("формат кадра: лист сверки со сценой рисует плитки 3:4, а не 9:16",
            abs(gate_conformance.frame_ratio(pdir) - 4 / 3) < 1e-6, str(gate_conformance.frame_ratio(pdir)))
        rec("формат кадра: карточки студийной панели — 3:4", clip_studio.frame_ar(pj) == "1080/1440")
    with tempfile.TemporaryDirectory() as t:
        code, _ = run_py("clip_scaffold.py", "--name", "Сумка", "--slug", "bag", "--kind", "ad",
                         "--aspect", "1:1", "--root", t)
        pj = project_json(Path(t) / "bag")
        rec("формат кадра: --aspect 1:1 — квадрат и в паспорте, и в project.json",
            code == 0 and passport_of(Path(t) / "bag").get("aspect") == "1:1"
            and pj["video"]["aspect_ratio"] == "1:1"
            and (pj["render"]["width"], pj["render"]["height"]) == (1080, 1080), f"код {code}")
    with tempfile.TemporaryDirectory() as t:
        code, _ = run_py("clip_scaffold.py", "--name", "Клип", "--kind", "clip", "--aspect", "3:4", "--root", t)
        rec("формат кадра: --aspect клипу — отказ (клип всегда 9:16)", code != 0, f"код {code}")
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), kind="clip")
        pj = project_json(pdir)
        rec("формат кадра: клип остался 9:16 (кадры, видео, 1080x1920)",
            pj["image"]["aspect_ratio"] == "9:16" and pj["video"]["aspect_ratio"] == "9:16"
            and (pj["render"]["width"], pj["render"]["height"]) == (1080, 1920), str(pj.get("render")))
        rec("формат кадра: лист сверки клипа остался 9:16",
            abs(gate_conformance.frame_ratio(pdir) - 16 / 9) < 1e-6)
    code, out = gp({**PASSPORT_OK, "aspect": "5:7"})
    rec("гейт товара: формат кадра вне набора 3:4 / 1:1 / 9:16 — отказ", code == 2 and "aspect" in out,
        out.strip()[:200])
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), PASSPORT_OK)
        put_photos(pdir)
        pp = pdir / "clip-memory/product/product.json"
        d = json.loads(pp.read_text(encoding="utf-8"))
        d.pop("aspect", None)
        pp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        code, out = run_py("gate_product.py", "--project", str(pdir))
        rec("гейт товара: aspect не записан — принят с предупреждением, берётся 3:4",
            code == 0 and "aspect не записан" in out, out.strip()[:200])
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), {**PASSPORT_OK, "aspect": "9:16"})   # project.json остался 3:4
        put_photos(pdir)
        code, out = run_py("gate_product.py", "--project", str(pdir))
        rec("гейт товара: паспорт 9:16, а project.json 3:4 — отказ с подсказкой --apply-aspect",
            code == 2 and "--apply-aspect" in out, out.strip()[:240])
        code, out = run_py("gate_product.py", "--project", str(pdir), "--apply-aspect")
        pj = project_json(pdir)
        rec("гейт товара: --apply-aspect приводит project.json к паспорту и пропускает",
            code == 0 and pj["video"]["aspect_ratio"] == "9:16" and pj["image"]["aspect_ratio"] == "9:16"
            and pj["render"]["height"] == 1920, out.strip()[:240])
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), {**PASSPORT_OK, "aspect": "1:1"})   # project.json остался 3:4
        put_photos(pdir)
        write_ad_shotlist(pdir, GOOD4())
        code, out = run_py("gate_ad_script.py", "--project", str(pdir))
        rec("рекламный шот-лист: формат паспорта разошёлся с project.json — отказ (кадры ушли бы не в том формате)",
            code == 2 and "формат кадра расходится" in out, out.strip()[:240])

    # ── gate_ad_script ──
    def gs(shots, **kw):
        with tempfile.TemporaryDirectory() as t:
            pdir = new_ad(Path(t), PASSPORT_OK)
            put_photos(pdir)
            write_ad_shotlist(pdir, shots, **kw)
            code, out = run_py("gate_ad_script.py", "--project", str(pdir))
            markers = sorted(p.name for p in (pdir / ".gates").glob("*.json")) if (pdir / ".gates").exists() else []
            return code, out, markers

    code, out, mk = gs(GOOD4())
    rec("рекламный шот-лист: корректный — принят", code == 0, out.strip()[:200])
    rec("рекламный шот-лист: пишет script-ok и density-ok для хука",
        "script-ok.json" in mk and "density-ok.json" in mk, str(mk))
    bad = GOOD4(); bad[-1]["product_visible"] = False
    code, out, _ = gs(bad)
    rec("рекламный шот-лист: в финале нет товара — отказ", code == 2 and "нет товара" in out)
    bad = GOOD4(); bad[1]["anchors"] = []; bad[1]["anchors_free"] = True
    code, out, _ = gs(bad)
    rec("рекламный шот-лист: товар в кадре без якоря товара — отказ", code == 2 and "product" in out)
    bad = GOOD4(); bad[0]["sec"] = 5
    code, out, _ = gs(bad)
    rec("рекламный шот-лист: сумма секунд не сходится — отказ", code == 2 and "сумма sec" in out)
    bad = GOOD4(); bad[1]["size"], bad[1]["movement"] = bad[0]["size"], bad[0]["movement"]
    code, out, _ = gs(bad)
    rec("рекламный шот-лист: соседи с одной крупностью и движением — отказ", code == 2)
    aba = [ad_shot(1, "intro", 2, "WS", "static", vis=False), ad_shot(2, "turn", 2, "CU", "push_in_slow"),
           ad_shot(3, "main", 2.5, "WS", "tracking"), ad_shot(4, "outro", 1.5, "MCU", "static")]
    code, out, _ = gs(aba)
    rec("рекламный шот-лист: «через один» — предупреждение, не отказ",
        code == 0 and "через один" in out, out.strip()[:160])
    code, out, _ = gs(GOOD4())
    rec("рекламный шот-лист: без красных пар крупностей предупреждения «звезды» нет",
        code == 0 and "схеме «звезда»" not in out, out.strip()[:160])
    red = [ad_shot(1, "intro", 2, "EWS", "static", vis=False), ad_shot(2, "turn", 2, "CU", "push_in_slow"),
           ad_shot(3, "main", 2.5, "MS", "tracking"), ad_shot(4, "outro", 1.5, "MCU", "static")]
    code, out, _ = gs(red)
    rec("рекламный шот-лист: Дальний рядом с Крупным — предупреждение схемы «звезда», не отказ",
        code == 0 and "схеме «звезда»" in out and "EWS и CU" in out, out.strip()[:200])
    noturn = GOOD4(); noturn[1]["act"] = "main"
    code, out, _ = gs(noturn)
    rec("рекламный шот-лист: нет поворота — предупреждение", code == 0 and "act=turn" in out)
    longout = GOOD4()   # сумма держится на 8 с: 0,5 + 0,5 + 0,5 + 6,5
    for shot, sec in zip(longout, (0.5, 0.5, 0.5, 6.5)):
        shot["sec"] = sec
    code, out, _ = gs(longout)
    rec("рекламный шот-лист: развязка длиннее 5 с — предупреждение", code == 0 and "развязка" in out)
    code, out, _ = gs(GOOD4(), form="narrative")
    rec("рекламный шот-лист: form не ad — отказ", code == 2)
    code, out, _ = gs(GOOD4()[:2])
    rec("рекламный шот-лист: два плана для ad — отказ (нужно 3–7)", code == 2)

    # ── статус ──
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), PASSPORT_OK)
        code, out = run_py("clip_status.py", "--project", str(pdir))
        rec("статус рекламного проекта: узнаёт рекламу, подсказывает паспорт товара",
            code == 0 and "реклама" in out and "паспорт товара" in out, out.strip()[-160:])

    # ── сборка (нужен ffmpeg) ──
    if not ffmpeg or not Path(ffmpeg).exists():
        res.append(("рекламная сборка пропущена: нет ffmpeg", True, ""))
        return res
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), PASSPORT_OK)
        put_photos(pdir)
        write_ad_shotlist(pdir, GOOD4())
        for i in range(1, 5):
            # Клип 24 к/с, а ролик собирается в 30: именно на разнице частот первая версия теряла кадры.
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            f"testsrc2=size=1080x1920:rate=24:duration=4", "-c:v", "libx264", "-pix_fmt",
                            "yuv420p", str(pdir / "clips" / f"N0{i}.mp4")], check=True)
        code, out = run_py("ad_assemble.py", "--project", str(pdir))
        rec("рекламная сборка: 4 плана из клипов 24 к/с → ролик 30 к/с", code == 0, out.strip()[:200])
        rec("рекламная сборка: ровно 240 кадров (потери кадра на стыках нет)", "кадров : 240 (ждали 240)" in out, out)
        rec("рекламная сборка: на нормальном 30 к/с ложного предупреждения о частоте нет (метаданные врут)",
            "[~] частота кадров" not in out, out)
        rec("рекламная сборка: размер по формату проекта — 1080x1440, а не клиповые 1080x1920",
            "· 1080x1440 ·" in out, out)
        rec("рекламная сборка: клипы 9:16 в кадре 3:4 — предупреждение, что теряется четверть высоты",
            "[~]" in out and "теряется 25% высоты" in out, out)
        short = pdir / "clips" / "N03.mp4"
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=1080x1920:rate=24:duration=1", "-c:v", "libx264", "-pix_fmt",
                        "yuv420p", str(short)], check=True)
        code, out = run_py("ad_assemble.py", "--project", str(pdir), "--out", "short")
        rec("рекламная сборка: клип короче плана — отказ, не растяжка (R21)",
            code == 2 and "не хватает материала" in out, out.strip()[:200])
    with tempfile.TemporaryDirectory() as t:
        pdir = new_ad(Path(t), PASSPORT_OK)
        put_photos(pdir)
        write_ad_shotlist(pdir, GOOD4())
        for i in range(1, 5):
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            f"testsrc2=size=1080x1440:rate=24:duration=4", "-c:v", "libx264", "-pix_fmt",
                            "yuv420p", str(pdir / "clips" / f"N0{i}.mp4")], check=True)
        code, out = run_py("ad_assemble.py", "--project", str(pdir))
        rec("рекламная сборка: клипы уже 3:4 — ролик 1080x1440 и ни слова об обрезке",
            code == 0 and "1080x1440" in out and "теряется" not in out, out.strip()[:240])
        code, out = run_py("ad_assemble.py", "--project", str(pdir), "--size", "1080x1920", "--out", "tall")
        rec("рекламная сборка: --size перекрывает формат проекта (1080x1920), обрезка 3:4 в 9:16 названа",
            code == 0 and "· 1080x1920 ·" in out and "теряется" in out, out.strip()[:240])
    return res


# --- предполёт: мост против Kie (12.10.2026, <проект>) -------------------------
# Видео шло через Kie, а предполёт считал квоту моста и стоял на «НЕ ВЛЕЗАЕМ»; деньги Kie не
# держал никакой код. Здесь — во временной папке: свой конфиг, своя книга расходов, а баланс
# Kie подменяется, потому что настоящий запрос ушёл бы в сеть с настоящим ключом.
# Цифры — из сметы того прогона: 4,5 кр./с, потолок 198, ролик 6 с = 27 кр.
def preflight_checks():
    import contextlib
    import datetime
    import io
    import os
    import time
    import clip_ledger
    import gate_preflight
    import kie_tasks

    results = []

    def rec(desc, ok, detail=""):
        results.append((desc, ok, detail))

    def run(pdir, argv, balance, task_state=None, entry=None):
        # Состояние задачи Kie тоже подменяется: настоящий запрос ушёл бы в сеть с настоящим ключом.
        orig_bal, orig_argv, orig_state = clip_ledger.kie_balance, sys.argv, kie_tasks.state
        clip_ledger.kie_balance = (lambda cfg: (balance, None)) if balance is not None \
            else (lambda cfg: (None, "selbsttest: без сети"))
        kie_tasks.state = (lambda cfg, tid: (task_state, {"resultJson": '{"resultUrls": ["http://x/v.mp4"]}'}, None)) \
            if task_state else (lambda cfg, tid: (None, {}, "selbsttest: без сети"))
        sys.argv = [(entry or gate_preflight).__name__ + ".py", "--project", str(pdir), *argv]
        buf, code = io.StringIO(), 0
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                (entry or gate_preflight).main()
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
        finally:
            clip_ledger.kie_balance, sys.argv, kie_tasks.state = orig_bal, orig_argv, orig_state
        return code, buf.getvalue()

    env_old = {k: os.environ.get(k) for k in ("CLIPMAKER_CONFIG", "LOCALAPPDATA", "CLIPMAKER_STUDIO")}
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        bridge = root / "bruecke"
        bridge.mkdir()
        cfg = lib.load_config()
        cfg.update({"grok_bridge": str(bridge), "batch_max": 5, "default_retries": 1})
        (root / "paths.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        os.environ["CLIPMAKER_CONFIG"] = str(root / "paths.json")
        os.environ["LOCALAPPDATA"] = str(root / "appdata")
        os.environ["CLIPMAKER_STUDIO"] = str(root / "appdata" / "ClipMaker")
        ledger = clip_ledger.ledger_path()
        try:
            n = [0]

            def task_log(pdir, tasks, files=()):
                # tasks — [(сцена, сколько часов назад создана)]; files — ролики под clips/, моложе задач.
                (pdir / "clips").mkdir(parents=True, exist_ok=True)
                now = datetime.datetime.now(datetime.timezone.utc)
                (pdir / "clips" / "tasks.jsonl").write_text("".join(
                    json.dumps({"at": (now - datetime.timedelta(hours=h)).isoformat().replace("+00:00", "Z"),
                                "scene": sid, "taskId": f"task-{sid}"}) + "\n" for sid, h in tasks), encoding="utf-8")
                for rel in files:
                    (pdir / "clips" / rel).parent.mkdir(parents=True, exist_ok=True)
                    (pdir / "clips" / rel).write_bytes(b"mp4")

            def case(desc, argv, want, frag="", balance=8146.1, video=None, budget="ok",
                     spent=0.0, marker=None, stage="shoot", review="ok", tasks=None, task_state=None, clip_files=()):
                n[0] += 1
                pdir = root / f"p{n[0]}"
                v = {"provider": "bridge", "model": "grok-imagine/image-to-video", "duration": 6}
                v.update(video or {})
                v = {k: x for k, x in v.items() if x is not None}
                scenes = [{"id": f"S0{i}", "block": 1 if i <= 4 else 2} for i in range(1, 7)]
                lib.write_json(pdir / "project.json", {"project": pdir.name, "video": v, "scenes": scenes})
                # Глаз оператора (0.8.28): кадры и их разбор. review — ok | None | stale | reject | nokinds.
                frames = {}
                for sc in scenes:
                    fp = pdir / "frames" / f"{sc['id']}.png"
                    fp.parent.mkdir(parents=True, exist_ok=True)
                    fp.write_bytes(b"frame " + sc["id"].encode())
                    kinds = ["light", "camera"] if review == "nokinds" else list(lib.FRAME_REVIEW_KINDS)
                    frames[sc["id"]] = {
                        "sha1": "0" * 40 if review == "stale" else lib.file_sha1(fp),
                        "verdict": "reject" if review == "reject" else "accept",
                        "note": "рука и линия в разных местах" if review == "reject" else "",
                        "checks": [{"id": k, "kind": k, "ok": True} for k in kinds]}
                if review:
                    lib.write_json(pdir / "clip-memory" / "reports" / "frames-review.json",
                                   {"reviewer": "clip-guardian", "frames": frames})
                if budget:
                    b = {"verdict": "OK", "generation_allowed": True,
                         "prices": {"kie_grok_imagine_i2v_720p_credits_per_sec": 4.5},
                         "kie_balance": {"credits": 8146.1},
                         "motion": {"model": "grok-imagine/image-to-video", "ceiling_credits": 198.0}}
                    if isinstance(budget, dict):
                        b.update(budget)
                    lib.write_json(pdir / "clip-memory" / "reports" / "budget.json", b)
                # Чужой проект в книге — всегда: его траты в потолок этого не идут.
                rows = [{"kind": "spend", "project": "anderer-clip", "stage": "shoot", "kie_spent": 150.0}]
                if spent:
                    rows.append({"kind": "spend", "project": pdir.name, "stage": stage, "kie_spent": spent})
                ledger.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
                if tasks:
                    task_log(pdir, tasks, clip_files)
                code, out = run(pdir, argv, balance, task_state)
                mk = lib.read_marker(pdir, "preflight-ok.json", 0)
                ok = code == want and frag in out and (want != 0 or bool(mk))
                if ok and marker:
                    ok = all(mk.get(k) == x for k, x in marker.items())
                rec(f"{desc}: код {code} (ждали {want})", ok, out)

            api = ["--provider", "api"]
            one = api + ["--only", "S01"]
            case("глаз оператора: кадры не разобраны — стоп", one, 2, "ГЛАЗ ОПЕРАТОРА", review=None)
            case("глаз оператора: разбор от прежнего файла кадра — стоп", one, 2, "перегенерирован",
                 review="stale")
            case("глаз оператора: кадр отклонён — стоп с причиной", one, 2, "рука и линия", review="reject")
            case("глаз оператора: нет проверок цвета и физики — стоп", one, 2, "color, physics",
                 review="nokinds")
            case("глаз оператора: --no-frames-review с причиной — проходит, причина в маркере",
                 one + ["--no-frames-review", "проба модели"], 0, "ПРЕДУПРЕЖДЕНИЕ", review=None,
                 marker={"frames_review": {"skipped": "проба модели"}})
            case("глаз оператора: принятый разбор — маркер frames_review accepted", one, 0,
                 marker={"frames_review": "accepted"})
            case("журнал решений: явный --provider api с причиной — гейт проходит, запись video-provider:<проект>",
                 one + ["--provider-reason", "проба Kie на S01"], 0)
            dec = lib.last_decision(root / f"p{n[0]}", "video-provider", f"p{n[0]}")
            rec("журнал решений: в decisions.jsonl choice api, причина, отвергнут bridge",
                bool(dec) and dec["choice"] == "api" and dec["reason"] == "проба Kie на S01"
                and dec["rejected"] == ["bridge"], str(dec))
            case("Kie, прогон 1 сметы: S01–S03 по 6 с = 81 кр. — маркер provider api",
                 api + ["--only", "S01,S02,S03"], 0,
                 marker={"provider": "api", "batch_credits": 81.0, "scenes": ["S01", "S02", "S03"],
                         "only": True, "duration": 6})
            case("форма 12.10: квота моста пуста, Kie это не касается — проходит",
                 api + ["--only", "S04"], 0, video={"duration": 10}, marker={"batch_credits": 45.0})
            case("Kie, блок 1 без --only: 4 × 27 = 108 кр.", api + ["--block", "1"], 0,
                 marker={"only": False, "scenes": ["S01", "S02", "S03", "S04"], "block": 1})
            case("provider api из project.json без флага — ветка Kie", ["--only", "S01"], 0,
                 video={"provider": "api"}, marker={"provider": "api"})
            case("СТОП-2 сметы: блок 1 по 10 с = 180 кр. после 81 по книге — потолок",
                 api + ["--block", "1"], 2, "ПОТОЛОК", video={"duration": 10}, spent=81.0)
            case("потолок не снимает --force-estimate", api + ["--block", "1", "--force-estimate"], 2,
                 "ПОТОЛОК", video={"duration": 10}, spent=81.0)
            case("баланс Kie меньше партии — стоп", api + ["--only", "S01,S02,S03"], 2, "на балансе",
                 balance=50.0, budget={"kie_balance": {"credits": 60.0}})
            # Живой случай 12.10.2026 23:38: прогон 1 (81 кр.) прошёл, в книгу не попал.
            case("прогон не в книге: баланс со сметы упал на 81 — блок 1 по 10 с упирается в потолок",
                 api + ["--block", "1"], 2, "ПОТОЛОК", video={"duration": 10}, balance=8065.1)
            case("прогон не в книге: S04 по 10 с = 45 из оставшихся 117 — летим, счёт от баланса",
                 api + ["--only", "S04"], 0, "Считаю от баланса", video={"duration": 10}, balance=8065.1,
                 marker={"spent_before": 81.0})
            case("retake в книге — переген кадров, не видео (12.10.2026)", api + ["--only", "S01"], 0,
                 spent=12.0, stage="retake", marker={"spent_before": 0.0})
            case("баланс не снят — стоп", api + ["--only", "S01"], 2, "баланс Kie не снят", balance=None)
            case("баланс не снят, --force-estimate — летим с предупреждением",
                 api + ["--only", "S01", "--force-estimate"], 0, "ПРЕДУПРЕЖДЕНИЕ", balance=None)
            case("нет budget.json — потолка нет, стоп", api + ["--only", "S01"], 2, "нет сметы", budget=None)
            case("вердикт сметы BLOCKER — стоп", api + ["--only", "S01"], 2, "вердикт сметы",
                 budget={"verdict": "BLOCKER"})
            case("смета на другую модель — стоп", api + ["--only", "S01"], 2, "Другая модель",
                 budget={"motion": {"model": "seedance", "ceiling_credits": 198.0}})
            case("--only со сценой не из выборки — стоп", api + ["--only", "S01,S09"], 2, "S09")
            case("нет video.model — стоп", api + ["--only", "S01"], 2, "video.model", video={"model": None})
            case("6 сцен без --only — больше batch_max, стоп (R11)", api, 2, "6 > 5")
            case("--planned не равен выборке — стоп", api + ["--only", "S01,S02", "--planned", "3"], 2,
                 "--planned 3")
            # Модели нет в motion_prices: иначе цену дала бы таблица, а не cost_hint.
            nomodel = {"prices": {}, "motion": {"model": "unknown/model", "ceiling_credits": 198.0}}
            case("цена только cost_hint (модели нет в таблице) — летим, но с предупреждением",
                 api + ["--only", "S01"], 0, "cost_hint — цена ролика",
                 video={"cost_hint": 27, "model": "unknown/model"}, budget=nomodel,
                 marker={"batch_credits": 27.0})
            case("нет цены вовсе (модели нет в таблице) — стоп", api + ["--only", "S01"], 2,
                 "цена ролика неизвестна", video={"model": "unknown/model"}, budget=nomodel)
            case("мост по video.provider проекта — как прежде, маркер provider bridge",
                 ["--planned", "4"], 0, "отправок режима", marker={"provider": "bridge", "planned": 4})
            case("--only у моста — стоп: партию моста задаёт --planned", ["--only", "S01"], 2, "--planned")
            # 29.10.2026: бесплатный мост Grok кончился. Умолчание — Kie, цена — из motion_prices.
            case("умолчание 29.10.2026: ни флага, ни video.provider — ветка Kie, не мост",
                 ["--only", "S01"], 0, video={"provider": None}, marker={"provider": "api"})
            case("умолчание: без провайдера --planned моста не годится — партию Kie задаёт --only",
                 ["--planned", "4"], 2, "--planned 4", video={"provider": None})
            case("цена из таблицы: проект и смета её не дают — Grok 6 с = 27 кр. по motion_prices",
                 api + ["--only", "S01"], 0, "motion_prices", budget={"prices": {}},
                 marker={"credits_per_clip": 27.0, "batch_credits": 27.0})
            veo_budget = {"prices": {}, "motion": {"model": "veo3_lite", "ceiling_credits": 198.0}}
            case("Veo 3.1 Lite 8 с — ролик 30 кр. по таблице (цена ролика, не секунды)",
                 api + ["--only", "S01"], 0, "motion_prices", video={"model": "veo3_lite", "duration": 8},
                 budget=veo_budget, marker={"credits_per_clip": 30.0, "batch_credits": 30.0, "model": "veo3_lite"})
            case("доллары на экране: партия Veo Lite 30 кр. ≈ $0.15",
                 api + ["--only", "S01"], 0, "≈ $0.15", video={"model": "veo3_lite", "duration": 8},
                 budget=veo_budget)
            case("Veo Lite на 6 с — стоп: у модели цена задана только для 8 с",
                 api + ["--only", "S01"], 2, "длительностей 8 с", video={"model": "veo3_lite", "duration": 6},
                 budget=veo_budget)
            case("смета считает 3,0 кр./с, таблица 4,5 — ВНИМАНИЕ о расхождении, летим по смете",
                 api + ["--only", "S01"], 0, "расходится с таблицей",
                 budget={"motion": {"model": "grok-imagine/image-to-video", "ceiling_credits": 198.0,
                                    "credits_per_sec": 3.0}},
                 marker={"credits_per_clip": 18.0})
            # 11.12.2026, «Hotel»: у HappyWan цена секунды зависит от разрешения, таблица знала одну (480p).
            hw_video = {"model": "happywan/video", "duration": 37, "resolution": "720p"}
            hw = {"prices": {}, "motion": {"model": "happywan/video", "ceiling_credits": 800.0}}
            case("HappyWan 720p: цена своего разрешения из таблицы — 37 с × 20 = 740 кр., а не 370",
                 one, 0, "720p", video=hw_video, budget=hw, marker={"batch_credits": 740.0})
            case("HappyWan 480p: 37 с × 10 = 370 кр.", one, 0, video=dict(hw_video, resolution="480p"),
                 budget=hw, marker={"batch_credits": 370.0})
            case("HappyWan 720p, проект называет 10 кр./с — ВНИМАНИЕ: таблица для 720p даёт 740",
                 one, 0, "— 740.0. Цена расходится с таблицей", video=dict(hw_video, cost_per_sec=10), budget=hw)
            # 11.12.2026: съёмочный скрипт вышел по таймауту ожидания, задача на Kie шла дальше — повторный запуск
            # оплатил бы сцену второй раз. Предполёт видит последнюю задачу сцены, от которой нет ролика.
            fresh = [("S01", 1)]
            case("задача без ролика ещё идёт на Kie — стоп, названа задача", one, 2,
                 "задача task-S01", tasks=fresh, task_state="generating")
            case("задача без ролика готова, но не скачана — стоп", one, 2, "готова и оплачена",
                 tasks=fresh, task_state="success")
            case("состояние задачи не снято — стоп, а не догадка", one, 2, "состояние не снято", tasks=fresh)
            case("задача провалена (Kie её не списывает) — летим", one, 0, tasks=fresh, task_state="fail",
                 marker={"new_take": ""})
            case("--new-take с причиной — летим с предупреждением, причина в маркере",
                 one + ["--new-take", "прежний дубль ушёл с чужим промптом"], 0, "ПРЕДУПРЕЖДЕНИЕ (--new-take)",
                 tasks=fresh, task_state="success", marker={"new_take": "прежний дубль ушёл с чужим промптом"})
            case("ролик задачи лежит в подпапке clips/ (прошлый этап убран в архив) — летим",
                 one, 0, tasks=fresh, task_state="generating", clip_files=["v1-480p/S01.mp4"])
            case("задача старше 48 ч — история, партию не держит", one, 0, tasks=[("S01", 72)],
                 task_state="generating")
            case("задача по сцене не из партии — партию не держит", one, 0, tasks=[("S02", 1)],
                 task_state="generating")

            # kie_tasks.py: забрать готовое без новой оплаты
            def collect(desc, tasks, state, files, argv, want, frag, saved):
                n[0] += 1
                pdir = root / f"p{n[0]}"
                lib.write_json(pdir / "project.json", {"project": pdir.name, "video": {"model": "happywan/video"},
                                                       "scenes": [{"id": "S01"}, {"id": "S02"}]})
                task_log(pdir, tasks)
                for rel in files:           # дубль старше задачи: его затирать нельзя
                    old = pdir / "clips" / rel
                    old.write_bytes(b"old")
                    os.utime(old, (time.time() - 7200, time.time() - 7200))
                orig_fetch = kie_tasks.fetch
                kie_tasks.fetch = lambda url, dest: Path(dest).write_bytes(b"new") or 3
                try:
                    code, out = run(pdir, argv, 0.0, state, entry=kie_tasks)
                finally:
                    kie_tasks.fetch = orig_fetch
                got = sorted(x.name for x in (pdir / "clips").glob("*.mp4") if x.read_bytes() == b"new")
                rec(f"{desc}: код {code} (ждали {want})", code == want and frag in out and got == saved, f"{got}: {out}")

            collect("kie_tasks: задача готова, без --collect — названа, ничего не скачано",
                    fresh, "success", [], [], 3, "--collect", [])
            collect("kie_tasks --collect: готовое скачано в clips/S01.mp4",
                    fresh, "success", [], ["--collect"], 0, "скачано", ["S01.mp4"])
            collect("kie_tasks --collect: задача ещё идёт — код 3, новую не заказывать",
                    fresh, "generating", [], ["--collect"], 3, "ещё идёт", [])
            collect("kie_tasks --collect: прежний дубль на месте — новый ложится рядом под taskId, старый цел",
                    fresh, "success", ["S01.mp4"], ["--collect"], 0, "скачано", ["S01_task-S01.mp4"])
        finally:
            for k, x in env_old.items():
                if x is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = x
    return results


# --- смета движения: цена из таблицы, не из головы (29.10.2026) ----------------------------------
# Бесплатный мост Grok кончился, движение стало платным, а Grok в Kie подорожал с 18 до 27 кр. за
# ролик 6 с. Смета с одним дублем занижала расход (в октябре на сцену ушло 1,94 съёмки): цену и
# дубли теперь считает код (motion_prices.py, motion_cost.py), роль только вставляет напечатанное.
def motion_cost_checks():
    import contextlib
    import io
    import motion_cost
    import motion_prices as mp

    results = []

    def rec(desc, ok, detail=""):
        results.append((desc, ok, detail))

    cfg = lib.load_config()

    def est(model, dur, scenes, takes=None):
        try:
            return motion_cost.estimate(cfg, model, dur, scenes, takes), ""
        except mp.NoPrice as e:
            return None, str(e)

    grok = "grok-imagine/image-to-video"
    r, _ = est(grok, 6, 10, 1.0)
    rec("Grok 6 с: ролик 27 кр., 10 сцен одним дублем = 270 кр. = $1,35",
        bool(r) and r["credits_per_clip"] == 27.0 and r["credits_one_take"] == 270.0
        and r["usd_one_take"] == 1.35 and r["credits_per_sec"] == 4.5, str(r))
    r, _ = est(grok, 6, 10, 1.94)
    rec("Grok 6 с, 10 сцен × 1,94 съёмки = 523,8 кр., потолок 524, $2,62",
        bool(r) and r["credits_with_takes"] == 523.8 and r["ceiling_credits"] == 524
        and r["usd_with_takes"] == 2.62, str(r))
    r, _ = est(grok, 6, 10)
    rec("дубли по умолчанию — video_takes_factor из конфига (1,94 по книге октября)",
        bool(r) and r["takes_factor"] == mp.takes_factor(cfg) == 1.94 and r["ceiling_credits"] == 524, str(r))
    r, _ = est(grok, 10, 1, 1.0)
    rec("Grok 10 с = 45 кр. (книга: 45 кр. за ролик 10 с)", bool(r) and r["credits_per_clip"] == 45.0, str(r))
    r, _ = est("veo3_lite", 8, 3, 1.0)
    rec("Veo 3.1 Lite 8 с — цена ролика 30 кр., цены секунды нет, статус «замер»",
        bool(r) and r["credits_per_clip"] == 30.0 and r["credits_per_sec"] is None and r["price_status"] == "замер",
        str(r))
    r, err = est("veo3_lite", 6, 3, 1.0)
    rec("Veo Lite на 6 с — стоп: цена задана только для 8 с", r is None and "8 с" in err, err)
    r, _ = est("google/gemini-omni-flash-1-1", 6, 1, 1.0)
    rec("Omni 6 с = 84 кр., статус «страница» (с прайса, не замерено)",
        bool(r) and r["credits_per_clip"] == 84.0 and r["price_status"] == "страница", str(r))
    r, err = est("seedance-1.5-pro", 6, 1, 1.0)
    rec("модели нет в таблице (Seedance сегодня не подтверждён) — стоп, а не догадка",
        r is None and "нет в motion_prices" in err, err)

    def cli(*argv):
        buf, code = io.StringIO(), 0
        old = sys.argv
        sys.argv = ["motion_cost.py", *argv]
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                motion_cost.main()
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
        finally:
            sys.argv = old
        return code, buf.getvalue()

    code, out = cli("--model", grok, "--duration", "6", "--scenes", "10", "--takes", "1.94", "--json")
    try:
        block = json.loads(out)
    except ValueError:
        block = {}
    rec("--json печатает блок для budget.json → motion: потолок 524, цена секунды 4,5",
        code == 0 and block.get("ceiling_credits") == 524 and block.get("credits_per_sec") == 4.5
        and block.get("price_status") == "замер", out)
    # 27.11.2026 (R40): цена Veo и Omni с июля–октября не сверялась, смета по ней идёт только с --stale-ok.
    code, out = cli("--model", "veo3_lite", "--duration", "8", "--scenes", "2", "--takes", "1")
    rec("R40: цену Veo Lite не сверяли — смета не печатается, названо, где сверить",
        code == 2 and "price-check.md" in out, out)
    rec("R40: в монтаж идёт 44% оплаченного — названо «дорого» и длинный дубль; 80% — молчит",
        "длинные дубли" in mp.used_share_problem(cfg, 0.44) and mp.used_share_problem(cfg, 0.8) == ""
        and mp.used_share_problem(cfg, None) == "")
    code, out = cli("--model", "grok-imagine/image-to-video", "--duration", "15", "--scenes", "1")
    rec("R40: старый Grok дольше 10 с не снимает — стоп, а не цена несуществующего ролика",
        code == 2 and "не длиннее 10" in out, out)
    code, out = cli("--model", "grok-imagine-video-1-5-preview", "--duration", "15", "--scenes", "2", "--takes", "1",
                    "--resolution", "720p")
    rec("R40: Grok 1.5, дубль 15 с = 67,5 кр., два дубля 135",
        code == 0 and "67.5" in out and "135.0" in out, out)
    # 22.12.2026: у Grok 1.5 цена по разрешению (замер 1080p — журнал заказов Codex: 64 кр. за 8 с).
    code, out = cli("--model", "grok-imagine-video-1-5-preview", "--duration", "8", "--scenes", "1", "--takes", "1",
                    "--resolution", "1080p")
    rec("Grok 1.5 1080p: ролик 8 с = 64 кр.", code == 0 and "64.0" in out, out)
    code, out = cli("--model", "grok-imagine-video-1-5-preview", "--duration", "8", "--scenes", "1", "--takes", "1")
    rec("Grok 1.5 без разрешения — стоп: 1080p почти вдвое дороже 720p", code == 2 and "разрешения" in out, out)
    code, out = cli("--model", "veo3_lite", "--duration", "8", "--scenes", "2", "--takes", "1", "--stale-ok")
    rec("Veo Lite на экране: $0,30 за два ролика и ВНИМАНИЕ про прайс не нужно (статус «замер»)",
        code == 0 and "$0.3" in out and "R23" not in out, out)
    code, out = cli("--model", "google/gemini-omni-flash-1-1", "--duration", "6", "--scenes", "1", "--takes", "1",
                    "--stale-ok")
    rec("цена с прайса — на экране ВНИМАНИЕ: заявлено, проверяется пилотом (R23)",
        code == 0 and "ВНИМАНИЕ" in out and "R23" in out, out)
    code, out = cli("--model", "veo3_lite", "--duration", "6", "--scenes", "1")
    rec("нет цены на экране — код 2", code == 2 and "8 с" in out, out)
    # 11.12.2026, «Hotel»: для HappyWan 720P смета печатала цену 480P (370 вместо 740) со статусом «замер».
    hw = "happywan/video"
    # Статус 720p берётся из таблицы: страница, пока цену не замерили, потом замер (R23) — тест не держит одно из двух.
    st720 = cfg["motion_prices"][hw]["by_resolution"]["720p"]["status"]
    r720 = motion_cost.estimate(cfg, hw, 37, 1, 1.0, "720P")
    r480 = motion_cost.estimate(cfg, hw, 37, 1, 1.0, "480p")
    rec("HappyWan: 37 с на 720p = 740 кр. со статусом своего разрешения из таблицы, на 480p = 370 кр. «замер»",
        r720["credits_one_take"] == 740.0 and r720["price_status"] == st720 and r720["resolution"] == "720p"
        and r480["credits_one_take"] == 370.0 and r480["price_status"] == "замер", f"{r720} {r480}")
    try:
        motion_cost.estimate(cfg, hw, 37, 1, 1.0, "4k")
        err = ""
    except mp.NoPrice as e:
        err = str(e)
    rec("HappyWan: разрешения 4k в таблице нет — стоп, а не цена соседнего", "480p, 720p, 1080p" in err, err)
    rec("Grok без by_resolution: разрешение проекта цену не меняет",
        motion_cost.estimate(cfg, grok, 6, 1, 1.0, "720p")["credits_per_clip"] == 27.0)
    code, out = cli("--model", hw, "--duration", "37", "--scenes", "1", "--takes", "1")
    rec("HappyWan без разрешения — смета не считается", code == 2 and "зависит от разрешения" in out, out)
    code, out = cli("--model", hw, "--duration", "37", "--scenes", "1", "--takes", "1", "--resolution", "720p")
    # 27.12.2026: общий список моделей. Без конвейера на машине (публичная сборка) сравнивать не с чем.
    models = mp.kie_models(cfg)
    if models:
        prices = cfg["motion_prices"]
        gaps = [m for m, s in models.items() if m not in prices
                or not set(prices[m].get("by_resolution") or {}) <= set(s["resolutions"])
                or (s.get("duration") and s["duration"]["max"] != prices[m]["max_sec"])]
        rec("у каждой модели models.json есть цена, её разрешения и длина те же", not gaps, str(gaps))
        rows = mp.compare(cfg, [8, 8], "frame")
        paid = [r["credits"] for r in rows if r["credits"] is not None]
        by = {(r["model"], r["resolution"]): r["credits"] for r in rows}
        rec("сравнение 2 × 8 с от кадра: дешёвые сверху, Grok 1.5 720p 72 кр., Omni 720p 144, Kling 4.0 Flash 272",
            paid == sorted(paid) and by.get(("grok-imagine-video-1-5-preview", "720p")) == 72
            and by.get(("google/gemini-omni-flash-1-2", "720p")) == 144
            and by.get(("kling-4.0/flash-keyframe-to-video", "720p")) == 272
            and not any(r["model"].startswith("happywan") for r in rows), str(by))
        why = {r["model"]: r["why"] for r in mp.compare(cfg, [18], "frame")}
        rec("сравнение на 18 с: Omni не берёт и сказано почему, Kling 4.0 берёт",
            "не длиннее 15" in why["google/gemini-omni-flash-1-2"] and not why["kling-4.0/keyframe-to-video"], str(why))
        c_code, c_out = cli("--compare", "--duration", "8", "--scenes", "2", "--start", "dance")
        rec("--compare --start dance: на экране только модели танца",
            c_code == 0 and "motion-control" in c_out and "grok" not in c_out, c_out)
    rec("HappyWan --resolution 720p на экране: 740 кр. и ВНИМАНИЕ про прайс (R23)",
        code == 0 and "740.0" in out and "R23" in out and "· 720p ·" in out, out)
    with tempfile.TemporaryDirectory() as t:
        lib.write_json(Path(t) / "project.json", {"project": "hw", "scenes": [{"id": "t01"}], "video": {
            "model": hw, "duration": 37, "resolution": "720p", "cost_per_sec": 10}})
        code, out = cli("--project", t, "--takes", "1")
        code_j, out_j = cli("--project", t, "--takes", "1", "--json")
    rec("проект называет 10 кр./с при 720p — смета 740 по таблице и ВНИМАНИЕ о расхождении с ценой проекта",
        code == 0 and "740.0" in out and "video.cost_per_sec = 10" in out, out)
    try:
        block = json.loads(out_j)
    except ValueError:
        block = {}
    rec("--json для HappyWan: resolution 720p, потолок 740, статус 720p из таблицы, расхождение названо",
        code_j == 0 and block.get("resolution") == "720p" and block.get("ceiling_credits") == 740
        and block.get("price_status") == st720 and "price_conflict" in block, out_j)
    return results


# --- книга расходов: цена принятой секунды движения (29.10.2026) ---------------------------------
# Сырая секунда Grok в Kie — $0,0225, принятая в октябре — $0,051: брак (1,94 съёмки на сцену)
# удваивает цену. Пока он не посчитан в деньгах, экономика врёт в свою пользу (R24).
def ledger_checks():
    import contextlib
    import io
    import os
    import clip_ledger

    results = []

    def rec(desc, ok, detail=""):
        results.append((desc, ok, detail))

    def run(*argv):
        buf, code = io.StringIO(), 0
        old_argv, old_bal = sys.argv, clip_ledger.kie_balance
        clip_ledger.kie_balance = lambda cfg: (None, "selbsttest: без сети")
        sys.argv = ["clip_ledger.py", *argv]
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                clip_ledger.main()
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
        finally:
            sys.argv, clip_ledger.kie_balance = old_argv, old_bal
        return code, buf.getvalue()

    g = "grok-imagine/image-to-video"
    env_old = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "CLIPMAKER_STUDIO")}
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        os.environ["LOCALAPPDATA"] = str(root / "appdata")
        os.environ["CLIPMAKER_STUDIO"] = str(root / "appdata" / "ClipMaker")
        try:
            def mkproject(name, accepted, rejected):
                pdir = root / name
                lib.write_json(pdir / "project.json",
                               {"project": name, "video": {"model": g, "duration": 6}, "scenes": []})
                lib.write_json(lib.verdicts_path(pdir),
                               [{"verdict": "accept"}] * accepted + [{"verdict": "reject"}] * rejected)
                return pdir

            pdir = mkproject("pL", 3, 3)
            code, out = run("record", "--project", "pL", "--stage", "shoot", "--before", "1000",
                            "--after", "892", "--items", "4", "--model", g, "--seconds", "6")
            ev = clip_ledger.load_events()
            rec("record с --model и --seconds: поля в книге; 108 кр. на 4 ролика по 6 с = 4,50 кр./с",
                code == 0 and bool(ev) and ev[-1].get("model") == g and ev[-1].get("clip_seconds") == 6.0
                and ev[-1].get("kie_spent") == 108.0 and "4.50 кр./с" in out, out)
            rec("record: цена секунды по таблице (4,50) — предупреждения нет",
                code == 0 and "ВНИМАНИЕ" not in out, out)
            # 01.11.2026: --seconds 20 вместо 10 (секунды ОДНОГО ролика) дало в книге 2,25 кр./с при таблице 4,50.
            code, out = run("record", "--project", "pW", "--stage", "shoot", "--before", "1000", "--after", "910",
                            "--items", "2", "--model", g, "--seconds", "20")
            rec("record: 90 кр. на 2 ролика, --seconds 20 — подразумеваемые 2,25 кр./с против таблицы 4,50: ВНИМАНИЕ, запись сделана",
                code == 0 and "ВНИМАНИЕ" in out and "2.25 кр./с" in out and "4.50 кр./с" in out
                and clip_ledger.load_events()[-1].get("clip_seconds") == 20.0, out)
            code, out = run("record", "--project", "pW", "--stage", "shoot", "--before", "910", "--after", "862",
                            "--items", "2", "--model", g, "--seconds", "6")
            rec("record: 48 кр. на 2 ролика по 6 с = 4,00 кр./с (−11 % к таблице) — в пределах 20 %, без предупреждения",
                code == 0 and "ВНИМАНИЕ" not in out, out)
            code, out = run("record", "--project", "pW", "--stage", "shoot", "--before", "862", "--after", "800",
                            "--items", "2", "--model", "unknown/model", "--seconds", "6")
            rec("record: модели нет в таблице цен — сверять не с чем, предупреждения нет",
                code == 0 and "ВНИМАНИЕ" not in out, out)
            # scene.duration (01.11.2026): цепочка планов пишется одной записью, секунды каждого ролика списком.
            code, out = run("record", "--project", "pW", "--stage", "shoot", "--before", "800", "--after", "696.5",
                            "--model", g, "--seconds", "7,10,6")
            ev = clip_ledger.load_events()[-1]
            rec("record --seconds 7,10,6: 103,5 кр. = 23 с × 4,50; --items не нужен (3), секунды каждого лежат в книге, предупреждения нет",
                code == 0 and "ВНИМАНИЕ" not in out and "4.50 кр./с" in out and ev.get("items") == 3
                and ev.get("seconds_each") == [7.0, 10.0, 6.0] and ev.get("kie_spent") == 103.5, out)
            code, out = run("record", "--project", "pW", "--stage", "shoot", "--before", "696.5", "--after", "646.5",
                            "--model", g, "--seconds", "7,10,6")
            rec("record --seconds 7,10,6: 50 кр. вместо 103,5 — ВНИМАНИЕ с перечислением секунд",
                code == 0 and "ВНИМАНИЕ" in out and "7 + 10 + 6" in out, out)
            code, out = run("record", "--project", "pW", "--stage", "shoot", "--before", "646.5", "--after", "600",
                            "--items", "2", "--seconds", "7,10,6")
            rec("record: список секунд из трёх роликов при --items 2 — отказ, запись не сделана",
                code != 0 and "число должно совпасть" in out, out)

            pdir5 = root / "pW3"
            lib.write_json(pdir5 / "project.json", {"project": "pW3", "video": {"model": g, "duration": 6}, "scenes": [
                {"id": "S01", "duration": 7}, {"id": "S02", "duration": 10}]})
            lib.write_json(lib.verdicts_path(pdir5), [{"clip": "S01.mp4", "verdict": "accept"},
                                                      {"clip": "S02.mp4", "verdict": "accept"}])
            run("record", "--project", "pW3", "--stage", "shoot", "--before", "1000", "--after", "923.5",
                "--model", g, "--seconds", "7,10")
            code, out = run("report", "--project", "pW3", "--project-dir", str(pdir5))
            rec("report без файлов роликов: секунды принятого по заказу сцен (7 + 10 = 17 с), а не 2 × общая 6 с; цена 4,50 кр./с",
                code == 0 and "17 с принятых по заказу: 7 + 10" in out and "4.50 кр./с = $0.022" in out, out)
            run("record", "--project", "pL", "--stage", "shoot", "--before", "892", "--after", "838",
                "--items", "2", "--model", g, "--seconds", "6")
            code, out = run("report", "--project", "pL", "--project-dir", str(pdir))
            rec("report: цена принятой секунды движения = 162 кр. / (3 принятых × 6 с) = 9,00 кр./с = $0,045",
                code == 0 and "9.00 кр./с = $0.045" in out and "3 клипов по 6 с" in out, out)
            rec("report: сырая секунда по модели отдельно — 4,50 кр./с = $0,0225 (дрейф прайса виден)",
                "4.50 кр./с = $0.0225/с" in out, out)

            pdir2 = mkproject("pM", 0, 2)
            run("record", "--project", "pM", "--stage", "shoot", "--before", "838", "--after", "784",
                "--items", "2", "--model", g, "--seconds", "6")
            code, out = run("report", "--project", "pM", "--project-dir", str(pdir2))
            rec("report: принятых нет — «принятых клипов нет», а не деление на ноль",
                code == 0 and "принятых клипов нет" in out and "54 кр." in out, out)

            pdir3 = mkproject("pN", 2, 0)
            run("record", "--project", "pN", "--stage", "anchors", "--before", "500", "--after", "470", "--items", "5")
            code, out = run("report", "--project", "pN", "--project-dir", str(pdir3))
            rec("report: видео Kie не тратилось (только якоря) — строки про принятую секунду движения нет",
                code == 0 and "цена принятой секунды движения" not in out, out)

            # 01.11.2026, <проект>: планы 7 и 10 с при общей длительности проекта 6 с; v1 отложена в _takes.
            ff = lib.load_config().get("ffmpeg")
            if ff and Path(ff).exists():
                pdir4 = root / "pW2"
                lib.write_json(pdir4 / "project.json", {"project": "pW2", "video": {"model": g, "duration": 6}, "scenes": []})
                for name, secs in (("S01", 7), ("S02", 10)):
                    for folder in (pdir4 / "clips", pdir4 / "clips" / "_takes" / "v1"):
                        folder.mkdir(parents=True, exist_ok=True)
                        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                                        f"testsrc2=s=64x64:r=5:d={secs}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                                        str(folder / f"{name}.mp4")], capture_output=True)
                lib.write_json(lib.verdicts_path(pdir4), [{"clip": "S01.mp4", "verdict": "accept"},
                                                          {"clip": "S02.mp4", "verdict": "accept"}])
                run("record", "--project", "pW2", "--stage", "shoot", "--before", "1000", "--after", "800",
                    "--items", "4", "--model", g, "--seconds", "10")
                code, out = run("report", "--project", "pW2", "--project-dir", str(pdir4))
                rec("report: секунды принятого — длины файлов (7 + 10 с), а не 2 клипа × 6 с общей длительности проекта",
                    code == 0 and "с принятых файлов: 7.0" in out and "10.0" in out and "клипов по 6 с" not in out, out)
                rec("report: 200 кр. на видео при ≈17 принятых секундах (≈76 кр. по таблице) — рядом с «брака 0 %» строка «на непринятое ≈ 12x кр.»",
                    "доля брака по вердиктам панели: 0%" in out and "на непринятое ≈ 12" in out, out)
                rec("report: отложенные съёмки из clips/_takes видны (2 ролика), вердикты по ним в долю брака не входят",
                    "роликов прежних съёмок в clips/_takes: 2" in out, out)

            # 11.12.2026, «Hotel»: запись прогона HappyWan 720P (740 кр.) получила «ВНИМАНИЕ … 10 кр./с» —
            # сверка книги брала цену 480P; `report --project .` печатал «событий 0», хотя record писал.
            hw = "happywan/video"
            ph = root / "pH"
            lib.write_json(ph / "project.json", {"project": "pH", "scenes": [{"id": "t01"}],
                                                  "video": {"model": hw, "duration": 37, "resolution": "720p"}})
            lib.write_json(lib.verdicts_path(ph), [{"clip": "t01.mp4", "verdict": "accept"}])
            code, out = run("record", "--project", str(ph), "--stage", "shoot", "--before", "8584.85",
                            "--after", "7844.85", "--items", "1", "--model", hw, "--seconds", "37")
            ev = clip_ledger.load_events()[-1]
            rec("record HappyWan 720p (папка проекта): 740 кр. сходятся с ценой 720p — без ВНИМАНИЕ, разрешение в книге",
                code == 0 and "ВНИМАНИЕ" not in out and ev.get("resolution") == "720p" and ev.get("project") == "pH", out)
            code, out = run("record", "--project", "pH-other", "--stage", "shoot", "--before", "1000", "--after", "260",
                            "--items", "1", "--model", hw, "--seconds", "37", "--resolution", "480p")
            rec("record HappyWan --resolution 480p, а списано 740 — ВНИМАНИЕ с ценой 480p",
                code == 0 and "ВНИМАНИЕ" in out and "для 480p" in out, out)
            code, out = run("record", "--project", "pH-other", "--stage", "shoot", "--before", "1000", "--after", "260",
                            "--items", "1", "--model", hw, "--seconds", "37")
            rec("record HappyWan без разрешения — сверять не с чем, предупреждения нет",
                code == 0 and "ВНИМАНИЕ" not in out, out)
            cwd = os.getcwd()
            try:
                os.chdir(ph)
                code, out = run("report", "--project", ".")
            finally:
                os.chdir(cwd)
            rec("report --project . из папки проекта: записи record --project <папка> видны, принятое посчитано",
                code == 0 and "событий 1" in out and "pH" in out and "принято 1" in out, out)
            code, out = run("report", "--project", str(ph))
            rec("report --project <путь>: принятое считается в названной папке, а не в cwd",
                code == 0 and "принято 1" in out and "20.00 кр./с" in out, out)
        finally:
            for k, x in env_old.items():
                if x is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = x
    return results


# ── Suno-ветка: упаковка ролика под hook (13.10.2026) ─────────────────────────────────────────
# Повод — <проект>: звук трека вшивали руками, копию под загрузку (инструмент Chrome
# берёт до 10 МБ) пережимали руками. Синтетика: трек 20 с, окно 4–16 с (12 с, Suno требует ≥ 10).

def suno_media(ffmpeg, path, seconds, size="1080x1920", heavy=False):
    # heavy: шум без сжатия — мастер тяжелее потолка загрузки, как живой Grok-монтаж (20 МБ на 22 с).
    src = (f"nullsrc=s={size}:d={seconds}:r=24,geq=random(1)*255:128:128" if heavy
           else f"testsrc=duration={seconds}:size={size}:rate=24")
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", src,
                    "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}",
                    "-shortest", "-c:v", "libx264", "-b:v", "8M" if heavy else "1M",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   check=True)


def suno_project(root, ffmpeg, hook=(4.0, 16.0)):
    (root / "clip-memory" / "song").mkdir(parents=True)
    grid = {"duration": 20.0, "bpm": 100.0, "beat": 0.6, "sections": [{"name": "chorus"}]}
    if hook:
        grid["hook"] = {"start": hook[0], "end": hook[1]}
    (root / "clip-memory" / "song" / "grid.json").write_text(json.dumps(grid), encoding="utf-8")
    make_audio(ffmpeg, root / "song.mp3", seconds=20)


def run_pack(root, *extra, review=False):
    # Разбор склеек (0.8.35) у большинства случаев не предмет проверки: у них --no-cuts-review.
    skip = [] if review else ["--no-cuts-review", "selbsttest"]
    r = subprocess.run([PY, str(HERE / "suno_pack.py"), "--project", str(root), *skip, *extra],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def two_shot_video(ffmpeg, path, seconds=12, size="1080x1920", colors=("red", "blue")):
    """Две заливки встык: красная и синяя; склейка ровно посередине."""
    half = seconds / 2
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c={colors[0]}:s={size}:d={half}:r=24",
                    "-f", "lavfi", "-i", f"color=c={colors[1]}:s={size}:d={half}:r=24",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)


def run_cuts(root, *extra):
    r = subprocess.run([PY, str(HERE / "cut_review.py"), "--project", str(root), *extra],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def fill_review(root, spec):
    """spec: {критерий: (state, note)} на единственной склейке разбора."""
    path = root / "clip-memory" / "reports" / "cuts-review.json"
    d = lib.read_json(path)
    for c in d["cuts"]:
        c["criteria"] = {k: {"state": v[0], "note": v[1]} for k, v in spec.items()}
    lib.write_json(path, d)


ALL_KEPT = {k: ("kept", "") for k in ("emotion", "story", "rhythm", "eye_trace", "plane", "space")}


def cuts_checks(ffmpeg):
    res = []
    if not ffmpeg or not Path(ffmpeg).exists():
        return res
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        suno_project(root, ffmpeg)
        two_shot_video(ffmpeg, root / "m.mp4")
        code, out = run_cuts(root, "--video", "m.mp4", "--cuts", "6")
        rv = root / "clip-memory" / "reports" / "cuts-review.json"
        data = lib.read_json(rv) if rv.exists() else {}
        res.append(("склейки: шаблон разбора со склейкой 6 с, измерено, лист кадров записан",
                    code == 0 and data.get("cuts_in_review") == 1
                    and data["cuts"][0]["luma"]["before"] != data["cuts"][0]["luma"]["after"]
                    and (root / "output" / "cuts" / "cuts-sheet.jpg").exists(), out))
        code, out = run_cuts(root, "--video", "m.mp4", "--check")
        res.append(("склейки: пустой шаблон не принят — нет вердикта по критериям",
                    code == 2 and "нет вердикта" in out, out))
        fill_review(root, {**ALL_KEPT, "emotion": ("sacrificed", "ради ритма")})
        code, out = run_cuts(root, "--video", "m.mp4", "--check")
        res.append(("склейки: эмоция принесена в жертву при сохранённом ритме — нарушен порядок приоритета",
                    code == 2 and "жертвуют снизу вверх" in out, out))
        fill_review(root, {**ALL_KEPT, "space": ("sacrificed", "")})
        code, out = run_cuts(root, "--video", "m.mp4", "--check")
        res.append(("склейки: жертва без причины — отказ", code == 2 and "без причины" in out, out))
        fill_review(root, {**ALL_KEPT, "plane": ("sacrificed", "пара меняется местами"),
                           "space": ("sacrificed", "обратный ракурс")})
        code, out = run_cuts(root, "--video", "m.mp4", "--check")
        mk = lib.read_marker(root, "cuts-ok.json", 0)
        res.append(("склейки: жертвуют снизу вверх (плоскость и пространство) — принят, маркер на sha1 монтажа",
                    code == 0 and bool(mk) and mk.get("video_sha1") == lib.file_sha1(root / "m.mp4"), out))
        code, out = run_pack(root, "--master", "m.mp4", review=True)
        res.append(("упаковка: разобранный монтаж проходит, паспорт знает о разборе склеек",
                    code == 0 and (lib.read_json(root / "publish" / "suno-hook.json")
                                   .get("cuts_review") or {}).get("cuts") == 1, out))
        two_shot_video(ffmpeg, root / "m2.mp4", seconds=12, colors=("green", "yellow"))
        code, out = run_pack(root, "--master", "m2.mp4", "--force", review=True)
        res.append(("упаковка: тот же монтаж другим файлом без своего разбора — стоп по правилу шести",
                    code == 2 and "правило шести" in out, out))
        code, out = run_cuts(root, "--video", "m.mp4", "--auto", "--thr", "0.3")
        res.append(("склейки: перезапись заполненного разбора не затирает его",
                    code == 2 and "уже заполнен" in out, out))

    # 11.12.2026, «Hotel»: склейка на 13,7083 с, кадр «до» брался по «13,667» — уже после склейки,
    # один план мерился с обеих сторон. Здесь склейка на 41/24 = 1,70833 с: 1/24 до неё округляется вверх.
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        two_shot_video(ffmpeg, root / "b.mp4", seconds=41 / 12, size="108x192", colors=("black", "white"))
        code, out = run_cuts(root, "--video", "b.mp4", "--cuts", "1.7083")
        data = lib.read_json(root / "clip-memory" / "reports" / "cuts-review.json") if code == 0 else {}
        lu = (data.get("cuts") or [{}])[0].get("luma") or {}
        res.append(("склейки: склейка ровно по границе кадра (1,7083 с) — «до» чёрный, «после» белый, а не один план",
                    code == 0 and lu.get("before", 255) < 30 and lu.get("after", 0) > 220, f"{lu}: {out}"))
    # --auto пропускает мягкие склейки: шот-лист знает, где они заказаны.
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        two_shot_video(ffmpeg, root / "m.mp4", seconds=12, size="108x192")
        lib.write_json(root / "clip-memory" / "script" / "shotlist.json", {"shots": [
            {"id": "S01", "track_s": [10.0, 13.0]}, {"id": "S02", "track_s": [13.0, 16.0]},
            {"id": "S03", "track_s": [16.0, 22.0]}]})
        code, out = run_cuts(root, "--video", "m.mp4", "--auto", "--window-start", "10")
        res.append(("склейки: --auto нашёл 6 с, шот-лист заказал ещё 3 с — ВНИМАНИЕ со списком ненайденных",
                    code == 0 and "ВНИМАНИЕ" in out and "3.00" in out and "6.00 с, а --auto" not in out, out))
        code, out = run_cuts(root, "--video", "m.mp4", "--cuts", "3,6")
        res.append(("склейки: склейки поданы списком — сверки с шот-листом нет, ВНИМАНИЕ не печатается",
                    code == 0 and "ВНИМАНИЕ: по шот-листу" not in out, out))
    return res


# Вывод ebur128: строки с текущим I: идут до блока Summary и не должны попасть в замер.
EBUR_SAMPLE = """t: 0.1 I: -70.0 LUFS
Summary:
 Integrated loudness:
  I: -14.3 LUFS
 True peak:
  Peak: -0.4 dBFS
"""
EBUR_SILENCE = """Summary:
 Integrated loudness:
  I: -inf LUFS
 True peak:
  Peak: -inf dBFS
"""


def suno_checks(ffmpeg):
    res = []
    if not ffmpeg or not Path(ffmpeg).exists():
        return res
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        suno_project(root, ffmpeg)
        suno_media(ffmpeg, root / "ok.mp4", 12)
        code, out = run_pack(root, "--master", "ok.mp4", "--fade-from", "15")
        rec = root / "publish" / "suno-hook.json"
        good = code == 0 and rec.exists() and (root / "output" / f"{root.name}-suno.mp4").exists()
        if good:
            r = lib.read_json(rec)
            good = (r["audio_source"] == "video" and r["window"]["length"] == 12.0
                    and r["status"] == "ready" and r["url"] is None)
        res.append(("Suno: годный ролик 9:16 ровно в окно — упакован, паспорт status ready", good, out))

        # Админ, 14.10.2026: первый кадр — это hook и обложка; после публикации он не правится.
        ff = root / "output" / f"{root.name}-first-frame.jpg"
        good = (good and ff.exists() and ff.stat().st_size > 0 and "ПЕРВЫЙ КАДР" in out
                and lib.read_json(rec).get("first_frame") == f"output/{ff.name}")
        res.append(("Suno: рядом с роликом лежит первый кадр, упаковщик напоминает его посмотреть до загрузки",
                    good, out))

        # Громкость итога (0.8.36): замер пишется в паспорт и в вывод. Синусоида sine по умолчанию тихая
        # (около -22 LUFS) — предупреждение о громкости обязано быть, но пакет упакован (код 0).
        loud = lib.read_json(rec).get("loudness") or {}
        good = (isinstance(loud.get("integrated_lufs"), float) and isinstance(loud.get("true_peak_dbtp"), float)
                and loud.get("target_lufs") == -14.0 and loud.get("warnings")
                and "ПРЕДУПРЕЖДЕНИЕ (громкость)" in out and "сторонних обзоров" in out)
        res.append(("Suno: громкость итога замерена (LUFS, истинный пик), тихий трек — предупреждение, не отказ",
                    bool(good), out))

        # Тот же ролик с треком на ~-15 LUFS: предупреждения нет. Мастер сведён автором — не нормализуется.
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "sine=frequency=330:duration=20", "-af", "volume=7dB", str(root / "song.mp3")], check=True)
        code, out = run_pack(root, "--master", "ok.mp4", "--force")
        loud = lib.read_json(rec).get("loudness") or {}
        res.append(("Suno: трек в ориентире громкости — без предупреждения; замер около -15 LUFS",
                    code == 0 and not loud.get("warnings") and -17 < (loud.get("integrated_lufs") or 0) < -13
                    and "ПРЕДУПРЕЖДЕНИЕ (громкость)" not in out, out))
        import suno_pack
        res.append(("Suno: разбор вывода ebur128 — берётся блок Summary, тишина (-inf) не число",
                    suno_pack.parse_ebur128(EBUR_SAMPLE)
                    == {"integrated_lufs": -14.3, "true_peak_dbtp": -0.4}
                    and suno_pack.parse_ebur128(EBUR_SILENCE) is None, ""))
        w = suno_pack.loudness_warnings({"integrated_lufs": -14.0, "true_peak_dbtp": -0.2})
        res.append(("Suno: истинный пик выше -1 dBTP — предупреждение, громкость в ориентире — без него",
                    len(w) == 1 and "пик" in w[0], str(w)))

        # Тяжёлый мастер → копия под загрузку ниже потолка.
        suno_media(ffmpeg, root / "heavy.mp4", 12, heavy=True)
        code, out = run_pack(root, "--master", "heavy.mp4", "--max-mb", "3")
        up = root / "output" / f"{root.name}-suno-upload.mp4"
        full = root / "output" / f"{root.name}-suno.mp4"
        good = (code == 0 and up.exists() and up.stat().st_size / 1e6 <= 3
                and full.stat().st_size / 1e6 > 3)
        res.append(("Suno: мастер тяжелее --max-mb — пережатая копия под загрузку", good, out))

        # Потолок, под который выходит только мыло, — честный отказ, а не мутная копия.
        code, out = run_pack(root, "--master", "heavy.mp4", "--max-mb", "0.5")
        res.append(("Suno: под потолок только мыло (< 800 кбит/с) — отказ",
                    code == 2 and "мыло" in out, out))

        # Опубликованный hook не затирается повторной упаковкой.
        r = lib.read_json(rec)
        r["url"] = "https://suno.com/hook/x"
        lib.write_json(rec, r)
        code, out = run_pack(root, "--master", "ok.mp4")
        res.append(("Suno: паспорт опубликованного hook'а без --force не перезаписывается",
                    code == 2 and "уже опубликован" in out, out))

    for desc, size, secs, hook, want in [
        ("Suno: квадратный кадр — стоп", "1080x1080", 12, (4.0, 16.0), "не 9:16"),
        ("Suno: ролик 8 с при окне 12 с — стоп, звук разойдётся", "1080x1920", 8, (4.0, 16.0),
         "звук разойдётся"),
        ("Suno: окно 6 с — стоп, Suno короче 10 с не примет", "1080x1920", 6, (4.0, 10.0),
         "короче 10"),
        ("Suno: в grid.json нет окна — стоп, это полный клип", "1080x1920", 12, None, "нет окна"),
    ]:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            suno_project(root, ffmpeg, hook)
            suno_media(ffmpeg, root / "m.mp4", secs, size)
            code, out = run_pack(root, "--master", "m.mp4")
            res.append((desc, code == 2 and want in out, out))
    return res


# ── полка движений: карточка из ролика (0.8.28) ──────────────────────────────────────────────

def motion_checks(ffmpeg):
    res = []
    if not ffmpeg or not Path(ffmpeg).exists():
        return res
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        suno_media(ffmpeg, root / "v.mp4", 4)

        def run(*extra):
            r = subprocess.run([PY, str(HERE / "motion_ref.py"), "--video", str(root / "v.mp4"),
                                "--shelf", str(root / "shelf"), *extra],
                               capture_output=True, encoding="utf-8", errors="replace")
            return r.returncode, (r.stdout or "") + (r.stderr or "")

        base = ["--start", "0.5", "--end", "2.5", "--title", "Тест", "--source", "selbsttest"]
        code, out = run("--slug", "test-anti", "--kind", "anti", *base)
        card = root / "shelf" / "test-anti"
        res.append(("полка: карточка «так не бывает» — strip.jpg и card.md с 8 кадрами",
                    code == 0 and (card / "strip.jpg").exists()
                    and "8 кадров" in (card / "card.md").read_text(encoding="utf-8"), out))
        code, out = run("--slug", "test-anti", "--kind", "anti", *base)
        res.append(("полка: существующая карточка не перезаписывается", code == 2 and "уже есть" in out, out))
        code, out = run("--slug", "test-real", "--kind", "real", *base)
        res.append(("полка: эталон без лицензии — стоп", code == 2 and "лицензия" in out, out))
        code, out = run("--slug", "test-tech", "--kind", "technique", *base)
        res.append(("полка: приём (technique) заводится без лицензии, вид указан в карточке",
                    code == 0 and "приём: как мы это сделали"
                    in (root / "shelf" / "test-tech" / "card.md").read_text(encoding="utf-8"), out))
        code, out = run("--slug", "Мел ветер", "--kind", "anti", *base)
        res.append(("полка: slug не латиницей — стоп (R25)", code == 2 and "slug" in out, out))
    return res


# ── слайдшоу-риск шот-листа (0.8.36) ──────────────────────────────────────────────────────────

def slideshow_checks():
    import gate_slideshow as gs
    res = []

    def shot(i, size, mv, beats=4, src=None):
        d = {"id": f"S{i:02d}", "size": size, "movement": mv, "beats": beats}
        if src:
            d["src"] = src
        return d

    lively = [shot(1, "WS", "static", src="a"), shot(2, "CU", "push_in_slow", src="b"),
              shot(3, "MS", "tracking", src="c"), shot(4, "ECU", "static", src="d"),
              shot(5, "WS", "pan", src="e")]
    r = gs.analyze(lively, beat=0.5)
    res.append(("слайдшоу: живой шот-лист (смена крупностей и движения) — риск низкий, флагов нет",
                r["verdict"] == "низкий" and not r["flags"], str(r)))

    dead = [shot(i, "MS", "static", beats=8, src="a") for i in range(1, 7)]
    r = gs.analyze(dead, beat=0.5)
    codes = {f["code"] for f in r["flags"]}
    res.append(("слайдшоу: шесть статичных планов одной крупности от одного источника — высокий риск, "
                "флаги статики, повтора крупности и источника",
                r["verdict"] == "высокий" and {"static_share", "static_run", "size_run", "src_reuse"} <= codes
                and r["metrics"]["static_share"] == 1.0, str(r)))

    # Статичная камера — законный выбор: короткий шот-лист с разными крупностями не тревожит.
    r = gs.analyze([shot(1, "WS", "static"), shot(2, "CU", "static"), shot(3, "MS", "pan")], beat=0.5)
    res.append(("слайдшоу: два статичных плана из трёх разных крупностей — не тревога",
                r["verdict"] == "низкий", str(r)))

    r = gs.analyze([{"id": "S01", "size": "WS", "movement": "static", "sec": 10.0}] +
                   [{"id": f"S0{i}", "size": s_, "movement": "pan", "sec": 2.0}
                    for i, s_ in zip((2, 3), ("CU", "MS"))])
    res.append(("слайдшоу: реклама в секундах (sec) — план 10 с помечен как слишком долгий",
                any(f["code"] == "long_shot" for f in r["flags"]) and r["metrics"]["timed"], str(r)))

    r = gs.analyze([{"id": "S01", "size": "WS", "movement": "static"}] * 4)
    res.append(("слайдшоу: длин планов нет — доли считаются по числу планов, в метриках пометка",
                r["metrics"]["timed"] is False and "note" in r["metrics"], str(r)))

    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        (root / "clip-memory" / "script").mkdir(parents=True)
        (root / "clip-memory" / "song").mkdir(parents=True)
        (root / "clip-memory" / "song" / "grid.json").write_text(json.dumps({"beat": 0.5}), encoding="utf-8")
        (root / "clip-memory" / "script" / "shotlist.json").write_text(
            json.dumps({"shots": dead}), encoding="utf-8")
        r_ = subprocess.run([PY, str(HERE / "gate_slideshow.py"), "--project", str(root)],
                            capture_output=True, encoding="utf-8", errors="replace")
        out = (r_.stdout or "") + (r_.stderr or "")
        rep = root / "clip-memory" / "reports" / "slideshow-risk.json"
        res.append(("слайдшоу: скрипт на проекте — код 0 (предупреждение, не блок), отчёт на диске, [~] в выводе",
                    r_.returncode == 0 and rep.exists() and lib.read_json(rep)["verdict"] == "высокий"
                    and "[~]" in out and "не блок" in out, out))
        r_ = subprocess.run([PY, str(HERE / "gate_slideshow.py"), "--project", str(root / "нет")],
                            capture_output=True, encoding="utf-8", errors="replace")
        res.append(("слайдшоу: нет шот-листа — стоп с понятной причиной",
                    r_.returncode == 2 and "нет шот-листа" in (r_.stderr or ""), r_.stderr or ""))
    return res


# ── журнал решений о провайдере (0.8.36) ──────────────────────────────────────────────────────

def note_to(pdir, args, provider):
    import contextlib
    import io
    import gate_preflight
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        gate_preflight.note_provider_decision(args, pdir, provider)
    return buf.getvalue()


class _Args:
    provider = None
    provider_reason = None


def decisions_checks():
    res = []
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        r1 = lib.log_decision(root, "video-provider", "p", "api", "Kie: квота моста пуста", ["bridge"], "selbsttest")
        again = lib.log_decision(root, "video-provider", "p", "api")
        same_reason = lib.log_decision(root, "video-provider", "p", "api", "Kie: квота моста пуста")
        r2 = lib.log_decision(root, "video-provider", "p", "bridge", "квота сброшена")
        other = lib.log_decision(root, "video-provider", "q", "api", "другой проект")
        rows = lib.read_decisions(root, "video-provider", "p")
        res.append(("журнал решений: запись с ключом, повтор без изменений не дописывается, смена — новая запись "
                    "со ссылкой на прежний выбор",
                    bool(r1 and again is None and same_reason is None and r2 and r2["supersedes"] == "api"
                         and [x["choice"] for x in rows] == ["api", "bridge"] and other
                         and len(lib.read_decisions(root)) == 3 and rows[0]["rejected"] == ["bridge"]), str(rows)))
        # Битая строка в середине не роняет чтение: журнал дописывается руками и агентами.
        with open(lib.decisions_path(root), "a", encoding="utf-8") as f:
            f.write("не json\n")
        res.append(("журнал решений: битая строка пропускается",
                    len(lib.read_decisions(root, "video-provider", "p")) == 2, ""))

        pdir = root / "proj"
        pdir.mkdir()
        a_ = _Args()
        a_.provider, a_.provider_reason = "api", "проба Kie"
        e1 = note_to(pdir, a_, "api")
        e2 = note_to(pdir, _Args(), "bridge")     # без --provider, а в журнале api
        a_.provider, a_.provider_reason = "bridge", None
        e3 = note_to(pdir, a_, "bridge")          # явная смена без причины
        last = lib.last_decision(pdir, "video-provider", "proj")
        res.append(("журнал решений: молча сменённый провайдер (project.json против журнала) — предупреждение R10",
                    e1 == "" and "тихая смена" in e2 and "api" in e2, e2))
        res.append(("журнал решений: явная смена без --provider-reason — предупреждение, запись всё равно есть",
                    "без --provider-reason" in e3 and last["choice"] == "bridge" and last["supersedes"] == "api", e3))
    return res


# ── субтитры (0.8.36) ─────────────────────────────────────────────────────────────────────────

SUB_WORDS = [("Пять", 0.2, 0.6), ("дней", 0.6, 0.9), ("хватит,", 0.9, 1.6), ("я", 1.7, 1.8),
             ("дверь", 1.8, 2.1), ("закрываю", 2.1, 3.0), ("Внутри", 3.0, 3.5), ("уже", 3.5, 3.7),
             ("легче,", 3.7, 4.4), ("и", 5.4, 5.5), ("я", 5.5, 5.6), ("оживаю", 5.6, 6.4)]
SUB_LYRICS = ("# Текст песни\n\nслужебная строка до разделителя\n---\n[Verse 1][Female]\nПять дней и хватит\n"
              "Я дверь закрываю\nВнутри уже легче\nИ я оживаю\nСтрока которой нет в тайминге вовсе\n")


def run_sub(*args, env_extra=None):
    import os
    env = dict(os.environ)
    env.update(env_extra or {})
    r = subprocess.run([PY, str(HERE / "subtitles.py"), *args], capture_output=True,
                       encoding="utf-8", errors="replace", env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def psnr_avg(ffmpeg, a, b, t, region):
    import re
    r = subprocess.run([ffmpeg, "-hide_banner", "-ss", str(t), "-i", str(a), "-ss", str(t), "-i", str(b),
                        "-frames:v", "1", "-lavfi", f"[0:v]crop={region}[x];[1:v]crop={region}[y];[x][y]psnr",
                        "-f", "null", "-"], capture_output=True, encoding="utf-8", errors="replace")
    m = re.search(r"average:(inf|[\d.]+)", r.stderr or "")
    if not m:
        return None
    return float("inf") if m.group(1) == "inf" else float(m.group(1))


def subtitles_checks(ffmpeg):
    import re
    import subtitles as st
    res = []
    words = [{"word": w, "start": a, "end": b} for w, a, b in SUB_WORDS]

    ph = st.phrase_times(st.group_words(words, caps_break=st.is_cyrillic(words)))
    texts = [" ".join(x["word"] for x in p["words"]) for p in ph]
    res.append(("субтитры: фразы по запятой, большой букве и паузе (кириллица) — четыре строки песни",
                texts == ["Пять дней хватит,", "я дверь закрываю", "Внутри уже легче,", "и я оживаю"], str(texts)))
    de = [{"word": w, "start": i * 0.3, "end": i * 0.3 + 0.28}
          for i, w in enumerate("Ich schreibe Namen an die Wand".split())]
    res.append(("субтитры: в немецком большие буквы существительных строку не ломают (caps_break выключен)",
                len(st.group_words(de, caps_break=st.is_cyrillic(de))) == 1, ""))
    long_ = [{"word": "слово", "start": i * 0.3, "end": i * 0.3 + 0.28} for i in range(20)]
    res.append(("субтитры: длинная фраза режется по max_chars, ни одна не длиннее предела",
                all(len(" ".join(x["word"] for x in p)) <= 40 for p in st.group_words(long_)), ""))
    ph1 = st.phrase_times([[{"word": "да", "start": 1.0, "end": 1.1}], [{"word": "нет", "start": 1.2, "end": 1.3}]])
    res.append(("субтитры: фраза короче 0,35 с продлевается, но не налезает на следующую",
                ph1[0]["end"] <= ph1[1]["start"] and ph1[0]["end"] > 1.1, str(ph1)))
    srt = st.to_srt(ph)
    res.append(("субтитры: SRT — нумерация, запятая в миллисекундах, времена по словам",
                srt.startswith("1\n00:00:00,200 --> 00:00:01,") and "\n2\n00:00:01,700 --> " in srt, srt[:120]))
    ass = st.to_ass(ph, 1080, 1920, "Arial", karaoke=True)
    k_ok = True
    dl = [x for x in ass.splitlines() if x.startswith("Dialogue")]
    for p, line in zip(ph, dl):
        ks = [int(x) for x in re.findall(r"\\k(\d+)", line)]
        k_ok = k_ok and len(ks) == len(p["words"]) and abs(sum(ks) - round((p["end"] - p["start"]) * 100)) <= 1
    res.append(("субтитры: караоке ASS — метка \\k на каждое слово, сумма равна длине фразы",
                k_ok and len(dl) == len(ph) and ",2,90,90,576,1" in ass, ass[-300:]))
    land = st.style_params(1920, 1080)
    res.append(("безопасная зона: вертикаль — низ текста на 30 % выше кромки (MarginV 576), горизонталь — 8 %",
                st.style_params(1080, 1920)["margin_v"] == 576 and st.style_params(1080, 1920)["text_bottom_y"] == 1344
                and land["margin_v"] == 86, str(land)))
    cw = st.cut_window(words, 3.0, 4.5)
    res.append(("субтитры: окно трека сдвигает слова к нулю ролика, слова вне окна отброшены",
                [w["word"] for w in cw] == ["Внутри", "уже", "легче,"] and cw[0]["start"] == 0.0, str(cw)))

    m, dropped = st.align_lyrics(st.parse_lyrics(SUB_LYRICS), words)
    res.append(("субтитры --lyrics: текст автора привязан к таймингам, «оживаю» без «о» в whisper — "
                "по сходству, строка без слов в тайминге выпала",
                [x["text"] for x in m] == ["Пять дней и хватит", "Я дверь закрываю", "Внутри уже легче",
                                           "И я оживаю"] and len(dropped) == 1
                and m[3]["words"][-1]["word"] == "оживаю" and m[3]["words"][-1]["start"] == 5.6, str(m)))

    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        (root / "clip-memory" / "song").mkdir(parents=True)
        wjson = json.dumps([{"word": w, "start": a, "end": b} for w, a, b in SUB_WORDS], ensure_ascii=False)
        (root / "clip-memory" / "song" / "words.json").write_text(wjson, encoding="utf-8")
        (root / "clip-memory" / "song" / "lyrics-author.md").write_text(SUB_LYRICS, encoding="utf-8")
        code, out = run_sub("--project", str(root), "--lyrics")
        res.append(("субтитры: показ фраз по умолчанию без записи файлов, текст автора из lyrics-author.md",
                    code == 0 and "Пять дней и хватит" in out and "привязано 4" in out, out))
        code, out = run_sub("--project", str(root), "--srt", str(root / "o.srt"), "--ass", str(root / "o.ass"),
                            "--karaoke")
        ass_text = (root / "o.ass").read_text(encoding="utf-8") if (root / "o.ass").exists() else ""
        res.append(("субтитры: SRT и ASS записаны, шрифт назван в стиле",
                    code == 0 and (root / "o.srt").exists() and "Style: Cap," in ass_text and "\\k" in ass_text, out))
        empty = root / "nofonts"
        empty.mkdir()
        code, out = run_sub("--project", str(root), "--ass", str(root / "x.ass"),
                            env_extra={"CLIPMAKER_FONTS_DIR": str(empty)})
        res.append(("субтитры: нет шрифта с кириллицей — отказ, а не молчаливая подмена",
                    code == 2 and "нет шрифта" in out and not (root / "x.ass").exists(), out))
        code, out = run_sub("--project", str(root), "--ass", str(root / "x.ass"), "--font-file", str(root / "нет.ttf"))
        res.append(("субтитры: явный --font-file не найден — отказ", code == 2 and "не найден" in out, out))
        code, out = run_sub("--check-fonts", env_extra={"CLIPMAKER_FONTS_DIR": str(empty)})
        res.append(("субтитры: проверка шрифтов без единого годного — код 2", code == 2, out))

        # Suno-hook: букв в кадре нет. Выжигание отказывает по grid.json → hook; SRT отдаётся с предупреждением.
        hook = root / "hook"
        (hook / "clip-memory" / "song").mkdir(parents=True)
        (hook / "clip-memory" / "song" / "words.json").write_text(wjson, encoding="utf-8")
        (hook / "clip-memory" / "song" / "grid.json").write_text(
            json.dumps({"duration": 20.0, "hook": {"start": 2.0, "end": 14.0}}), encoding="utf-8")
        code, out = run_sub("--project", str(hook), "--burn", str(hook / "v.mp4"), "--out", str(hook / "o.mp4"))
        res.append(("субтитры: на проекте с окном hook выжигание отказывает — букв в кадре Suno-hook быть не должно",
                    code == 2 and "Suno-hook" in out and "букв в кадре" in out and not (hook / "o.mp4").exists(), out))
        code, out = run_sub("--project", str(hook), "--srt", str(hook / "o.srt"))
        res.append(("субтитры: на hook файл SRT отдаётся с предупреждением «не вшивать»",
                    code == 0 and "не вшивать" in out and (hook / "o.srt").exists(), out))
        (root / "publish").mkdir()
        (root / "publish" / "suno-hook.json").write_text("{}", encoding="utf-8")
        code, out = run_sub("--project", str(root), "--burn", str(root / "v.mp4"), "--out", str(root / "o.mp4"))
        res.append(("субтитры: паспорт publish/suno-hook.json тоже признак hook — выжигание отказывает",
                    code == 2 and "Suno-hook" in out, out))
        (root / "publish" / "suno-hook.json").unlink()

        if ffmpeg and Path(ffmpeg).exists() and any(r["ok"] for r in st.font_report()):
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc=duration=7:size=1080x1920:rate=24", "-f", "lavfi", "-i",
                            "sine=frequency=330:duration=7", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", str(root / "v.mp4")], check=True)
            code, out = run_sub("--project", str(root), "--lyrics", "--karaoke", "--burn", str(root / "v.mp4"),
                                "--out", str(root / "o.mp4"))
            ok = code == 0 and (root / "o.mp4").exists()
            if ok:
                # Фраза «Я дверь закрываю» идёт 1,7–3,0 с. Картинка отличается от исходной в средней части кадра
                # (текст есть) и совпадает в нижних 30 % (там пусто). Видео сжато с потерями, поэтому судим по PSNR.
                mid = psnr_avg(ffmpeg, root / "v.mp4", root / "o.mp4", 2.5, "iw:ih*0.3:0:ih*0.6")
                low = psnr_avg(ffmpeg, root / "v.mp4", root / "o.mp4", 2.5, "iw:ih*0.3:0:ih*0.7")
                ok = mid is not None and low is not None and mid < 35 and low > 38
                out += f" | PSNR текстовой полосы {mid}, нижних 30 % {low}"
            res.append(("субтитры: выжигание ffmpeg — текст виден в средней части кадра и не заходит в нижние 30 %",
                        ok, out))
            code, out = run_sub("--project", str(root), "--burn", str(root / "v.mp4"))
            res.append(("субтитры: --burn без --out — отказ", code == 2 and "--out" in out, out))
    return res


# ── платформы: «для чего делаем» (0.8.37) ─────────────────────────────────────────────────────

def put_platform(root, name, extra=None):
    d = {"project": "selbsttest", "platform": name} if name else {"project": "selbsttest"}
    d.update(extra or {})
    (Path(root) / "project.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def run_scaffold(*args):
    r = subprocess.run([PY, str(HERE / "clip_scaffold.py"), *args], capture_output=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def platform_checks(ffmpeg):
    import os
    import subtitles as st
    res = []
    names = {"suno-hook", "instagram-reels", "tiktok", "youtube-shorts", "youtube-long", "vk-clips",
             "ads-ozon-wb", "generic-vertical"}
    data = lib.load_platforms()
    profs = data["profiles"]
    complete = set(profs) == names
    for n, p in profs.items():
        _, err = lib.platform_check(n)
        z = p.get("safe_zone", {})
        complete = (complete and err is None and re.fullmatch(r"\d+:\d+", p["aspect"])
                    and all(0 <= z.get(k, -1) < 0.5 for k in ("bottom", "top", "side"))
                    and set(p["provenance"]) >= {"aspect", "length_sec", "subtitles", "safe_zone", "loudness"})
    res.append(("платформы: восемь профилей, у каждого aspect, длина, субтитры, безопасная зона, громкость и "
                "происхождение чисел", bool(complete), str(sorted(profs))))
    res.append(("платформы: suno-hook — субтитры запрещены (forbidden), остальные профили — нет, и метка «проверено» "
                "у suno-hook стоит только на aspect и длине",
                profs["suno-hook"]["subtitles"] == "forbidden"
                and all(p["subtitles"] != "forbidden" for n, p in profs.items() if n != "suno-hook")
                and "проверено" in profs["suno-hook"]["provenance"]["aspect"]
                and "проверено" not in profs["suno-hook"]["provenance"]["safe_zone"]
                and "сверить с площадкой" in profs["instagram-reels"]["provenance"]["length_sec"], ""))
    prof, err = lib.platform_check("инстаграм")
    res.append(("платформы: неизвестное имя — ошибка со списком допустимых", prof is None and "instagram-reels" in err, err))
    with tempfile.TemporaryDirectory() as t:
        bad = Path(t) / "bad.json"
        bad.write_text(json.dumps({"profiles": {"x": {"title": "x", "aspect": "9:16"}}}), encoding="utf-8")
        old = os.environ.get("CLIPMAKER_PLATFORMS")
        os.environ["CLIPMAKER_PLATFORMS"] = str(bad)
        try:
            _, err = lib.platform_check("x")
        finally:
            if old is None:
                os.environ.pop("CLIPMAKER_PLATFORMS", None)
            else:
                os.environ["CLIPMAKER_PLATFORMS"] = old
        res.append(("платформы: профиль без обязательных полей — ошибка, а не молчаливое умолчание",
                    err and "нет полей" in err, str(err)))
    w = lib.platform_warnings(profs["suno-hook"], 1080, 1080, 5.0)
    res.append(("платформы: ролик не того кадра и короче ориентира — предупреждения, не отказ",
                len(w) == 2 and any("9:16" in x for x in w) and any("короче" in x for x in w), str(w)))

    # скаффолд: платформа пишется в project.json при заведении
    with tempfile.TemporaryDirectory() as t:
        def plat(slug):
            f = list((Path(t) / slug).glob("project.*.json"))
            return lib.read_json(f[0]).get("platform") if f else "нет файла"
        c1, o1 = run_scaffold("--name", "Т1", "--slug", "t-clip", "--root", t)
        c2, o2 = run_scaffold("--name", "Т2", "--slug", "t-hook", "--root", t, "--hook")
        c3, o3 = run_scaffold("--name", "Т3", "--slug", "t-reels", "--root", t, "--platform", "instagram-reels")
        c4, o4 = run_scaffold("--name", "Т4", "--slug", "t-ad", "--root", t, "--kind", "ad")
        res.append(("скаффолд: платформа по умолчанию — клип generic-vertical, --hook suno-hook, реклама ads-ozon-wb, "
                    "явная --platform главнее",
                    (c1, c2, c3, c4) == (0, 0, 0, 0) and (plat("t-clip"), plat("t-hook"), plat("t-reels"), plat("t-ad"))
                    == ("generic-vertical", "suno-hook", "instagram-reels", "ads-ozon-wb")
                    and "ЗАПРЕЩЕНЫ" in o2 and "t-reels" in o3
                    and "instagram-reels" in (Path(t) / "t-reels" / "clip-memory" / "00-brief.md").read_text(encoding="utf-8"),
                    o1 + o2))
        c, o = run_scaffold("--name", "Т5", "--slug", "t-bad", "--root", t, "--platform", "nope")
        res.append(("скаффолд: неизвестная платформа — стоп, папка не создана",
                    c == 2 and "неизвестна" in o and not (Path(t) / "t-bad").exists(), o))
        c, o = run_scaffold("--name", "Т6", "--slug", "t-bad2", "--root", t, "--kind", "ad", "--hook")
        res.append(("скаффолд: --hook у рекламы — стоп", c == 2 and "--hook" in o, o))
        # Существующий проект без явного ключа не трогается; с ключом — платформа меняется.
        pj = next((Path(t) / "t-clip").glob("project.*.json"))
        d = lib.read_json(pj)
        d.pop("platform")
        lib.write_json(pj, d)
        c, o = run_scaffold("--name", "Т1", "--slug", "t-clip", "--root", t)
        untouched = "platform" not in lib.read_json(pj)
        c2_, o2_ = run_scaffold("--name", "Т1", "--slug", "t-clip", "--root", t, "--platform", "tiktok")
        res.append(("скаффолд: у существующего проекта без --platform поле не появляется (старое поведение), "
                    "с --platform — меняется",
                    c == 0 and untouched and c2_ == 0 and lib.read_json(pj)["platform"] == "tiktok", o + o2_))

    # статус: подсказка про субтитры
    def status(name, extra=None):
        with tempfile.TemporaryDirectory() as t:
            put_platform(t, name, extra)
            r = subprocess.run([PY, str(HERE / "clip_status.py"), "--project", t], capture_output=True,
                               encoding="utf-8", errors="replace")
            return r.returncode, (r.stdout or "") + (r.stderr or "")
    c, o1 = status("instagram-reels")
    c_, o2 = status("suno-hook")
    c__, o3 = status(None)
    c___, o4 = status("инстаграм")
    res.append(("статус: подсказка «субтитры: включены/ЗАПРЕЩЕНЫ для платформы X»; нет поля — «не задана»; "
                "опечатка — предупреждение, сводка не падает",
                (c, c_, c__, c___) == (0, 0, 0, 0) and "субтитры: включены (рекомендуются) для платформы instagram-reels" in o1
                and "субтитры: ЗАПРЕЩЕНЫ для платформы suno-hook" in o2 and "платформа не задана" in o3
                and "неизвестна" in o4, o1 + o2 + o3 + o4))

    # субтитры по платформе
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        (root / "clip-memory" / "song").mkdir(parents=True)
        wjson = json.dumps([{"word": w_, "start": a, "end": b} for w_, a, b in SUB_WORDS], ensure_ascii=False)
        (root / "clip-memory" / "song" / "words.json").write_text(wjson, encoding="utf-8")
        (root / "clip-memory" / "song" / "grid.json").write_text(
            json.dumps({"duration": 20.0, "hook": {"start": 2.0, "end": 14.0}}), encoding="utf-8")
        put_platform(root, "suno-hook")
        code, out = run_sub("--project", str(root), "--burn", str(root / "v.mp4"), "--out", str(root / "o.mp4"))
        res.append(("субтитры по платформе: suno-hook в project.json — выжигание отказывает «запрещены профилем»",
                    code == 2 and "запрещены" in out and not (root / "o.mp4").exists(), out))
        code, out = run_sub("--project", str(root), "--srt", str(root / "o.srt"))
        res.append(("субтитры по платформе: suno-hook — SRT отдаётся с предупреждением «не вшивать»",
                    code == 0 and "не вшивать" in out, out))
        put_platform(root, "instagram-reels")
        code, out = run_sub("--project", str(root), "--srt", str(root / "o.srt"))
        res.append(("субтитры по платформе: instagram-reels на проекте с окном hook в grid.json — явная платформа "
                    "главнее, предупреждения про Suno-hook нет",
                    code == 0 and "Suno-hook" not in out and "субтитры включены (рекомендуются)" in out, out))
        put_platform(root, "инстаграм")
        code, out = run_sub("--project", str(root), "--srt", str(root / "o.srt"))
        res.append(("субтитры по платформе: опечатка в project.json → platform — отказ со списком",
                    code == 2 and "неизвестна" in out, out))
        put_platform(root, "suno-hook")
        code, out = run_sub("--project", str(root), "--platform", "tiktok", "--srt", str(root / "o.srt"))
        res.append(("субтитры по платформе: --platform tiktok главнее project.json (suno-hook)",
                    code == 0 and "платформа tiktok" in out and "не вшивать" not in out, out))
        code, out = run_sub("--project", str(root), "--platform", "suno-hook", "--burn", str(root / "v.mp4"),
                            "--out", str(root / "o.mp4"))
        res.append(("субтитры по платформе: --platform suno-hook — выжигание отказывает",
                    code == 2 and "запрещены" in out, out))
        code, out = run_sub("--project", str(root), "--platform", "nope", "--srt", str(root / "o.srt"))
        res.append(("субтитры по платформе: неизвестная --platform — отказ", code == 2 and "неизвестна" in out, out))

        # безопасная зона берётся из профиля
        def margin(*a):
            c, o = run_sub("--project", str(root), "--ass", str(root / "z.ass"), *a)
            txt = (root / "z.ass").read_text(encoding="utf-8") if (root / "z.ass").exists() else ""
            m = re.search(r"Style: Cap,[^\n]*,2,(\d+),(\d+),(\d+),1", txt)
            return c, (int(m.group(3)) if m else None)
        put_platform(root, "generic-vertical")
        res.append(("безопасная зона из профиля: вертикаль 30 % (576), youtube-long 1920x1080 — 8 % (86), "
                    "ads-ozon-wb 1080x1440 — 10 % (144)",
                    margin("--size", "1080x1920") == (0, 576)
                    and margin("--platform", "youtube-long", "--size", "1920x1080") == (0, 86)
                    and margin("--platform", "ads-ozon-wb", "--size", "1080x1440") == (0, 144), ""))

        if ffmpeg and Path(ffmpeg).exists() and any(r["ok"] for r in st.font_report()):
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc=duration=7:size=1080x1920:rate=24", "-f", "lavfi", "-i",
                            "sine=frequency=330:duration=7", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", str(root / "v.mp4")], check=True)
            put_platform(root, "instagram-reels")
            code, out = run_sub("--project", str(root), "--burn", str(root / "v.mp4"), "--out", str(root / "o.mp4"))
            res.append(("субтитры по платформе: instagram-reels — выжигание разрешено и выполнено",
                        code == 0 and (root / "o.mp4").exists(), out))
            shutil_copy = root / "clip-suno-final.mp4"
            shutil_copy.write_bytes((root / "v.mp4").read_bytes())
            code, out = run_sub("--project", str(root), "--burn", str(shutil_copy), "--out", str(root / "o2.mp4"))
            res.append(("субтитры по платформе: файл «*-suno*.mp4» (упаковка под Suno) отказывает даже при instagram-reels",
                        code == 2 and "под Suno" in out and not (root / "o2.mp4").exists(), out))
            put_platform(root, "youtube-long")
            code, out = run_sub("--project", str(root), "--burn", str(root / "v.mp4"), "--out", str(root / "o3.mp4"))
            res.append(("субтитры по платформе: кадр 9:16 при профиле 16:9 — предупреждение про кадр, выжигание идёт",
                        code == 0 and "ждёт 16:9" in out, out))

    # упаковка Suno с платформой в project.json
    if ffmpeg and Path(ffmpeg).exists():
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            suno_project(root, ffmpeg)
            suno_media(ffmpeg, root / "ok.mp4", 12)
            put_platform(root, "instagram-reels")
            code, out = run_pack(root, "--master", "ok.mp4")
            res.append(("упаковка Suno: в project.json другая платформа — предупреждение, упаковка идёт",
                        code == 0 and "[~] в project.json платформа instagram-reels" in out, out))
            put_platform(root, "инстаграм")
            code, out = run_pack(root, "--master", "ok.mp4", "--force")
            res.append(("упаковка Suno: опечатка в platform — стоп до всякой работы", code == 2 and "неизвестна" in out, out))
    return res


def main():
    # 29.12.2026: книга и личные настройки — в папках вне AppData. Самопроверка работает в своих временных, чтобы
    # никогда не писать в настоящую книгу и не читать настоящий config.json.
    iso = Path(tempfile.mkdtemp(prefix="clipmaker-selbsttest-"))
    os.environ["CLIPMAKER_HOME"] = str(iso / "home")
    os.environ["CLIPMAKER_STUDIO"] = str(iso / "studio")
    # 02.01.2027: самопроверка, запущенная из хука, не должна ходить на GitHub за номером версии.
    for k in ("CLAUDE_PLUGIN_DATA", "CLAUDE_PLUGIN_OPTION_UPDATE_NOTICES"):
        os.environ.pop(k, None)
    errors = 0
    print("── gate_script: герой СТНЦ ──")
    for desc, form, hero, want_code, want_warn in SCRIPT_CASES:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            make_project(root, form, hero)
            code, out = run_script(root)
            warned = "[~]" in out and "hero.json" in out
            ok = code == want_code and warned == want_warn
            errors += not ok
            print(f"{'ok  ' if ok else 'FALSCH'} {desc}: код {code}, предупреждение {warned}"
                  f" (ждали {want_code}/{want_warn})")
            if not ok:
                print("      вывод:", out.strip()[:300].replace("\n", " | "))

    # Герой не должен отнимать пройденный маркер: гейт зелёный → script-ok на месте.
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        make_project(root, "narrative", None)
        run_script(root)
        marker = root / ".gates" / "script-ok.json"
        ok = marker.exists()
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} narrative без героя: маркер script-ok записан (ждали да)")

    print("\n── регистр реальности: reality и miracle в шот-листе ──")
    reality_results = reality_checks()
    place_results = place_checks()
    for desc, ok, detail in place_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail[:300])
    for desc, ok, detail in reality_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[:300].replace("\n", " | "))

    print("\n── швы, состояния, направление, удар (R44) ──")
    seam_results = seam_checks()
    for desc, ok, detail in seam_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[:400].replace("\n", " | "))

    print("\n── библия клипа (bible.py) ──")
    bible_results = bible_checks()
    for desc, ok, detail in bible_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[:400].replace("\n", " | "))

    print("\n── формат hook: gate_script и gate_density по окну трека ──")
    hook_results = hook_checks()
    for desc, ok, detail in hook_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[:300].replace("\n", " | "))

    print("\n── gate_preflight: мост Grok против Kie API ──")
    preflight_results = preflight_checks()
    for desc, ok, detail in preflight_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── смета движения: цена из таблицы, дубли из конфига ──")
    motion_cost_results = motion_cost_checks()
    for desc, ok, detail in motion_cost_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── книга расходов: цена принятой секунды движения, ключ проекта ──")
    ledger_results = ledger_checks()
    for desc, ok, detail in ledger_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── gate_assembly: частота кадров ──")
    cfg = lib.load_config()
    ffmpeg = cfg.get("ffmpeg")
    if not ffmpeg or not Path(ffmpeg).exists():
        print("[~] ffmpeg из config/paths.json не найден — проверка fps пропущена")
    else:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            audio = root / "a.mp3"
            make_audio(ffmpeg, audio)
            for desc, fps, want_warn in FPS_CASES:
                video = root / f"v_{fps}.mp4"
                make_video(ffmpeg, video, fps)
                r = subprocess.run([PY, str(HERE / "gate_assembly.py"), "--video", str(video),
                                    "--audio", str(audio)],
                                   capture_output=True, encoding="utf-8", errors="replace")
                out = (r.stdout or "") + (r.stderr or "")
                warned = "[~] частота кадров" in out
                # fps — предупреждение, не брак: код выхода остаётся 0 при любой частоте.
                ok = r.returncode == 0 and warned == want_warn
                errors += not ok
                print(f"{'ok  ' if ok else 'FALSCH'} {desc}: код {r.returncode}, "
                      f"предупреждение {warned} (ждали 0/{want_warn})")
                if not ok:
                    print("      вывод:", out.strip()[:300].replace("\n", " | "))

    print("\n── рекламная ветка: скаффолд, гейт товара, рекламный шот-лист, статус, сборка ──")
    ad_results = ad_checks(ffmpeg) + plate_checks()
    for desc, ok, detail in ad_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[:300].replace("\n", " | "))

    print("\n── Suno-ветка: упаковка ролика под hook ──")
    suno_results = suno_checks(ffmpeg)
    if not suno_results:
        print("[~] ffmpeg из config/paths.json не найден — проверка Suno пропущена")
    for desc, ok, detail in suno_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── правило шести: разбор склеек и требование при упаковке ──")
    cuts_results = cuts_checks(ffmpeg)
    for desc, ok, detail in cuts_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── полка движений: карточка из ролика ──")
    motion_results = motion_checks(ffmpeg)
    for desc, ok, detail in motion_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── слайдшоу-риск шот-листа ──")
    slideshow_results = slideshow_checks()
    for desc, ok, detail in slideshow_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── журнал решений о провайдере ──")
    decisions_results = decisions_checks()
    for desc, ok, detail in decisions_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── субтитры: фразы, SRT/ASS, текст автора, шрифты, hook, выжигание ──")
    subtitles_results = subtitles_checks(ffmpeg)
    for desc, ok, detail in subtitles_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", detail.strip()[-400:].replace("\n", " | "))

    print("\n── платформы: профили, скаффолд, статус, субтитры и упаковка по платформе ──")
    platform_results = platform_checks(ffmpeg)
    for desc, ok, detail in platform_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── быстрая полоса: заказ по готовым входам ──")
    order_results = order_checks(ffmpeg)
    for desc, ok, detail in order_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── ремейк по референсу: разбор, гейт, заказ, монтаж ──")
    remake_results = remake_checks(ffmpeg)
    for desc, ok, detail in remake_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── свет кодом поверх монтажа ──")
    light_fx_results = light_fx_checks()
    for desc, ok, detail in light_fx_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── бесконечная поездка кодом ──")
    ride_results = endless_ride_checks()
    for desc, ok, detail in ride_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── полка приёмов ──")
    shelf_results = trick_shelf_checks()
    for desc, ok, detail in shelf_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── упаковка под YouTube ──")
    youtube_results = youtube_checks(ffmpeg)
    for desc, ok, detail in youtube_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── карта возможностей ──")
    codex_results = codex_checks()
    for desc, ok, detail in codex_results:
        if not ok:
            bad += 1
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}" + ("" if ok else f"\n      вывод: {detail[-400:]}"))

    capabilities_results = capabilities_checks()
    for desc, ok, detail in capabilities_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    print("\n── сообщение о новой версии ──")
    update_results = update_check_checks()
    for desc, ok, detail in update_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-600:].replace("\n", " | "))

    print("\n── генераторы, настройки, ключ ──")
    generator_results = generator_checks()
    for desc, ok, detail in generator_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-900:].replace("\n", " | "))

    print("\n── сверка роликов со сценой: пустая сверка и перерисованный первый кадр ──")
    conformance_results = conformance_checks(ffmpeg)
    for desc, ok, detail in conformance_results:
        errors += not ok
        print(f"{'ok  ' if ok else 'FALSCH'} {desc}")
        if not ok and detail:
            print("      вывод:", str(detail).strip()[-400:].replace("\n", " | "))

    total = (len(SCRIPT_CASES) + 1 + (len(FPS_CASES) if ffmpeg and Path(ffmpeg).exists() else 0)
             + len(ad_results) + len(hook_results) + len(preflight_results) + len(suno_results)
             + len(motion_results) + len(reality_results) + len(place_results) + len(cuts_results)
             + len(slideshow_results) + len(decisions_results) + len(subtitles_results)
             + len(platform_results) + len(motion_cost_results) + len(ledger_results) + len(generator_results)
             + len(order_results) + len(remake_results) + len(light_fx_results) + len(ride_results)
             + len(shelf_results) + len(youtube_results) + len(capabilities_results) + len(update_results)
             + len(codex_results)
             + len(conformance_results) + len(seam_results) + len(bible_results))
    print()
    if errors:
        print(f"{errors} из {total} случаев неверны.")
        return 1
    print(f"Все {total} случаев верны.")
    return 0


# ── Полка приёмов и упаковка под YouTube (0.8.48, 28.11.2026) ─────────────────────────────────
# Полка проверяется на временном корне (--root): настоящая лежит вне плагина и здесь не читается. YouTube — на
# синтетических роликах; в сеть ничего не ходит, загрузки в скрипте нет вовсе.

def shelf_card(cid, value, **kw):
    return {"id": cid, "title": f"Приём {cid}", "kind": "effect", "for": ["ad", "clip"], "how": ["code"], "tags": ["проба"],
            "post": 7, "date": "01.01.2026", "what": "Зритель видит вспышку.", "steps": ["Сделать раз.", "Сделать два."],
            "value": value, **kw}


def trick_shelf_checks():
    import trick_shelf as ts
    res = []
    with tempfile.TemporaryDirectory() as tmp:
        root, proj = Path(tmp) / "shelf", Path(tmp) / "clip-a"
        shelf = lambda *a: run_py("trick_shelf.py", "--root", str(root), *a)
        text = lambda cid: (root / "cards" / f"{cid}.md").read_text(encoding="utf-8")
        picked = lambda out: [ln.split()[0] for ln in out.splitlines() if ln and not ln.startswith((" ", "предложено", "найдено", "OK"))]

        code, out = shelf("add", "--id", "own-trick", "--title", "Свой приём", "--kind", "effect", "--for", "clip", "--how", "code")
        res.append(("полка: add заводит карточку по шаблону со статусом «видели» и собирает указатель",
                    code == 0 and "status: seen" in text("own-trick") and "own-trick" in (root / "INDEX.md").read_text(encoding="utf-8"), out))
        code, out = shelf("index")
        res.append(("полка: карточка с пустыми «Что видит зритель» и «Как сделать» — index называет её и выходит с кодом 2",
                    code == 2 and "own-trick" in out and out.count("пустой раздел") == 2, out))
        (root / "cards" / "own-trick.md").unlink()

        src = Path(tmp) / "cards.json"
        lib.write_json(src, [shelf_card("weak", 1), shelf_card("strong", 3), shelf_card("worn", 3),
                             shelf_card("broken", 2, kind="trick"), shelf_card("empty", 2, steps=[])])
        code, out = shelf("import", "--source", "chan", str(src))
        res.append(("полка: import вносит годные карточки как «видели»; чужой kind и пустое «Как сделать» называет и не вносит",
                    code == 0 and sorted(p.stem for p in (root / "cards").glob("*.md")) == ["strong", "weak", "worn"]
                    and "broken" in out and "empty" in out and "внесено 3" in out and "post: chan #7" in text("weak"), out))
        before = text("strong")
        lib.write_json(src, [shelf_card("strong", 1, what="Другое.")])
        code, out = shelf("import", "--source", "chan", str(src))
        res.append(("полка: повторный import существующую карточку не трогает", code == 0 and text("strong") == before and "уже были" in out, out))

        code, out = shelf("mark", "worn", "--status", "tried", "--note", "вышло на втором дубле", "--project", str(proj))
        res.append(("полка: mark пишет итог пробы в карточку — проект, статус, заметка",
                    code == 0 and "status: tried" in text("worn") and "в clip-a: пробовали. вышло на втором дубле" in text("worn"), out))
        code, out = shelf("pick", "--for", "ad", "--n", "3", "--project", str(proj))
        mark = proj / ".gates" / "trick-shelf-checked.json"
        res.append(("полка: pick ставит «видели» перед «пробовали», сильные первыми, и пишет маркер проекта",
                    code == 0 and picked(out) == ["strong", "weak", "worn"] and mark.exists()
                    and lib.read_json(mark).get("pick") == ["strong", "weak", "worn"], out))
        code, out = shelf("find", "--for", "clip", "--status", "tried")
        res.append(("полка: find отбирает по назначению и статусу", code == 0 and picked(out) == ["worn"] and "найдено: 1" in out, out))

        code, out = shelf("mark", "strong", "--status", "ours", "--note", "стоит в ролике")
        untouched = "status: seen" in text("strong")
        code2, out2 = shelf("mark", "strong", "--status", "ours", "--note", "стоит в ролике", "--approved-by", "Админ")
        res.append(("полка: «наше» без --approved-by — отказ, карточка не меняется; с ним — статус и имя принявшего",
                    code == 2 and untouched and code2 == 0 and "status: ours" in text("strong") and "принял Админ" in text("strong"), out + out2))

        (root / "sources" / "chan").mkdir(parents=True)
        (root / "sources" / "chan" / "posts.jsonl").write_text(
            json.dumps({"id": 7, "date": "01.01.2026", "text": "Исходный пост дословно."}, ensure_ascii=False) + "\n", encoding="utf-8")
        code, out = shelf("source", "weak")
        res.append(("полка: source печатает исходный пост карточки из выгрузки", code == 0 and "Исходный пост дословно." in out, out))

    body = "## Что видит зритель\n\nВспышка.\n\n## Как сделать\n\n## Чего избегать\n\nВсего.\n"
    card = {"id": "x", "title": "t", "kind": "effect", "status": "seen", "for": ["clip"], "how": ["code"], "body": body, "path": Path("x.md")}
    res.append(("полка: пустой раздел не засчитывается за счёт следующего заголовка",
                ts.problems(card) == ["пустой раздел «Как сделать»"], str(ts.problems(card))))
    where = str(lib.load_config().get("trick_library", ""))
    res.append(("полка: путь trick_library в paths.json — без управляющих знаков (перенос строки в него уже попадал)",
                not re.search(r"[\x00-\x1f]", where), repr(where)))
    return res


def youtube_checks(ffmpeg):
    import youtube_pack as yp
    res = []
    tall = {"w": 1080, "h": 1920, "duration": 30.0, "fps": 24.0}
    wide = {"w": 1920, "h": 1080, "duration": 200.0, "fps": 24.0}
    res.append(("YouTube: Shorts — квадрат или вертикаль до трёх минут; шире квадрата и длиннее — отказ",
                yp.check("shorts", tall) == ([], []) and yp.check("shorts", {**tall, "h": 1080}) == ([], [])
                and len(yp.check("shorts", wide)[0]) == 2 and len(yp.check("shorts", {**tall, "duration": 180.5})[0]) == 1, ""))
    stop, warn = yp.check("shorts", {**tall, "duration": 61.0})
    res.append(("YouTube: Shorts длиннее минуты — не отказ, а предупреждение о блокировке при претензии правообладателя",
                stop == [] and len(warn) == 1 and "правообладателя" in warn[0], str(warn)))
    res.append(("YouTube: вертикаль как обычное видео — не отказ, способ по умолчанию blur; готовый 16:9 — чисто; 4:3 — предупреждение о полях",
                yp.check("long", tall) == ([], []) and yp.FIT_DEFAULT == "blur" and yp.check("long", tall, "panels") == ([], [])
                and yp.check("long", wide) == ([], []) and len(yp.check("long", {**wide, "w": 1440})[1]) == 1, str(yp.check("long", tall))))
    over = [yp.text_problems("я" * 101, "", []), yp.text_problems("ок", "я" * 2501, []), yp.text_problems("ок", "", ["тег"] * 126),
            yp.text_problems("a<b", "", []), yp.text_problems("  ", "", [])]
    res.append(("YouTube: лимиты полей — название 100 знаков, описание 5000 байт (кириллица по два), теги 500 знаков, без < и >",
                yp.text_problems("я" * 100, "я" * 2500, ["тег"] * 100) == [] and all(len(x) == 1 for x in over), str(over)))
    res.append(("YouTube: совет по битрейту — по меньшей стороне кадра: 1080p 8 Мбит/с до 30 к/с и 12 при 60, 2160p 40",
                (yp.rec_mbps(1920, 1080, 30), yp.rec_mbps(1080, 1920, 24), yp.rec_mbps(1920, 1080, 60), yp.rec_mbps(3840, 2160, 30))
                == (8.0, 8.0, 12.0, 40.0), ""))
    if not ffmpeg or not Path(ffmpeg).exists():
        return res
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clip, flat, out_dir = root / "clip.mp4", root / "flat.mp4", root / "yt"
        suno_media(ffmpeg, clip, 2)
        suno_media(ffmpeg, flat, 2, size="1280x720")
        pack = lambda master, *a: run_py("youtube_pack.py", "--master", str(master), "--out-dir", str(out_dir), *a)
        record = lambda stem: lib.read_json(out_dir / f"{stem}.json") if (out_dir / f"{stem}.json").exists() else {}

        code, out = pack(clip, "--as", "shorts", "--title", "я" * 101)
        res.append(("YouTube: название длиннее 100 знаков — стоп до кодирования", code == 2 and "предел 100" in out and not out_dir.exists(), out))
        code, out = pack(clip, "--as", "shorts", "--title", "Проба")
        rec, up = record("clip-youtube-shorts"), out_dir / "clip-youtube-shorts.mp4"
        raw = up.read_bytes() if up.exists() else b""
        res.append(("YouTube: Shorts из готового вертикального ролика — дорожки скопированы, moov в начале файла, обложка и запись на месте",
                    code == 0 and rec.get("video_copied") is True and rec.get("audio_copied") is True and rec.get("status") == "ready"
                    and 0 < raw.find(b"moov") < raw.find(b"mdat") and (out_dir / "clip-youtube-shorts-oblozhka.jpg").exists(), out))
        page = out_dir / "clip-youtube-shorts.md"
        page = page.read_text(encoding="utf-8") if page.exists() else ""
        res.append(("YouTube: лист загрузки несёт название, пометку об ИИ и не требует хэштега #Shorts",
                    "Проба" in page and "AI use" in page and "Хэштег #Shorts не нужен" in page, page[:300]))
        res.append(("YouTube: звук не 48 кГц остаётся как есть, с предупреждением, а не пережимается",
                    any("Гц" in w for w in rec.get("warnings", [])), str(rec.get("warnings"))))
        code, out = pack(clip, "--as", "long")
        rec = record("clip-youtube-long-blur")
        res.append(("YouTube: вертикальный ролик как обычное видео без --fit — размытые поля (Админ, 28.11.2026), кадр 1920x1080, "
                    "в выводе «по умолчанию»; копии «как есть» нет",
                    code == 0 and rec.get("fit") == "blur" and rec.get("frame") == "1920x1080" and "по умолчанию" in out
                    and not (out_dir / "clip-youtube-long.mp4").exists(), out))
        for stale in out_dir.glob("clip-youtube-long-blur*"):
            stale.unlink()
        code, out = pack(clip, "--as", "shorts", "--fit", "blur")
        res.append(("YouTube: --fit вместе с --as shorts — стоп", code == 2 and "только для --as long" in out, out))
        for fit in ("blur", "panels"):
            code, out = pack(clip, "--as", "long", "--fit", fit)
            rec = record(f"clip-youtube-long-{fit}")
            res.append((f"YouTube: вертикаль в 16:9 способом {fit} — кадр 1920x1080, длина ролика, видео пережато, звук скопирован",
                        code == 0 and rec.get("frame") == "1920x1080" and abs(rec.get("duration", 0) - 2.0) <= 0.15
                        and rec.get("video_copied") is False and rec.get("audio_copied") is True and rec.get("fit") == fit
                        and "по умолчанию" not in out, out))
        code, out = pack(flat, "--as", "shorts")
        res.append(("YouTube: горизонтальный ролик как Shorts — стоп", code == 2 and "шире квадрата" in out, out))
        code, out = pack(flat, "--as", "long", "--fit", "blur")
        rec = record("flat-youtube-long")
        res.append(("YouTube: готовый горизонтальный ролик упаковывается как есть, --fit к нему не применяется",
                    code == 0 and rec.get("video_copied") is True and rec.get("fit") is None and rec.get("frame") == "1280x720"
                    and "уже горизонтальный" in out, out))
    return res


# ── Карта возможностей (28.11.2026) ───────────────────────────────────────────────────────────
# Админ: «чтобы эти возможности использовались … а не лежали мёртвым грузом … если оно действительно нужно».
# Проверяем три вещи: карта не гниёт (новый скрипт мимо неё — ошибка), сводка показывает возможности шага,
# решение с причиной ложится в журнал и уходит из списка.

# ── Сборка для Codex (20.12.2026) ─────────────────────────────────────────────────────────────
# Админ решил подключить Codex к той же рабочей среде. Плагин один, манифестов два; здесь — что они не
# разъехались, роли собираются, а владелец клипа виден и снимается.
def codex_checks():
    import codex_agents
    res = []
    code, out = run_py("codex_check.py")
    res.append(("codex_check: манифесты одной версии, хук держит вызовы в виде Codex, подсказка называет папку плагина",
                code == 0 and "НЕТ " not in out, out))
    with tempfile.TemporaryDirectory() as t:
        agents = Path(t) / ".codex" / "agents"
        code, out = run_py("codex_agents.py", "--out", str(agents))
        import tomllib
        made = sorted(agents.glob("*.toml"))
        roles = {tomllib.loads(p.read_text(encoding="utf-8"))["name"] for p in made}
        res.append(("codex_agents: роль на каждый agents/*.md, TOML читается, имена те же",
                    code == 0 and len(made) == len(list((lib.plugin_root() / "agents").glob("*.md"))) and "clip-director" in roles, out))
        (agents / "foreign.toml").write_text('name = "x"\n', encoding="utf-8")
        (agents / "clip-editor.toml").write_text((agents / "clip-editor.toml").read_text(encoding="utf-8") + "# правка\n",
                                                  encoding="utf-8")
        code, out = run_py("codex_agents.py", "--out", str(agents), "--check")
        res.append(("codex_agents --check: правка руками названа, чужой файл не наш", code == 2 and "clip-editor.toml" in out
                    and "foreign" not in out, out))
        clip = Path(t) / "klip"
        (clip / "clip-memory").mkdir(parents=True)
        code, out = run_py("clip_owner.py", "take", "--project", str(clip), "--agent", "codex", "--why", "")
        res.append(("clip_owner take без причины — отказ", code == 2 and "с причиной" in out, out))
        code, out = run_py("clip_owner.py", "take", "--project", str(clip), "--agent", "codex", "--why", "слово Админа")
        code2, out2 = run_py("clip_owner.py", "show", "--project", str(clip))
        code3, _ = run_py("clip_owner.py", "release", "--project", str(clip))
        _, out4 = run_py("clip_owner.py", "show", "--project", str(clip))
        res.append(("clip_owner: взят с причиной — виден владелец; release — клип свободен",
                    (code, code2, code3) == (0, 0, 0) and "ведёт Codex" in out2 and "слово Админа" in out2 and "свободен" in out4,
                    out + out2 + out4))
    return res


def generator_checks():
    """Генераторы внутри плагина (28.12.2026): свои тесты; путь, личные настройки и ключ у Python и у Node одинаковы."""
    import os
    res = []
    pipe = HERE.parent / "pipeline"
    tests = ["test-settings.js", "test-http.js", "test-gate-marker.js", "test-motion-prompt.js"]
    if Path(lib.load_config()["ffmpeg"]).exists():
        tests += ["test-models.js", "test-happywan.js", "test-video-parallel.js"]
    for t in tests:
        r = subprocess.run(["node", str(pipe / t)], capture_output=True, encoding="utf-8", errors="replace")
        res.append((f"генераторы: {t}", r.returncode == 0, (r.stdout or "")[-900:] + (r.stderr or "")))
    with tempfile.TemporaryDirectory() as tmp:
        # Новая машина (29.12.2026): личная папка CLIPMAKER_HOME пуста, папка студии не выбрана, прежняя AppData — tmp.
        env = {k: v for k, v in os.environ.items() if k not in ("CLIPMAKER_CONFIG", "KIE_API_KEY", "CLIPMAKER_STUDIO")}
        home = Path(tmp) / "home"
        env["CLIPMAKER_HOME"], env["LOCALAPPDATA"] = str(home), tmp
        projects = Path(tmp) / "мои клипы"

        def py(*args, **extra):
            return subprocess.run([PY, *map(str, args)], capture_output=True, encoding="utf-8", errors="replace",
                                  env={**env, "PYTHONUTF8": "1", **extra})
        (Path(tmp) / "blank.json").write_text("{}", encoding="utf-8")      # настройки чистой установки
        r = py(HERE / "setup.py", CLIPMAKER_CONFIG=str(Path(tmp) / "blank.json"))
        res.append(("setup.py на новой машине: ничего не заводит сам, а спрашивает папку проектов и папку студии",
                    r.returncode == 0 and r.stdout.count("[?]") == 2 and "--projects" in r.stdout
                    and "--studio" in r.stdout and not (home / "config.json").exists(), r.stdout + r.stderr))
        r = py(HERE / "setup.py", "--projects", projects)
        mine = lib.read_json(home / "config.json")
        studio = projects.resolve() / "_clipmaker"
        res.append(("setup.py --projects: папка проектов и рядом папка студии _clipmaker, в личных настройках только свои поля",
                    r.returncode == 0 and projects.is_dir() and studio.is_dir()
                    and sorted(mine) == ["new_project_root", "project_roots", "studio_dir"]
                    and mine["studio_dir"] == str(studio), r.stdout + r.stderr))
        # Прежние книги: из AppData и «без папки» сливаются в книгу студии, одна и та же трата — один раз.
        same = {"kind": "spend", "project": "p", "stage": "frames", "kie_spent": 30.0, "at": 100}
        (Path(tmp) / "ClipMaker").mkdir(exist_ok=True)
        (Path(tmp) / "ClipMaker" / "ledger.jsonl").write_text(json.dumps(same) + "\n", encoding="utf-8")
        (home / "ledger-unassigned.jsonl").write_text(json.dumps(same) + "\n" + json.dumps(dict(same, stage="shoot", kie_spent=85.5, at=200)) + "\n", encoding="utf-8")
        r = py(HERE / "setup.py")
        book = [json.loads(x) for x in (studio / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if x]
        res.append(("setup.py: прежние книги слиты в книгу студии без повторов и по времени, старые файлы переименованы",
                    [e["kie_spent"] for e in book] == [30.0, 85.5] and not (home / "ledger-unassigned.jsonl").exists()
                    and not (Path(tmp) / "ClipMaker" / "ledger.jsonl").exists(), r.stdout + r.stderr))
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import clip_ledger as c; c.append({'kind': 'spend', 'kie_spent': 1}); "
                "print(c.check())")
        r = py("-c", code, HERE)
        n = len((studio / "ledger.jsonl").read_text(encoding="utf-8").splitlines())
        res.append(("книга: запись идёт в папку студии, проверка перед оплатой молчит", n == 3 and r.stdout.strip() == "None",
                    r.stdout + r.stderr))
        bare = dict(env)
        bare["CLIPMAKER_HOME"] = str(Path(tmp) / "home-bare")
        r = subprocess.run([PY, "-c", code, str(HERE)], capture_output=True, encoding="utf-8", errors="replace",
                           env={**bare, "PYTHONUTF8": "1", "CLIPMAKER_CONFIG": str(Path(tmp) / "blank.json")})
        res.append(("книга без папки студии: трата не теряется (личная папка, предупреждение), проверка перед оплатой — стоп",
                    (Path(tmp) / "home-bare" / "ledger-unassigned.jsonl").exists() and "ВНИМАНИЕ" in r.stderr
                    and "не выбрана" in r.stdout, r.stdout + r.stderr))
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import clip_lib as l, clip_ledger as c; g = l.load_config(); "
                "g['kie_env_file'] = ''; print(g['new_project_root']); print(g['pipeline']); print(c.kie_key(g))")
        (home / ".env").write_text("KIE_API_KEY=from-home\n", encoding="utf-8")
        r = py("-c", code, HERE, KIE_API_KEY="from-env")
        res.append(("настройки: личные поверх плагина, генераторы — папка этой копии, ключ — личный .env раньше переменной",
                    r.stdout.split("\n")[:3] == [str(projects.resolve()), str(pipe), "from-home"], r.stdout + r.stderr))
        (home / ".env").unlink()
        (Path(tmp) / "ClipMaker" / ".env").write_text("KIE_API_KEY=from-legacy\n", encoding="utf-8")
        r = py("-c", code, HERE, KIE_API_KEY="from-env")
        res.append(("ключ: в личной папке нет — прежний .env из AppData", r.stdout.split("\n")[2:3] == ["from-legacy"],
                    r.stdout + r.stderr))
        (Path(tmp) / "ClipMaker" / ".env").unlink()
        r = py("-c", code, HERE, KIE_API_KEY="from-env")
        res.append(("ключ: без файлов — переменная KIE_API_KEY", r.stdout.split("\n")[2:3] == ["from-env"], r.stdout + r.stderr))
    return res


def capabilities_checks():
    import capabilities as cap
    res = []
    data = cap.load_map()
    bad = cap.problems(data)
    res.append(("карта возможностей цела: у каждой строки шаги, «брать» и «не брать», скрипт и документ на месте; "
                "каждый скрипт плагина либо в карте, либо привязан к цепочке", bad == [], str(bad)))
    with tempfile.TemporaryDirectory() as t:
        fake = Path(t)
        for n in ("clip_lib.py", "gate_x.py", "trick_shelf.py", "novinka.py"):
            (fake / n).write_text("", encoding="utf-8")
        mini = {"stages": {"script": "сценарий"}, "wired": {"clip_lib.py": "", "gate_*.py": ""},
                "items": [{"id": "a", "title": "A", "stages": ["script"], "when": "да", "skip": "нет", "run": ["x"],
                           "script": "trick_shelf.py"}]}
        bad = cap.problems(mini, fake)
        res.append(("карта возможностей: новый скрипт мимо карты — ошибка с его именем; скрипты из items и wired не трогаются",
                    len(bad) == 1 and "novinka.py" in bad[0], str(bad)))
        broken = {**mini, "items": [{**mini["items"][0], "skip": " ", "stages": ["нет такого"], "script": "net.py", "run": "строка"}]}
        bad = cap.problems(broken, fake)
        res.append(("карта возможностей: пустое «не брать», чужой шаг, несуществующий скрипт и run не списком — четыре ошибки строки",
                    sum(b.startswith("a:") for b in bad) == 4, str(bad)))
    ids = lambda kind: [i["id"] for i in cap.items_for(data, "research", kind)]
    res.append(("карта возможностей: строка «только клип» рекламному проекту не показывается",
                "clip-order" in ids("clip") and "clip-order" not in ids("ad"), str(ids("ad"))))
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        pdir = new_ad(root, PASSPORT_OK)
        # Полка идей (R43) и её скрипт лежат вне плагина: команда в карте собирается из пути в paths.json.
        shelf = lib.load_config().get("idea_library")
        want = (Path(shelf).as_posix() if shelf else "<paths.json → idea_library>") + "/tools/idea_shelf.py"
        res.append(("карта возможностей: в команду полки идей подставляется путь из paths.json (idea_library); "
                    "рекламному проекту её строка не показывается",
                    cap.fill("{idea_library}/tools/idea_shelf.py", pdir) == want
                    and "idea-shelf" in ids("clip") and "idea-shelf" not in ids("ad"), cap.fill("{idea_library}", pdir)))
        code, out = run_py("clip_status.py", "--project", str(pdir))
        res.append(("статус: под «→ дальше» стоят возможности шага — «брать», «не брать», команда и строка «решение записать»; "
                    "возможностей других шагов нет",
                    code == 0 and "· ref-library — Библиотека" in out and "не брать:" in out and "ref_library.py" in out
                    and "решение записать" in out and "· youtube-pack —" not in out, out[-700:]))
        code, out = run_py("capabilities.py", "decide", "--project", str(pdir), "remake", "skip")
        res.append(("решение без причины — отказ, в журнал ничего не пишется",
                    code == 2 and "--why" in out and not lib.read_decisions(pdir, "capability"), out))
        code, out = run_py("capabilities.py", "decide", "--project", str(pdir), "net-takoy", "take", "--why", "проверка отказа")
        res.append(("решение по возможности, которой нет в карте, — отказ", code == 2 and "в карте нет" in out, out))
        code, out = run_py("capabilities.py", "decide", "--project", str(pdir), "remake", "skip", "--why", "образца нет")
        rows = lib.read_decisions(pdir, "capability", "remake")
        code2, out2 = run_py("clip_status.py", "--project", str(pdir))
        res.append(("решение с причиной — запись в журнале решений проекта; в сводке возможность уходит из списка в «решено»",
                    code == 0 and len(rows) == 1 and rows[0]["choice"] == "skip" and "· remake — Ремейк" not in out2
                    and "· remake — не нужно: образца нет" in out2 and "· ref-library — Библиотека" in out2, out2[-700:]))
        code, out = run_py("capabilities.py", "decide", "--project", str(root), "remake", "skip", "--why", "чужая папка")
        res.append(("решение в папке без проекта — стоп: журнал в чужую папку не ложится",
                    code != 0 and not (root / "clip-memory").exists(), out))
        (pdir / "output").mkdir(exist_ok=True)
        (pdir / "output" / "final.mp4").write_bytes(b"0")
        code, out = run_py("clip_status.py", "--project", str(pdir))
        res.append(("статус: в output/ лежит готовый монтаж — к возможностям раннего шага добавляются возможности сборки",
                    code == 0 and "готовый монтаж (1 шт., последний final.mp4)" in out and "· youtube-pack —" in out, out[-700:]))
        as_ad = cap.shelf_for(pdir)
        passport = pdir / "clip-memory" / "product" / "product.json"
        passport.write_text(json.dumps({**json.loads(passport.read_text(encoding="utf-8")), "format": "card"}, ensure_ascii=False),
                            encoding="utf-8")
        with tempfile.TemporaryDirectory() as t2, tempfile.TemporaryDirectory() as t3:
            put_platform(t2, "suno-hook")
            put_platform(t3, None)
            got = (as_ad, cap.shelf_for(pdir), cap.shelf_for(t2), cap.shelf_for(t3))
        res.append(("раздел полки приёмов берётся из проекта: паспорт ad → ad, паспорт card → card, платформа suno-hook → hook, "
                    "иначе clip", got == ("ad", "card", "hook", "clip"), str(got)))
        code, out = run_py("capabilities.py", "hint", "--cwd", str(pdir))
        code2, out2 = run_py("capabilities.py", "hint", "--cwd", str(root))
        with tempfile.TemporaryDirectory() as empty:
            code3, out3 = run_py("capabilities.py", "hint", "--cwd", empty)
        res.append(("подсказка в начале чата: в проекте — «это проект ролика», в папке с проектами — их число, в чужой папке молчит",
                    (code, code2, code3) == (0, 0, 0) and "это проект ролика" in out and "clip_status.py" in out
                    and "проекты роликов (1)" in out2 and out3.strip() == "", out + out2 + out3))
        r = subprocess.run([PY, str(HERE / "capabilities.py"), "hint"], input=json.dumps({"cwd": str(pdir)}),
                           capture_output=True, encoding="utf-8", errors="replace")
        try:
            hint = json.loads(r.stdout)["hookSpecificOutput"]
        except (ValueError, KeyError):
            hint = {}
        res.append(("подсказка в начале чата читает папку из JSON хука и отвечает JSON, который понимают Claude и Codex",
                    r.returncode == 0 and hint.get("hookEventName") == "SessionStart" and "это проект ролика" in hint.get("additionalContext", "")
                    and lib.plugin_root().as_posix() in hint["additionalContext"], (r.stdout or "") + (r.stderr or "")))
    hooks = lib.read_json(lib.plugin_root() / "hooks" / "hooks.json")["hooks"]
    start = json.dumps(hooks.get("SessionStart", []))
    res.append(("хуки плагина: SessionStart зовёт capabilities.py hint, сторож генерации в PreToolUse на месте",
                "capabilities.py" in start and " hint" in start and "hook_guard.py" in json.dumps(hooks.get("PreToolUse", [])), start))
    return res


# ── Сообщение о новой версии публичной сборки (0.8.73, 02.01.2027) ─────────────────────────────
# Без сети: «GitHub» подменён функцией, номер публичной версии читается из файла по file://.
def update_check_checks():
    import io
    import contextlib
    import update_check as uc
    import capabilities as cap
    res = []

    def rec(desc, ok, detail=""):
        res.append((desc, bool(ok), str(detail)))

    def plugin(base, version="0.8.68", declared=True):
        base.mkdir(parents=True, exist_ok=True)
        d = {"name": "clipmaker", "version": version}
        if declared:
            d["userConfig"] = {"update_notices": {"type": "boolean", "title": "t", "description": "d"}}
        lib.write_json(base / ".claude-plugin" / "plugin.json", d)
        return base

    class Net:
        def __init__(self, answer):
            self.answer, self.calls = answer, 0

        def __call__(self):
            self.calls += 1
            return self.answer

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        root = plugin(t / "plugins" / "cache" / "clipmaker" / "clipmaker" / "0.8.68")
        data = t / "data"

        def env(option=None, **extra):
            e = {"CLAUDE_PLUGIN_DATA": str(data)}
            if option is not None:
                e["CLAUDE_PLUGIN_OPTION_UPDATE_NOTICES"] = option
            e.update(extra)
            return e

        def fresh():
            if (data / uc.STATE).exists():
                (data / uc.STATE).unlink()

        rec("id плагина берётся из пути установки: cache/<маркетплейс>/<плагин>/<версия>; вне кэша — clipmaker@clipmaker",
            (uc.plugin_id(root), uc.plugin_id(plugin(t / "plugins" / "cache" / "mine" / "clipmaker" / "1.0")),
             uc.plugin_id(plugin(t / "loose"))) == ("clipmaker@clipmaker", "clipmaker@mine", "clipmaker@clipmaker"))
        rec("сравнение версий по числам: 0.8.100 новее 0.8.99, 0.8.73 новее 0.8.68, мусор не новее ничего",
            uc.newer("0.8.100", "0.8.99") and uc.newer("0.8.73", "0.8.68") and not uc.newer("0.8.68", "0.8.68")
            and not uc.newer("abc", "0.8.68") and not uc.newer(None, "0.8.68") and not uc.newer("0.8.73", "x"))

        net = Net("0.8.73")
        got = [uc.notice(plugin(t / "private", declared=False), env("true"), "2027-01-02", net),
               uc.notice(root, env("true", PLUGIN_ROOT=str(root)), "2027-01-02", net),
               uc.notice(root, {"CLAUDE_PLUGIN_OPTION_UPDATE_NOTICES": "true"}, "2027-01-02", net)]
        rec("молчит и не ходит в сеть даже при «да»: в рабочей копии (вопроса update_notices в plugin.json нет), в Codex, "
            "без CLAUDE_PLUGIN_DATA", got == [None, None, None] and net.calls == 0, got)

        fresh()
        net = Net("0.8.73")
        first = uc.notice(root, env(), "2027-01-02", net)
        again = [uc.notice(root, env(), "2027-01-02", net), uc.notice(root, env(), "2027-01-05", net)]
        ok = (first is not None and "/plugin configure clipmaker@clipmaker" in first[0]
              and "claude plugin configure clipmaker@clipmaker --values-stdin" in first[1] and '"update_notices":"true"' in first[1])
        rec("ответа нет — один раз просит спросить человека и называет команду записи ответа; потом молчит, в сеть не ходит",
            ok and again == [None, None] and net.calls == 0, [first, again])

        fresh()
        net = Net("0.8.73")
        rec("ответ «нет» — молчит и в сеть не ходит", uc.notice(root, env("false"), "2027-01-02", net) is None and net.calls == 0)

        fresh()
        net = Net("0.8.73")
        day1 = uc.notice(root, env("true"), "2027-01-02", net)
        same = uc.notice(root, env("true"), "2027-01-02", net)
        day2 = uc.notice(root, env("true"), "2027-01-03", net)
        ok = (day1 is not None and "0.8.73" in day1[0] and "0.8.68" in day1[0]
              and "claude plugin update clipmaker@clipmaker" in day1[0] and "claude plugin marketplace update clipmaker" in day1[0]
              and "0.8.73" in day1[1] and "без его «да»" in day1[1])
        rec("«да» и вышла новая: пишет обе версии и как обновить; второй чат того же дня молчит без сети, назавтра напоминает снова",
            ok and same is None and day2 is not None and net.calls == 2, [day1, same, day2, net.calls])

        fresh()
        net = Net("0.8.68")
        same_ver = uc.notice(root, env("true"), "2027-01-02", net)
        fresh()
        off = Net(None)
        offline = [uc.notice(root, env("true"), "2027-01-02", off), uc.notice(root, env("true"), "2027-01-02", off)]
        rec("версия та же — молчит; сети нет — молчит и в тот же день больше не пробует (старт чата не ждёт дважды)",
            same_ver is None and offline == [None, None] and off.calls == 1, [same_ver, offline, off.calls])

        fresh()
        (data / uc.STATE).write_text("{битый", encoding="utf-8")
        rec("испорченный файл состояния не роняет проверку", uc.notice(root, env("true"), "2027-01-02", Net("0.8.73")) is not None)

        src = t / "remote.json"
        src.write_text(json.dumps({"name": "clipmaker", "version": "0.9.1"}), encoding="utf-8")
        rec("номер версии читается из plugin.json по адресу; нет файла — None",
            (uc.fetch_latest(src.as_uri()), uc.fetch_latest((t / "nope.json").as_uri())) == ("0.9.1", None))
        rec("адрес проверки — plugin.json публичной сборки на GitHub",
            uc.SOURCE == "https://raw.githubusercontent.com/nowoandi/clipmaker-release/main/.claude-plugin/plugin.json")

    # Хук: строка человеку — systemMessage, строка агенту — в конец additionalContext; сбой проверки подсказку не ломает.
    with tempfile.TemporaryDirectory() as t:
        pdir = Path(t) / "proekt"
        (pdir / "clip-memory").mkdir(parents=True)

        def hint(fake):
            saved_notice, saved_stdin = cap.update_check.notice, sys.stdin
            cap.update_check.notice = fake
            sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps({"cwd": str(pdir)}).encode("utf-8")), encoding="utf-8")
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    cap.cmd_hint(type("A", (), {"cwd": None})())
            finally:
                cap.update_check.notice, sys.stdin = saved_notice, saved_stdin
            try:
                return json.loads(out.getvalue())
            except ValueError:
                return {"raw": out.getvalue()}

        def boom(_root):
            raise RuntimeError("сеть упала странно")

        with_notice = hint(lambda _root: ("ЧЕЛОВЕКУ", "АГЕНТУ"))
        broken = hint(boom)
        ctx = with_notice.get("hookSpecificOutput", {}).get("additionalContext", "")
        rec("хук: новость о версии — systemMessage человеку и строка в конце подсказки агенту",
            with_notice.get("systemMessage") == "ЧЕЛОВЕКУ" and ctx.endswith("АГЕНТУ") and "это проект ролика" in ctx, with_notice)
        rec("хук: сбой проверки версии не ломает подсказку",
            "systemMessage" not in broken and "это проект ролика" in broken.get("hookSpecificOutput", {}).get("additionalContext", ""),
            broken)
    return res


# ── Быстрая полоса: заказ по готовым входам (31.10.2026) ──────────────────────────────────────
# Повод: «Тестовый заказ видео» (30.10.2026) за 48 минут дошёл до принятого ролика, собирая файлы для гейтов руками.
# Проверяем без сети и без трат: баланс Kie подменён, референсы заданы ссылками (заливки нет), ролики синтетические.

def tiny_png(path):
    import struct
    import zlib

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"\x80\x60\x40" * 4 for _ in range(4))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def order_checks(ffmpeg):
    import contextlib
    import io
    import os
    import clip_ledger
    import clip_order
    import gate_order
    import gate_preflight

    results = []

    def rec(desc, ok, detail=""):
        results.append((desc, ok, detail))

    def inproc(fn, script, *argv, balance=5000.0):
        buf, code = io.StringIO(), 0
        old_argv, old_bal = sys.argv, clip_ledger.kie_balance
        clip_ledger.kie_balance = lambda cfg: (balance, None)
        sys.argv = [script, *argv]
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                ret = fn()
            code = ret if isinstance(ret, int) else 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
        finally:
            sys.argv, clip_ledger.kie_balance = old_argv, old_bal
        return code, buf.getvalue()

    have_ff = bool(ffmpeg and Path(ffmpeg).exists())
    motion1 = "The woman dances a lively cumbia on the spot; locked-off camera, no cuts, her skirt swings once."
    scene2 = "Show her once from behind, standing in a plain light-grey studio with generous empty space above her head."
    video = {"model": "grok-imagine/image-to-video", "duration": 6, "aspect_ratio": "9:16", "resolution": "720p"}

    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        (root / "projects").mkdir()
        cfg = dict(lib.load_config(), new_project_root=str(root / "projects"), order_max_scenes=3)
        lib.write_json(root / "paths.json", cfg)
        keys = ("CLIPMAKER_CONFIG", "LOCALAPPDATA", "CLIP_PROJECT", "CLIPMAKER_STUDIO")
        old_env = {k: os.environ.get(k) for k in keys}
        os.environ["CLIPMAKER_CONFIG"] = str(root / "paths.json")
        os.environ["LOCALAPPDATA"] = str(root / "appdata")
        os.environ["CLIPMAKER_STUDIO"] = str(root / "appdata" / "ClipMaker")
        os.environ.pop("CLIP_PROJECT", None)
        tiny_png(root / "f1.png")

        def order_file(slug, scenes=None):
            d = {"name": "Заказ " + slug, "slug": slug, "video": video,
                 "refs": {"hero": "https://example.com/hero.jpg"},
                 "scenes": scenes or [
                     {"id": "S01", "motion": motion1, "frame": "f1.png", "refs": ["hero"]},
                     {"id": "S02", "scene": scene2, "motion": "She turns slowly to the camera and smiles once.",
                      "refs": ["hero"], "ref_only": True}]}
            lib.write_json(root / f"{slug}.json", d)
            return str(root / f"{slug}.json")

        def pj(pdir):
            return lib.read_json(lib.find_project_json(pdir))

        review_args = ["--light", "мягкий свет слева", "--camera", "средний план, горизонт ровный",
                       "--color", "тёплая палитра", "--physics", "поза устойчивая", "--composition", "фигура по центру"]
        try:
            code, out = run_py("clip_order.py", "init", "--order", order_file("ord-a"))
            pa = root / "projects" / "ord-a"
            mk = {n: lib.read_marker(pa, n, 0) for n in ("order-ok.json", "density-ok.json", "script-ok.json", "prompts-ok.json")}
            rec("init: проект заведён одной командой, гейты gate_order и gate_prompts пройдены, маркеры на месте",
                code == 0 and all(mk.values()) and mk["density-ok.json"].get("order") is True
                and mk["script-ok.json"].get("order") is True and pj(pa)["order"]["mode"] == "order"
                and (pa / "frames" / "S01.png").exists() and (pa / "clip-memory" / "00-brief.md").exists(), out)

            code, out = run_py("clip_order.py", "init", "--order", order_file("ord-bad", [{"id": "S01", "motion": ""}]))
            rec("init: сцена без текста движения — отказ до заведения папки",
                code != 0 and "нужны id и motion" in out and not (root / "projects" / "ord-bad").exists(), out)

            code, out = run_py("clip_order.py", "init", "--order", order_file("ord-big", [
                {"id": f"S0{i}", "scene": scene2, "motion": motion1, "refs": ["hero"]} for i in range(1, 5)]))
            rec("gate_order: 4 сцены при потолке order_max_scenes = 3 — это полный клип, заказом не заводится",
                code != 0 and "order_max_scenes" in out, out)

            base = pj(pa)
            c_cfg = lib.load_config()

            def probs(mut):
                p = json.loads(json.dumps(base))
                mut(p)
                return " | ".join(gate_order.problems_for(pa, p, c_cfg))

            rec("gate_order: мост Grok вместо Kie — претензия (заказ идёт через api)",
                "api" in probs(lambda p: p["video"].update(provider="bridge")))
            rec("gate_order: ссылка сцены на референс, которого нет в canon.refs — претензия",
                "не залит в canon.refs" in probs(lambda p: p["scenes"][0].update(refs=["ghost"])))
            rec("gate_order: video_refs на несуществующий файл (и не кадр сцены) — претензия; кадр сцены проекта допустим",
                "video_refs" in probs(lambda p: p["scenes"][0].update(video_refs=["anchors/none.png"]))
                and "video_refs" not in probs(lambda p: p["scenes"][0].update(video_refs=["frames/S02.png"])))
            sl = pa / "clip-memory" / "script"
            sl.mkdir(parents=True, exist_ok=True)
            lib.write_json(sl / "shotlist.json", {"form": "concept", "shots": []})
            rec("gate_order: проект с настоящим шот-листом (form не order) — отказ: лазейкой в обход гейтов быстрая полоса не станет",
                "полный клип" in probs(lambda p: None))
            (sl / "shotlist.json").unlink()
            rec("gate_order: без order.mode проект — не заказ",
                "не заказ" in probs(lambda p: p.pop("order")))

            # 31.10.2026, <проект>: 2 ролика по 10 с + 6 референсов R39 упёрлись в «80 с при потолке 60»:
            # потолки считают снимаемые сцены, кадры-референсы (ref_only) — свой потолок.
            g_cfg = dict(c_cfg, order_max_scenes=8, order_max_seconds=60, order_max_ref_scenes=12)

            def mix(n_shoot, n_ref, dur=10):
                def mut(p):
                    p["video"]["duration"] = dur
                    p["scenes"] = [dict({"id": f"S{i:02d}", "block": 1, "enabled": True, "refs": ["hero"],
                                         "scene": scene2, "motion": motion1}, **({"ref_only": True} if i > n_shoot else {}))
                                   for i in range(1, n_shoot + n_ref + 1)]
                return mut

            def probs_g(mut):
                p = json.loads(json.dumps(base))
                mut(p)
                return " | ".join(gate_order.problems_for(pa, p, g_cfg))

            rec("gate_order: 2 снимаемых по 10 с + 6 ref_only проходят потолки (<проект>); 12 референсов — граница, 13 — претензия",
                "order_max" not in probs_g(mix(2, 6)) and "order_max" not in probs_g(mix(2, 12))
                and "order_max_ref_scenes" in probs_g(mix(2, 13)))
            rec("gate_order: 7 снимаемых по 10 с = 70 с при потолке 60 — по-прежнему претензия, ref_only лазейкой не стали",
                "order_max_seconds" in probs_g(mix(7, 0)) and "order_max_seconds" in probs_g(mix(7, 5))
                and "order_max_scenes" in probs_g(mix(9, 0, dur=6)))
            rec("gate_order: все сцены ref_only — снимать нечего, претензия",
                "нет снимаемых сцен" in probs_g(mix(0, 3)))

            # 01.11.2026, раунд лица (<проект>): 4 портрета по 6 кр., видео нет. Без признака frames_only
            # заказ из одних кадров по-прежнему претензия (забытый ref_only не должен молча стать заказом без видео).
            def only_frames(mut):
                def m(p):
                    mix(0, 4)(p)
                    p["order"]["frames_only"] = True
                    for s in p["scenes"]:
                        s["motion"] = ""
                    mut(p)
                return m

            rec("gate_order: frames_only и одни кадры — нет претензии «нет снимаемых сцен»; у ref_only текст движения не нужен",
                probs_g(only_frames(lambda p: None)) == "")
            rec("gate_order: frames_only не пускает лишнего — 13 кадров всё равно упираются в order_max_ref_scenes",
                "order_max_ref_scenes" in probs_g(lambda p: (mix(0, 13)(p), p["order"].update(frames_only=True))))
            rec("gate_order: снимаемая сцена без текста движения — претензия и при frames_only (освобождение только у ref_only)",
                "нет текста движения" in probs_g(lambda p: (mix(1, 2)(p), p["order"].update(frames_only=True),
                                                            p["scenes"][0].update(motion=""))))

            # смета: кадра S02 ещё нет
            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pa))
            rec("estimate: кадров не хватает — печатает цену кадров (1 × 6 кр.), смета видео после них, budget.json не пишется",
                code == 0 and "S02" in out and "1 × 6 = 6 кр." in out
                and not (pa / "clip-memory" / "reports" / "budget.json").exists(), out)

            tiny_png(pa / "frames" / "S02.png")
            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pa))
            rec("estimate: кадры есть — расчёт 27 кр. за ролик, потолок 53 (ceil 27 × 1,94), без «да» budget.json не пишется",
                code == 0 and "потолок видео       : 53 кр." in out
                and not (pa / "clip-memory" / "reports" / "budget.json").exists(), out)

            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pa), "--ceiling", "10",
                               "--approve", "Да")
            rec("estimate: потолок меньше одной съёмки — отказ", code != 0 and "не покрывает" in out, out)

            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pa), "--takes", "1",
                               "--approve", "Да, заказывай")
            b = lib.read_json(pa / "clip-memory" / "reports" / "budget.json") if code == 0 else {}
            rec("estimate --approve: budget.json с потолком 27 (один дубль), словами Админа и снимком баланса 5000",
                code == 0 and b.get("verdict") == "OK" and b["motion"]["ceiling_credits"] == 27
                and b.get("approved_by") == "Да, заказывай" and b["kie_balance"]["credits"] == 5000.0
                and b["motion"]["model"] == video["model"], out)

            code, out = run_py("clip_order.py", "review", "--project", str(pa), "--scene", "S01")
            rec("review: принять кадр без описания пяти видов проверок нельзя (штамп)", code != 0 and "штамп" in out, out)
            code, out = run_py("clip_order.py", "review", "--project", str(pa), "--scene", "S01", *review_args,
                               "--admin-saw", "Согласен")
            code2, out2 = run_py("gate_frames.py", "--project", str(pa), "--only", "S01")
            rec("review: пять видов по фразе — разбор принимает gate_frames, sha1 кадра записан",
                code == 0 and code2 == 0, out + out2)

            code, out = inproc(gate_preflight.main, "gate_preflight.py", "--project", str(pa), "--provider", "api",
                               "--only", "S01")
            rec("предполёт после approve и разбора: проходит (ref_only-сцена S02 в партию не входит), маркер выдан",
                code == 0 and lib.read_marker(pa, "preflight-ok.json", 30) is not None, out)

            run_py("clip_order.py", "init", "--order", order_file("ord-c"))
            pc = root / "projects" / "ord-c"
            tiny_png(pc / "frames" / "S02.png")
            run_py("clip_order.py", "review", "--project", str(pc), "--scene", "S01", *review_args)
            code, out = inproc(gate_preflight.main, "gate_preflight.py", "--project", str(pc), "--provider", "api",
                               "--only", "S01")
            rec("предполёт без «да» Админа на смету: нет budget.json — стоп (деньги без согласия не тратятся)",
                code != 0 and lib.read_marker(pc, "preflight-ok.json", 30) is None, out)

            # scene.duration (01.11.2026, <проект>): планы цепочки заказывались на 7, 10 и 6 с при одной общей
            # длительности проекта; check останавливал каждый ролик, принимали с --ignore. Теперь секунды у сцены свои.
            def chain(*ds):
                def mut(p):
                    p["video"]["duration"] = 6
                    p["scenes"] = [{"id": f"S{i:02d}", "block": 1, "enabled": True, "refs": ["hero"], "scene": scene2,
                                    "motion": motion1, "duration": d} for i, d in enumerate(ds, 1)]
                return mut

            rec("scene.duration: цепочка 7 + 10 + 6 = 23 с проходит потолок секунд; 30 + 20 + 20 = 70 с — претензия с перечислением",
                "order_max" not in probs_g(chain(7, 10, 6))
                and "order_max_seconds" in probs_g(chain(30, 20, 20)) and "30 + 20 + 20" in probs_g(chain(30, 20, 20)))
            rec("scene.duration: 7,5 с и 0 с — претензия (нужны целые секунды), «семь» — тоже",
                "целые секунды" in probs_g(chain(7.5, 6)) and "целые секунды" in probs_g(chain(0, 6))
                and "не число" in probs_g(chain("семь", 6)))
            rec("scene.duration: модель с ценой за ролик (veo3_lite только 8 с) и сцена на 7 с — претензия таблицы цен",
                "motion_prices" in probs_g(lambda p: (chain(8, 7)(p), p["video"].update(model="veo3_lite")))
                and "motion_prices" not in probs_g(lambda p: (chain(8, 8)(p), p["video"].update(model="veo3_lite"))))

            run_py("clip_order.py", "init", "--order", order_file("ord-d", [
                {"id": "S01", "motion": motion1, "frame": "f1.png", "refs": ["hero"], "duration": 7},
                {"id": "S02", "motion": motion1, "frame": "f1.png", "refs": ["hero"], "duration": 10},
                {"id": "S03", "motion": motion1, "frame": "f1.png", "refs": ["hero"]}]))
            pd = root / "projects" / "ord-d"
            ordd = pj(pd) if (pd / "project.json").exists() or list(pd.glob("project*.json")) else {}
            ds = [s.get("duration") for s in ordd.get("scenes", [])]
            rec("init со scene.duration: у S01 7, у S02 10, у S03 нет поля (общая 6); t сцен [0,7] [0,10] [0,6], длина заказа 23 с",
                ds == [7, 10, None] and [s["t"][1] for s in ordd["scenes"]] == [7, 10, 6]
                and ordd["song"]["duration"] == 23 and lib.read_marker(pd, "order-ok.json", 0)["seconds"] == 23,
                str(ds))
            code, out = run_py("clip_order.py", "init", "--order", order_file("ord-e", [
                {"id": "S01", "motion": motion1, "frame": "f1.png", "refs": ["hero"], "duration": 7.5}]))
            rec("init: duration 7,5 с — отказ до заведения папки", code != 0 and "целые секунды" in out
                and not (root / "projects" / "ord-e").exists(), out)

            # Заказ только из кадров (01.11.2026, раунд лица): 4 портрета без motion и без ref_only на сценах.
            def frames_order(slug, scenes):
                lib.write_json(root / f"{slug}.json", {"name": "Лицо " + slug, "slug": slug, "frames_only": True,
                                                       "video": video, "scenes": scenes})
                return str(root / f"{slug}.json")

            portraits = [{"id": f"S0{i}", "scene": scene2} for i in range(1, 5)]
            code, out = run_py("clip_order.py", "init", "--order", frames_order("ord-f", portraits))
            pf = root / "projects" / "ord-f"
            pjf = pj(pf) if list(pf.glob("project*.json")) else {"scenes": [], "order": {}}
            mkf = lib.read_marker(pf, "order-ok.json", 0) or {}
            rec("init frames_only: 4 портрета без motion заведены; все сцены ref_only, order.frames_only, маркер order-ok без видео",
                code == 0 and [s.get("ref_only") for s in pjf["scenes"]] == [True] * 4
                and pjf["order"].get("frames_only") is True and mkf.get("scenes") == 0 and mkf.get("seconds") == 0
                and mkf.get("frames_only") is True and "только кадры" in out and "--approve не нужен" in out, out)

            code, out = run_py("clip_order.py", "init", "--order", frames_order("ord-g", [
                {"id": "S01", "scene": scene2}, {"id": "S02", "scene": scene2, "ref_only": False}]))
            rec("init frames_only: сцена с ref_only false — отказ до заведения папки (видео по такому заказу не снимается)",
                code != 0 and "frames_only" in out and not (root / "projects" / "ord-g").exists(), out)

            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pf))
            rec("estimate frames_only: кадров нет — 4 × 6 = 24 кр., про видео ни слова (ни потолка, ни баланса), budget.json не пишется",
                code == 0 and "4 × 6 = 24 кр." in out and "только из кадров" in out and "потолок" not in out
                and "баланс" not in out and not (pf / "clip-memory" / "reports" / "budget.json").exists(), out)

            for i in range(1, 5):
                tiny_png(pf / "frames" / f"S0{i}.png")
            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pf), "--approve", "Да")
            rec("estimate frames_only: кадры есть, --approve не пишет budget.json и говорит об этом, ошибки «нет снимаемых сцен» нет",
                code == 0 and "генерировать нечего" in out and "--approve здесь не нужен" in out
                and not (pf / "clip-memory" / "reports" / "budget.json").exists(), out)

            if have_ff:
                for sid in ("S01", "S02", "S03"):
                    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                                    "testsrc2=s=720x1280:d=1", "-frames:v", "1", str(pd / "frames" / f"{sid}.png")],
                                   capture_output=True)
            code, out = inproc(clip_order.main, "clip_order.py", "estimate", "--project", str(pd), "--takes", "1",
                               "--approve", "Да, заказывай цепочку")
            b = lib.read_json(pd / "clip-memory" / "reports" / "budget.json") if code == 0 else {"motion": {}}
            rec("estimate со scene.duration: 7 + 10 + 6 = 23 с × 4,5 = 103,5 кр., потолок 104; в budget.json секунды сцен, цены ролика нет",
                code == 0 and "всего 23 с" in out and b["motion"].get("ceiling_credits") == 104
                and b["motion"].get("durations") == {"S01": 7.0, "S02": 10.0, "S03": 6.0}
                and b["motion"].get("credits_per_clip") is None and b["motion"].get("credits_per_sec") == 4.5, out)
            for sid in ("S01", "S02", "S03"):
                run_py("clip_order.py", "review", "--project", str(pd), "--scene", sid, *review_args)
            code, out = inproc(gate_preflight.main, "gate_preflight.py", "--project", str(pd), "--provider", "api",
                               "--only", "S01,S02,S03")
            mkd = lib.read_marker(pd, "preflight-ok.json", 30) or {}
            rec("предполёт со scene.duration: партия до 103,5 кр. (7 + 10 + 6 с × 4,5), в маркере секунды каждой сцены",
                code == 0 and "до 103.5 кр." in out and mkd.get("durations") == {"S01": 7.0, "S02": 10.0, "S03": 6.0}, out)

            if have_ff:
                def mk_len(path, secs):
                    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i",
                                    str(pd / "frames" / "S01.png"), "-t", str(secs), "-vf", "scale=720:1280",
                                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], capture_output=True)
                (pd / "clips").mkdir(exist_ok=True)
                mk_len(pd / "clips" / "S01.mp4", 7)
                mk_len(pd / "clips" / "S02.mp4", 7)
                code, out = run_py("clip_order.py", "check", "--project", str(pd), "--only", "S01,S02")
                rec("check со scene.duration: ролик 7 с годится для S01 (заказано 7), для S02 (заказано 10) — «длина»",
                    code != 0 and "годится    S01" in out and "НЕ ГОДИТСЯ S02" in out and "при заказе 10 с" in out
                    and "годится    S01: 720x1280, 7.0" in out, out)

            rec("format_problems: 1280x720 при заказе 9:16, короткая длина и верный ролик",
                "формат" in " ".join(lib.format_problems(video, {"width": 1280, "height": 720, "duration": 6.0}))
                and "длина" in " ".join(lib.format_problems(video, {"width": 720, "height": 1280, "duration": 3.0}))
                and lib.format_problems(video, {"width": 720, "height": 1280, "duration": 6.0}) == [])

            key, _ = clip_ledger.project_key("C:/ClipMaker/projects/ord-a")
            os.environ["CLIP_PROJECT"] = str(pa)
            key_env, _ = clip_ledger.project_key("")
            os.environ.pop("CLIP_PROJECT", None)
            rec("книга расходов: ключ проекта — имя папки (путь приводится, пустой берётся из $CLIP_PROJECT, имя не трогается)",
                key == "ord-a" and key_env == "ord-a" and clip_ledger.project_key("pX")[0] == "pX")

            # KKT-02 (31.10.2026): записи под ключом-путём (прямые слэши, чужой родитель), именем и путём с обратными слэшами
            # читаются как один проект; чужой проект и этап кадров в видео-расход не попадают.
            for stage, spent, proj in (("shoot", 27.0, "C:/ClipMaker/projects/ord-a"), ("shoot", 18.0, "ord-a"),
                                       ("frames", 6.0, "C:\\ClipMaker\\projects\\ord-a"), ("shoot", 99.0, "ord-other")):
                clip_ledger.append({"kind": "spend", "project": proj, "stage": stage, "kie_spent": spent})
            code, out = run_py("clip_ledger.py", "report", "--project", "ord-a", "--project-dir", str(pa))
            rec("книга: предполёт читает записи под ключом-путём (видео 27 + 18 = 45, кадры и чужой проект не считаются)",
                gate_preflight.kie_spent_video({str(pa)}) == 45.0
                and gate_preflight.kie_spent_video({"ord-a", "ord-a", ""}) == 45.0
                and gate_preflight.kie_spent_video({"ord-nothing"}) == 0.0)
            rec("книга: report --project ord-a видит три записи под тремя написаниями ключа одной строкой отчёта, чужой проект не виден",
                code == 0 and "событий 3" in out and "shoot 45" in out and "frames 6" in out and "ord-other" not in out, out)

            if have_ff:
                def mk_clip(path, size):
                    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                                        "testsrc2=s=720x1280:d=1", "-frames:v", "1", str(pa / "frames" / "S01.png")],
                                       capture_output=True)
                    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i",
                                    str(pa / "frames" / "S01.png"), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                                    "-t", "6", "-vf", f"scale={size}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                                    "-c:a", "aac", "-shortest", str(path)], capture_output=True)
                    return r.returncode
                (pa / "clips").mkdir(exist_ok=True)
                mk_clip(pa / "clips" / "S01.mp4", "1280:720")
                code, out = run_py("clip_order.py", "check", "--project", str(pa))
                code2, out2 = run_py("clip_order.py", "accept", "--project", str(pa), "--scene", "S01",
                                     "--reason", "тест принятия", "--by", "Принимаем")
                rec("check: ролик 1280x720 при заказе 9:16 — не годится (формат), и принять его нельзя без --ignore",
                    code != 0 and "заказано 9:16" in out and code2 != 0 and "--ignore" in out2
                    and not lib.verdicts_path(pa).exists(), out + out2)
                mk_clip(pa / "clips" / "S01.mp4", "720:1280")
                code, out = run_py("clip_order.py", "check", "--project", str(pa))
                code2, out2 = run_py("clip_order.py", "accept", "--project", str(pa), "--scene", "S01",
                                     "--reason", "тест принятия: 9:16, кадр совпал", "--by", "Принимаем")
                v = lib.read_json(lib.verdicts_path(pa)) if lib.verdicts_path(pa).exists() else []
                rec("check и accept: ролик 720x1280, первый кадр совпал — годится; вердикт со словами Админа записан в verdicts.json",
                    code == 0 and code2 == 0 and len(v) == 1 and v[0]["scene_ok"] is True and v[0]["said"] == "Принимаем",
                    out + out2)

                # KKT-01 (31.10.2026): у сцены с video_refs первый кадр — справка, у сцены с одной картинкой — стоп
                import gate_conformance

                def still(name, src):
                    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src,
                                    "-frames:v", "1", str(pa / "frames" / name)], capture_output=True)

                still("other.png", "smptebars=s=720x1280")        # от testsrc2 кадра сцены: dist 105
                still("third.png", "mandelbrot=s=720x1280")       # от обоих далеко (121 и 108)
                subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i",
                                str(pa / "frames" / "other.png"), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                                "-t", "6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                                str(pa / "clips" / "S01.mp4")], capture_output=True)
                d_scene = gate_conformance.hamming(gate_conformance.ahash(ffmpeg, str(pa / "clips" / "S01.mp4"), seek=0),
                                                   gate_conformance.ahash(ffmpeg, str(pa / "frames" / "S01.png")))
                limit = int(lib.load_config().get("conformance_max_dist", 12))
                code, out = run_py("clip_order.py", "check", "--project", str(pa))
                code2, out2 = run_py("clip_order.py", "accept", "--project", str(pa), "--scene", "S01",
                                     "--reason", "тест: первый кадр не кадр сцены", "--by", "Принимаем")
                rec(f"check: одна картинка, первый кадр ролика не кадр сцены (dist {d_scene} > {limit}) — по-прежнему стоп, принять нельзя без --ignore",
                    d_scene > limit and code != 0 and "не совпал с заказанным" in out and code2 != 0 and "--ignore" in out2,
                    out + out2)

                pjf = lib.find_project_json(pa)
                pdata = lib.read_json(pjf)
                pdata["scenes"][0]["video_refs"] = ["frames/other.png"]
                lib.write_json(pjf, pdata)
                code, out = run_py("clip_order.py", "check", "--project", str(pa))
                code2, out2 = run_py("clip_order.py", "accept", "--project", str(pa), "--scene", "S01",
                                     "--reason", "тест: первый кадр совпал с картинкой из video_refs", "--by", "Принимаем")
                rec("check и accept: у сцены video_refs первый кадр совпал с картинкой из списка — годится, справка называет картинку, принять можно без --ignore",
                    code == 0 and "годится" in out and "справка: первый кадр совпал с frames/other.png" in out and code2 == 0, out + out2)

                pdata["scenes"][0]["video_refs"] = ["frames/third.png"]
                lib.write_json(pjf, pdata)
                code, out = run_py("clip_order.py", "check", "--project", str(pa))
                rec("check: у сцены video_refs первый кадр далёк от кадра сцены и от всех картинок — не стоп, справка с минимумом и словом «глазами»",
                    code == 0 and "годится" in out and "справка: первый кадр ближе всего к" in out and "глазами" in out, out)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    return results


# ── Ремейк по референсу (22.11.2026, метод OpenMotion) ───────────────────────────────────────
# Без сети и без трат: референс синтетический (три заливки), дубли — синтетические ролики 24 к/с.

def remake_checks(ffmpeg):
    res = []
    if not ffmpeg or not Path(ffmpeg).exists():
        return res

    def run(*argv):
        r = subprocess.run([PY, str(HERE / "remake.py"), *argv], capture_output=True, encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    def ff(*argv):
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *argv], check=True)

    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        ff("-f", "lavfi", "-i", "testsrc2=s=360x640:d=1.5:r=30", "-f", "lavfi", "-i", "color=c=red:s=360x640:d=2:r=30",
           "-f", "lavfi", "-i", "color=c=blue:s=360x640:d=2:r=30", "-f", "lavfi", "-i", "sine=f=440:d=5.5",
           "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "3:a",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(root / "ref.mp4"))
        code, out = run("read", "--video", str(root / "ref.mp4"), "--slug", "rm-test", "--root", str(root), "--no-speech")
        pdir = root / "rm-test"
        rj = pdir / "remake" / "reference.json"
        ref = lib.read_json(rj) if rj.exists() else {}
        res.append(("ремейк: read находит обе склейки (1,5 и 3,5 с) и пишет листы кадров",
                    code == 0 and ref.get("cuts_draft") == [1.5, 3.5]
                    and (pdir / "remake" / "sheets" / "cut02.jpg").exists(), out))
        code, out = run("read", "--video", str(root / "ref.mp4"), "--slug", "Ремейк", "--root", str(root))
        res.append(("ремейк: slug не латиницей — стоп (R25)", code == 2 and "slug" in out, out))
        code, out = run("check", "--project", str(pdir))
        res.append(("ремейк: пустой разбор не проходит гейт", code == 2 and "rights" in out and "R01: role" in out, out))

        mp = pdir / "remake" / "motion.json"
        m = lib.read_json(mp)
        m.update(rights="reference", rights_note="чужой ролик: берём только ритм, лица и звук не берём",
                 idea="три удара цвета подряд на сильную долю", hook="тестовая таблица сразу, без вступления",
                 sound={"decision": "silent", "note": "тест"}, keep=["тайминг склеек 1,5 и 3,5 секунды"],
                 replace=["заливки заменяем на кадры кафе"])
        for i, sh in enumerate(m["shots"]):
            sh.update(role=("hook", "build", "payoff")[i], framing="общий план по центру", camera="статика, без движения",
                      action="заливка цветом целиком", ours="наш кадр с героиней вместо заливки",
                      take="S01" if i < 2 else "S02")
        m["takes"] = [{"id": "S01", "scene": "героиня за стойкой кафе", "motion": "медленно поворачивает голову", "duration": 6},
                      {"id": "S02", "scene": "чашка на стойке крупно", "motion": "пар поднимается над чашкой", "duration": 6}]
        lib.write_json(mp, m)

        def variant(patch):
            mm = json.loads(json.dumps(m))
            patch(mm)
            lib.write_json(mp, mm)
            c, o = run("check", "--project", str(pdir))
            lib.write_json(mp, m)
            return c, o

        c, o = variant(lambda mm: mm["sound"].update(decision="reference"))
        res.append(("ремейк: звук оригинала у чужого ролика — стоп", c == 2 and "звук оригинала не наш" in o, o))
        c, o = variant(lambda mm: mm["shots"][1].update(start=1.8))
        res.append(("ремейк: дыра между планами — стоп", c == 2 and "дыра" in o, o))
        c, o = variant(lambda mm: mm["shots"][0].update(role="build"))
        res.append(("ремейк: первый план не крючок — стоп", c == 2 and "крючок" in o, o))
        c, o = variant(lambda mm: mm["takes"][0].update(duration=3))
        res.append(("ремейк: два плана не влезают в дубль 3 с — стоп", c == 2 and "а дубль 3" in o, o))

        code, out = run("order", "--project", str(pdir))
        res.append(("ремейк: order без check — стоп", code == 2 and "сначала remake.py check" in out, out))
        code, out = run("check", "--project", str(pdir))
        ok_check = code == 0 and (pdir / "remake" / "MOTION.md").exists()
        res.append(("ремейк: заполненный разбор проходит и пишет MOTION.md", ok_check, out))
        code, out = run("order", "--project", str(pdir))
        order = lib.read_json(pdir / "remake" / "order.json") if code == 0 else {}
        res.append(("ремейк: заказ для быстрой полосы — два дубля, формат 9:16 как у референса",
                    code == 0 and [s["id"] for s in order.get("scenes", [])] == ["S01", "S02"]
                    and order["video"]["aspect_ratio"] == "9:16", out))

        (pdir / "clips").mkdir(exist_ok=True)
        ff("-f", "lavfi", "-i", "testsrc=s=360x640:d=6:r=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(pdir / "clips" / "S01.mp4"))
        ff("-f", "lavfi", "-i", "color=c=green:s=360x640:d=6:r=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(pdir / "clips" / "S02.mp4"))
        code, out = run("assemble", "--project", str(pdir))
        got = lib.probe_clip(ffmpeg, pdir / "final" / "remake.mp4") or {}
        cmp_ = lib.probe_clip(ffmpeg, pdir / "final" / "compare.mp4") or {}
        res.append(("ремейк: монтаж по таймингу оригинала — длина 5,5 с (дубли 24 к/с не теряют кадры), сравнение вдвое шире",
                    code == 0 and abs((got.get("duration") or 0) - 5.5) < 0.05 and cmp_.get("width") == 2 * got.get("width", -1)
                    and "черновой" in out, out))
        m["sound"]["decision"] = "own"
        lib.write_json(mp, m)
        code, out = run("assemble", "--project", str(pdir))
        res.append(("ремейк: звук own без --audio — стоп", code == 2 and "--audio" in out, out))
    return res


# ── бесконечная поездка кодом (endless_ride.py, 29.12.2026) ───────────────────────────────────────────────
# Повод: сцена из поста Олега Парса (t.me/olegparsart/1792), Админ 29.12.2026: «давай проверим и интегрируем».
# Chrome здесь не нужен: проверяются отказы до запуска сцены, петля звука и счёт движения вне силуэта машины.
def endless_ride_checks():
    import wave
    import numpy as np
    import endless_ride as er
    res = []
    code, out = run_py("endless_ride.py", "--out", "x.mp4", "--camera", "front", "--light", "night", "stills")
    res.append(("поездка: ночью камера спереди — стоп (фары в объектив)", code == 2 and "фары" in out, out))
    code, out = run_py("endless_ride.py", "--out", "x.mp4", "--loop", "6.02", "stills")
    res.append(("поездка: петля не в целое число кадров — стоп (иначе шов)", code == 2 and "не целое число кадров" in out, out))
    code, out = run_py("endless_ride.py", "--out", "x.mp4", "--speed", "200", "stills")
    res.append(("поездка: скорость вне 40–140 км/ч — стоп", code == 2 and "км/ч" in out, out))
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "e.wav"
        er.write_engine(wav, 6.0, 12.0, 80.0, 1)
        with wave.open(str(wav)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)[:, 0].astype(float)
        n = 6 * er.SR
        step = np.abs(np.diff(x))
        res.append(("поездка: звук мотора повторяется с петлёй и не щёлкает на стыке",
                    len(x) == 2 * n and np.array_equal(x[:n], x[n:]) and step[n - 2:n + 1].max() <= np.percentile(step, 99.5),
                    f"{len(x)} {step[n - 2:n + 1].max()} {np.percentile(step, 99.5)}"))
    a = np.zeros((100, 100), np.float32)
    b = a.copy()
    b[40:60, 40:60] = 255            # «машина» дёрнулась
    hero = np.zeros((100, 100), bool)
    hero[35:65, 35:65] = True
    still = er.world_motion(a, b, hero)
    b[0:10, :] = 255                 # проехал столб
    moved = er.world_motion(a, b, hero)
    res.append(("поездка: движение считается вне силуэта машины — тряска не в счёт, проехавший столб в счёт",
                still == 0.0 and moved > er.MOTION_MIN, f"{still} {moved}"))
    return res


# ── свет кодом поверх монтажа (R41, 27.11.2026) ───────────────────────────────────────────────
# Повод: шаг light_fx.py. Браузер и ffmpeg здесь не нужны: проверяется счёт (удары, склейки, диск) и то, что
# правило «слой только прибавляет свет» записано в странице-движке, а не оставлено сцене проекта.
def light_fx_checks():
    import numpy as np
    import light_fx as fx
    res = []
    t = np.arange(0, 6, 0.01)
    low = np.full(len(t), 0.1)
    for k in (1.0, 1.5, 2.0, 2.2, 4.0):
        low[(t >= k) & (t < k + 0.12)] = 0.9
    kicks = fx.kicks_of(low, t)
    res.append(("свет: удары бочки находятся по росту низа; удар через 0,2 с после соседнего не считается",
                len(kicks) == 4 and all(min(abs(k - w) for k in kicks) < 0.02 for w in (1.0, 1.5, 4.0)), kicks))
    diffs = np.full(421, 2.0)
    diffs[135], diffs[244], diffs[352] = 43.0, 18.6, 47.7
    cuts = fx.snap_cuts(diffs, [4.537, 8.144, 11.75], 30.0)
    res.append(("свет: секунда склейки привязывается к кадру со скачком картинки (8,144 с — кадр 245, а не 244)",
                cuts == [0, 136, 245, 353], cuts))
    res.append(("свет: монтаж без склеек — один план", fx.snap_cuts(diffs, [], 30.0) == [0], ""))
    yy, xx = np.mgrid[0:400, 0:400]
    img = np.zeros((400, 400, 3), np.float32)
    img[:] = (16, 43, 90)
    img[np.hypot(xx - 205.3, yy - 150.6) < 80] = (240, 222, 205)
    img[np.hypot(xx - 230, yy - 250) < 60] = (40, 28, 22)
    f = fx.fit_disc(*fx.disc_edge(img, 200, 155, 78), 200, 155, 78)
    res.append(("свет: диск, снизу закрытый головой, находится с точностью до пикселя",
                bool(f) and abs(f[0] - 205.3) < 1 and abs(f[1] - 150.6) < 1 and abs(f[2] - 80) < 1.5, f))
    k = np.arange(60, dtype=float)
    par = 0.01 * k * k - 0.3 * k + 5
    res.append(("свет: сглаживание пути не искажает плавное движение", float(np.abs(fx.smooth(par) - par).max()) < 1e-6, ""))
    page = (HERE / "light_fx.html").read_text(encoding="utf-8")
    res.append(("свет: страница-движок сама кладёт свет «экраном» и принимает сцену и данные по меткам",
                "1.0 - (1.0-base)*(1.0-fx)" in page and "/*SCENE*/" in page and "/*CTX*/null" in page, ""))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "m.mp4").write_bytes(b"x")
        (root / "s.js").write_text("const SCENE = {};", encoding="utf-8")
        lib.write_json(root / "p.json", {"master": "m.mp4", "scene": "s.js", "out": "m.mp4"})
        code, out = run_py("light_fx.py", "--plan", str(root / "p.json"), "render")
        res.append(("свет: запись поверх монтажа — стоп", code == 2 and "не перезаписывается" in out, out))
        lib.write_json(root / "p.json", {"master": "none.mp4", "scene": "s.js", "out": "o.mp4"})
        code, out = run_py("light_fx.py", "--plan", str(root / "p.json"), "render")
        res.append(("свет: план без файла монтажа — стоп", code == 2 and "нет файла" in out, out))
    # Готовую сцену копируют в проект вместе с примером плана (0.8.46, вторая сцена — гроза): пример обязан читаться,
    # называть именно свою сцену и не писать поверх монтажа, а сцена — отдавать движку все три свои части.
    fx_dir, bad = HERE.parent / "shared" / "fx", []
    scenes = sorted(fx_dir.glob("*.scene.js"))
    for scene in scenes:
        example = fx_dir / scene.name.replace(".scene.js", ".plan.example.json")
        try:
            plan = json.loads(example.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            bad.append(f"{example.name}: {e}")
            continue
        if plan.get("scene") != scene.name or not plan.get("master") or not plan.get("out") or plan["out"] == plan["master"]:
            bad.append(f"{example.name}: поля master, scene, out")
        text = scene.read_text(encoding="utf-8")
        if not all(part in text for part in ("const SCENE", "source:", "light:", "uniforms(")):
            bad.append(f"{scene.name}: нет source, light или uniforms")
    res.append(("свет: у каждой готовой сцены есть читаемый пример плана, который называет её",
                bool(scenes) and not bad, bad or "в shared/fx нет сцен"))
    # Сторож (0.8.47). Повод: 27.11.2026 съёмка встала насовсем, и остановить её пришлось руками. Браузер здесь не нужен:
    # проверяется сам сторож и то, что остановка убирает обрывок ролика вместе с паспортом прошлой удачной съёмки.
    import threading
    import time
    fired, quiet, hit = [], [], threading.Event()
    dog = fx.Watchdog(0.2, lambda what, idle: (fired.append((what, idle)), hit.set()))
    dog.beat("кадр 7 из 10: страница")
    hit.wait(3)
    dog.stop()
    res.append(("свет: сторож срабатывает, когда шаг стоит дольше предела, и называет этот шаг",
                len(fired) == 1 and fired[0][0] == "кадр 7 из 10: страница" and fired[0][1] > 0.2, fired))
    dog = fx.Watchdog(0.8, lambda what, idle: quiet.append(what))
    for k in range(10):
        dog.beat(f"кадр {k}")
        time.sleep(0.05)
    dog.stop()
    time.sleep(1.0)
    res.append(("свет: сторож молчит, пока шаги сменяются, и после остановки", not quiet, quiet))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "o.mp4").write_bytes(b"x" * 48)
        (root / "o.light-fx.json").write_text('{"ok": true}', encoding="utf-8")
        # setup_io как в main() light_fx: без него в канале cp1252 кириллица уходит кодами \uXXXX, и тест падал
        # не из-за сторожа, а из-за окружения (25.12.2026, без PYTHONUTF8).
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import light_fx as fx; "
                "fx.lib.setup_io(); fx.abort_stalled('кадр 3 из 9: кодер', 130.0, {'out': Path(sys.argv[2]) / 'o.mp4'})")
        r = subprocess.run([PY, "-c", code, str(HERE), str(root)], capture_output=True, encoding="utf-8", errors="replace")
        res.append(("свет: вставшая съёмка — стоп с кодом 2, шаг назван, обрывок ролика и старый паспорт убраны",
                    r.returncode == 2 and "кадр 3 из 9: кодер" in (r.stderr or "") and not (root / "o.mp4").exists()
                    and not (root / "o.light-fx.json").exists(), (r.stdout or "") + (r.stderr or "")))
    # Общая папка кадров (28.11.2026). Повод: две сессии на одном монтаже — съёмка одной стёрла кадры, по которым шли
    # stills другой. Съёмка кадры больше не стирает; здесь проверяется уборка по простою и то, что раскладка становится
    # общей одним переименованием, а опоздавшая сессия чужую готовую папку не трогает.
    import os
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, hours in (("old", 30), ("fresh", 1), ("mine", 30)):
            (root / name).mkdir()
            (root / name / "used").write_text("x", encoding="utf-8")
            past = time.time() - hours * 3600
            os.utime(root / name / "used", (past, past))
        gone = fx.purge_frames(root, keep="mine")
        res.append(("свет: кадры монтажа убираются после суток простоя; свежие и те, что нужны сейчас, остаются",
                    gone == ["old"] and not (root / "old").exists() and (root / "fresh").exists() and (root / "mine").exists(), gone))
        first, late, cache = root / "abc.part-1", root / "abc.part-2", root / "abc"
        for part, n in ((first, 3), (late, 9)):
            part.mkdir()
            lib.write_json(part / "frames.json", {"frames": n})
        fx.settle_frames(first, cache)
        fx.settle_frames(late, cache)
        res.append(("свет: раскладка кадров становится общей переименованием; опоздавшая сессия берёт готовую папку",
                    not first.exists() and not late.exists() and lib.read_json(cache / "frames.json")["frames"] == 3, ""))
    # Готовые маски (поле плана masks, 28.11.2026). Повод: ключ по цвету теряет небо, тёплое от взрыва; маску «что перед
    # небом» теперь можно принести готовой. Здесь — то, что обязано остановить съёмку ДО неё: масок не столько, сколько
    # кадров, маска не в размер кадра, маски другого монтажа, сцена ждёт маску, которой в плане нет.
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mdir = root / "masks"
        mdir.mkdir()
        for i in range(3):
            Image.new("L", (8, 12), 255).save(mdir / f"{i:05d}.png")
        good = fx.masks_problem(mdir, range(3), 8, 12, 3)
        res.append(("свет: маски в размер кадра и по числу кадров принимаются", good is None, good))
        few = fx.masks_problem(mdir, range(4), 8, 12, 4)
        res.append(("свет: масок меньше, чем кадров, — стоп, названы оба числа",
                    bool(few) and "масок 3" in few and "кадров в монтаже 4" in few, few))
        Image.new("L", (8, 10), 255).save(mdir / "00001.png")
        size = fx.masks_problem(mdir, range(3), 8, 12, 3)
        res.append(("свет: маска не в размер кадра — стоп, назван кадр и оба размера",
                    bool(size) and "кадра 1" in size and "8x10" in size and "8x12" in size, size))
        one = fx.masks_problem(mdir, [2], 8, 12)
        res.append(("свет: для отдельных кадров (stills) сверяются только их маски", one is None, one))
        lib.write_json(mdir / "masks.json", {"master_sha1": "aaa"})
        alien = fx.masks_problem(mdir, [2], 8, 12, None, "bbb")
        res.append(("свет: маски, снятые с другого монтажа, — стоп", bool(alien) and "другого монтажа" in alien, alien))
        (root / "m.mp4").write_bytes(b"x")
        (root / "s.js").write_text("const SCENE = {};", encoding="utf-8")
        lib.write_json(root / "p.json", {"master": "m.mp4", "scene": "s.js", "out": "o.mp4", "masks": "nowhere"})
        code, out = run_py("light_fx.py", "--plan", str(root / "p.json"), "render")
        res.append(("свет: в плане masks, а папки масок нет — стоп", code == 2 and "нет папки масок" in out, out))
        (root / "s.js").write_text("const SCENE = { source: `vec4 source(vec3 c, vec2 p){ return vec4(c, maskAt(p)); }` };",
                                   encoding="utf-8")
        lib.write_json(root / "p.json", {"master": "m.mp4", "scene": "s.js", "out": "o.mp4"})
        code, out = run_py("light_fx.py", "--plan", str(root / "p.json"), "render")
        res.append(("свет: сцена читает маску, а в плане нет поля masks — стоп", code == 2 and "maskAt" in out, out))
    res.append(("свет: маска, упомянутая в комментарии сцены, чтением не считается",
                not fx.scene_reads_mask("// maskAt(p) здесь не нужен\nfloat k = 1.0;") and fx.scene_reads_mask("float k = maskBlur (p, 1.0);"), ""))
    res.append(("свет: страница-движок даёт сцене готовую маску кадра (uMask, maskAt, maskBlur)",
                all(s in page for s in ("uniform sampler2D uMask", "float maskAt(vec2 p)", "float maskBlur(vec2 p, float lod)",
                                        "(i, src, amount, maskSrc)")), ""))
    # Готовая сцена, которая читает маску (storm-mask.scene.js, 28.11.2026). Пример плана копируют в проект как есть,
    # а без поля masks движок такую сцену не снимает: пример обязан это поле называть.
    def example_masks(scene):
        try:
            return json.loads((fx_dir / scene.name.replace(".scene.js", ".plan.example.json")).read_text(encoding="utf-8")).get("masks")
        except (OSError, ValueError):
            return None
    masked = [s for s in scenes if fx.scene_reads_mask(s.read_text(encoding="utf-8"))]
    silent = [s.name for s in masked if not example_masks(s)]
    res.append(("свет: готовая сцена, которая читает маску, называет в примере плана папку масок",
                bool(masked) and not silent, silent or "в shared/fx нет сцены, читающей маску"))
    # Маски неба из карты глубины (light_fx_mask.py, 28.11.2026). Модель и onnxruntime здесь не нужны: проверяется счёт
    # (размер входа, порог) и главное правило — без файла модели скрипт ничего не скачивает, а называет файл, источник,
    # размер и лицензию и останавливается.
    import light_fx_mask as mk
    res.append(("маска: вход модели кратен 14, короткая сторона — заданная и не больше самого кадра",
                mk.model_input(1080, 1920, 1036) == (1036, 1848) and mk.model_input(1080, 1920, 518) == (518, 924)
                and mk.model_input(1920, 1080, 1036) == (1848, 1036) and mk.model_input(720, 1280, 1036) == (714, 1274), ""))
    depth = np.zeros((8, 6), np.float32)
    depth[4:] = 3.0
    sky = mk.sky_mask(depth, 60, 80)
    res.append(("маска: глубина ноль — небо (белое), всё остальное — перед небом (чёрное), маска в размер кадра",
                sky.shape == (80, 60) and sky.dtype == np.uint8 and int(sky[10, 30]) == 255 and int(sky[70, 30]) == 0, sky.shape))
    keep = os.environ.get("CLIPMAKER_DEPTH_MODEL")
    os.environ["CLIPMAKER_DEPTH_MODEL"] = "env.onnx"
    order = (mk.model_path("cli.onnx"), mk.model_path(None))
    if keep is None:
        del os.environ["CLIPMAKER_DEPTH_MODEL"]
    else:
        os.environ["CLIPMAKER_DEPTH_MODEL"] = keep
    res.append(("маска: файл модели — сначала ключ --model, потом переменная CLIPMAKER_DEPTH_MODEL",
                order == (Path("cli.onnx"), Path("env.onnx")), order))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "m.mp4").write_bytes(b"x")
        lib.write_json(root / "p.json", {"master": "m.mp4", "scene": "s.js", "out": "o.mp4", "masks": "masks"})
        code, out = run_py("light_fx_mask.py", "--plan", str(root / "p.json"), "--model", str(root / "none.onnx"))
        res.append(("маска: файла модели нет — стоп; названы файл, источник, размер и лицензия, ничего не скачано",
                    code == 2 and all(s in out for s in ("onnx/model.onnx", "huggingface.co/onnx-community/depth-anything-v2-small",
                                                         "94,5 МБ", "Apache-2.0", "не скачивается"))
                    and not (root / "none.onnx").exists() and not (root / "masks").exists(), out))
        lib.write_json(root / "p.json", {"master": "m.mp4", "scene": "s.js", "out": "o.mp4"})
        code, out = run_py("light_fx_mask.py", "--plan", str(root / "p.json"), "--model", str(root / "none.onnx"))
        res.append(("маска: в плане нет поля masks — стоп", code == 2 and "нет поля masks" in out, out))
    return res


# ── Сверка роликов со сценой (R31): пустая сверка и перерисованный первый кадр (29.11.2026) ──
# Картинки собираются из матриц 16x16, поэтому расстояние отпечатков задаётся числом бит, а не «примерно».

def conformance_checks(ffmpeg):
    res = []
    if not ffmpeg or not Path(ffmpeg).exists():
        return res
    import random
    import gate_conformance as g

    def pattern(seed):
        cells = [1] * 128 + [0] * 128
        random.Random(seed).shuffle(cells)
        return cells

    def flip(src, k, seed):
        # Отличается ровно k битами (k чётное): светлых и тёмных поровну, порог по среднему не плывёт.
        r = random.Random(seed)
        out = list(src)
        for value in (1, 0):
            for i in r.sample([i for i, v in enumerate(src) if v == value], k // 2):
                out[i] = 1 - value
        return out

    def ff(*argv):
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *argv], check=True)

    def png(path, cells):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".raw")
        tmp.write_bytes(bytes(200 if v else 40 for v in cells))
        ff("-f", "rawvideo", "-pix_fmt", "gray", "-s", "16x16", "-i", str(tmp),
           "-vf", "scale=320:320:flags=neighbor", "-frames:v", "1", str(path))
        tmp.unlink()

    def mp4(path, cells):
        still = path.with_suffix(".src.png")
        png(still, cells)
        ff("-loop", "1", "-i", str(still), "-t", "0.5", "-r", "24", "-c:v", "libx264", "-crf", "12",
           "-pix_fmt", "yuv420p", str(path))
        still.unlink()

    kie = "grok-imagine/image-to-video"
    a, b = pattern(1), pattern(2)
    redrawn = flip(a, 20, 3)      # тот же кадр, перерисованный моделью: 20 бит от своего

    with tempfile.TemporaryDirectory() as t:
        made = []

        def project(frames, clips, srcs=None, model=None, takes=None, extra=None, verdicts=False):
            root = Path(t) / f"p{len(made)}"
            made.append(root)
            srcs = srcs or list(clips)
            sources = {s: {"desc": "тест", **(extra or {}).get(s, {})} for s in srcs}
            lib.write_json(root / "clip-memory" / "script" / "shotlist.json",
                           {"shots": [{"id": s, "src": s} for s in srcs], "sources": sources})
            for name, cells in frames.items():
                png(root / "frames" / f"{name}.png", cells)
            for name, cells in (takes or {}).items():
                png(root / "frames" / "_takes" / f"{name}.png", cells)
            (root / "clips").mkdir(parents=True)
            for name, cells in clips.items():
                mp4(root / "clips" / f"{name}.mp4", cells)
            if model:
                (root / "clips" / "tasks.jsonl").write_text(
                    "".join(json.dumps({"scene": n, "model": model}) + "\n" for n in clips), encoding="utf-8")
            if verdicts:
                lib.write_json(root / "clips" / "verdicts.json",
                               [{"clip": f"{n}.mp4", "verdict": "accept", "scene_ok": True, "reason": "тест"}
                                for n in clips])
            return root

        def case(desc, root, argv, code_want, frags=(), marker_want=None, absent=()):
            # Перед каждым прогоном лежит маркер прежней проверки: не прошедший целиком не вправе его оставить.
            lib.write_marker(root, "conformance-ok.json", {"gate": "conformance", "stale": True})
            code, out = run_py("gate_conformance.py", "--project", str(root), *argv)
            mpath = root / ".gates" / "conformance-ok.json"
            fresh = mpath.exists() and not lib.read_json(mpath).get("stale")
            stale = mpath.exists() and not fresh
            want = (code_want == 0) if marker_want is None else marker_want
            ok = (code == code_want and all(f in out for f in frags) and not any(f in out for f in absent)
                  and fresh == want and not stale)
            res.append((desc, ok, f"код {code}, новый маркер {fresh}, старый остался {stale}: {out}"))

        batch = ["--verdicts-optional"]
        two = {"S01": a, "S02": b}

        # 1. пустая сверка
        renamed = project(two, two)
        lib.write_json(renamed / "clip-memory" / "script" / "shotlist.json",
                       {"shots": [{"id": "S01", "src": "P1"}, {"id": "S02", "src": "P2"}],
                        "sources": {"P1": {"desc": "т"}, "P2": {"desc": "т"}}})
        case("сверка: src P1/P2 против файлов S01/S02 после партии — «сверено 0 из 2», отказ, старый маркер снят",
             renamed, batch, 2, ["сверено 0 из 2", "S01.mp4, S02.mp4"])
        case("сверка: тот же разнобой в итоговом прогоне — отказ, названы источники без ролика",
             renamed, [], 2, ["P1, P2: нет clips", "S01.mp4"])
        part = project(two, {"S01": a}, srcs=["S01", "S02"], verdicts=True)
        case("сверка: часть партии (S02 ещё не снят) с --verdicts-optional — проходит, но маркера монтажа нет",
             part, batch, 0, ["ЧАСТЬ ПАРТИИ", "S02"], marker_want=False)
        case("сверка: та же часть партии в итоговом прогоне с вердиктами — отказ",
             part, [], 2, ["S02: нет clips"])
        case("сверка: все источники сняты и совпали — маркер записан",
             project(two, two, verdicts=True), [], 0, ["2/2", "Монтаж разрешён"])
        case("сверка: ролик есть, заказанного кадра нет — отказ и после партии",
             project({}, {"S01": a}), batch, 2, ["не с чем сравнить"])
        case("сверка: источник без ролика с причиной no_compare — проходит, причина напечатана, «без машинной сверки 1»",
             project({"S01": a}, {"S01": a}, srcs=["S01", "T1"], extra={"T1": {"no_compare": "титр рисует монтаж"}},
                     verdicts=True), [], 0, ["титр рисует монтаж", "без машинной сверки 1"])
        case("сверка: no_compare без причины словами (true) не действует — отказ",
             project({"S01": a}, {"S01": a}, srcs=["S01", "T1"], extra={"T1": {"no_compare": True}},
                     verdicts=True), [], 2, ["T1: нет clips"])
        sheet = project({"S01": a}, {"S01": a, "T1": b}, extra={"T1": {"no_compare": "сток, кадра нет"}})
        code, out = run_py("gate_conformance.py", "--project", str(sheet), "--verdicts-optional", "--sheet")
        page = sheet / "clips" / "_review" / "contact-sheet-01.jpg"
        res.append(("сверка: источник без заказанного кадра (no_compare) не ломает общий лист «заказано / снято»",
                    code == 0 and page.exists() and "contact-sheet-01.jpg" in out, out))
        case("сверка: дубль S01_v2 без своего кадра сравнивается с frames/S01.png",
             project({"S01": a}, {"S01_v2": a}), batch, 0, ["1/1"], marker_want=False)
        case("сверка: перепутанные ролики — отказ, старый маркер снят",
             project(two, {"S01": b, "S02": a}), batch, 2, ["это кадр «S02»"])

        # 1а. монтаж открывает только приёмка (11.12.2026, «Hotel»: единственный источник
        # снят по референсам, вердиктов нет, а гейт написал «Монтаж разрешён» при accept 0)
        by_refs = {"T1": {"no_compare": "режим референсов, стартового кадра нет"}}
        accept_other = [{"clip": "S09.mp4", "verdict": "accept", "scene_ok": True, "reason": "тест"}]
        case("сверка: после партии все ролики сняты и совпали, вердиктов нет — проходит, маркера монтажа нет",
             project(two, two), batch, 0, ["ПРОВЕРКА ПОСЛЕ ПАРТИИ", "2/2"], marker_want=False,
             absent=["Монтаж разрешён"])
        case("сверка: после партии единственный источник no_compare, вердиктов нет — маркера монтажа нет",
             project({}, {"T1": a}, extra=by_refs), batch, 0, ["без машинной сверки 1"], marker_want=False,
             absent=["Монтаж разрешён"])
        unseen = project({}, {"T1": a}, extra=by_refs)
        lib.write_json(unseen / "clips" / "verdicts.json", [])
        case("сверка: итоговый прогон, источник no_compare, verdicts.json пустой — отказ «ни одного accept»",
             unseen, [], 2, ["ни одного accept"])
        lib.write_json(unseen / "clips" / "verdicts.json", accept_other)
        case("сверка: источник no_compare с роликом, accept есть только по другому ролику — отказ, источник назван",
             unseen, [], 2, ["T1: машина этот ролик не сверяла"])
        case("сверка: источник no_compare с роликом и своим accept — маркер записан",
             project({}, {"T1": a}, extra=by_refs, verdicts=True), [], 0,
             ["без машинной сверки 1", "Монтаж разрешён"])
        rejected = project(two, two)
        lib.write_json(rejected / "clips" / "verdicts.json",
                       [{"clip": "S01.mp4", "verdict": "reject", "scene_ok": True, "reason": "тест"}])
        case("сверка: все ролики совпали, но в вердиктах только reject — отказ «ни одного accept»",
             rejected, [], 2, ["ни одного accept"])

        # 2. перерисованный первый кадр
        good = project(two, {"S01": redrawn}, model=kie, takes={"S01_t1_raw": a})
        d_own = g.hamming(g.ahash(ffmpeg, good / "clips" / "S01.mp4", 0),
                          g.ahash(ffmpeg, good / "frames" / "S01.png"))
        res.append(("сверка: синтетический перерисованный кадр отстоит от своего ровно на 20 бит",
                    d_own == 20, str(d_own)))
        case("сверка: Kie перерисовал кадр (20 бит), прочие далеко, копия своего в _takes не соперник — проходит по отрыву",
             good, batch, 0, ["принят по отрыву", "перерисованных по отрыву: 1"], marker_want=False)
        rep = lib.read_json(good / "clip-memory" / "reports" / "conformance.json")["sources"][0]
        res.append(("сверка: в отчёте статус match_redraw с моделью и ближайшей чужой картинкой",
                    rep.get("status") == "match_redraw" and rep.get("model") == kie
                    and rep.get("next_picture") == "S02.png", str(rep)))
        case("сверка: --threshold на командной строке правило отрыва выключает",
             good, batch + ["--threshold", "12"], 2, ["дист 20 > 12"], absent=["принят по отрыву"])
        case("сверка: тот же ролик без tasks.jsonl (не Kie) — отказ по порогу 12",
             project(two, {"S01": redrawn}), batch, 2, ["дист 20 > 12"])
        case("сверка: другая модель в tasks.jsonl допуска не получает",
             project(two, {"S01": redrawn}, model="some-vendor/no-redraw-rule"), batch, 2, ["дист 20 > 12"])
        room = flip(a, 26, 4)        # другой кадр той же комнаты: от своего S01 в пределах допуска
        case("сверка: чужой ролик из той же комнаты (26 бит от своего), его кадр в проекте есть — отказ",
             project({"S01": a, "S02": room}, {"S01": room}, model=kie), batch, 2,
             ["отрыв мал", "frames/S02.png на дист 0"], absent=["принят по отрыву"])
        old_take = flip(a, 22, 7)    # старый дубль того же кадра; ролик снят с него, а не с нынешнего
        case("сверка: ролик старого дубля той же комнаты (дубль в frames/_takes) — в пределах допуска, но отрыв мал, отказ",
             project(two, {"S01": flip(old_take, 4, 5)}, model=kie, takes={"S01-t2": old_take}), batch, 2,
             ["отрыв мал", "_takes/S01-t2.png"], absent=["принят по отрыву", "выше допуска"])
        case("сверка: свой кадр дальше допуска 28 — отказ, даже если прочие далеко",
             project(two, {"S01": flip(a, 40, 6)}, model=kie), batch, 2, ["выше допуска 28"])
        case("сверка: в frames/ одна картинка, отрыв не на чем проверить — отказ",
             project({"S01": a}, {"S01": redrawn}, model=kie), batch, 2, ["не на чем"])
    return res


if __name__ == "__main__":
    sys.exit(main())
