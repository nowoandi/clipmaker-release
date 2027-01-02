# light_fx_mask.py — маска «небо / всё, что перед небом» из карты глубины для шага «свет кодом» (R41).
#
# Зачем: проба 28.11.2026 на ролике с грозой и взрывом. Ключ по цвету теряет небо, когда оно тёплое от взрыва (видит
# 0–4 % кадра вместо 16–20 %), и не отличает от неба решётку дальнего моста в дымке. Модель глубины отдаёт для неба
# ровно 0, а для всего остального число больше нуля: небо отделяется одним порогом, без подбора чисел на ролик.
# BiRefNet для этого не подошёл: он вырезает одного героя. Админ, 28.11.2026: «Давай тогда все нужно к себе
# переймём всё».
#
#   python light_fx_mask.py --plan <план.json>                — маски всех кадров в папку из поля плана masks
#   python light_fx_mask.py --plan <план.json> --frames 5 93  — только эти кадры: посмотреть до полного счёта
#
# Модель в поставку не входит и сама не скачивается: без файла скрипт называет файл, источник, размер и лицензию
# и останавливается. Считает тот onnxruntime, который стоит; на видеокарте — если стоит onnxruntime-directml.
# Чего маска не умеет (замеры пробы, shared/suno/06-light-fx.md): огонь, дым и дальнюю воду она тоже считает небом,
# а в огне мигает от кадра к кадру. Огонь сцена отсекает цветом сама.
# Выход: 0 — маски лежат; 2 — нет (stderr скажет чем).
import argparse
import hashlib
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import light_fx as fx

import numpy as np
from PIL import Image

# Модель: Depth Anything V2 Small, пересчёт в ONNX от onnx-community. Лицензия проверена 28.11.2026 отдельно для весов:
# Small — Apache-2.0; Base, Large и Giant той же модели — CC-BY-NC-4.0 (некоммерческая), их сюда не подставлять.
MODEL = {
    "file": "onnx/model.onnx",
    "page": "https://huggingface.co/onnx-community/depth-anything-v2-small",
    "url": "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx",
    "bytes": 99060839,
    "sha256": "afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c",
    "license": "Apache-2.0",
}
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
# Небо у модели ровно 0. Между 0 и 0,05 на семи контрольных кадрах пробы лежало 0,5–2,9 % кадра: порог не подбирался под ролик.
TAU = 0.05
# Короткая сторона входа модели. Замер 28.11.2026 на кадре 1080×1920: при 1036 канат шириной 3 px не потерян ни в одном
# из 301 замера, при 518 — в трёх, и звенья цепи местами рвутся; зато 518 считается впятеро быстрее.
SHORT = 1036


def model_default():
    """Место модели по умолчанию: в папке студии (clip_lib.studio_dir), вне проекта и вне репозитория. До 29.12.2026
    модель лежала в %LOCALAPPDATA%\\ClipMaker: там, где она уже есть, она и берётся."""
    rel = Path("models") / "depth-anything-v2-small" / "model.onnx"
    old = lib.legacy_dir()
    base = lib.studio_dir() or lib.user_dir()
    if not (base / rel).exists() and old and (old / rel).exists():
        return old / rel
    return base / rel


def model_path(cli=None):
    """Файл модели: ключ --model, переменная CLIPMAKER_DEPTH_MODEL, поле depth_model в config/paths.json, место по умолчанию."""
    if cli:
        return Path(cli)
    if os.environ.get("CLIPMAKER_DEPTH_MODEL"):
        return Path(os.environ["CLIPMAKER_DEPTH_MODEL"])
    try:
        named = lib.load_config().get("depth_model")
    except (OSError, ValueError):
        named = None
    return Path(named) if named else model_default()


