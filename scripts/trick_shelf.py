#!/usr/bin/env python3
"""trick_shelf.py — полка приёмов: эффекты, переходы, форматы и ходы, на которых ролик перестаёт быть пресным.

Зачем (Админ, 28.11.2026): «какая-то должна у нас вестись база … то, что у людей хорошо получается … куча
экспериментов, которые были проведены до этого, а это уже итог … нам на этом надо бы учиться … как мы начали
строить базу для персонажей, вот такую базу промтов для создания каких-то определённых ситуаций или решений».
И о том, почему не искать каждый раз заново: «в тот момент, когда нам что-то нужно, не факт, что мы найдём именно
то, что нам нужно». И о цели: «делать видеоклипы более творческими … нет вау-эффектов … нужен эффект всегда, вот
хотелось бы при каждой работе чему-то учиться дополнительно».

Полка лежит ВНЕ плагина и вне проектов: paths.json → trick_library. В плагине только этот скрипт и правила:
карточки — наше ноу-хау и пересказ чужих находок, в открытую сборку они не идут. Раскладка:
    <корень>/cards/<id>.md      карточка: шапка «ключ: значение» и разделы
    <корень>/INDEX.md           таблица, пересобирается сама
    <корень>/sources/<имя>/     исходники дословно (выгрузки каналов): только для нас, в карточки не копируются

Статус карточки — что мы об этом приёме знаем на деле:
    seen   видели у других, сами не пробовали
    tried  пробовали сами, итог записан в карточке
    ours   сделали в своём ролике, и Админ принял (mark без --approved-by отказывает)
    anti   пробовали, не вышло: почему — в карточке; учит не хуже удачи

Команды:
    find  [--for clip|hook|reel|ad|card] [--kind K] [--status S] [--how H] [--text СЛОВО …] [--project P]
          что есть; с --project пишет маркер .gates/trick-shelf-checked.json
    pick  --for F [--n 3] [--project P]   предложить приёмы, которых мы ещё не делали: новый приём с каждой работы
    show  ID                              карточка целиком
    source ID                             исходный пост дословно (если карточка из выгрузки)
    add   --id --title --kind --for --how [--tags] [--source] [--status seen]   завести карточку по шаблону
    mark  ID --status tried|ours|anti --note "…" [--project P] [--approved-by Админ]   записать итог пробы
    import --source ИМЯ ФАЙЛ.json …       внести разобранные карточки источника (статус «видели»); формат —
                                          sources/<имя>/BRIEF.md; существующие карточки не трогает
    index                                 пересобрать INDEX.md
    stats                                 сколько карточек в каком статусе
"""
import argparse
import datetime
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib  # noqa: E402

KINDS = ("effect", "transition", "format", "hook", "style", "camera", "scene", "story")
FOR = ("clip", "hook", "reel", "ad", "card")
HOW = ("prompt", "code", "montage", "shoot")
STATUS = ("seen", "tried", "ours", "anti")
KIND_RU = {"effect": "эффект", "transition": "переход", "format": "формат ролика", "hook": "крючок", "style": "стиль картинки",
           "camera": "камера", "scene": "схема сцены", "story": "ход сюжета"}
STATUS_RU = {"seen": "видели", "tried": "пробовали", "ours": "наше", "anti": "не вышло"}
SECTIONS = ("Что видит зритель", "Почему работает", "Когда брать", "Как сделать", "Слова для промпта", "Чего избегать",
            "Проверка глазом", "Итоги проб")
LISTS = ("for", "how", "tools", "tags")


def root(explicit=None):
    r = explicit or lib.load_config().get("trick_library")
    if not r:
        lib.fail("в config/paths.json нет trick_library — пути к полке приёмов")
    return Path(r)


def parse(path):
    """Карточка: шапка между строками '---' из «ключ: значение» и тело. Списки — через запятую."""
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if not m:
        return None
    head = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            head[k.strip()] = v.strip()
    for k in LISTS:
        head[k] = [x.strip() for x in head.get(k, "").split(",") if x.strip()]
    head["body"], head["path"] = m.group(2), path
    return head


def dump(c):
    keys = ("id", "title", "kind", "for", "how", "tools", "status", "value", "tags", "source", "post", "added")
    lines = [f"{k}: {', '.join(c[k]) if k in LISTS else c.get(k, '')}" for k in keys if c.get(k) or k in ("id", "title", "kind", "status")]
    return "---\n" + "\n".join(lines) + "\n---\n" + c["body"].lstrip("\n")


