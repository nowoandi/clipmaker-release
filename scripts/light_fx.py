# light_fx.py — свет кодом поверх готового монтажа (R41).
#
# Зачем: «Echo», 27.11.2026. Генератор не попадает светом в удар: лампы, звёзды и луна живут сами
# по себе. Проба показала, что свет можно досчитать кодом уже после монтажа: звёзды за людьми, лампы на каждый
# удар бочки, луна на слове песни. Админ: «Очень интересно, прямо прикольно получилось» и «Да, делай шагом».
#
# Как устроено: монтаж раскладывается на кадры, каждый кадр проходит через страницу light_fx.html в Chrome без
# окна (WebGL), сцена проекта считает ДОБАВЛЕННЫЙ свет, ffmpeg собирает кадры обратно со звуком монтажа.
# Сцена и числа ролика лежат в проекте (план .json и сцена .js); здесь только то, что одинаково для всех.
#
#   python light_fx.py --plan <план.json> stills 0 75 139     — отдельные кадры посмотреть глазами
#   python light_fx.py --plan <план.json> render              — весь ролик и проверки
#
# Необязательное поле плана masks — папка готовых масок, по PNG на кадр (см. light_fx_mask.py): сцена читает их
# через maskAt / maskBlur там, где фон по цвету не отделить. До съёмки сверяются число и размер масок.
#
# Проверки при render (без них ролик не считается снятым):
#   сила 0 возвращает кадр монтажа; кодирование не сдвигает цвет; кадров столько же; звук совпадает побитно.
# Сторож: если шаг съёмки стоит дольше STALL_SEC, кодер останавливается, недописанный ролик удаляется, выход 2.
# Кадры монтажа лежат во временной папке, общей для всех сессий: съёмка их не стирает, убирает запуск через сутки простоя.
# Выход: 0 — снято и проверено; 2 — нет (stderr скажет чем).
import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

import numpy as np
from PIL import Image

ENGINE = Path(__file__).resolve().with_suffix(".html")
LUMA = np.array([0.299, 0.587, 0.114], np.float32)
SAMPLES = 8                 # столько кадров сверяется попиксельно
# Пороги взяты с запасом от замера 27.11.2026 (1080x1920, 422 кадра: сила 0 дала 0,00 и 0,0; кодирование 1,25 и 0,28).
# Единица — уровень яркости из 255.
ZERO_MEAN_MAX = 0.5         # сила 0: средняя разница с кадром монтажа
ZERO_P999_MAX = 2.0         # сила 0: 99,9-й процентиль разницы
ENCODE_MEAN_MAX = 4.0       # после кодирования: средняя разница с тем, что отдали кодеру
ENCODE_BIAS_MAX = 1.0       # после кодирования: сдвиг любого из каналов (так ловится чужая матрица цвета)
# Сторож. Кадр 1080x1920 идёт 0,3–0,5 с (замер 27.11.2026). Столько тишины на одном шаге — зависание, а не медленная машина.
STALL_SEC = 120
# Кадры монтажа во временной папке: столько часов к папке никто не обращался — её убирает следующий запуск.
FRAMES_IDLE_HOURS = 24
FRAMES_BUSY_SEC = 120       # недописанная папка кадров моложе этого — её прямо сейчас раскладывает другая сессия