def model_missing(path):
    mb = f"{MODEL['bytes'] / 1048576:.1f}".replace(".", ",")
    size = f"{MODEL['bytes']:,}".replace(",", " ")
    return (f"нет файла модели глубины: {path}\n"
            "Модель в поставку плагина не входит и сама не скачивается. Что нужно:\n"
            f"  файл      {MODEL['file']}\n"
            f"  источник  {MODEL['page']}\n"
            f"            прямая ссылка: {MODEL['url']}\n"
            f"  размер    {mb} МБ ({size} байт)\n"
            f"  лицензия  {MODEL['license']} — у модели Small и код, и веса. Base и Large той же модели — CC-BY-NC-4.0\n"
            "            (некоммерческая): их не брать\n"
            f"  SHA-256   {MODEL['sha256']}\n"
            f"Положить в {model_default()} или назвать своё место: ключ --model, переменная CLIPMAKER_DEPTH_MODEL,\n"
            "поле depth_model в config/paths.json. Скачивать ли файл, решает человек, а не скрипт.")


def model_input(w, h, short):
    """Размер входа модели: короткая сторона short (не больше самого кадра), обе стороны кратны 14."""
    s = min(short, min(w, h)) / min(w, h)
    return max(14, int(round(w * s / 14)) * 14), max(14, int(round(h * s / 14)) * 14)


