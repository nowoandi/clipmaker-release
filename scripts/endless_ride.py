# endless_ride.py — бесконечная поездка кодом: машина стоит, мир едет навстречу, петля без шва. Без кредитов.
#
# Зачем: пост Олега Парса 06.12.2026 (t.me/olegparsart/1792) — «копейка» стоит, мимо едут разметка, берёзы, столбы и
# элеватор, петля со звуком мотора без шва, ни одной генерации. Админ 29.12.2026, разобрав канал: «нам нужны только
# интересные, готовые решения для плагинов … давай проверим и интегрируем». Метод автора (по скиллу endless-scene Джозефа Азара, MIT) перенесён на движок logo_bang: та же
# страница three.js в Chrome без окна, кадр — функция времени, ffmpeg собирает.
#
# Для чего: фон hook-ролика под песню о дороге, лете, детстве, ностальгии; заставка; петля для площадок, где ролик
# крутится по кругу. Люди, лица и сюжет — это генераторы, не сюда.
#
#   python endless_ride.py --out ride.mp4 stills                       — ключевые кадры посмотреть глазами
#   python endless_ride.py --out ride.mp4 render                       — ролик и проверки
#   python endless_ride.py --plan plan.json render                     — то же из файла (ключи как у флагов)
#
# Параметры: --camera side|chase|front · --light golden|day|night · --color цвет машины (#b3202a) · --roof rug|luggage|
# none (ковёр, поклажа или пусто на крыше) · --speed км/ч · --loop длина петли, с · --duration длина ролика (петля
# повторяется) · --size 1080x1920 · --fps · --audio своя музыка и --audio-start (без неё — синтезированный мотор,
# --audio none — без звука) · --hero свой предмет вместо машины (.js, см. shared/fx/endless-ride.md) · --seed.
#
# Проверки при render (без них ролик не считается снятым): кадр t = петля совпадает с кадром 0 (шва нет); мир
# движется; кадр не пустой и не залит светом; кадров, размер, длина и звук — как заказано.
# Выход: 0 — снято и проверено; 2 — нет (stderr скажет чем).
import argparse
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "endless_ride.html"
KIT = HERE / "vendor" / "three-kit.js"
DEFAULTS = {"camera": "chase", "light": "golden", "color": "#b3202a", "roof": "rug", "speed": 80.0, "loop": 12.0,
            "duration": None, "size": "1080x1920", "fps": 24, "audio": None, "audio_start": 0.0, "hero": None,
            "seed": 1792}
CAMERAS = ("side", "chase", "front")
LIGHTS = ("golden", "day", "night")
ROOFS = ("rug", "luggage", "none")
SPEED_RANGE = (40.0, 140.0)     # км/ч; медленнее мир не успевает уйти за туман, быстрее ближний слой рябит
LOOP_RANGE = (6.0, 30.0)
DURATION_MAX = 180.0
# Пороги проверок, единица — уровень яркости из 255. SEAM_MAX: кадр t = петля против кадра 0, средняя разница по
# кадру; при честной периодичности она — дрожание округления (замер 29.12.2026 ниже, в endless-ride.md).
# MOTION_MIN: доля пикселей вне силуэта машины, изменившихся за треть петли сильнее MOTION_LEVEL, в процентах.
# Силуэт вырезан, потому что тряска машины сама по себе давала по всему кадру 0,4–2,0 — столько же, сколько едущий
# мир ночью. Замер 29.12.2026 на восьми сочетаниях камеры и света: мир стоит — не больше 0,013%, мир едет — не
# меньше 3,9%. Порог посередине по порядку величины.
SEAM_MAX = 1.0
MOTION_MIN = 0.5
MOTION_LEVEL = 20.0
MASK_GROW = 10
LUMA_RANGE = (8.0, 240.0)
SR = 48000


