# setup.py — первая настройка машины: где проекты, где папка студии, где ключ Kie, что готово, а чего нет.
#
#   python setup.py                                          показать состояние и спросить недостающее
#   python setup.py --projects "D:\Clips"                    папка проектов; папка студии по умолчанию D:\Clips\_clipmaker
#   python setup.py --studio "D:\Clips\_clipmaker"           папка студии отдельно
#   python setup.py --merge <книга.jsonl> …                  слить в книгу студии ещё книги (копии, чужие машины)
#
# Админ 29.12.2026: «надо только продумать систему, где будет создаваться эта папка, если это будет новая установка,
# чтобы было понятно … нужен или выбор, или целенаправленный запрос». Поэтому скрипт сам ничего не выбирает: папку
# проектов и папку студии называет человек, а без них скрипт печатает вопрос, который агент задаёт человеку. До
# 29.12.2026 папка проектов молча заводилась в ~\ClipMaker.
#
# Личное лежит в ~\.clipmaker, вне плагина: config.json (только свои поля, поверх config/paths.json) и .env с ключом.
# Папка студии — книга расходов, память студии, модели (почему не AppData — clip_lib.py). Ключ скрипт не спрашивает
# и не печатает: его вписывает человек в файл, чтобы он не оказался в переписке.
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_ledger
import clip_lib as lib

STUDIO_NAME = "_clipmaker"


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser()
    ap.add_argument("--projects", help="папка, где будут лежать проекты клипов")
    ap.add_argument("--studio", help="папка студии: книга расходов, память студии, модели")
    ap.add_argument("--ffmpeg", help="путь к ffmpeg.exe, если его нет в PATH")
    ap.add_argument("--merge", nargs="*", default=[], help="ещё книги расходов, которые слить в книгу студии")
    a = ap.parse_args()

    home = lib.user_dir()
    mine_path = home / "config.json"
    old_mine = lib.personal_file("config.json")
    mine = lib.read_json(old_mine) if old_mine.exists() else {}
    cfg = lib.load_config()
    changed = old_mine != mine_path and old_mine.exists()    # прежний config.json из AppData переезжает в ~\.clipmaker

    if a.ffmpeg:
        if not Path(a.ffmpeg).is_file():
            lib.fail(f"нет файла {a.ffmpeg}")
        mine["ffmpeg"] = str(Path(a.ffmpeg).resolve())
        changed = True
    if a.projects:
        root = Path(a.projects).resolve()
        root.mkdir(parents=True, exist_ok=True)
        mine["new_project_root"], mine["project_roots"] = str(root), [str(root)]
        changed = True
        if not a.studio and not lib.studio_dir(cfg):
            a.studio = str(root / STUDIO_NAME)
    if a.studio:
        studio = Path(a.studio).resolve()
        studio.mkdir(parents=True, exist_ok=True)
        mine["studio_dir"] = str(studio)
        changed = True
    if changed:
        lib.write_json(mine_path, mine)
        print(f"[+] личные настройки: {mine_path}")
        cfg = lib.load_config()

    asks = []
    root = str(cfg.get("new_project_root") or "")
    if root and Path(root).is_dir():
        print(f"[+] папка проектов: {root}")
    else:
        asks.append("Где держать проекты клипов? Папку называет человек: python setup.py --projects <папка>")

    studio = lib.studio_dir(cfg)
    if studio:
        problem = clip_ledger.check()
        print(f"[{'+' if not problem else '!'}] папка студии: {studio}" + (f" — {problem}" if problem else ""))
        if not problem:
            sources = [Path(m) for m in a.merge]
            legacy = lib.legacy_dir()
            if legacy and (legacy / "ledger.jsonl").exists():
                sources.append(legacy / "ledger.jsonl")
            if (home / clip_ledger.UNASSIGNED).exists():
                sources.append(home / clip_ledger.UNASSIGNED)
            missing = [s for s in sources if not s.exists()]
            if missing:
                lib.fail("нет книги для слияния: " + ", ".join(map(str, missing)))
            target = clip_ledger.ledger_path()
            sources = [s for s in sources if s.resolve() != target.resolve()]
            if sources:
                added, total = clip_ledger.merge(target, sources)
                print(f"[+] книга расходов: {target} — добавлено {added}, всего {total}")
                # Прежние книги не удаляются, а переименовываются: видно, что их уже слили, и второй раз они не
                # подхватятся. Файлы из --merge чужие (копии, другие машины) — их не трогаем.
                stamp = time.strftime("%Y-%m-%d")
                for s in sources:
                    if s.name == clip_ledger.UNASSIGNED or (legacy and s == legacy / "ledger.jsonl"):
                        s.replace(s.with_name(s.name + ".merged-" + stamp))
            else:
                n = len(clip_ledger.read_lines(target)) if target.exists() else 0
                print(f"[+] книга расходов: {target}, строк {n}")
    else:
        hint = f"{root}\\{STUDIO_NAME}" if root else f"<папка проектов>\\{STUDIO_NAME}"
        asks.append("Где держать папку студии (книга расходов, память студии, модели)? Предложи человеку "
                    f"{hint} и после его ответа: python setup.py --studio <папка>")

    if clip_ledger.kie_key(cfg):
        print("[+] ключ Kie найден")
    else:
        env = home / ".env"
        if not env.exists():
            home.mkdir(parents=True, exist_ok=True)
            env.write_text("# Ключ Kie (kie.ai, раздел API Key). Впиши после знака равно и сохрани файл.\nKIE_API_KEY=\n",
                           encoding="utf-8")
        print(f"[~] ключа Kie нет. Впиши его в файл {env} (кадры и видео платные, без ключа работает всё до них)")

    for q in asks:
        print(f"[?] {q}")
    print("Дальше: python \"" + str(Path(__file__).with_name("gate_env.py")) + "\" — проверка окружения")


if __name__ == "__main__":
    main()