# ── видео ─────────────────────────────────────────────────────────────────────────────────────
def stream_info(ffmpeg, path):
    """Размер, частота, диапазон и матрица цвета видеодорожки по `ffmpeg -i` (ffprobe в поставке нет, R22)."""
    r = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(path)], capture_output=True, encoding="utf-8", errors="replace")
    line = next((l for l in (r.stderr or "").splitlines() if "Video:" in l), None)
    if not line:
        lib.fail(f"в {path} нет видеодорожки")
    wh = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})(?=[\s,\[])", line)
    fps = re.search(r"([\d.]+) fps", line)
    if not wh or not fps:
        lib.fail(f"не читается размер или частота кадров: {path}")
    return {"w": int(wh.group(1)), "h": int(wh.group(2)), "fps": float(fps.group(1)),
            "range": "pc" if re.search(r"\(pc[,)]", line) or "yuvj" in line else "tv",
            "matrix": "bt601" if re.search(r"bt470bg|smpte170m", line) else "bt709",
            "audio": "Audio:" in (r.stderr or "")}


def to_rgb_filter(info):
    return (f"scale=in_color_matrix={info['matrix']}:out_color_matrix=bt601:in_range={info['range']}:out_range=pc:"
            "flags=accurate_rnd+full_chroma_int")


# Кадры монтажа лежат во временной папке, одной на монтаж (имя — начало его суммы) и общей для всех сессий.
# Повод для правил ниже: 28.11.2026 две сессии работали на одном монтаже, и съёмка одной, закончившись, стёрла кадры,
# по которым в ту же минуту шли stills другой. Поэтому:
#   съёмка кадры за собой не стирает — папку убирает следующий запуск, когда к ней сутки никто не обращался;
#   раскладка идёт в свою папку и становится общей одним переименованием — две сессии не пишут в одни файлы;
#   готовая папка переиспользуется: повторные stills и съёмка по тому же монтажу кадры заново не раскладывают.
def frames_root():
    return Path(tempfile.gettempdir()) / "clipmaker-light-fx"


def purge_frames(root, keep=None, idle_hours=FRAMES_IDLE_HOURS, now=None):
    """Убрать папки кадров, к которым давно никто не обращался (кроме keep). Возвращает имена убранных."""
    now, gone = now or time.time(), []
    if not root.is_dir():
        return gone
    for d in root.iterdir():
        if not d.is_dir() or d.name == keep:
            continue
        try:
            stamp = d / "used"
            last = (stamp if stamp.exists() else d).stat().st_mtime
        except OSError:
            continue
        if now - last > idle_hours * 3600:
            shutil.rmtree(d, ignore_errors=True)
            if not d.exists():
                gone.append(d.name)
    return gone


def settle_frames(part, cache):
    """Свою готовую раскладку сделать общей. Если другая сессия успела раньше, остаётся её папка, своя убирается."""
    done = cache / "frames.json"
    if not done.exists() and cache.exists():
        # Папка без отметки о конце — обрывок прерванной раскладки. Свежую не трогаем: её может прямо сейчас
        # раскладывать сессия на прежней версии скрипта, которая пишет сразу в общую папку.
        if time.time() - cache.stat().st_mtime < FRAMES_BUSY_SEC:
            shutil.rmtree(part, ignore_errors=True)
            lib.fail(f"папку кадров {cache} прямо сейчас раскладывает другая сессия: запустить ещё раз через минуту")
        shutil.rmtree(cache, ignore_errors=True)
    if not cache.exists():
        try:
            part.rename(cache)
            return
        except OSError:
            pass                                    # в этот миг папку заняла другая сессия
    shutil.rmtree(part, ignore_errors=True)
    if not done.exists():
        lib.fail(f"папка кадров {cache} не дописана и не убирается: удалить её руками и запустить ещё раз")


def extract_frames(ffmpeg, master, info, cache):
    """Монтаж -> JPEG 4:4:4 в полном диапазоне с матрицей bt601: так кадр без сдвига цвета читает Chrome."""
    done = cache / "frames.json"
    if not done.exists():
        part = cache.with_name(f"{cache.name}.part-{os.getpid()}")
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        r = subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(master), "-vf",
                            to_rgb_filter(info) + ",format=yuvj444p", "-q:v", "1", "-start_number", "0", str(part / "%05d.jpg")],
                           capture_output=True, encoding="utf-8", errors="replace")
        n = len(list(part.glob("*.jpg")))
        if r.returncode != 0 or n == 0:
            shutil.rmtree(part, ignore_errors=True)
            lib.fail(f"монтаж не раскладывается на кадры: {(r.stderr or '')[-400:]}")
        lib.write_json(part / "frames.json", {"frames": n})
        settle_frames(part, cache)
    try:
        (cache / "used").write_text(str(int(time.time())), encoding="utf-8")       # отметка для purge_frames: папкой пользуются
    except OSError:
        pass
    return lib.read_json(done)["frames"]


def load_frame(cache, i):
    return np.asarray(Image.open(cache / f"{i:05d}.jpg").convert("RGB")).astype(np.float32)


def snap_cuts(diffs, cuts_sec, fps, reach=3):
    """Секунды склеек из монтажного плана -> первые кадры планов: рядом с секундой берётся кадр с наибольшим
    скачком картинки (round() ошибается на кадр: 8,144 с при 30 к/с — это кадр 245, а не 244)."""
    out = [0]
    for sec in sorted(cuts_sec):
        c = int(round(sec * fps))
        lo, hi = max(1, c - reach), min(len(diffs), c + reach)
        if lo > hi:
            continue
        out.append(lo + int(np.argmax(diffs[lo - 1:hi])))
    return sorted(set(out))


