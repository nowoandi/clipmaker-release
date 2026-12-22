# youtube_pack.py — упаковка готового ролика под YouTube: Shorts или обычное видео 16:9.
#
# Зачем. Админ, 28.11.2026: «мне нужно какое-то решение, чтобы это легко переносилось на платформу Ютуба», и на
# вопрос, что именно нужно: «И длинные 16:9». Профили youtube-shorts и youtube-long в platforms.json стояли с
# пометкой «сверить с площадкой», а шага упаковки, как для Suno, не было. Разбор требований лежит в проекте клипов:
# _research/youtube-perenos-2026-11-28.md.
#
#   python youtube_pack.py --master <ролик> --as shorts [--project <клип>] [--title "…"] [--thumb-at 3.5]
#   python youtube_pack.py --master <ролик> --as long   [--fit blur|panels] …
#
# Что делает: проверяет ролик по правилам площадки, кладёт копию под загрузку (MP4, moov в начале), обложку и лист
# загрузки: название, описание, теги, пометка об ИИ, порядок действий в YouTube Studio. Сам ничего не загружает:
# публикация — только после «да» Админа.
#
# --fit — как вертикальный монтаж перекладывается в обычное видео 16:9:
#   blur    ролик по центру, по бокам он же, размытый и притемнённый;
#   panels  три вертикальные панели: в центре ролик, по бокам он же с задержкой в четверть и в полсекунды.
# Без --fit вертикальный ролик как «long» перекладывается способом blur (FIT_DEFAULT). Как есть он не уходит: до трёх
# минут YouTube сам сделал бы из него Shorts.
#
# Выход: 0 — готово; 2 — ролик не годится (stderr скажет чем).
import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
from suno_pack import loudness_warnings, measure_loudness

lib.setup_io()

# Справка YouTube «Understand three-minute YouTube Shorts» (support.google.com/youtube/answer/15424877), прочитана на
# странице 28.11.2026: «Any videos uploaded on or after this date with a square or vertical aspect ratio up to three
# minutes in length will be categorized as Shorts» и «Any Short that is over one minute in duration with an active
# copyright claim of any type … will be blocked globally».
SHORTS_MAX_SEC = 180.0
SHORTS_CLAIM_SEC = 60.0
# Справка «YouTube recommended upload encoding settings» (answer/1722171), прочитана на странице 28.11.2026: MP4, moov
# в начале; H.264 High, без чересстрочности, 2 B-кадра подряд, закрытая GOP в половину частоты кадров, 4:2:0; звук
# AAC-LC, стерео, 48 кГц, 384 кбит/с; цвет BT.709. Битрейт видео, Мбит/с: (24–30 к/с, 48–60 к/с) по меньшей стороне.
REC_MBPS = {2160: (40.0, 60.0), 1440: (16.0, 24.0), 1080: (8.0, 12.0), 720: (5.0, 7.5), 480: (2.5, 4.0), 360: (1.0, 1.5)}
AUDIO_KBPS, AUDIO_HZ = 384, 48000
WIDE = 16 / 9
ASPECT_TOL = 0.03
# Админ, 28.11.2026, на вопрос, какой способ для 16:9 оставить основным (обе пробы ему были отправлены): «Размытые поля».
FIT_DEFAULT = "blur"
# Лимиты полей — из разбора (ресурс videos в YouTube Data API и справка Studio), на страницах мной не сверены.
TITLE_MAX, DESC_MAX_BYTES, TAGS_MAX = 100, 5000, 500
LENGTH_TOL = 0.15


def info(ffmpeg, path):
    """Длина, кадр, частота, кодеки и звук ролика по выводу `ffmpeg -i` (ffprobe в поставке нет, R22)."""
    r = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(path)], capture_output=True, encoding="utf-8", errors="replace")
    out = r.stderr or ""
    v = next((l for l in out.splitlines() if "Video:" in l), None)
    d = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
    if not v or not d:
        lib.fail(f"не читается видеодорожка или длительность: {path}")
    wh = re.search(r",\s*(\d{2,5})x(\d{2,5})(?=[\s,\[])", v)
    fps = re.search(r"([\d.]+) fps", v)
    a = next((l for l in out.splitlines() if "Audio:" in l), "")
    hz = re.search(r"(\d+) Hz", a)
    return {"duration": int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)),
            "w": int(wh.group(1)), "h": int(wh.group(2)), "fps": float(fps.group(1)) if fps else 0.0,
            "vcodec": (re.search(r"Video:\s*(\w+)", v) or [None, ""])[1], "pix": (re.search(r"\b(yuvj?\d{3}p\d*\w*)", v) or [None, ""])[1],
            "acodec": (re.search(r"Audio:\s*(\w+)", a) or [None, ""])[1], "hz": int(hz.group(1)) if hz else 0}


