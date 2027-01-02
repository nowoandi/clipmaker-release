# capabilities.py — карта возможностей: что у плагина есть сверх обязательной цепочки и когда об этом вспомнить.
#
# Зачем. Админ, 28.11.2026: «нам нужно как-то придумать, чтобы вот эти возможности как-то использовались … чтоб это
# ты тоже видел при работе с каким-то проектом, а не просто так, что мы их установили, и они у нас будут лежать
# мёртвым грузом … прежде чем чё-то делать, чтоб ты придумывал им использование, если оно действительно нужно,
# конечно, не просто так во все дырки его пихать». Проверка перед этой правкой показала, что он прав: пять скриптов
# упоминались в одном-единственном документе, а gate_slideshow.py не был назван ни в одном навыке и ни в одной роли.
#
# Устройство. Карта — shared/capabilities.json: строка на возможность, шаги, на которых о ней вспомнить, когда брать
# и когда не брать. clip_status.py печатает строки под следующий шаг; решение («берём» или «не нужно» и почему)
# пишется в журнал решений проекта и уходит из сводки в одну строку «решено». Это подсказка и память, а не замок:
# ни один гейт на карту не смотрит. Скрипт, которого нет ни в items, ни в wired, роняет самопроверку (check):
# новая возможность не может лечь в плагин молча.
#
#   python capabilities.py list                                      — вся карта по шагам
#   python capabilities.py show --project <папка> --stage <шаг>      — строки под шаг проекта
#   python capabilities.py decide --project <папка> <id> take|skip --why "<где и зачем | почему не нужно>"
#   python capabilities.py check                                     — карта цела, ни один скрипт не лежит мимо неё
#   python capabilities.py hint [--cwd <папка>]                      — строка в начало чата (хук SessionStart)
#
# Выход: 0; 2 — карта сломана (check) или решение не принято (decide: нет причины, нет такой возможности).
import argparse
import fnmatch
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import update_check

CATEGORY = "capability"
CHOICES = {"take": "берём", "skip": "не нужно"}
KINDS = ("clip", "ad")
HINT_SCAN_MAX = 400


def map_path():
    return Path(os.environ.get("CLIPMAKER_CAPABILITIES") or (lib.plugin_root() / "shared" / "capabilities.json"))


def load_map():
    return lib.read_json(map_path())


def project_kind(pdir):
    """Рекламный проект узнаётся по паспорту товара — так же, как в clip_status.py."""
    return "ad" if (Path(pdir) / "clip-memory" / "product" / "product.json").exists() else "clip"


def shelf_for(pdir):
    """Какой раздел полки приёмов подходит проекту: card или ad по паспорту товара, hook по платформе, иначе clip."""
    passport = Path(pdir) / "clip-memory" / "product" / "product.json"
    if passport.exists():
        try:
            return "card" if lib.read_json(passport).get("format") == "card" else "ad"
        except Exception:
            return "ad"
    name, _, _ = lib.project_platform(pdir)
    return "hook" if name == "suno-hook" else "clip"


def items_for(data, stage, kind):
    return [i for i in data["items"] if stage in i["stages"] and kind in i.get("kinds", KINDS)]


def decisions(pdir):
    """Последнее решение проекта по каждой возможности: {id: запись журнала}."""
    return {r.get("subject"): r for r in lib.read_decisions(pdir, CATEGORY)}


def fill(text, pdir):
    # {idea_library}: полка идей и её скрипт лежат вне плагина (R43, слова Админа 28.11.2026 — в paths.json), путь знает только paths.json
    cfg = lib.load_config()
    shelf, motions = cfg.get("idea_library"), cfg.get("motion_refs")
    values = {"scripts": (lib.plugin_root() / "scripts").as_posix(), "project": Path(pdir).as_posix(), "for": shelf_for(pdir),
              "idea_library": Path(shelf).as_posix() if shelf else "<paths.json → idea_library>",
              "motion_refs": Path(motions).as_posix() if motions else "<paths.json → motion_refs>"}
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def block(pdir, stage, data=None):
    """Строки для сводки проекта: возможности под шаг stage. Пусто, если на этом шаге вспоминать нечего."""
    data = data or load_map()
    items = items_for(data, stage, project_kind(pdir))
    if not items:
        return []
    done = decisions(pdir)
    todo = [i for i in items if i["id"] not in done]
    rows = []
    if todo:
        rows.append(f"  к шагу «{data['stages'][stage]}» у плагина есть ещё вот что; по каждой строке решить, берём или не нужно:")
        for i in todo:
            rows.append(f"   · {i['id']} — {i['title']}")
            rows.append(f"       брать:    {i['when']}")
            rows.append(f"       не брать: {i['skip']}")
            rows += [f"       как:      {fill(r, pdir)}" for r in i["run"]]
        rows.append("    решение записать: " + fill('python "{scripts}/capabilities.py" decide --project "{project}" <id> take|skip --why "…"', pdir))
    closed = [i for i in items if i["id"] in done]
    if closed:
        rows.append("  решено по возможностям этого шага:")
        rows += [f"   · {i['id']} — {CHOICES.get(done[i['id']].get('choice'), done[i['id']].get('choice'))}: "
                 f"{done[i['id']].get('reason') or 'причина не записана'}" for i in closed]
    return rows