def frame_diffs(cache, n):
    """Скачок картинки между соседними кадрами: diffs[i-1] — между кадрами i-1 и i."""
    prev, out = None, []
    for i in range(n):
        a = np.asarray(Image.open(cache / f"{i:05d}.jpg").convert("L").resize((108, 192))).astype(np.float32)
        if prev is not None:
            out.append(float(np.abs(a - prev).mean()))
        prev = a
    return np.array(out)


# ── звук ──────────────────────────────────────────────────────────────────────────────────────
def kicks_of(low, t, floor=0.12, gap=0.3):
    """Удары бочки: резкий рост низа, не чаще раза в gap секунд."""
    flux = np.maximum(np.diff(low, prepend=low[0]), 0)
    kicks = []
    for i in np.argsort(flux)[::-1]:
        if flux[i] < floor:
            break
        if all(abs(t[i] - k) > gap for k in kicks):
            kicks.append(float(t[i]))
    return sorted(kicks)


def audio_features(ffmpeg, master, fps, frames, sr=48000):
    """Огибающие низа, середины и верха по кадрам и секунды ударов бочки — из звука самого монтажа."""
    raw = subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-i", str(master), "-map", "0:a:0", "-ac", "1",
                          "-ar", str(sr), "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    zeros = [0.0] * frames
    hop, n = 480, 2048
    if len(x) < n * 2:
        return {"kicks": [], "low": zeros, "mid": zeros, "high": zeros}
    win = np.hanning(n)
    spec = np.abs(np.fft.rfft(np.array([x[i:i + n] * win for i in range(0, len(x) - n, hop)]), axis=1))
    freq = np.fft.rfftfreq(n, 1 / sr)
    t = (np.arange(len(spec)) * hop + n / 2) / sr

    def band(lo, hi):
        e = np.sqrt((spec[:, (freq >= lo) & (freq < hi)] ** 2).mean(axis=1))
        return e / (np.percentile(e, 98) + 1e-9)

    low, mid, high = band(30, 130), band(300, 3000), band(5000, 16000)
    per = lambda e: [round(float(min(np.interp(i / fps, t, e), 1.2)), 3) for i in range(frames)]
    return {"kicks": [round(k, 3) for k in kicks_of(low, t)], "low": per(low), "mid": per(mid), "high": per(high)}


# ── светлый диск (луна, солнце, фонарь) как опора для неба ───────────────────────────────────
def _grow(m, n):
    for _ in range(n):
        g = m.copy()
        g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
        m = g
    return m


def _shrink(m, n):
    return ~_grow(~m, n)


def disc_edge(a, cx, cy, r):
    """Точки края тёплого диска, у которых снаружи синее небо, а не волосы, кожа или ткань. a — кадр 0..255."""
    h, w = a.shape[:2]
    x0, x1 = int(max(cx - 1.4 * r, 0)), int(min(cx + 1.4 * r, w))
    y0, y1 = int(max(cy - 1.4 * r, 0)), int(min(cy + 1.4 * r, h))
    c = a[y0:y1, x0:x1] / 255.0
    rb = c[..., 0] - c[..., 2]
    warm = _grow(_shrink(((c @ LUMA) > 0.5) & (rb > 0.05), 2), 2)          # диск кремовый, ореол голубой
    yy, xx = np.mgrid[y0:y1, x0:x1]
    warm &= np.hypot(xx - cx, yy - cy) < 1.25 * r
    ys, xs = np.nonzero(warm & ~_shrink(warm, 1) & _grow(rb < -0.08, 7))
    return xs + x0, ys + y0


def fit_disc(xs, ys, cx, cy, r, fixed_r=None):
    keep = np.ones(len(xs), bool)
    for _ in range(8):
        x, y = xs[keep].astype(float), ys[keep].astype(float)
        if len(x) < 6:
            return None
        if fixed_r is None:
            sol, *_ = np.linalg.lstsq(np.c_[2 * x, 2 * y, np.ones(len(x))], x * x + y * y, rcond=None)
            cx, cy = sol[0], sol[1]
            r = float(np.sqrt(max(sol[2] + cx * cx + cy * cy, 1)))
        else:
            r = fixed_r
            for _ in range(4):                      # радиус известен: ищем только центр, это устойчиво и по куску дуги
                d = np.hypot(x - cx, y - cy)
                step, *_ = np.linalg.lstsq(np.c_[-(x - cx) / d, -(y - cy) / d], -(d - r), rcond=None)
                cx, cy = cx + step[0], cy + step[1]
        keep = np.abs(np.hypot(xs - cx, ys - cy) - r) < 2.5
    return float(cx), float(cy), float(r), int(keep.sum())


