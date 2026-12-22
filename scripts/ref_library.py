#!/usr/bin/env python3
"""ref_library.py — общая библиотека референсов: герои, животные, места.

Зачем (Админ, 10.11.2026): «подборку референсов … если мы уже их один раз подготовили
и они нам нравятся … чтобы мы потом его 10 раз не генерили … всегда, если у нас какая-то
задача идёт, первоначально чтобы он туда заглядывал». Героя, которого Админ принял,
второй раз не рисуют: берут из библиотеки.

Библиотека лежит ВНЕ проектов: paths.json → ref_library. Раскладка:
    <корень>/<вид>/<id>/card.json, sheet.png, views/<вид-ракурса>.png
    <корень>/INDEX.md — таблица по видам и возрастам, пересобирается сама

Вид (kind): man, woman, child, dog, cat, animal, place, prop.
Возрастная полоса считается по годам (для man, woman, child): child < 18, young 18-29,
adult 30-44, middle 45-59, senior 60+.

Команды:
    find   [--kind K] [--age N | --band B] [--text СЛОВО] [--project P]   что есть; с --project пишет
           маркер .gates/ref-library-checked.json (gate_prompts по нему видит, что смотрели)
    show   ID                                                             карточка целиком
    add    --id --kind --sheet … --view имя=файл …                        внести ПРИНЯТОГО Админом героя
    use    ID --project P --as ИМЯ                                        залить виды на CDN, вписать в canon.refs
    links  --project P [--fix]                                            мёртвые ссылки в canon.refs

Ссылки Kie временные: ссылки от 07.11.2026 дали 404 к 10.11.2026. Поэтому в библиотеке лежат
ФАЙЛЫ, а ссылки заливаются при каждом использовании (use) и чинятся командой links --fix.
Только принятое Админом: add без --approved-by отказывает.
"""
import argparse
import datetime
import hashlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib  # noqa: E402

KINDS = ("man", "woman", "child", "dog", "cat", "animal", "place", "prop")
PEOPLE = ("man", "woman", "child")
BANDS = ("child", "young", "adult", "middle", "senior")
# ракурсы по умолчанию для --as: имя ракурса в библиотеке -> суффикс ключа canon.refs
VIEWS_PEOPLE = {"portrait": "", "front": "_front", "3q_left": "_3q_left",
                "3q_right": "_3q_right", "profile_left": "_profile_left"}
VIEWS_ANIMAL = {"portrait": "", "side": "_side", "lying": "_lying", "3q": "_3q", "sit": "_sit"}
VIEWS_PLACE = {"main": ""}


def band_of(age):
    if age is None:
        return None
    if age < 18:
        return "child"
    if age < 30:
        return "young"
    if age < 45:
        return "adult"
    if age < 60:
        return "middle"
    return "senior"


def root():
    cfg = lib.load_config()
    p = cfg.get("ref_library")
    if not p:
        sys.exit("paths.json: нет поля ref_library — куда класть библиотеку?")
    return Path(p)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def cards(r):
    out = []
    if not r.is_dir():
        return out
    for f in sorted(r.glob("*/*/card.json")):
        try:
            out.append((f.parent, lib.read_json(f)))
        except Exception as e:  # битая карточка не должна глушить поиск по остальным
            print(f"[!] не читается {f}: {e}", file=sys.stderr)
    return out


def line(c):
    age = f"{c['age_years']} л. ({c['age_band']})" if c.get("age_years") else (c.get("age_band") or "—")
    return (f"  {c['id']}  [{c['kind']}, {age}]  {c.get('look_ru') or c.get('look', '')}\n"
            f"      принят: {c.get('approved_by')} {c.get('approved_at')} · виды: "
            f"{', '.join(c.get('views', {}))} · использован в: "
            f"{', '.join(sorted({u['project'] for u in c.get('used_in', [])})) or 'нигде'}")