def options():
    ap = argparse.ArgumentParser(description="Бесконечная поездка кодом: машина стоит, мир едет, петля без шва")
    ap.add_argument("mode", choices=["stills", "render"])
    ap.add_argument("frames", nargs="*", type=int, help="для stills: номера кадров (без них — ключевые моменты)")
    ap.add_argument("--plan", help="план .json с теми же ключами; флаги важнее")
    ap.add_argument("--out")
    ap.add_argument("--camera", choices=CAMERAS)
    ap.add_argument("--light", choices=LIGHTS)
    ap.add_argument("--color")
    ap.add_argument("--roof", choices=ROOFS)
    ap.add_argument("--speed", type=float, help="км/ч")
    ap.add_argument("--loop", type=float, help="длина петли, с")
    ap.add_argument("--duration", type=float, help="длина ролика, с (по умолчанию — одна петля)")
    ap.add_argument("--size")
    ap.add_argument("--fps", type=int)
    ap.add_argument("--audio")
    ap.add_argument("--audio-start", dest="audio_start", type=float)
    ap.add_argument("--hero", help="свой предмет: .js с window.HERO")
    ap.add_argument("--seed", type=int)
    args = ap.parse_args()

    cfg, root = dict(DEFAULTS), Path.cwd()
    if args.plan:
        plan_path = Path(args.plan).resolve()
        if not plan_path.exists():
            lib.fail(f"нет плана: {plan_path}")
        root = plan_path.parent
        cfg.update({k: v for k, v in lib.read_json(plan_path).items() if not k.startswith("_")})
    cfg.update({k: v for k, v in vars(args).items() if v is not None and k not in ("mode", "frames", "plan")})

    if not cfg.get("out"):
        lib.fail("не сказано, куда писать ролик: --out")
    for key, allowed in (("camera", CAMERAS), ("light", LIGHTS), ("roof", ROOFS)):
        if cfg[key] not in allowed:
            lib.fail(f"{key} {cfg[key]!r}: бывает {', '.join(allowed)}")
    if cfg["camera"] == "front" and cfg["light"] == "night":
        # 29.12.2026: фары бьют в объектив, засветка на полкадра, мира за машиной не видно (движение 0,02%)
        lib.fail("ночью камера спереди смотрит в фары: кадр засвечен, мира не видно. Взять --camera chase или side")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(cfg["color"])):
        lib.fail(f"цвет {cfg['color']!r}: нужен вид #rrggbb, например #b3202a")
    m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", str(cfg["size"]))
    if not m or int(m.group(1)) % 2 or int(m.group(2)) % 2:
        lib.fail(f"размер {cfg['size']!r}: нужен ШИРИНАxВЫСОТА чётными числами, например 1080x1920")
    cfg["w"], cfg["h"] = int(m.group(1)), int(m.group(2))
    speed, loop = float(cfg["speed"]), float(cfg["loop"])
    if not SPEED_RANGE[0] <= speed <= SPEED_RANGE[1]:
        lib.fail(f"скорость {speed} км/ч: сцена держит от {SPEED_RANGE[0]:.0f} до {SPEED_RANGE[1]:.0f}")
    if not LOOP_RANGE[0] <= loop <= LOOP_RANGE[1]:
        lib.fail(f"петля {loop} с: от {LOOP_RANGE[0]:.0f} до {LOOP_RANGE[1]:.0f} с")
    if int(cfg["fps"]) not in (24, 25, 30):
        lib.fail("частота кадров: 24, 25 или 30")
    cfg["fps"] = int(cfg["fps"])
    if abs(loop * cfg["fps"] - round(loop * cfg["fps"])) > 1e-6:
        lib.fail(f"петля {loop} с при {cfg['fps']} к/с — не целое число кадров, шов будет виден")
    dur = float(cfg["duration"]) if cfg.get("duration") else loop
    if not loop <= dur <= DURATION_MAX:
        lib.fail(f"длина ролика {dur} с: от одной петли ({loop} с) до {DURATION_MAX:.0f} с")
    cfg["speed"], cfg["loop"], cfg["duration"] = speed, loop, dur
    cfg["out"] = (root / cfg["out"]).resolve()
    if cfg.get("hero"):
        cfg["hero"] = (root / cfg["hero"]).resolve()
        if not cfg["hero"].exists():
            lib.fail(f"нет файла предмета: {cfg['hero']}")
    a = cfg.get("audio")
    cfg["audio"] = None if a in (None, "", "synth") else ("none" if a == "none" else (root / a).resolve())
    if isinstance(cfg["audio"], Path) and not cfg["audio"].exists():
        lib.fail(f"нет звука: {cfg['audio']}")
    return args, cfg


