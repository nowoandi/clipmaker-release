# codex_agents.py — роли студии (agents/*.md) в формате агентов Codex.
#
#   python codex_agents.py --out "<папка клипов>\.codex\agents"            # собрать или обновить
#   python codex_agents.py --out "<папка клипов>\.codex\agents" --check    # совпадает ли с плагином
#
# Зачем. Директор ClipMaker раздаёт работу ролям через Task, а плагин Codex своих агентов не везёт:
# Codex берёт их из TOML-файлов папки проекта (.codex/agents) или пользователя. Папка проекта выбрана,
# чтобы роли клипов не появлялись в чужих проектах.
#
# Файл роли — её инструкция слово в слово плюс преамбула про путь к плагину. Списка инструментов у
# агента Codex нет: он наследует права родителя. Файлы собирает этот скрипт, руками их не правят:
# правка живёт в agents/*.md, затем --out ещё раз. Чужие файлы в папке не трогаются.
#
# Выход: 0 — собрано или совпадает; 2 — расходится с плагином.
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

MARK = "# Собрано codex_agents.py ClipMaker из agents/"
INSTALLED = r"$HOME\.codex\plugins\cache\andrej-local\clipmaker"
PREAMBLE = f"""Ты роль студии ClipMaker; тебя вызвал директор клипа в Codex.

`${{CLAUDE_PLUGIN_ROOT}}` ниже — папка плагина ClipMaker. Codex эту переменную в тексте не подставляет, поэтому
сначала узнай путь и впиши его в команды сам:

    (Get-ChildItem "{INSTALLED}" -Directory | Sort-Object {{ [version]$_.Name }} | Select-Object -Last 1).FullName

Файл навыка, названный ниже, прочитай целиком до работы. Платные шаги запускает только директор и только после
«да» Админа; гейт, который остановил команду, не обходи — исправь то, что он назвал.

---

"""


def version():
    return json.loads((lib.plugin_root() / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def parse(text):
    """(поля шапки, тело) из agents/*.md. Из шапки нужны name и description."""
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n(.*)", text, re.S)
    if not m:
        raise ValueError("нет шапки ---")
    head = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep and re.match(r"[A-Za-z_]+$", k.strip()):
            v = v.strip()
            head[k.strip()] = json.loads(v) if v.startswith('"') else v
    return head, m.group(2).strip() + "\n"


def toml_str(text):
    """Многострочная строка TOML: буквальная, а при ''' внутри — обычная с экранированием."""
    if "'''" not in text:
        return "'''\n" + text + "'''"
    return '"""\n' + text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"') + '"""'


def build():
    """имя файла → содержимое для всех ролей плагина."""
    out = {}
    for md in sorted((lib.plugin_root() / "agents").glob("*.md")):
        head, body = parse(md.read_text(encoding="utf-8-sig").replace("\r\n", "\n"))
        out[f"{head['name']}.toml"] = (
            f"{MARK}{md.name}, версия {version()}. Руками не править.\n"
            f"name = {json.dumps(head['name'], ensure_ascii=False)}\n"
            f"description = {json.dumps(head['description'], ensure_ascii=False)}\n"
            f"developer_instructions = {toml_str(PREAMBLE + body)}\n")
    return out


def stale(out_dir):
    """Наши файлы в папке, которых в плагине больше нет."""
    return [p for p in Path(out_dir).glob("*.toml")
            if p.read_text(encoding="utf-8").startswith(MARK)]


def differs(out_dir):
    want, probs = build(), []
    for name, text in want.items():
        p = Path(out_dir) / name
        if not p.exists():
            probs.append(f"{name}: нет файла")
        elif p.read_text(encoding="utf-8").replace("\r\n", "\n") != text:
            probs.append(f"{name}: отличается от плагина {version()}")
    probs += [f"{p.name}: в плагине такой роли больше нет" for p in stale(out_dir) if p.name not in want]
    return probs


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Роли ClipMaker для Codex")
    ap.add_argument("--out", required=True, help="папка .codex/agents")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    out_dir = Path(args.out)
    if args.check:
        probs = differs(out_dir)
        if probs:
            lib.fail("роли Codex расходятся с плагином:\n  · " + "\n  · ".join(probs)
                     + f"\nСобрать заново: python codex_agents.py --out \"{out_dir}\"")
        lib.ok(f"роли Codex совпадают с плагином {version()}: {len(build())} шт.")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    files = build()
    for name, text in files.items():
        p = out_dir / name
        if p.exists() and not p.read_text(encoding="utf-8").startswith(MARK):
            lib.fail(f"{p} не наш файл (нет пометки codex_agents.py) — не перезаписываю.")
        p.write_text(text, encoding="utf-8", newline="\n")
    gone = [p for p in stale(out_dir) if p.name not in files]
    for p in gone:
        p.unlink()
    lib.ok(f"собрано ролей Codex: {len(files)} → {out_dir}" + (f"; убрано устаревших: {len(gone)}" if gone else ""))


if __name__ == "__main__":
    main()
