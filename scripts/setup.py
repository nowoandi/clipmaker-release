# setup.py — первая настройка машины: личные пути, место для ключа Kie, что готово, а чего нет.
#
#   python setup.py                                         показать состояние, завести недостающее
#   python setup.py --projects "D:\Clips" --ffmpeg "D:\Tools\ffmpeg.exe"
#
# Личное лежит в %LOCALAPPDATA%\ClipMaker, вне плагина: config.json (только свои поля, поверх config/paths.json) и .env
# с ключом. Обновление плагина их не трогает. Ключ скрипт не спрашивает и не печатает: его вписывает человек в файл,
# чтобы он не оказался в переписке.
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_ledger
import clip_lib as lib


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser()
    ap.add_argument("--projects", help="папка, где будут лежать проекты клипов")
    ap.add_argument("--ffmpeg", help="путь к ffmpeg.exe, если его нет в PATH")
    a = ap.parse_args()

    home = lib.user_dir()
    mine_path = home / "config.json"
    mine = lib.read_json(mine_path) if mine_path.exists() else {}
    cfg = lib.load_config()

    if a.ffmpeg:
        if not Path(a.ffmpeg).is_file():
            lib.fail(f"нет файла {a.ffmpeg}")
        mine["ffmpeg"] = str(Path(a.ffmpeg).resolve())
    root = a.projects
    if not root and not Path(cfg.get("new_project_root") or "").is_dir():
        root = Path.home() / "ClipMaker"
    if root:
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        mine["new_project_root"], mine["project_roots"] = str(root), [str(root)]
    if a.ffmpeg or root:
        lib.write_json(mine_path, mine)
        print(f"[+] личные настройки: {mine_path}")
        cfg = lib.load_config()
    print(f"[+] папка проектов: {cfg['new_project_root']}")

    if clip_ledger.kie_key(cfg):
        print("[+] ключ Kie найден")
    else:
        env = home / ".env"
        if not env.exists():
            home.mkdir(parents=True, exist_ok=True)
            env.write_text("# Ключ Kie (kie.ai, раздел API Key). Впиши после знака равно и сохрани файл.\nKIE_API_KEY=\n",
                           encoding="utf-8")
        print(f"[~] ключа Kie нет. Впиши его в файл {env} (кадры и видео платные, без ключа работает всё до них)")
    print("Дальше: python \"" + str(Path(__file__).with_name("gate_env.py")) + "\" — проверка окружения")


if __name__ == "__main__":
    main()