class Stage:
    """Chrome без окна со страницей-движком. Отдаёт только свои файлы, всё остальное запрещено (как logo_bang.py)."""

    def __init__(self, cfg):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            lib.fail("нужен Python-пакет playwright (pip install playwright) и установленный Chrome")
        scene = {k: cfg[k] for k in ("w", "h", "fps", "loop", "camera", "light", "color", "roof", "seed")}
        scene["speed"] = cfg["speed"] / 3.6
        self.files = {
            "/index.html": ("text/html", ENGINE.read_bytes()),
            "/three-kit.js": ("text/javascript", KIT.read_bytes()),
            "/cfg.js": ("text/javascript", ("window.CFG = " + json.dumps(scene, ensure_ascii=False) + ";").encode()),
            "/hero.js": ("text/javascript", cfg["hero"].read_bytes() if cfg.get("hero") else b""),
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
        self.page.goto("http://endless-ride.local/index.html")
        try:
            self.page.wait_for_function("window.ready === true", timeout=120000)
        except Exception:
            self.close()
            lib.fail("сцена не запустилась:\n" + "\n".join(self.errors)[:3000])
        problem = self.page.evaluate("window.problem || null")
        if problem:
            self.close()
            lib.fail("сцена упала:\n" + str(problem.get("error"))[:3000])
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

    def hero_mask(self):
        """Силуэт машины в кадре 0, расширенный на MASK_GROW пикселей: тряска и тень за его край не выходят."""
        self.page.evaluate("window.renderFrame(0)")
        self.page.evaluate("window.heroMask()")
        m = luma(self.page.screenshot(type="png")) > 128
        for _ in range(MASK_GROW):
            g = m.copy()
            g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
            m = g
        return m

    def close(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()


def write_engine(path, loop, duration, speed_kmh, seed):
    """Мотор и дорога синтезом, периодичные с петлёй: спектр строится на отрезке петли, поэтому шва нет и в звуке.

    Гул — гармоники частоты вспышек четырёхцилиндрового мотора (обороты растут со скоростью), шорох шин — шум
    150–2500 Гц, ветер — шум ниже 300 Гц. Каждая частота стоит на сетке k/петля."""
    rng = np.random.default_rng(seed)
    n = int(round(SR * loop))
    f = np.fft.rfftfreq(n, 1 / SR)
    rpm = 1100 + speed_kmh * 28
    fire = rpm / 60 * 2

    def channel():
        spec = np.zeros(len(f), complex)
        for mult, amp in ((0.5, 0.55), (1.0, 1.0), (1.5, 0.35), (2.0, 0.5), (3.0, 0.22), (4.0, 0.12)):
            centre = fire * mult
            for d in np.linspace(-1.2, 1.2, 7):                       # чуть размытая линия, а не чистый тон
                k = int(round((centre + d) * loop))
                if 0 < k < len(f):
                    spec[k] += amp * np.exp(-d * d) * np.exp(2j * np.pi * rng.random()) * n * 0.012
        band = (1 / np.sqrt(1 + (f / 2500) ** 4)) / np.sqrt(1 + (150 / np.maximum(f, 1)) ** 4)
        wind = 1 / np.sqrt(1 + (f / 300) ** 4) * 0.8
        noise = (band * 0.9 + wind) / np.sqrt(np.maximum(f, 20) / 20)
        spec += noise * np.exp(2j * np.pi * rng.random(len(f))) * np.sqrt(n) * 0.9
        spec[0] = 0
        x = np.fft.irfft(spec, n)
        t = np.arange(n) / SR
        wob = 1 + 0.07 * np.sin(2 * np.pi * round(0.6 * loop) * t / loop) + 0.04 * np.sin(2 * np.pi * round(1.9 * loop) * t / loop + 1.1)
        return x * wob

    left, right = channel(), channel()
    peak = max(np.abs(left).max(), np.abs(right).max()) or 1
    left, right = left / peak * 0.42, right / peak * 0.42
    reps = int(np.ceil(duration / loop))
    total = int(round(SR * duration))
    st = np.stack([np.tile(left, reps)[:total], np.tile(right, reps)[:total]], axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((st * 32767).astype("<i2").tobytes())


def world_motion(a, b, hero):
    """Доля пикселей вне силуэта машины, изменившихся сильнее MOTION_LEVEL, в процентах."""
    keep = ~hero
    return float((np.abs(a - b)[keep] > MOTION_LEVEL).mean() * 100) if keep.any() else 0.0


def key_frames(total):
    return [0, total // 4, total // 2, 3 * total // 4]


def luma(png):
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(np.float32)
    return a @ np.array([0.299, 0.587, 0.114], np.float32)


# Матрица bt709 названа явно: без неё ffmpeg пишет кадр RGB по bt601, а плеер читает как bt709 (см. logo_bang.py).
COLOR = ["-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-colorspace", "bt709",
         "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def count_frames(ffmpeg, path):
    r = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(path), "-map", "0:v:0", "-f", "null", "-"],
                       capture_output=True, encoding="utf-8", errors="replace")
    found = re.findall(r"frame=\s*(\d+)", r.stderr or "")
    return int(found[-1]) if found else None


def main():
    lib.setup_io()
    args, cfg = options()
    ffmpeg = lib.load_config()["ffmpeg"]
    fps = cfg["fps"]
    period = int(round(cfg["loop"] * fps))         # кадров в петле: кадр period совпадает с кадром 0
    total = int(round(cfg["duration"] * fps))
    out = cfg["out"]
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.mode == "stills":
        picks = args.frames or key_frames(period)
        bad = [i for i in picks if not 0 <= i <= period]
        if bad:
            lib.fail(f"кадры вне петли (0..{period}): {bad}")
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

    tmp = Path(tempfile.mkdtemp(prefix="endless_ride_"))
    loop_file = tmp / "loop.mp4"
    stage = Stage(cfg)
    hero = stage.hero_mask()
    checks = {}
    motion_i = period // 3
    enc = subprocess.Popen([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe",
                            "-c:v", "png", "-framerate", str(fps), "-i", "-", *COLOR, "-c:v", "libx264",
                            "-preset", "slow", "-crf", "16", "-g", str(fps * 2), str(loop_file)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    t0 = time.time()
    try:
        for i in range(period + 1):
            png = stage.frame(i)
            if i in (0, motion_i, period):
                checks[i] = luma(png)
            if i == period:
                break                       # кадр шва только для проверки, в ролик не идёт
            try:
                enc.stdin.write(png)
            except (BrokenPipeError, OSError):
                break
            if i % (fps * 2) == 0:
                print(f"кадр {i}/{period}  {time.time() - t0:.0f} с", flush=True)
    finally:
        stage.close()
        try:
            enc.stdin.close()
        except OSError:
            pass
        err = enc.stderr.read().decode("utf-8", "replace")
        enc.wait()
    if enc.returncode != 0:
        lib.fail("ffmpeg не собрал петлю:\n" + err[:2000])
    print(f"снято {period} кадров петли за {time.time() - t0:.0f} с")

    problems = []
    seam = float(np.abs(checks[period] - checks[0]).mean())
    if seam > SEAM_MAX:
        problems.append(f"шов виден: кадр {period} отличается от кадра 0 на {seam:.2f} при пороге {SEAM_MAX}")
    motion = world_motion(checks[0], checks[motion_i], hero)
    if motion < MOTION_MIN:
        problems.append(f"мир не едет: за треть петли изменилось {motion:.2f}% кадра при пороге {MOTION_MIN}%")
    mean0 = float(checks[0].mean())
    if not LUMA_RANGE[0] <= mean0 <= LUMA_RANGE[1]:
        problems.append(f"кадр пустой или залит: средняя яркость {mean0:.0f}, норма {LUMA_RANGE[0]:.0f}–{LUMA_RANGE[1]:.0f}")
    print(f"петля: шов {seam:.2f}; движение {motion:.1f}% кадра; яркость {mean0:.0f}")
    if problems:
        lib.fail("петля не прошла проверки:\n  " + "\n  ".join(problems))

    sound = None
    if cfg["audio"] is None:
        sound = tmp / "engine.wav"
        write_engine(sound, cfg["loop"], cfg["duration"], cfg["speed"], cfg["seed"])
    elif cfg["audio"] != "none":
        sound = cfg["audio"]
    part = out.with_name(out.stem + ".part" + out.suffix)
    cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-stream_loop", "-1", "-i", str(loop_file)]
    if sound:
        if sound == cfg.get("audio"):
            cmd += ["-ss", f"{float(cfg['audio_start']):.3f}", "-t", f"{cfg['duration']:.3f}"]
        cmd += ["-i", str(sound), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "256k"]
        if sound == cfg.get("audio"):
            # своя музыка: короче ролика — добивается тишиной, в конце короткое затухание (как logo_bang.py)
            cmd += ["-af", f"apad,afade=t=out:st={max(0.0, cfg['duration'] - 0.6):.3f}:d=0.6"]
    else:
        cmd += ["-an"]
    # -t при копировании режет по пакетам и оставлял два лишних кадра (замер 29.12.2026: 290 вместо 288);
    # число кадров названо явно.
    cmd += ["-t", f"{cfg['duration']:.3f}", "-frames:v", str(total), "-c:v", "copy", "-movflags", "+faststart", str(part)]
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        part.unlink(missing_ok=True)
        lib.fail("ffmpeg не собрал ролик:\n" + (r.stderr or "")[:2000])

    n = count_frames(ffmpeg, part)
    if n != total:
        problems.append(f"кадров {n}, заказано {total}")
    info = lib.probe_clip(ffmpeg, part) or {}
    if (info.get("width"), info.get("height")) != (cfg["w"], cfg["h"]):
        problems.append(f"размер {info.get('width')}x{info.get('height')}, заказан {cfg['w']}x{cfg['h']}")
    if info.get("duration") is None or abs(info["duration"] - cfg["duration"]) > 1.5 / fps + 0.05:
        problems.append(f"длина {info.get('duration')} с, заказано {cfg['duration']} с")
    if bool(sound) != bool(info.get("audio")):
        problems.append("звука нет, а он заказан" if sound else "звук есть, а заказан ролик без звука")
    if problems:
        part.unlink(missing_ok=True)
        lib.fail("ролик не прошёл проверки:\n  " + "\n  ".join(problems))
    part.replace(out)
    print(f"ролик: кадров {n}; "
          f"{info['width']}x{info['height']}; {info['duration']:.2f} с; звук {'есть' if info.get('audio') else 'нет'}")
    lib.ok(f"ролик {out}")


if __name__ == "__main__":
    main()
