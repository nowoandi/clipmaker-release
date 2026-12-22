# logo_bang.py — 3D-ролик кодом: символ взрывается в сотни нот, камера пролетает сквозь них, ноты собираются в надпись.
#
# Зачем: проба «П.А.М.П. — большой взрыв» 13.12.2026. Ролик сделан двумя способами: в браузере (three.js, около
# минуты на 10 с) и в Blender/Cycles (13 минут). Админ сравнил: «особо разницы нет, ты сделал почти так же хорошо»,
# и попросил: «было бы неплохо именно добавить простой вариант … чтобы ты мог быстро этим воспользоваться».
# Поэтому здесь браузерный способ: заставка, логотип, финал клипа, хук без кредитов и без нейросетей.
#
# Как устроено: страница logo_bang.html считает кадр по времени в Chrome без окна (WebGL), ffmpeg собирает кадры
# со звуком. Внешние запросы запрещены: библиотеки (scripts/vendor/three-kit.js) и шрифты отдаются из файлов.
#
#   python logo_bang.py --text "П.А.М.П." --out ролик.mp4 stills          — ключевые кадры посмотреть глазами
#   python logo_bang.py --text "П.А.М.П." --out ролик.mp4 render          — весь ролик и проверки
#   python logo_bang.py --plan план.json render                            — то же из файла (ключи как у флагов)
#
# Параметры: --text надпись · --symbol что взрывается (по умолчанию скрипичный ключ) · --metal gold|silver|rose|copper
# · --duration секунд · --boom секунда удара · --size 1080x1920 · --fps · --font шрифт надписи (.ttf/.otf)
# · --audio своя музыка и --audio-start откуда её брать (без неё — синтезированный звук, --audio none — без звука).
# Удар ставят на сильную долю трека: так взрыв попадает в музыку.
#
# Проверки при render (без них ролик не считается снятым): кадров столько, сколько заказано; размер и длина ролика
# совпадают; звук есть, если заказан; последний кадр не пустой (надпись видна); через секунду после удара вспышка
# погасла, а не залила кадр белым насовсем.
# Выход: 0 — снято и проверено; 2 — нет (stderr скажет чем).
import argparse
import io
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import logo_bang_sound

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "logo_bang.html"
KIT = HERE / "vendor" / "three-kit.js"
FONTS = Path("C:/Windows/Fonts")
DEFAULTS = {"symbol": "\U0001D11E", "metal": "gold", "duration": 10.0, "boom": 2.5, "size": "1080x1920", "fps": 24,
            "font": str(FONTS / "georgiab.ttf"), "symbol_font": str(FONTS / "seguisym.ttf"),
            "audio": None, "audio_start": 0.0, "seed": 520}
METALS = ("gold", "silver", "rose", "copper")
# Сцена поставлена на 10 с с ударом на 2,5 с. До удара и после него время растягивается отдельно; дальше этих
# пределов ноты разлетаются слишком быстро или висят без дела (растяжение больше двух раз не смотрели).
BOOM_RANGE = (1.0, 6.0)
AFTER_RANGE = (5.0, 15.0)
TEXT_MAX = 24               # длиннее надпись становится тонкой полоской в вертикальном кадре
# Пороги проверки картинки, единица — уровень яркости из 255. Замер на пробе «П.А.М.П.» 13.12.2026 (1080x1920):
# средняя полоса последнего кадра с надписью 66, пустой фон того же кадра 0,2. Кадры сразу после удара белые по
# замыслу (230–240 в среднем), через секунду 153, через две 140.
LOGO_BAND_MIN = 25.0
FLASH_MEAN_MAX = 215.0
FLASH_AFTER = 1.0           # секунд после удара в исходном времени сцены