def problems(c):
    """Что в карточке не так. Пустой список — карточка годна."""
    bad = []
    if not c.get("id") or c["id"] != c["path"].stem:
        bad.append("id не совпадает с именем файла")
    if not c.get("title"):
        bad.append("нет title")
    if c.get("kind") not in KINDS:
        bad.append(f"kind «{c.get('kind')}» — нужен один из {', '.join(KINDS)}")
    if c.get("status") not in STATUS:
        bad.append(f"status «{c.get('status')}» — нужен один из {', '.join(STATUS)}")
    if not c["for"] or any(x not in FOR for x in c["for"]):
        bad.append(f"for {c['for']} — нужны значения из {', '.join(FOR)}")
    if not c["how"] or any(x not in HOW for x in c["how"]):
        bad.append(f"how {c['how']} — нужны значения из {', '.join(HOW)}")
    for s in ("Что видит зритель", "Как сделать"):
        if not re.search(rf"^## {re.escape(s)}[ \t]*\n+(?!## )\S", c["body"], re.M):
            bad.append(f"пустой раздел «{s}»")
    return bad


def cards(r):
    out = []
    for p in sorted((r / "cards").glob("*.md")):
        c = parse(p)
        if c is None:
            lib.fail(f"карточка без шапки: {p}")
        out.append(c)
    return out


def line(c):
    return (f"{c['id']:<34} {STATUS_RU.get(c['status'], c['status']):<9} {KIND_RU.get(c['kind'], c['kind']):<14} "
            f"{'/'.join(c['for']):<16} {c['title']}")


def rebuild_index(r):
    cs = cards(r)
    rows = ["# Полка приёмов — указатель", "",
            "Собирается сама (`trick_shelf.py index`), руками не править. Статус: видели — у других; пробовали — сами; "
            "наше — принято Админом в нашем ролике; не вышло — пробовали, причина в карточке.", "",
            f"Карточек: {len(cs)}. " + ", ".join(f"{STATUS_RU[s]} — {sum(1 for c in cs if c['status'] == s)}" for s in STATUS) + ".", ""]
    for kind in KINDS:
        part = [c for c in cs if c["kind"] == kind]
        if not part:
            continue
        rows += [f"## {KIND_RU[kind].capitalize()} ({len(part)})", "", "| id | приём | для чего | чем делается | статус | метки |", "|---|---|---|---|---|---|"]
        for c in sorted(part, key=lambda c: (STATUS.index(c["status"]) if c["status"] in STATUS else 9, c["id"])):
            rows.append(f"| `{c['id']}` | {c['title']} | {', '.join(c['for'])} | {', '.join(c['how'])} | "
                        f"{STATUS_RU.get(c['status'], c['status'])} | {', '.join(c['tags'][:6])} |")
        rows.append("")
    (r / "INDEX.md").write_text("\n".join(rows), encoding="utf-8", newline="\n")
    return len(cs)


def match(c, a):
    if a.use and a.use not in c["for"]:
        return False
    if a.kind and c["kind"] != a.kind:
        return False
    if a.status and c["status"] != a.status:
        return False
    if getattr(a, "how", None) and a.how not in c["how"]:
        return False
    hay = " ".join([c["id"], c["title"], " ".join(c["tags"]), c["body"]]).lower()
    return all(w.lower() in hay for w in (a.text or []))


def marker(pdir, payload):
    lib.write_marker(pdir, "trick-shelf-checked.json", payload)


def cmd_find(a):
    r = root(a.root)
    hit = [c for c in cards(r) if match(c, a)]
    for c in hit:
        print(line(c))
    print(f"найдено: {len(hit)}")
    if a.project:
        marker(lib.project_dir(a.project), {"query": {"for": a.use, "kind": a.kind, "status": a.status, "text": a.text or []},
                                            "found": [c["id"] for c in hit]})


def cmd_pick(a):
    """Приёмы, которых мы ещё не делали. Сначала «видели», потом «пробовали»; внутри — сначала сильные (value 3).
    Порядок среди равных зависит от проекта: разным клипам предлагается разное, одному клипу — каждый раз то же."""
    r = root(a.root)
    pool = [c for c in cards(r) if a.use in c["for"] and c["status"] in ("seen", "tried")]
    rnd = random.Random(Path(a.project).name if a.project else "")
    rnd.shuffle(pool)
    strength = lambda c: int(c["value"]) if str(c.get("value", "")).isdigit() else 0
    pool.sort(key=lambda c: (STATUS.index(c["status"]), -strength(c)))
    hit = pool[:a.n]
    for c in hit:
        print(line(c))
        what = re.search(r"^## Что видит зритель\s*\n+(.+)", c["body"], re.M)
        if what:
            print("    " + what.group(1).strip()[:200])
    print(f"предложено: {len(hit)} из {len(pool)} для «{a.use}»: «видели» — {sum(1 for c in pool if c['status'] == 'seen')}, "
          f"«пробовали» — {sum(1 for c in pool if c['status'] == 'tried')}")
    if a.project:
        marker(lib.project_dir(a.project), {"pick": [c["id"] for c in hit], "for": a.use})