def smooth(v, win=21):
    """Скользящая парабола (как фильтр Савицкого — Голея 2-го порядка), на краях окно упирается в край."""
    v = np.asarray(v, float)
    half, out = win // 2, np.empty(len(v))
    for i in range(len(v)):
        lo, hi = max(0, min(i - half, len(v) - win)), min(len(v), max(i + half + 1, win))
        k = np.arange(lo, hi)
        out[i] = np.polyval(np.polyfit(k - i, v[lo:hi], min(2, len(k) - 1)), 0)
    return out


def track_disc(cache, cuts, frames, seeds):
    """Центр и радиус диска в каждом кадре; seeds — [x, y, радиус] в первом кадре плана или null, если диска нет."""
    track, bounds = [None] * frames, list(zip(cuts, cuts[1:] + [frames]))
    if len(seeds) != len(bounds):
        lib.fail(f"disc.seeds: планов {len(bounds)}, а опорных точек {len(seeds)} (на каждый план одна или null)")
    for (s, e), seed in zip(bounds, seeds):
        if not seed:
            continue
        cx, cy, r = seed
        pts, free = {}, {}
        for i in range(s, e):
            pts[i] = disc_edge(load_frame(cache, i), cx, cy, r)
            f = fit_disc(*pts[i], cx, cy, r)
            if f and abs(f[2] - r) < 0.15 * r and np.hypot(f[0] - cx, f[1] - cy) < 0.3 * r:
                free[i] = f
                cx, cy = f[0], f[1]
        good = [i for i in free if free[i][3] > 60]
        if len(good) < max(3, (e - s) // 4):
            lib.fail(f"диск в плане с кадра {s} не находится: край виден в {len(good)} кадрах из {e - s}. "
                     f"Проверить disc.seeds (x, y, радиус в первом кадре плана)")
        radius = np.polyfit(good, [free[i][2] for i in good], 1)           # радиус — прямая по времени (наезд камеры)
        cx, cy = free[good[0]][:2]
        seg = []
        for i in range(s, e):
            f = fit_disc(*pts[i], cx, cy, None, fixed_r=float(np.polyval(radius, i)))
            if f:
                cx, cy = f[0], f[1]
            seg.append((cx, cy, float(np.polyval(radius, i))))
        seg = np.array(seg)
        sx, sy = smooth(seg[:, 0]), smooth(seg[:, 1])
        dev = max(np.abs(seg[:, 0] - sx).max(), np.abs(seg[:, 1] - sy).max())
        print(f"диск, план с кадра {s}: радиус {seg[0, 2]:.1f} -> {seg[-1, 2]:.1f}, дрожание до {dev:.2f} px")
        for i in range(s, e):
            track[i] = [round(float(sx[i - s]), 2), round(float(sy[i - s]), 2), round(float(seg[i - s, 2]), 2)]
    return track


# ── готовые маски (поле плана masks) ──────────────────────────────────────────────────────────
# Повод: проба 28.11.2026 на ролике с грозой и взрывом. Ключ по цвету теряет небо, когда оно тёплое от взрыва, и не
# отличает от неба решётку дальнего моста в дымке; маска из карты глубины (light_fx_mask.py) отделяет. Движку всё
# равно, чем маска сделана: папка PNG, по файлу на кадр (00000.png …), в размер кадра, белое — «сюда свет можно».
# Сцена читает её через maskAt / maskBlur и сама решает, с чем перемножить. Без поля masks всё работает как раньше.
def masks_problem(folder, need, w, h, total=None, master_sha1=None):
    """Что не так с готовыми масками; None — всё в порядке. need — номера кадров, которые сейчас понадобятся;
    total — сколько масок обязано лежать в папке (съёмка всего ролика), None — не считать (отдельные кадры);
    master_sha1 — сумма монтажа: сверяется с паспортом масок, если он есть."""
    if not folder.is_dir():
        return f"нет папки масок: {folder}"
    if total is not None:
        have = sum(1 for p in folder.glob("*.png") if re.fullmatch(r"\d{5}", p.stem))
        if have != total:
            return f"масок {have}, а кадров в монтаже {total}: {folder}. Маски снимаются заново на каждый монтаж"
    for i in need:
        p = folder / f"{i:05d}.png"
        if not p.exists():
            return f"нет маски кадра {i}: {p}"
        try:
            with Image.open(p) as im:
                size = im.size
        except OSError as e:
            return f"маска кадра {i} не читается: {p} ({e})"
        if size != (w, h):
            return f"маска кадра {i} размером {size[0]}x{size[1]}, а кадр монтажа {w}x{h}: {p}"
    passport = folder / "masks.json"           # его пишет light_fx_mask.py; у масок, сделанных иначе, паспорта нет
    if master_sha1 and passport.exists():
        try:
            made_for = lib.read_json(passport).get("master_sha1")
        except (OSError, ValueError):
            made_for = None
        if made_for and made_for != master_sha1:
            return f"маски сняты с другого монтажа (паспорт {passport}): снять заново"
    return None


def masks_sha1(folder, n):
    """Одна сумма на все маски ролика по порядку кадров: в паспорт съёмки."""
    h = hashlib.sha1()
    for i in range(n):
        h.update((folder / f"{i:05d}.png").read_bytes())
    return h.hexdigest()


def scene_reads_mask(text):
    """Читает ли сцена готовую маску. Комментарии не в счёт: в них maskAt может быть просто упомянут."""
    return bool(re.search(r"\bmask(At|Blur)\s*\(", re.sub(r"//[^\n]*", "", text)))


# ── съёмка ────────────────────────────────────────────────────────────────────────────────────
class Watchdog:
    """Сторож: шаг не сменился за limit секунд — on_stall(что стояло, сколько секунд), один раз.

    Повод: 27.11.2026 съёмка грозы встала насовсем — Chrome без окна, ffmpeg и Python стояли без нагрузки больше десяти
    минут, в ролик ушло 48 байт, остановить пришлось руками; причина не найдена. Админ, 28.11.2026: «Да, ставь».
    Главный поток в такой момент стоит внутри вызова страницы или записи в кодер и сам себя прервать не может,
    поэтому следит отдельный поток.
    """

    def __init__(self, limit, on_stall):
        self.limit, self.on_stall = limit, on_stall
        self.what, self.at, self.done = "запуск", time.monotonic(), threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    def beat(self, what):
        self.what, self.at = what, time.monotonic()

    def stop(self):
        self.done.set()

    def _watch(self):
        while not self.done.wait(min(1.0, self.limit / 4)):
            idle = time.monotonic() - self.at
            if idle > self.limit:
                self.on_stall(self.what, idle)
                return


def abort_stalled(what, idle, live):
    """Съёмка встала: остановить кодер, убрать недописанный ролик с его паспортом, выйти с кодом 2.

    Зовётся из потока сторожа. Недописанный файл не оставляем: рядом мог лежать паспорт прошлой удачной съёмки,
    и обрывок приняли бы за готовый ролик.
    """
    enc, out = live.get("enc"), live.get("out")
    if enc is not None and enc.poll() is None:
        enc.kill()
        try:
            enc.wait(10)
        except subprocess.TimeoutExpired:
            pass
    gone = ""
    if out is not None:
        for p in (out, out.with_suffix(".light-fx.json")):
            try:
                p.unlink()
            except OSError:
                pass
        gone = (f" Недописанный {out.name} удалён." if not out.exists()
                else f" Недописанный {out.name} удалить не удалось: в работу не брать.")
    print(f"СТОП. Съёмка света встала: {what} — {idle:.0f} с без движения (предел {STALL_SEC} с).{gone} Запустить ещё раз; "
          "если встаёт на том же кадре и шаге, причина там: «страница» — сцена или Chrome, «кодер» и «проверка» — ffmpeg.",
          file=sys.stderr, flush=True)
    os._exit(2)       # sys.exit из потока главный поток не остановит


class Stage:
    """Chrome без окна со страницей-движком. Внешние запросы запрещены: всё берётся из файлов."""

    def __init__(self, html, w, h, masks=None):
        self.masks = masks                      # папка готовых масок или None
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            lib.fail("нужен Python-пакет playwright (pip install playwright) и установленный Chrome")
        self.pw = sync_playwright().start()
        try:
            self.browser = self.pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            self.pw.stop()
            lib.fail(f"Chrome не запускается: {str(e)[:300]}")
        self.page = self.browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        self.page.route("**/*", lambda r: r.abort())
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.set_content(html)
        try:
            self.page.wait_for_function("window.ready === true", timeout=60000)
        except Exception:
            self.close()
            lib.fail("сцена не запустилась:\n" + "\n".join(self.errors)[:3000])
        print("отрисовка:", self.page.evaluate("window.info()"))

    def frame(self, cache, i, amount=1.0):
        src = "data:image/jpeg;base64," + base64.b64encode((cache / f"{i:05d}.jpg").read_bytes()).decode()
        mask = None
        if self.masks:
            mask = "data:image/png;base64," + base64.b64encode((self.masks / f"{i:05d}.png").read_bytes()).decode()
        return base64.b64decode(self.page.evaluate("([i, s, a, m]) => window.renderFrame(i, s, a, m)",
                                                   [i, src, amount, mask]).split(",", 1)[1])

    def close(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()


def png_array(data):
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(np.float32)


def stream_md5(ffmpeg, path):
    r = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"],
                       capture_output=True, encoding="utf-8", errors="replace")
    return (r.stdout or "").strip() or None


def decode_small(ffmpeg, path, info):
    """Весь ролик уменьшенным вчетверо, в RGB: для подсчёта добавленного света по кадрам."""
    w, h = info["w"] // 4, info["h"] // 4
    raw = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(path), "-map", "0:v:0", "-vf", f"scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.float32)


def decode_picked(ffmpeg, path, info, picks):
    """Выбранные кадры ролика в полном размере, тем же пересчётом цвета, каким кадры уходили в Chrome."""
    sel = "+".join(f"eq(n\\,{i})" for i in picks)
    raw = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(path), "-map", "0:v:0", "-vf",
                          f"select='{sel}'," + to_rgb_filter(info) + ",format=rgb24", "-fps_mode", "vfr", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, info["h"], info["w"], 3).astype(np.float32)