def options():
    ap = argparse.ArgumentParser(description="3D-ролик кодом: взрыв символа в ноты и сборка надписи")
    ap.add_argument("mode", choices=["stills", "render"])
    ap.add_argument("frames", nargs="*", type=int, help="для stills: номера кадров (без них — ключевые моменты)")
    ap.add_argument("--plan", help="план .json с теми же ключами (text, out, symbol, metal, duration, boom, size, fps, font, audio, audio_start); флаги важнее")
    ap.add_argument("--text")
    ap.add_argument("--out")
    ap.add_argument("--symbol")
    ap.add_argument("--metal", choices=METALS)
    ap.add_argument("--duration", type=float)
    ap.add_argument("--boom", type=float)
    ap.add_argument("--size")
    ap.add_argument("--fps", type=int)
    ap.add_argument("--font")
    ap.add_argument("--audio")
    ap.add_argument("--audio-start", dest="audio_start", type=float)
    args = ap.parse_args()

    cfg, root = dict(DEFAULTS), Path.cwd()
    if args.plan:
        plan_path = Path(args.plan).resolve()
        if not plan_path.exists():
            lib.fail(f"нет плана: {plan_path}")
        root = plan_path.parent
        cfg.update({k: v for k, v in lib.read_json(plan_path).items() if not k.startswith("_")})
    cfg.update({k: v for k, v in vars(args).items() if v is not None and k not in ("mode", "frames", "plan")})

    if not str(cfg.get("text") or "").strip():
        lib.fail("нет надписи: --text")
    if len(cfg["text"]) > TEXT_MAX:
        lib.fail(f"надпись длиннее {TEXT_MAX} знаков: в кадре она станет тонкой полоской. Сократить")
    if not cfg.get("out"):
        lib.fail("не сказано, куда писать ролик: --out")
    if cfg["metal"] not in METALS:
        lib.fail(f"металл {cfg['metal']!r}: бывает {', '.join(METALS)}")
    m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", str(cfg["size"]))
    if not m or int(m.group(1)) % 2 or int(m.group(2)) % 2:
        lib.fail(f"размер {cfg['size']!r}: нужен ШИРИНАxВЫСОТА чётными числами, например 1080x1920")
    cfg["w"], cfg["h"] = int(m.group(1)), int(m.group(2))
    dur, boom = float(cfg["duration"]), float(cfg["boom"])
    if not BOOM_RANGE[0] <= boom <= BOOM_RANGE[1]:
        lib.fail(f"удар на {boom} с: сцена держит удар от {BOOM_RANGE[0]} до {BOOM_RANGE[1]} с")
    if not AFTER_RANGE[0] <= dur - boom <= AFTER_RANGE[1]:
        lib.fail(f"после удара {dur - boom:.1f} с: сцене нужно от {AFTER_RANGE[0]} до {AFTER_RANGE[1]} с "
                 f"(ролик от {boom + AFTER_RANGE[0]} до {boom + AFTER_RANGE[1]} с при ударе на {boom} с)")
    cfg["duration"], cfg["boom"] = dur, boom
    if int(cfg["fps"]) not in (24, 25, 30):
        lib.fail("частота кадров: 24, 25 или 30")
    cfg["fps"] = int(cfg["fps"])
    cfg["out"] = (root / cfg["out"]).resolve()
    for key in ("font", "symbol_font"):
        p = (root / cfg[key]).resolve()
        if not p.exists():
            lib.fail(f"нет шрифта {key}: {p}")
        cfg[key] = p
    a = cfg.get("audio")
    cfg["audio"] = None if a in (None, "", "synth") else ("none" if a == "none" else (root / a).resolve())
    if isinstance(cfg["audio"], Path) and not cfg["audio"].exists():
        lib.fail(f"нет звука: {cfg['audio']}")
    return args, cfg