def rebuild_index(r):
    rows = {}
    for _, c in cards(r):
        rows.setdefault(c["kind"], []).append(c)
    out = ["# Библиотека референсов", "",
           "Собирается сама (`ref_library.py add`). Руками не править. Только принятое Админом.", ""]
    for kind in KINDS:
        if kind not in rows:
            continue
        out += [f"## {kind}", "", "| id | возраст | облик | принят | где использован |", "|---|---|---|---|---|"]
        order = {b: i for i, b in enumerate(BANDS)}
        for c in sorted(rows[kind], key=lambda x: (order.get(x.get("age_band"), 9), x.get("age_years") or 0)):
            age = f"{c.get('age_years')} ({c['age_band']})" if c.get("age_years") else (c.get("age_band") or "—")
            used = ", ".join(sorted({u["project"] for u in c.get("used_in", [])})) or "—"
            out.append(f"| {c['id']} | {age} | {c.get('look_ru') or c.get('look', '')} | "
                       f"{c.get('approved_by')} {c.get('approved_at')} | {used} |")
        out.append("")
    (r / "INDEX.md").write_text("\n".join(out), encoding="utf-8", newline="\n")


def cmd_find(a):
    r = root()
    hits = []
    for d, c in cards(r):
        if a.kind and c["kind"] != a.kind:
            continue
        if a.band and c.get("age_band") != a.band:
            continue
        if a.age is not None:
            # «около»: ±7 лет, полоса не обязана совпасть
            if c.get("age_years") is None or abs(c["age_years"] - a.age) > 7:
                continue
        if a.text:
            blob = " ".join(str(c.get(k, "")) for k in ("id", "look", "look_ru", "notes")) + " " + " ".join(c.get("tags", []))
            if not all(w.lower() in blob.lower() for w in a.text.split()):
                continue
        hits.append(c)
    total = len(cards(r))
    print(f"Библиотека: {r} · карточек {total} · подошло {len(hits)}")
    for c in hits:
        print(line(c))
    if not hits:
        print("  подходящего нет: генерировать новое (clip-anchors), а после «да» Админа — ref_library.py add")
    if a.project:
        pdir = lib.project_dir(a.project)
        q = {k: v for k, v in (("kind", a.kind), ("band", a.band), ("age", a.age), ("text", a.text)) if v}
        old = lib.read_marker(pdir, "ref-library-checked.json", 0) or {}
        queries = old.get("queries", []) + [{"query": q, "hits": [c["id"] for c in hits]}]
        lib.write_marker(pdir, "ref-library-checked.json", {"library_cards": total, "queries": queries})
        print(f"  маркер: {pdir}/.gates/ref-library-checked.json (запросов {len(queries)})")
    return 0


def find_card(r, cid):
    for d, c in cards(r):
        if c["id"] == cid:
            return d, c
    sys.exit(f"нет карточки {cid}: ref_library.py find")


def cmd_show(a):
    d, c = find_card(root(), a.id)
    print(f"{d}")
    print(lib_json(c))
    return 0


def lib_json(c):
    import json
    return json.dumps(c, ensure_ascii=False, indent=1)