def problems(data=None, scripts_dir=None):
    """Что в карте не так. Пустой список — карта цела и ни один скрипт не лежит мимо неё."""
    data = data or load_map()
    root = lib.plugin_root()
    scripts_dir = Path(scripts_dir) if scripts_dir else root / "scripts"
    stages = data.get("stages") or {}
    bad, seen = [], set()
    for i in data.get("items") or []:
        iid = i.get("id") or "?"
        if iid in seen:
            bad.append(f"{iid}: id повторяется")
        seen.add(iid)
        bad += [f"{iid}: пустое поле {key}" for key in ("title", "when", "skip") if not str(i.get(key) or "").strip()]
        if not i.get("stages") or any(s not in stages for s in i["stages"]):
            bad.append(f"{iid}: шаги {i.get('stages')} — нужны ключи из stages")
        if any(k not in KINDS for k in i.get("kinds", [])):
            bad.append(f"{iid}: kinds {i.get('kinds')} — допустимо {', '.join(KINDS)}")
        if not isinstance(i.get("run"), list) or not i["run"]:
            bad.append(f"{iid}: run — список строк «как запустить», хотя бы одна")
        if i.get("script") and not (scripts_dir / i["script"]).exists():
            bad.append(f"{iid}: нет скрипта scripts/{i['script']}")
        if i.get("doc") and not (root / i["doc"]).exists():
            bad.append(f"{iid}: нет документа {i['doc']}")
    listed = {i.get("script") for i in data.get("items") or []}
    wired = list(data.get("wired") or {})
    names = sorted(p.name for p in scripts_dir.glob("*.py"))
    bad += [f"scripts/{n} нет в карте: добавь строку в items (когда брать и когда нет) или в wired (чем он уже привязан)"
            for n in names if n not in listed and not any(fnmatch.fnmatch(n, w) for w in wired)]
    bad += [f"wired: под «{w}» нет ни одного скрипта" for w in wired if not any(fnmatch.fnmatch(n, w) for n in names)]
    return bad


def cmd_list(_args):
    data = load_map()
    for stage, title in data["stages"].items():
        items = [i for i in data["items"] if stage in i["stages"]]
        if not items:
            continue
        print(f"── {title} ──")
        for i in items:
            only = "" if set(i.get("kinds", KINDS)) == set(KINDS) else f" [{', '.join(i['kinds'])}]"
            print(f"  {i['id']} — {i['title']}{only}")
            print(f"      брать:    {i['when']}")
            print(f"      не брать: {i['skip']}")
    print(f"всего возможностей: {len(data['items'])}; привязано к цепочке без напоминаний: {len(data.get('wired') or {})} строк")


def cmd_show(args):
    data = load_map()
    if args.stage not in data["stages"]:
        lib.fail(f"шаг «{args.stage}» неизвестен; есть: {', '.join(data['stages'])}")
    rows = block(lib.project_dir(args.project), args.stage, data)
    print("\n".join(rows) if rows else f"  к шагу «{data['stages'][args.stage]}» в карте возможностей ничего нет")


def cmd_decide(args):
    data = load_map()
    item = next((i for i in data["items"] if i["id"] == args.id), None)
    if not item:
        lib.fail(f"возможности «{args.id}» в карте нет; есть: {', '.join(i['id'] for i in data['items'])}")
    why = (args.why or "").strip()
    if len(why) < 5:
        lib.fail("нужна причина в --why: для take — где в ролике и зачем, для skip — почему не нужно")
    pdir = lib.project_dir(args.project)
    lib.find_project_json(pdir)   # не проект — СТОП: решение не должно лечь в чужую папку
    rec = lib.log_decision(pdir, CATEGORY, args.id, args.choice, why, source="capabilities.py")
    print(f"  {args.id} — {CHOICES[args.choice]}: {why}" + ("" if rec else " (уже записано так)"))