class Stage:
    """Chrome без окна со страницей-движком. Отдаёт только свои файлы, всё остальное запрещено."""

    def __init__(self, cfg):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            lib.fail("нужен Python-пакет playwright (pip install playwright) и установленный Chrome")
        import json
        scene = {k: cfg[k] for k in ("w", "h", "fps", "duration", "boom", "text", "symbol", "metal", "seed")}
        self.files = {
            "/index.html": ("text/html", ENGINE.read_bytes()),
            "/three-kit.js": ("text/javascript", KIT.read_bytes()),
            "/cfg.js": ("text/javascript", ("window.CFG = " + json.dumps(scene, ensure_ascii=False) + ";").encode()),
            "/font/logo.ttf": ("font/ttf", cfg["font"].read_bytes()),
            "/font/symbol.ttf": ("font/ttf", cfg["symbol_font"].read_bytes()),
        }
        self.pw = sync_playwright().start()
        # Без этих ключей Chrome без окна считает WebGL на процессоре: кадр идёт секунды вместо долей секунды.
        gpu = ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"] if sys.platform == "win32" else []
        try:
            self.browser = self.pw.chromium.launch(channel="chrome", headless=True, args=gpu)
        except Exception as e:
            self.pw.stop()
            lib.fail(f"Chrome не запускается: {str(e)[:300]}")
        self.page = self.browser.new_page(viewport={"width": cfg["w"], "height": cfg["h"]}, device_scale_factor=1)
        self.page.route("**/*", self.serve)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.goto("http://logo-bang.local/index.html")
        try:
            self.page.wait_for_function("window.ready === true", timeout=120000)
        except Exception:
            self.close()
            lib.fail("сцена не запустилась:\n" + "\n".join(self.errors)[:3000])
        problem = self.page.evaluate("window.problem || null")
        if problem:
            self.close()
            if problem.get("error"):
                lib.fail("сцена упала:\n" + problem["error"][:3000])
            lost = "; ".join(f"{k}: {' '.join(v)}" for k, v in problem.items() if v)
            lib.fail(f"в шрифте нет знаков ({lost}). Взять другой шрифт (--font) или другую надпись")
        self.info = self.page.evaluate("window.info()")
        print("отрисовка:", self.info)
        if "SwiftShader" in str(self.info.get("gpu")):
            print("ВНИМАНИЕ: Chrome считает без видеокарты, ролик будет идти в десятки раз дольше")

    def serve(self, route):
        path = re.sub(r"^https?://[^/]+", "", route.request.url).split("?")[0]
        if path in self.files:
            ctype, body = self.files[path]
            route.fulfill(status=200, content_type=ctype, body=body)
        else:
            route.abort()

    def frame(self, i):
        self.page.evaluate("i => window.renderFrame(i)", i)
        return self.page.screenshot(type="png")

    def close(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()


def key_frames(cfg):
    fps, b, d = cfg["fps"], cfg["boom"], cfg["duration"]
    k = (d - b) / 7.5
    marks = [0.3, b - 0.3, b + 0.15, b + 1.5 * k, b + 3.5 * k, b + 5.0 * k, b + 6.0 * k, d - 0.05]
    return [min(int(round(m * fps)), int(d * fps) - 1) for m in marks]


def luma(png):
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(np.float32)
    return a @ np.array([0.299, 0.587, 0.114], np.float32)


def encode_cmd(ffmpeg, cfg, sound, out):
    cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
           "-f", "image2pipe", "-c:v", "png", "-framerate", str(cfg["fps"]), "-i", "-"]
    if sound:
        if sound == cfg.get("audio"):
            cmd += ["-ss", f"{float(cfg['audio_start']):.3f}", "-t", f"{cfg['duration']:.3f}"]
        # Музыка короче ролика добивается тишиной, длина задаётся явно. С -shortest ffmpeg заканчивал ролик вместе с
        # музыкой и бросал читать кадры (13.12.2026: музыка 10 с, ролик 12 с — оборванная труба).
        cmd += ["-i", str(sound), "-map", "0:v", "-map", "1:a",
                "-af", f"apad,afade=t=out:st={cfg['duration'] - 0.6:.3f}:d=0.6", "-c:a", "aac", "-b:a", "256k"]
    cmd += ["-t", f"{cfg['duration']:.3f}"]
    # Матрица bt709 названа явно: без неё ffmpeg пишет кадр RGB по bt601, а плеер читает как bt709 — золото желтеет.
    cmd += ["-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-movflags", "+faststart", str(out)]
    return cmd


def count_frames(ffmpeg, path):
    r = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(path), "-map", "0:v:0", "-f", "null", "-"],
                       capture_output=True, encoding="utf-8", errors="replace")
    found = re.findall(r"frame=\s*(\d+)", r.stderr or "")
    return int(found[-1]) if found else None