def kind_of(w, h):
    """Как YouTube прочтёт кадр: wide — шире квадрата (обычное видео), tall — квадрат или вертикаль (до 3 минут это Shorts)."""
    return "wide" if w > h else "tall"


def check(mode, meta, fit=None):
    """Что мешает упаковать ролик как mode (shorts | long). (отказы, предупреждения). fit — то, что задано в --fit."""
    stop, warn = [], []
    w, h, dur, tall = meta["w"], meta["h"], meta["duration"], kind_of(meta["w"], meta["h"]) == "tall"
    if mode == "shorts":
        if not tall:
            stop.append(f"кадр {w}x{h} шире квадрата: Shorts — только квадрат или вертикаль")
        if dur > SHORTS_MAX_SEC:
            stop.append(f"ролик {dur:.1f} с длиннее {SHORTS_MAX_SEC:.0f} с: вертикаль длиннее трёх минут YouTube покажет обычным видео")
        elif dur > SHORTS_CLAIM_SEC:
            warn.append(f"ролик {dur:.1f} с длиннее минуты: Shorts длиннее минуты с любой претензией правообладателя блокируется целиком")
        if min(w, h) > 1080:
            warn.append(f"кадр {w}x{h}: Shorts показываются не выше 1080p")
    else:
        if not tall and abs(w / h - WIDE) > ASPECT_TOL:
            warn.append(f"кадр {w}x{h} — не 16:9: плеер подстроится, но на компьютере будут поля")
        if not tall and fit:
            warn.append("--fit задан, а кадр уже горизонтальный: ролик упакован как есть")
    if meta["fps"] and not 23.5 <= meta["fps"] <= 60.5:
        warn.append(f"частота {meta['fps']:g} к/с вне обычного ряда 24–60")
    return stop, warn


def text_problems(title, description, tags):
    """Лимиты полей YouTube. Описание считается в байтах: кириллица в UTF-8 занимает по два."""
    bad = []
    if title is not None:
        if not title.strip():
            bad.append("название пустое")
        if len(title) > TITLE_MAX:
            bad.append(f"название {len(title)} знаков, предел {TITLE_MAX}")
        if "<" in title or ">" in title:
            bad.append("в названии знаки < или >")
    if description:
        n = len(description.encode("utf-8"))
        if n > DESC_MAX_BYTES:
            bad.append(f"описание {n} байт, предел {DESC_MAX_BYTES} (кириллицей это около {DESC_MAX_BYTES // 2} знаков)")
        if "<" in description or ">" in description:
            bad.append("в описании знаки < или >")
    if tags:
        n = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)
        if n > TAGS_MAX:
            bad.append(f"теги вместе {n} знаков, предел {TAGS_MAX}")
    return bad


def rec_mbps(w, h, fps):
    side = min(w, h)
    tier = min(REC_MBPS, key=lambda t: abs(t - side))
    return REC_MBPS[tier][1 if fps > 40 else 0]


def fit_graph(mode):
    """Граф ffmpeg: вертикальный кадр → 1920x1080."""
    if mode == "blur":
        return ("[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,gblur=sigma=42,"
                "eq=brightness=-0.10:saturation=0.9[bg];[0:v]scale=-2:1080:flags=lanczos[fg];"
                "[bg][fg]overlay=(W-w)/2:0,format=yuv420p[v]")
    return ("[0:v]scale=608:1080:flags=lanczos,split=3[c0][l0][r0];"
            "[l0]tpad=start_duration=0.25:start_mode=clone,eq=brightness=-0.07:saturation=0.75,pad=640:1080:0:0:black[l];"
            "[c0]pad=640:1080:16:0:black[c];"
            "[r0]tpad=start_duration=0.5:start_mode=clone,eq=brightness=-0.07:saturation=0.75,pad=640:1080:32:0:black[r];"
            "[l][c][r]hstack=inputs=3,format=yuv420p[v]")