def one(r, cid):
    p = r / "cards" / f"{cid}.md"
    if not p.exists():
        lib.fail(f"нет карточки {cid} на полке {r}")
    return parse(p)


def cmd_show(a):
    print(one(root(a.root), a.id)["path"].read_text(encoding="utf-8"))


def cmd_source(a):
    r = root(a.root)
    c = one(r, a.id)
    m = re.match(r"\s*([\w.-]+)\s*#\s*(-?\d+)", c.get("post", ""))
    if not m:
        lib.fail(f"у карточки {a.id} нет исходного поста (поле post: имя-источника #номер)")
    f = r / "sources" / m.group(1) / "posts.jsonl"
    if not f.exists():
        lib.fail(f"нет файла исходников: {f}")
    for row in f.read_text(encoding="utf-8").splitlines():
        p = json.loads(row)
        if p["id"] == int(m.group(2)):
            print(f"# {m.group(1)}, пост {p['id']} от {p['date']}\n\n{p['text']}")
            return
    lib.fail(f"в {f} нет поста {m.group(2)}")


def cmd_add(a):
    r = root(a.root)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", a.id):
        lib.fail("id — латиница, цифры и дефисы: lightning-on-the-beat")
    p = r / "cards" / f"{a.id}.md"
    if p.exists():
        lib.fail(f"карточка уже есть: {p}")
    c = {"id": a.id, "title": a.title, "kind": a.kind, "for": a.use, "how": a.how, "tools": a.tools or [], "status": a.status,
         "tags": a.tags or [], "source": a.source or "", "post": a.post or "", "added": datetime.date.today().isoformat(),
         "body": "".join(f"## {s}\n\n\n" for s in SECTIONS), "path": p}
    bad = [b for b in problems(c) if "пустой раздел" not in b]
    if bad:
        lib.fail("карточка не заведена: " + "; ".join(bad))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(dump(c), encoding="utf-8", newline="\n")
    rebuild_index(r)
    lib.ok(f"{p} — заполнить разделы «Что видит зритель» и «Как сделать»")


def cmd_mark(a):
    r = root(a.root)
    c = one(r, a.id)
    if a.status == "ours" and not a.approved_by:
        lib.fail("статус «наше» ставится только после «да» Админа: --approved-by Админ")
    stamp = datetime.date.today().strftime("%d.%m.%Y")
    who = f", принял {a.approved_by}" if a.approved_by else ""
    where = f" в {Path(a.project).name}" if a.project else ""
    note = f"- {stamp}{where}: {STATUS_RU[a.status]}{who}. {a.note.strip()}\n"
    body = c["body"].rstrip("\n") + "\n"
    if "## Итоги проб" not in body:
        body += "\n## Итоги проб\n\n"
    c["body"], c["status"] = body + note, a.status
    c["path"].write_text(dump(c), encoding="utf-8", newline="\n")
    rebuild_index(r)
    lib.ok(f"{a.id}: {STATUS_RU[a.status]}")


def body_of(d):
    """Тело карточки из разобранной записи источника."""
    parts = {"Что видит зритель": d.get("what", ""), "Почему работает": d.get("why", ""), "Когда брать": d.get("when", ""),
             "Как сделать": "\n".join(f"{k}. {x.strip()}" for k, x in enumerate(d.get("steps") or [], 1)),
             "Слова для промпта": d.get("prompt", ""), "Чего избегать": d.get("avoid", ""), "Проверка глазом": d.get("check", ""),
             "Итоги проб": ""}
    return "".join(f"## {name}\n\n{str(text).strip()}\n\n" for name, text in parts.items() if str(text).strip() or name == "Итоги проб")