def main():
    lib.setup_io()
    args, cfg = options()
    ffmpeg = lib.load_config()["ffmpeg"]
    total = int(round(cfg["duration"] * cfg["fps"]))
    out = cfg["out"]
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.mode == "stills":
        picks = args.frames or key_frames(cfg)
        bad = [i for i in picks if not 0 <= i < total]
        if bad:
            lib.fail(f"кадры вне ролика (0..{total - 1}): {bad}")
        folder = out.with_name(out.stem + "-stills")
        folder.mkdir(exist_ok=True)
        stage = Stage(cfg)
        try:
            for i in picks:
                (folder / f"f{i:04d}.png").write_bytes(stage.frame(i))
        finally:
            stage.close()
        lib.ok(f"{len(picks)} кадров в {folder}: {', '.join(str(i) for i in picks)}")
        return

    tmp = Path(tempfile.mkdtemp(prefix="logo_bang_"))
    sound = None
    if cfg["audio"] is None:
        sound = tmp / "sound.wav"
        logo_bang_sound.write_sound(sound, cfg["duration"], cfg["boom"], cfg["seed"])
    elif cfg["audio"] != "none":
        sound = cfg["audio"]

    part = out.with_name(out.stem + ".part" + out.suffix)
    stage = Stage(cfg)
    k_after = (cfg["duration"] - cfg["boom"]) / 7.5
    boom_i = min(total - 1, int(round((cfg["boom"] + FLASH_AFTER * k_after) * cfg["fps"])))
    checks = {}
    enc = subprocess.Popen(encode_cmd(ffmpeg, cfg, sound, part), stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    t0 = time.time()
    try:
        for i in range(total):
            png = stage.frame(i)
            if i in (boom_i, total - 1):
                checks[i] = luma(png)
            try:
                enc.stdin.write(png)
            except (BrokenPipeError, OSError):
                break                   # ffmpeg вышел сам; почему — скажет его вывод ниже
            if i % (cfg["fps"] * 2) == 0:
                print(f"кадр {i}/{total}  {time.time() - t0:.0f} с", flush=True)
    finally:
        stage.close()
        try:
            enc.stdin.close()
        except OSError:
            pass
        err = enc.stderr.read().decode("utf-8", "replace")
        enc.wait()
    if enc.returncode != 0:
        part.unlink(missing_ok=True)
        lib.fail("ffmpeg не собрал ролик:\n" + err[:2000])
    print(f"снято {total} кадров за {time.time() - t0:.0f} с")

    problems = []
    n = count_frames(ffmpeg, part)
    if n != total:
        problems.append(f"кадров {n}, заказано {total}")
    info = lib.probe_clip(ffmpeg, part) or {}
    if (info.get("width"), info.get("height")) != (cfg["w"], cfg["h"]):
        problems.append(f"размер {info.get('width')}x{info.get('height')}, заказан {cfg['w']}x{cfg['h']}")
    if info.get("duration") is None or abs(info["duration"] - cfg["duration"]) > 1.5 / cfg["fps"] + 0.05:
        problems.append(f"длина {info.get('duration')} с, заказано {cfg['duration']} с")
    if bool(sound) != bool(info.get("audio")):
        problems.append("звука нет, а он заказан" if sound else "звук есть, а заказан ролик без звука")
    last = checks[total - 1]
    band = last[int(last.shape[0] * 0.4):int(last.shape[0] * 0.6)].mean()
    if band < LOGO_BAND_MIN:
        problems.append(f"последний кадр пустой: яркость полосы надписи {band:.1f} при пороге {LOGO_BAND_MIN}")
    flash = checks[boom_i].mean()
    if flash > FLASH_MEAN_MAX:
        problems.append(f"вспышка не гаснет: через {FLASH_AFTER} с после удара средняя яркость {flash:.0f} "
                        f"при пороге {FLASH_MEAN_MAX:.0f}")
    if problems:
        part.unlink(missing_ok=True)
        lib.fail("ролик не прошёл проверки:\n  " + "\n  ".join(problems))
    part.replace(out)
    print(f"проверки: кадров {n}; {info['width']}x{info['height']}; {info['duration']:.2f} с; "
          f"звук {'есть' if info.get('audio') else 'нет'}; надпись {band:.1f}; после удара {flash:.0f}")
    lib.ok(f"ролик {out}")


if __name__ == "__main__":
    main()