def encode_args(ffmpeg, master, info, out):
    tags = ["-color_range", info["range"]]
    vf = f"scale=out_color_matrix={info['matrix']}:in_range=pc:out_range={info['range']}:flags=accurate_rnd+full_chroma_int,format=yuv420p"
    if info["matrix"] == "bt709":
        vf += ",setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709"
        tags += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    fps = f"{info['fps']:g}"
    return [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "png", "-framerate", fps, "-i", "-",
            "-i", str(master), "-map", "0:v:0", "-map", "1:a:0?", "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-crf", "16",
            *tags, "-c:a", "copy", "-movflags", "+faststart", str(out)]


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Свет кодом поверх готового монтажа")
    ap.add_argument("--plan", required=True, help="план .json: master, scene, out, cuts_sec, disc, data (пути — от папки плана)")
    ap.add_argument("--keep-frames", action="store_true",
                    help="устарел и ничего не меняет: кадры монтажа после съёмки остаются, их убирает запуск через сутки простоя")
    ap.add_argument("mode", choices=["stills", "render"])
    ap.add_argument("frames", nargs="*", type=int, help="для stills: номера кадров")
    args = ap.parse_args()

    plan_path = Path(args.plan).resolve()
    if not plan_path.exists():
        lib.fail(f"нет плана: {plan_path}")
    plan, root = lib.read_json(plan_path), plan_path.parent
    for key in ("master", "scene", "out"):
        if not plan.get(key):
            lib.fail(f"в плане нет поля {key}")
    master, scene, out = (root / plan["master"]).resolve(), (root / plan["scene"]).resolve(), (root / plan["out"]).resolve()
    for p in (master, scene):
        if not p.exists():
            lib.fail(f"нет файла: {p}")
    if out == master:
        lib.fail("out совпадает с master: монтаж не перезаписывается, свет идёт в новый файл")
    masks = (root / plan["masks"]).resolve() if plan.get("masks") else None
    if masks and not masks.is_dir():
        lib.fail(f"нет папки масок: {masks}. Снять маски (light_fx_mask.py --plan {plan_path.name}) или убрать поле masks из плана")
    if not masks and scene_reads_mask(scene.read_text(encoding="utf-8")):
        lib.fail("сцена читает готовую маску (maskAt / maskBlur), а в плане нет поля masks: без масок она получит нули")
    ffmpeg = lib.load_config()["ffmpeg"]
    info = stream_info(ffmpeg, master)
    sha = lib.file_sha1(master)
    cache = frames_root() / sha[:12]
    gone = purge_frames(cache.parent, keep=cache.name)
    if gone:
        print(f"убраны кадры монтажей, к которым больше {FRAMES_IDLE_HOURS} ч никто не обращался: {len(gone)}")
    n = extract_frames(ffmpeg, master, info, cache)
    if masks:
        whole = args.mode == "render"           # до съёмки: масок столько же, сколько кадров, и все в размер кадра
        problem = masks_problem(masks, range(n) if whole else [i for i in args.frames if 0 <= i < n], info["w"], info["h"],
                                n if whole else None, sha)
        if problem:
            lib.fail(problem)
        print(f"маски: {masks}")
    cuts = snap_cuts(frame_diffs(cache, n), plan.get("cuts_sec") or [], info["fps"])
    print(f"монтаж: {info['w']}x{info['h']}, {info['fps']:g} к/с, {n} кадров, цвет {info['matrix']}/{info['range']}; планы с кадров {cuts}")
    audio = audio_features(ffmpeg, master, info["fps"], n) if info["audio"] else {"kicks": [], "low": [0.0] * n, "mid": [0.0] * n, "high": [0.0] * n}
    print(f"ударов бочки: {len(audio['kicks'])}")
    track = {}
    if plan.get("disc"):
        seeds = plan["disc"].get("seeds") or []
        tfile = cache / ("disc-" + hashlib.sha1(json.dumps([seeds, cuts]).encode()).hexdigest()[:10] + ".json")
        if not tfile.exists():
            lib.write_json(tfile, track_disc(cache, cuts, n, seeds))
        track["disc"] = lib.read_json(tfile)
    ctx = {"w": info["w"], "h": info["h"], "fps": info["fps"], "frames": n, "cuts": cuts, "audio": audio, "track": track,
           "data": plan.get("data") or {}}
    html = ENGINE.read_text(encoding="utf-8").replace("/*CTX*/null", json.dumps(ctx)).replace("/*SCENE*/", scene.read_text(encoding="utf-8"))
    stage = Stage(html, info["w"], info["h"], masks)
    live = {}                                   # что сторож уберёт, если съёмка встанет: кодер и недописанный ролик
    guard = Watchdog(STALL_SEC, lambda what, idle: abort_stalled(what, idle, live))
    try:
        if args.mode == "stills":
            folder = root / "light-fx-stills"
            folder.mkdir(exist_ok=True)
            for i in args.frames:
                if not 0 <= i < n:
                    lib.fail(f"кадра {i} нет: в монтаже кадры 0–{n - 1}")
                guard.beat(f"кадр {i}: страница")
                (folder / f"f{i:05d}.png").write_bytes(stage.frame(cache, i))
            print(f"кадры: {folder} ({len(args.frames)} шт.)")
            return
        problems = render(stage, guard, live, ffmpeg, master, info, cache, n, audio, out, sha, scene, plan_path)
    finally:
        guard.stop()
        stage.close()
        if stage.errors:
            print("ошибки страницы:", stage.errors[:5])
    if problems:
        lib.fail("свет снят, но проверки не прошли: " + "; ".join(problems) + f". Файл {out.name} в работу не брать")
    lib.ok(f"{out} — свет снят и проверен. Склейки нового файла разобрать заново (cut_review.py), первый кадр показать")