def cmd_add(a):
    r = root()
    if not a.approved_by or not a.approved_at:
        sys.exit("add отказывает: в библиотеку идёт только принятое Админом (--approved-by, --approved-at, "
                 "--approved-words его слова).")
    if a.kind not in KINDS:
        sys.exit(f"--kind из: {', '.join(KINDS)}")
    if not a.id.isascii() or " " in a.id:
        sys.exit("--id латиницей без пробелов (R25): man-45-ochre-jacket")
    band = a.band or band_of(a.age)
    if a.kind in PEOPLE and not band:
        sys.exit("для man/woman/child нужен --age (годы) или --band")
    if band and band not in BANDS:
        sys.exit(f"--band из: {', '.join(BANDS)}")
    d = r / a.kind / a.id
    if d.exists() and not a.force:
        sys.exit(f"{d} уже есть: --force заменит карточку и файлы")
    views = {}
    for v in a.view:
        name, _, src = v.partition("=")
        if not src or not Path(src).is_file():
            sys.exit(f"--view имя=файл: нет файла для «{v}»")
        views[name] = Path(src)
    if not views:
        sys.exit("нужен хотя бы один --view имя=файл (portrait, 3q_left … / side, lying … / main)")
    sheet = Path(a.sheet) if a.sheet else None
    if sheet and not sheet.is_file():
        sys.exit(f"нет листа: {sheet}")
    prompt = a.prompt
    if a.prompt_file:
        prompt = Path(a.prompt_file).read_text(encoding="utf-8").strip()
    (d / "views").mkdir(parents=True, exist_ok=True)
    files = {}
    for name, src in views.items():
        dst = d / "views" / f"{name}{src.suffix.lower()}"
        shutil.copyfile(src, dst)
        files[name] = {"file": f"views/{dst.name}", "sha256": sha(dst), "bytes": dst.stat().st_size}
    sheet_info = None
    if sheet:
        dst = d / f"sheet{sheet.suffix.lower()}"
        shutil.copyfile(sheet, dst)
        sheet_info = {"file": dst.name, "sha256": sha(dst), "bytes": dst.stat().st_size}
    card = {
        "id": a.id, "kind": a.kind, "age_years": a.age, "age_band": band,
        "look": a.look, "look_ru": a.look_ru, "tags": a.tag,
        "views": files, "sheet": sheet_info,
        "recipe": {"prompt": prompt, "model": a.model, "source_recipe": a.source_recipe, "cost_kr": a.cost_kr},
        "made_in": a.made_in, "made_at": a.made_at,
        "approved_by": a.approved_by, "approved_at": a.approved_at,
        "approved_words": a.approved_words, "words_provenance": a.words_provenance,
        "notes": a.notes, "used_in": [],
        "added_at": datetime.date.today().isoformat(),
    }
    lib.write_json(d / "card.json", card)
    rebuild_index(r)
    print(f"внесено: {d} (виды: {', '.join(files)})")
    return 0


def upload(path, name):
    cfg = lib.load_config()
    js = Path(cfg["pipeline"]) / "upload.js"
    p = subprocess.run(["node", str(js), str(path), name], capture_output=True, text=True, encoding="utf-8")
    out = (p.stdout or "").strip()
    if p.returncode != 0 or "->" not in out:
        sys.exit(f"заливка не удалась ({name}): {(p.stderr or out)[:300]}")
    return out.split("->", 1)[1].strip()


def keymap(c, as_name, views_arg):
    table = VIEWS_PEOPLE if c["kind"] in PEOPLE else VIEWS_PLACE if c["kind"] in ("place", "prop") else VIEWS_ANIMAL
    want = [v.strip() for v in views_arg.split(",")] if views_arg else [v for v in table if v in c["views"]]
    m = {}
    for v in want:
        if v not in c["views"]:
            sys.exit(f"у {c['id']} нет вида «{v}» (есть: {', '.join(c['views'])})")
        m[as_name + table.get(v, "_" + v)] = v
    return m


def cmd_use(a):
    r = root()
    d, c = find_card(r, a.id)
    pdir = lib.project_dir(a.project).resolve()  # resolve: у «.» пустое имя папки
    pj = lib.find_project_json(pdir)
    proj = lib.read_json(pj)
    refs = proj.setdefault("canon", {}).setdefault("refs", {})
    m = keymap(c, a.as_name, a.views)
    stamp = datetime.date.today().strftime("%y%m%d")
    dest = pdir / "anchors" / "lib" / c["id"]
    dest.mkdir(parents=True, exist_ok=True)
    keys = {}
    for key, view in m.items():
        src = d / c["views"][view]["file"]
        shutil.copyfile(src, dest / src.name)
        if a.no_upload:
            keys[key] = f"{c['id']}:{view}"
            continue
        refs[key] = upload(src, f"lib-{c['id']}-{view}-{stamp}{src.suffix.lower()}")
        keys[key] = f"{c['id']}:{view}"
        print(f"  {key} ← {c['id']}:{view}")
    if not a.no_upload:
        lib.write_json(pj, proj)
    c.setdefault("used_in", [])
    c["used_in"] = [u for u in c["used_in"] if u["project"] and u["project"] != pdir.name] + [
        {"project": pdir.name, "at": datetime.date.today().isoformat(), "keys": keys}]
    lib.write_json(d / "card.json", c)
    rebuild_index(r)
    print(f"{'записано без заливки' if a.no_upload else 'залито и вписано в canon.refs'}: {len(keys)} ключей, "
          f"файлы в {dest}")
    print("дальше: python gate_prompts.py --project … (refs_pending должен опустеть)")
    return 0