def sky_mask(depth, w, h, tau=TAU):
    """Карта глубины модели -> маска в размер кадра: 255 — небо (глубина около нуля), 0 — всё, что перед небом.
    Порог ставится ПОСЛЕ увеличения карты до размера кадра: так край идёт по пикселям кадра, а не по сетке модели."""
    full = np.asarray(Image.fromarray(np.asarray(depth, np.float32)).resize((w, h), Image.BICUBIC))
    return ((1.0 - np.clip(full / tau, 0.0, 1.0)) * 255 + 0.5).astype(np.uint8)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def open_session(ort, model, cpu):
    """Сессия модели на том, что стоит: видеокарта через DirectML, если пакет есть и не запрошен процессор."""
    so = ort.SessionOptions()
    so.log_severity_level = 3
    if not cpu and "DmlExecutionProvider" in ort.get_available_providers():
        dml = ort.SessionOptions()
        dml.log_severity_level = 3
        dml.enable_mem_pattern = False                      # требование DirectML
        dml.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        try:
            return ort.InferenceSession(str(model), dml, providers=["DmlExecutionProvider", "CPUExecutionProvider"])
        except Exception as e:
            print(f"видеокарта модель не приняла ({str(e)[:160]}), считаю на процессоре")
    return ort.InferenceSession(str(model), so, providers=["CPUExecutionProvider"])


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Маски неба из карты глубины для шага «свет кодом»")
    ap.add_argument("--plan", required=True, help="план света .json с полями master и masks (пути — от папки плана)")
    ap.add_argument("--frames", nargs="*", type=int, help="только эти кадры; без ключа — весь ролик")
    ap.add_argument("--model", help="файл модели; без ключа — CLIPMAKER_DEPTH_MODEL, depth_model в config/paths.json, папка ClipMaker")
    ap.add_argument("--short", type=int, default=SHORT,
                    help=f"короткая сторона входа модели, по умолчанию {SHORT}; 518 — впятеро быстрее, тонкое местами теряется")
    ap.add_argument("--cpu", action="store_true", help="считать на процессоре, даже если есть видеокарта")
    ap.add_argument("--force", action="store_true", help="снять заново, даже если маски этого монтажа уже лежат")
    args = ap.parse_args()

    plan_path = Path(args.plan).resolve()
    if not plan_path.exists():
        lib.fail(f"нет плана: {plan_path}")
    plan, root = lib.read_json(plan_path), plan_path.parent
    for key in ("master", "masks"):
        if not plan.get(key):
            lib.fail(f"в плане нет поля {key}" + (": это папка, куда лягут маски (путь от папки плана)" if key == "masks" else ""))
    master, folder = (root / plan["master"]).resolve(), (root / plan["masks"]).resolve()
    if not master.exists():
        lib.fail(f"нет файла: {master}")
    model = model_path(args.model)
    if not model.is_file():
        lib.fail(model_missing(model))
    try:
        import onnxruntime as ort
    except ImportError:
        lib.fail("нужен Python-пакет onnxruntime (pip install onnxruntime); на видеокарте считает onnxruntime-directml, он ставится вместо него")

    ffmpeg = lib.load_config()["ffmpeg"]
    info = fx.stream_info(ffmpeg, master)
    sha = lib.file_sha1(master)
    cache = fx.frames_root() / sha[:12]            # те же кадры, что увидит шейдер: папка общая с light_fx.py
    n = fx.extract_frames(ffmpeg, master, info, cache)
    w, h = info["w"], info["h"]
    whole = args.frames is None
    todo = list(range(n)) if whole else args.frames
    for i in todo:
        if not 0 <= i < n:
            lib.fail(f"кадра {i} нет: в монтаже кадры 0–{n - 1}")
    model_sha = file_sha256(model)
    if model_sha != MODEL["sha256"]:
        print("ВНИМАНИЕ: файл модели не тот, на котором снята проба 28.11.2026 (другая сумма). "
              "Лицензию весов и вид масок проверить самому: Base и Large — некоммерческие.")
    mw, mh = model_input(w, h, args.short)
    made = {"master": master.name, "master_sha1": sha, "frames": n, "size": [w, h], "model_sha256": model_sha,
            "model_input": [mw, mh], "tau": TAU}
    passport = folder / "masks.json"
    if whole and not args.force and passport.exists():
        try:
            old = lib.read_json(passport)
        except (OSError, ValueError):
            old = {}
        if all(old.get(k) == v for k, v in made.items()) and fx.masks_problem(folder, range(n), w, h, n, sha) is None:
            lib.ok(f"{folder} — маски этого монтажа уже лежат ({n} шт., вход модели {mw}x{mh}); снять заново: --force")
            return

    sess = open_session(ort, model, args.cpu)
    name = sess.get_inputs()[0].name
    provider = sess.get_providers()[0]
    print(f"монтаж: {w}x{h}, {n} кадров; вход модели {mw}x{mh}; считает {provider}")
    folder.mkdir(parents=True, exist_ok=True)
    if whole:
        passport.unlink(missing_ok=True)           # прерванный счёт не должен оставить паспорт «всё готово»
    t0 = t1 = time.perf_counter()
    for k, i in enumerate(todo):
        img = Image.open(cache / f"{i:05d}.jpg").convert("RGB")
        x = (np.asarray(img.resize((mw, mh), Image.BILINEAR), np.float32) / 255.0 - MEAN) / STD
        depth = sess.run(None, {name: np.ascontiguousarray(x.transpose(2, 0, 1)[None])})[0]
        Image.fromarray(sky_mask(depth.reshape(depth.shape[-2:]), w, h)).save(folder / f"{i:05d}.png")
        if k == 0:
            t1 = time.perf_counter()               # первый кадр не в счёт: модель разогревается
        elif k == 2 and len(todo) > 20:
            per = (time.perf_counter() - t1) / 2
            print(f"счёт: {per:.2f} с на кадр, весь ролик около {per * len(todo) / 60:.0f} мин"
                  + ("" if args.short <= 518 else " (быстрее: --short 518, тонкое местами теряется)"), flush=True)
    sec = time.perf_counter() - t0
    if whole:
        for p in folder.glob("*.png"):             # маски прежнего, более длинного монтажа
            if re.fullmatch(r"\d{5}", p.stem) and int(p.stem) >= n:
                p.unlink()
        lib.write_json(passport, {**made, "provider": provider, "seconds": round(sec, 1),
                                  "what": "белое — небо (глубина около нуля), чёрное — всё, что перед небом; огонь, дым и дальняя вода тоже белые"})
    lib.ok(f"{folder} — масок {len(todo)} за {sec:.0f} с. В сцене: maskAt(p) / maskBlur(p, lod), белое — небо; "
           "огонь и дым отсекать цветом, первые кадры смотреть глазами (light_fx.py stills)")


if __name__ == "__main__":
    main()