def cmd_check(_args):
    data = load_map()
    bad = problems(data)
    if bad:
        lib.fail("карта возможностей сломана:\n  · " + "\n  · ".join(bad))
    lib.ok(f"карта возможностей цела: {len(data['items'])} возможностей, каждый скрипт плагина либо в карте, либо привязан к цепочке")


def cmd_hint(args):
    """Строка в начало чата, если он открыт в проекте ролика или в папке с проектами. В остальных папках молчит."""
    try:
        cwd, hook = args.cwd, False
        if not cwd:
            # Хук SessionStart отдаёт JSON со stdin, как и hook_guard.py; без него — текущая папка.
            try:
                payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
                cwd, hook = payload.get("cwd"), bool(payload)
            except Exception:
                cwd = None
        cwd = Path(cwd or os.getcwd())
        scripts = (lib.plugin_root() / "scripts").as_posix()
        if (cwd / "clip-memory").is_dir():
            head, where = "ClipMaker: это проект ролика.", f'--project "{cwd.as_posix()}"'
        else:
            kids = 0
            for n, d in enumerate(cwd.iterdir()):
                if n >= HINT_SCAN_MAX:
                    break
                kids += d.is_dir() and (d / "clip-memory").is_dir()
            if not kids:
                return
            head, where = f"ClipMaker: в этой папке проекты роликов ({kids}).", '--project "<папка ролика>"'
        # Путь к плагину называется словами: навыки пишут команды через ${CLAUDE_PLUGIN_ROOT}, а Codex подставляет
        # эту переменную только хукам (20.12.2026), и в PowerShell такая запись — пустая переменная оболочки.
        text = (f'{head} Прежде чем что-то делать с роликом: python "{scripts}/clip_status.py" {where} — шаг проекта и '
                f'возможности плагина к этому шагу (в карте их {len(load_map()["items"])}; вся карта: python '
                f'"{scripts}/capabilities.py" list). Возможность берётся, только когда она нужна ролику; решение и причину '
                f'записывает capabilities.py decide. Папка плагина: "{lib.plugin_root().as_posix()}" — это она стоит в командах '
                "навыков как ${CLAUDE_PLUGIN_ROOT}; если переменная не подставлена, впиши путь сам.")
        # Новая установка (29.12.2026): папку студии выбирает человек, поэтому агенту — прямая просьба спросить.
        try:
            no_studio = not lib.studio_dir()
        except Exception:
            no_studio = False
        if no_studio:
            text += (" Папка студии ClipMaker не выбрана: книге расходов негде лежать, платная съёмка не стартует. "
                     "Спроси человека, где её держать (обычно <папка проектов>\\_clipmaker), и запусти "
                     f'python "{scripts}/setup.py" --studio <папка>.')
        # Codex, открытый в папке одного клипа, не видит ни AGENTS.md, ни ролей .codex/agents папки клипов
        # (замер 20.12.2026); Claude правила папки выше читает сам.
        rules = cwd.parent / "AGENTS.md"
        if os.environ.get("PLUGIN_ROOT") and (cwd / "clip-memory").is_dir() and rules.exists():
            text += (f' Сначала прочитай правила папки клипов: "{rules.as_posix()}". Роли студии видны, только когда Codex '
                     f'открыт в "{cwd.parent.as_posix()}".')
        # Из хука — JSON: такой ответ SessionStart одинаково читают Claude и Codex.
        out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
        if hook:
            # Новая версия публичной сборки (02.01.2027): строка человеку и строка агенту, см. update_check.py.
            try:
                news = update_check.notice(lib.plugin_root())
            except Exception:
                news = None
            if news:
                out["systemMessage"] = news[0]
                out["hookSpecificOutput"]["additionalContext"] = text + " " + news[1]
        print(json.dumps(out, ensure_ascii=False) if hook else text)
    except Exception:
        pass   # подсказка не должна мешать началу чата


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Карта возможностей ClipMaker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sh = sub.add_parser("show")
    sh.add_argument("--project")
    sh.add_argument("--stage", required=True)
    sh.set_defaults(fn=cmd_show)
    de = sub.add_parser("decide")
    de.add_argument("--project")
    de.add_argument("id")
    de.add_argument("choice", choices=tuple(CHOICES))
    de.add_argument("--why")
    de.set_defaults(fn=cmd_decide)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    hi = sub.add_parser("hint")
    hi.add_argument("--cwd")
    hi.set_defaults(fn=cmd_hint)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