def render(stage, guard, live, ffmpeg, master, info, cache, n, audio, out, sha, scene, plan_path):
    t0 = time.time()
    picks = sorted(set(int(round(k * (n - 1) / (SAMPLES - 1))) for k in range(SAMPLES)))
    # 1. сила 0 обязана вернуть кадр монтажа
    zero = []
    for i in picks:
        guard.beat(f"сила 0, кадр {i}: страница")
        zero.append(np.abs(png_array(stage.frame(cache, i, 0.0)) - load_frame(cache, i)))
    zero_mean, zero_p999 = float(np.mean([z.mean() for z in zero])), float(max(np.percentile(z, 99.9) for z in zero))
    # 2. съёмка
    out.parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(encode_args(ffmpeg, master, info, out), stdin=subprocess.PIPE)
    live.update(enc=enc, out=out)
    fed = {}
    for i in range(n):
        guard.beat(f"кадр {i} из {n}: страница")
        png = stage.frame(cache, i)
        if i in picks:
            fed[i] = png_array(png)
        guard.beat(f"кадр {i} из {n}: кодер")
        enc.stdin.write(png)
    guard.beat("кодер дописывает ролик")
    enc.stdin.close()
    enc.wait()
    print(f"{n} кадров за {time.time() - t0:.0f} с")
    problems = []
    if enc.returncode != 0 or not out.exists():
        return [f"ffmpeg завершился с кодом {enc.returncode}"]
    # 3. кодирование не сдвинуло цвет: кадры ролика против того, что ушло в кодер
    guard.beat("проверка: контрольные кадры готового ролика")
    got = decode_picked(ffmpeg, out, info, picks)
    if len(got) != len(picks):
        problems.append(f"из готового ролика прочиталось {len(got)} контрольных кадров из {len(picks)}")
        enc_mean = enc_bias = None
    else:
        d = [got[k] - fed[i] for k, i in enumerate(picks)]
        enc_mean = float(np.mean([np.abs(x).mean() for x in d]))
        enc_bias = float(max(abs(x[..., c].mean()) for x in d for c in range(3)))
    # 4. кадров столько же, звук тот же
    guard.beat("проверка: число кадров ролика")
    small_out = decode_small(ffmpeg, out, info)
    guard.beat("проверка: число кадров монтажа")
    small_in = decode_small(ffmpeg, master, info)
    guard.beat("проверка: звук")
    md5_in, md5_out = (stream_md5(ffmpeg, master), stream_md5(ffmpeg, out)) if info["audio"] else (None, None)
    if len(small_out) != n or len(small_in) != n:
        problems.append(f"кадров в ролике {len(small_out)}, в монтаже {len(small_in)}, разложено {n}")
    if md5_in != md5_out:
        problems.append("звук ролика не совпадает со звуком монтажа")
    if zero_mean > ZERO_MEAN_MAX or zero_p999 > ZERO_P999_MAX:
        problems.append(f"сила 0 не возвращает кадр монтажа: средняя разница {zero_mean:.2f} (предел {ZERO_MEAN_MAX}), "
                        f"99,9 % пикселей до {zero_p999:.1f} (предел {ZERO_P999_MAX})")
    if enc_mean is not None and (enc_mean > ENCODE_MEAN_MAX or enc_bias > ENCODE_BIAS_MAX):
        problems.append(f"кодирование исказило картинку: средняя разница {enc_mean:.2f} (предел {ENCODE_MEAN_MAX}), "
                        f"сдвиг канала {enc_bias:.2f} (предел {ENCODE_BIAS_MAX})")
    # 5. сколько света добавлено и попадает ли он в удары (справка, не гейт: не всякая сцена завязана на бочку)
    m = min(len(small_out), len(small_in))
    added = (small_out[:m] - small_in[:m]).mean((1, 2, 3)) if m else np.zeros(0)
    t = np.arange(m) / info["fps"]
    pulse = np.array([max([np.exp(-(x - k) * 6.5) for k in audio["kicks"] if k <= x + 1e-4], default=0.0) for x in t])
    corr = float(np.corrcoef(added, pulse)[0, 1]) if m > 2 and added.std() > 0 and pulse.std() > 0 else None
    jump = np.abs(np.diff(added)) if m > 1 else np.zeros(1)
    report = {
        "ok": not problems, "problems": problems, "out": out.name, "out_sha1": lib.file_sha1(out),
        "master": master.name, "master_sha1": sha, "scene_sha1": lib.file_sha1(scene), "plan": plan_path.name,
        "frames": n, "fps": info["fps"], "kicks": len(audio["kicks"]),
        "zero_strength": {"mean": round(zero_mean, 3), "p999": round(zero_p999, 2)},
        "encode": {"mean": None if enc_mean is None else round(enc_mean, 3), "channel_bias": None if enc_bias is None else round(enc_bias, 3)},
        "audio_md5_equal": md5_in == md5_out,
        "added_light": {"mean": round(float(added.mean()), 2) if m else None, "kick_correlation": None if corr is None else round(corr, 2),
                        "largest_jump": round(float(jump.max()), 2), "largest_jump_frame": int(np.argmax(jump)) + 1},
        "units": "уровни яркости из 255; added_light посчитан по кадру, уменьшенному вчетверо",
    }
    if stage.masks:
        report["masks"] = {"dir": stage.masks.name, "sha1": masks_sha1(stage.masks, n)}
    lib.write_json(out.with_suffix(".light-fx.json"), report)
    print(f"сила 0: разница с монтажом {zero_mean:.2f} в среднем, 99,9 % пикселей до {zero_p999:.1f}")
    if enc_mean is not None:
        print(f"кодирование: разница {enc_mean:.2f} в среднем, сдвиг канала до {enc_bias:.2f}")
    print(f"звук: {'совпадает побитно' if md5_in == md5_out else 'НЕ совпадает'}; кадров {len(small_out)} из {n}")
    print(f"добавлено света: {report['added_light']['mean']} в среднем; связь с ударами бочки: {report['added_light']['kick_correlation']}; "
          f"самый большой скачок {report['added_light']['largest_jump']} на кадре {report['added_light']['largest_jump_frame']}")
    print(f"паспорт: {out.with_suffix('.light-fx.json')}")
    return problems


if __name__ == "__main__":
    main()