def alive(url):
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status == 200
    except Exception:
        return False


def cmd_links(a):
    pdir = lib.project_dir(a.project).resolve()
    pj = lib.find_project_json(pdir)
    proj = lib.read_json(pj)
    refs = proj.get("canon", {}).get("refs", {})
    dead = [k for k, u in refs.items() if u and not alive(u)]
    empty = [k for k, u in refs.items() if not u]
    for k, u in refs.items():
        print(f"  {'МЁРТВА' if k in dead else 'пуста ' if k in empty else 'жива  '} {k}")
    if not dead:
        print("мёртвых ссылок нет" + (f" (пустых: {len(empty)})" if empty else ""))
        return 0
    if not a.fix:
        print(f"мёртвых: {len(dead)}. Починка: --fix (из библиотеки) или node upload.js по файлам проекта.")
        return 1
    r = root()
    mapping = {}
    for d, c in cards(r):
        for u in c.get("used_in", []):
            if u["project"] == pdir.name:
                for key, ref in u["keys"].items():
                    mapping[key] = (d, c, ref.split(":", 1)[1])
    stamp = datetime.date.today().strftime("%y%m%d")
    left = []
    for k in dead:
        if k not in mapping:
            left.append(k)
            continue
        d, c, view = mapping[k]
        src = d / c["views"][view]["file"]
        refs[k] = upload(src, f"lib-{c['id']}-{view}-{stamp}{src.suffix.lower()}")
        print(f"  {k}: перезалито из библиотеки ({c['id']}:{view})")
    lib.write_json(pj, proj)
    if left:
        print(f"не из библиотеки, чинить вручную (node upload.js по файлам проекта): {', '.join(left)}")
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find")
    f.add_argument("--kind", choices=KINDS)
    f.add_argument("--age", type=int, help="годы; ищет ±7")
    f.add_argument("--band", choices=BANDS)
    f.add_argument("--text", help="слова через пробел, все должны встретиться")
    f.add_argument("--project")
    s = sub.add_parser("show")
    s.add_argument("id")
    ad = sub.add_parser("add")
    ad.add_argument("--id", required=True)
    ad.add_argument("--kind", required=True)
    ad.add_argument("--age", type=int)
    ad.add_argument("--band")
    ad.add_argument("--look", default="", help="облик одной фразой по-английски")
    ad.add_argument("--look-ru", default="")
    ad.add_argument("--tag", action="append", default=[])
    ad.add_argument("--sheet")
    ad.add_argument("--view", action="append", default=[], help="имя=файл, повторять")
    ad.add_argument("--prompt")
    ad.add_argument("--prompt-file")
    ad.add_argument("--model", default="gpt-image-2-text-to-image")
    ad.add_argument("--source-recipe")
    ad.add_argument("--cost-kr", type=float)
    ad.add_argument("--made-in")
    ad.add_argument("--made-at")
    ad.add_argument("--approved-by")
    ad.add_argument("--approved-at")
    ad.add_argument("--approved-words", default="")
    ad.add_argument("--words-provenance", default="")
    ad.add_argument("--notes", default="")
    ad.add_argument("--force", action="store_true")
    u = sub.add_parser("use")
    u.add_argument("id")
    u.add_argument("--project", required=True)
    u.add_argument("--as", dest="as_name", required=True, help="имя якоря в canon.refs: hero, heroine, dog")
    u.add_argument("--views", help="portrait,3q_left … (по умолчанию все ракурсы по виду)")
    u.add_argument("--no-upload", action="store_true", help="только записать использование: ссылки уже стоят")
    lk = sub.add_parser("links")
    lk.add_argument("--project", required=True)
    lk.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    return {"find": cmd_find, "show": cmd_show, "add": cmd_add, "use": cmd_use, "links": cmd_links}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