def cmd_import(a):
    """Карточки, выписанные из источника (выгрузка канала), — на полку со статусом «видели»."""
    r = root(a.root)
    have = {c["id"] for c in cards(r)}
    made, skipped, bad = 0, [], []
    for f in a.files:
        for d in json.loads(Path(f).read_text(encoding="utf-8")):
            cid = str(d.get("id", "")).strip().lower()
            if cid in have:
                skipped.append(cid)
                continue
            posts = [d.get("post")] + list(d.get("more_posts") or [])
            c = {"id": cid, "title": str(d.get("title", "")).strip(), "kind": d.get("kind"), "for": list(d.get("for") or []),
                 "how": list(d.get("how") or []), "tools": list(d.get("tools") or []), "status": "seen",
                 "tags": [str(t).replace(",", " ") for t in d.get("tags") or []],
                 "source": f"{a.source}, пост от {d.get('date', '?')}" + (f"; ещё посты {', '.join(str(x) for x in posts[1:])}" if len(posts) > 1 else ""),
                 "post": f"{a.source} #{d.get('post')}", "added": datetime.date.today().isoformat(), "value": d.get("value"),
                 "body": body_of(d), "path": r / "cards" / f"{cid}.md"}
            wrong = problems(c) if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cid) else ["id не латиницей с дефисами"]
            if wrong:
                bad.append(f"{cid or '?'} ({Path(f).name}): {'; '.join(wrong)}")
                continue
            c["path"].parent.mkdir(parents=True, exist_ok=True)
            c["path"].write_text(dump(c), encoding="utf-8", newline="\n")
            have.add(cid)
            made += 1
    n = rebuild_index(r)
    for b in bad:
        print("  не внесена: " + b, file=sys.stderr)
    if skipped:
        print(f"  уже были на полке, не тронуты: {', '.join(skipped)}")
    lib.ok(f"внесено {made}, пропущено как уже имеющиеся {len(skipped)}, с ошибками {len(bad)}; на полке {n}")


def cmd_index(a):
    r = root(a.root)
    bad = [(c["id"] or c["path"].name, b) for c in cards(r) for b in problems(c)]
    n = rebuild_index(r)
    for cid, b in bad:
        print(f"  {cid}: {b}", file=sys.stderr)
    if bad:
        lib.fail(f"указатель собран ({n} карточек), но {len(set(c for c, _ in bad))} карточек с ошибками — поправить")
    lib.ok(f"{r / 'INDEX.md'} — {n} карточек")


def cmd_stats(a):
    cs = cards(root(a.root))
    for s in STATUS:
        print(f"{STATUS_RU[s]:<10} {sum(1 for c in cs if c['status'] == s)}")
    for f in FOR:
        part = [c for c in cs if f in c["for"]]
        print(f"для «{f}»: {len(part)}, из них не опробовано {sum(1 for c in part if c['status'] == 'seen')}")


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Полка приёмов")
    ap.add_argument("--root", help="корень полки (по умолчанию paths.json → trick_library)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find")
    f.add_argument("--for", dest="use", choices=FOR)
    f.add_argument("--kind", choices=KINDS)
    f.add_argument("--status", choices=STATUS)
    f.add_argument("--how", choices=HOW)
    f.add_argument("--text", nargs="*")
    f.add_argument("--project")
    f.set_defaults(fn=cmd_find)
    p = sub.add_parser("pick")
    p.add_argument("--for", dest="use", choices=FOR, required=True)
    p.add_argument("--n", type=int, default=3)
    p.add_argument("--project")
    p.set_defaults(fn=cmd_pick)
    for name, fn in (("show", cmd_show), ("source", cmd_source)):
        s = sub.add_parser(name)
        s.add_argument("id")
        s.set_defaults(fn=fn)
    ad = sub.add_parser("add")
    ad.add_argument("--id", required=True)
    ad.add_argument("--title", required=True)
    ad.add_argument("--kind", required=True, choices=KINDS)
    ad.add_argument("--for", dest="use", required=True, nargs="+", choices=FOR)
    ad.add_argument("--how", required=True, nargs="+", choices=HOW)
    ad.add_argument("--tools", nargs="*")
    ad.add_argument("--tags", nargs="*")
    ad.add_argument("--source")
    ad.add_argument("--post")
    ad.add_argument("--status", default="seen", choices=("seen", "tried", "anti"))
    ad.set_defaults(fn=cmd_add)
    mk = sub.add_parser("mark")
    mk.add_argument("id")
    mk.add_argument("--status", required=True, choices=("tried", "ours", "anti"))
    mk.add_argument("--note", required=True)
    mk.add_argument("--project")
    mk.add_argument("--approved-by")
    mk.set_defaults(fn=cmd_mark)
    im = sub.add_parser("import")
    im.add_argument("--source", required=True, help="имя папки в sources/")
    im.add_argument("files", nargs="+")
    im.set_defaults(fn=cmd_import)
    sub.add_parser("index").set_defaults(fn=cmd_index)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