def encode_args(ffmpeg, master, out, meta, fit):
    """Копия под загрузку. Ролик уже в нужных кодеках и без --fit — дорожки копируются, меняется только упаковка."""
    fps = meta["fps"] or 24.0
    video_ok = meta["vcodec"] == "h264" and meta["pix"] == "yuv420p" and not fit
    audio_ok = meta["acodec"] == "aac"
    cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(master)]
    if fit:
        cmd += ["-filter_complex", fit_graph(fit), "-map", "[v]"]
    else:
        cmd += ["-map", "0:v:0"]
    if meta["acodec"]:
        cmd += ["-map", "0:a:0"]
    if video_ok:
        cmd += ["-c:v", "copy"]
    else:
        w, h = (1920, 1080) if fit else (meta["w"], meta["h"])
        mbps = rec_mbps(w, h, fps)
        cmd += ["-c:v", "libx264", "-profile:v", "high", "-preset", "slow", "-crf", "16", "-maxrate", f"{mbps * 2:g}M",
                "-bufsize", f"{mbps * 4:g}M", "-bf", "2", "-g", str(max(1, round(fps / 2))), "-flags", "+cgop", "-pix_fmt", "yuv420p",
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    if meta["acodec"]:
        cmd += ["-c:a", "copy"] if audio_ok else ["-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-ar", str(AUDIO_HZ), "-ac", "2"]
    if fit:
        cmd += ["-shortest"]
    return cmd + ["-movflags", "+faststart", str(out)], video_ok, audio_ok


def sheet(mode, name, title, description, tags, meta_out, warn, loud, thumb, upload, fit):
    ai = ("**Пометка об ИИ (AI use): поставить «Да».** Правило YouTube: помечается реалистичная картинка, созданная ИИ, и "
          "музыка, созданная ИИ, если она — главное в ролике. Нереалистичную анимацию помечать не обязательно.")
    kind = "Shorts" if mode == "shorts" else "обычное видео"
    rows = [f"# Лист загрузки на YouTube: {name}", "",
            f"Вид: **{kind}**. Файл: `{upload.name}` — {meta_out['w']}x{meta_out['h']}, {meta_out['duration']:.1f} с, {meta_out['fps']:g} к/с."
            + (f" Вертикальный монтаж переложен в 16:9 способом «{fit}»." if fit else ""), "",
            "## Название", "", title or "_не задано: до 100 знаков, без знаков < и >_", "",
            "## Описание", "", description or "_не задано: до 5000 байт, кириллицей это около 2500 знаков_", "",
            "## Теги", "", ", ".join(tags) if tags else "_не заданы: вместе до 500 знаков; на поиск влияют мало_", "",
            "## При загрузке в YouTube Studio", "",
            f"1. Загрузить `{upload.name}`." + (" Хэштег #Shorts не нужен: вертикаль до трёх минут YouTube сам относит к Shorts." if mode == "shorts" else ""),
            "2. " + ai,
            "3. «Видео для детей» — нет.",
            f"4. Обложка: `{thumb.name}`." + (" Свою обложку можно поставить только на подтверждённом аккаунте."),
            "5. Доступ сначала «Ограниченный»: посмотреть ролик на телефоне, потом открыть.", ""]
    if loud:
        rows += [f"Громкость: {loud.get('integrated_lufs')} LUFS, истинный пик {loud.get('true_peak_dbtp')} dBTP. Официальной цифры у "
                 "YouTube нет; −14 LUFS — сторонние замеры, громкое он приглушает, тихое не поднимает.", ""]
    if warn:
        rows += ["## Предупреждения", ""] + [f"- {w}" for w in warn] + [""]
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser(description="Упаковка ролика под YouTube")
    ap.add_argument("--project", help="папка проекта; без неё всё кладётся рядом с роликом")
    ap.add_argument("--master", required=True, help="готовый смонтированный ролик")
    ap.add_argument("--as", dest="mode", required=True, choices=("shorts", "long"))
    ap.add_argument("--fit", choices=("blur", "panels"),
                    help=f"как переложить вертикальный монтаж в 16:9 (только для --as long); по умолчанию {FIT_DEFAULT}")
    ap.add_argument("--title")
    ap.add_argument("--description-file", help="текстовый файл с описанием")
    ap.add_argument("--tags", nargs="*", default=[])
    ap.add_argument("--thumb-at", type=float, default=0.0, help="секунда кадра для обложки; по умолчанию первый кадр")
    ap.add_argument("--out-dir", help="по умолчанию output/youtube проекта или папка ролика")
    args = ap.parse_args()

    cfg = lib.load_config()
    ffmpeg = cfg.get("ffmpeg")
    if not ffmpeg or not Path(ffmpeg).exists():
        lib.fail("ffmpeg из config/paths.json не найден (R22)")
    pdir = Path(args.project) if args.project else None
    master = Path(args.master)
    if pdir and not master.is_absolute():
        master = pdir / master
    if not master.exists():
        lib.fail(f"нет ролика {master}")
    if args.fit and args.mode != "long":
        lib.fail("--fit нужен только для --as long: Shorts остаётся вертикальным")

    title = args.title
    if title is None and pdir:
        try:
            title = str(lib.read_json(lib.find_project_json(pdir)).get("project") or "") or None
        except SystemExit:
            title = None
    description = Path(args.description_file).read_text(encoding="utf-8").strip() if args.description_file else ""
    meta = info(ffmpeg, master)
    stop, warn = check(args.mode, meta, args.fit)
    stop += text_problems(title, description, args.tags)
    if stop:
        lib.fail("ролик не упакован для YouTube:\n  · " + "\n  · ".join(stop))
    fit = (args.fit or FIT_DEFAULT) if args.mode == "long" and kind_of(meta["w"], meta["h"]) == "tall" else None

    out_dir = Path(args.out_dir) if args.out_dir else (pdir / "output" / "youtube" if pdir else master.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{master.stem}-youtube-{args.mode}" + (f"-{fit}" if fit else "")
    upload, thumb, page = out_dir / f"{stem}.mp4", out_dir / f"{stem}-oblozhka.jpg", out_dir / f"{stem}.md"
    if upload.resolve() == master.resolve():
        lib.fail("копия под загрузку совпала бы с самим роликом: задай --out-dir")
    cmd, video_ok, audio_ok = encode_args(ffmpeg, master, upload, meta, fit)
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not upload.exists():
        lib.fail(f"ffmpeg не собрал копию под загрузку: {(r.stderr or '').strip()[-400:]}")
    got = info(ffmpeg, upload)
    problems = []
    if abs(got["duration"] - meta["duration"]) > LENGTH_TOL:
        problems.append(f"копия {got['duration']:.2f} с, ролик {meta['duration']:.2f} с")
    if fit and (got["w"], got["h"]) != (1920, 1080):
        problems.append(f"копия {got['w']}x{got['h']}, ждали 1920x1080")
    if meta["acodec"] and not got["acodec"]:
        problems.append("в копии пропал звук")
    if problems:
        upload.unlink(missing_ok=True)
        lib.fail("копия под загрузку не сошлась с роликом, удалена: " + "; ".join(problems))
    subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, args.thumb_at):.3f}", "-i", str(upload),
                    "-frames:v", "1", "-q:v", "2", str(thumb)], capture_output=True)
    if not thumb.exists():
        warn.append("обложка не снята: кадра на этой секунде нет")
    if not meta["acodec"]:
        warn.append("в ролике нет звука")
    elif got["hz"] and got["hz"] != AUDIO_HZ:
        warn.append(f"звук {got['hz']} Гц; YouTube советует {AUDIO_HZ} Гц. Дорожка оставлена как есть, чтобы не пережимать её второй раз")
    loud = measure_loudness(ffmpeg, upload) if meta["acodec"] else None
    warn += [f"громкость: {w}" for w in (loudness_warnings(loud) if meta["acodec"] else [])]
    page.write_text(sheet(args.mode, master.name, title, description, args.tags, got, warn, loud, thumb, upload, fit),
                    encoding="utf-8", newline="\n")
    record = {"mode": args.mode, "fit": fit, "master": master.name, "master_sha1": lib.file_sha1(master), "upload": upload.name,
              "upload_sha1": lib.file_sha1(upload), "frame": f"{got['w']}x{got['h']}", "duration": round(got["duration"], 2),
              "video_copied": video_ok, "audio_copied": audio_ok, "loudness": loud, "warnings": warn, "title": title,
              "status": "ready", "ai_disclosure": "yes"}
    lib.write_json(out_dir / f"{stem}.json", record)

    print(f"  вид               : {'Shorts' if args.mode == 'shorts' else 'обычное видео 16:9'}" + (f", вертикаль переложена способом «{fit}»" + ("" if args.fit else " (по умолчанию)") if fit else ""))
    print(f"  под загрузку      : {upload.name}, {got['w']}x{got['h']}, {got['duration']:.2f} с, {upload.stat().st_size / 1048576:.1f} МБ"
          f" (видео {'скопировано' if video_ok else 'пережато'}, звук {'скопирован' if audio_ok or not meta['acodec'] else 'пережат'})")
    print(f"  обложка           : {thumb.name}")
    print(f"  лист загрузки     : {page.name}")
    for w_ in warn:
        print(f"  ПРЕДУПРЕЖДЕНИЕ: {w_}")
    lib.ok("ролик упакован для YouTube. Загрузка и публикация — только после «да» Админа; пометку об ИИ ставить «Да»")
    return 0


if __name__ == "__main__":
    sys.exit(main())
