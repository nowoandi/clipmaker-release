#!/usr/bin/env python3
"""Измеритель звука песни: файл -> JSON и короткий текст.

Меряет, на слух не оценивает: Админ, 23.11.2026, правка звука Suno; слышит он, я только считаю
(shared/suno/studio/01-plan.md, принцип 1). Метки [!] — повод послушать, а не приговор.

    python sound_report.py <файл.wav|mp3> [--out отчёт.json]

Нужны ffmpeg (путь из config/paths.json или CLIPMAKER_CONFIG) и numpy.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 48000
SILENCE_DB = -50.0          # ниже этого окно 10 мс считается тишиной
CLIP_LEVEL = 0.9995         # по модулю от полной шкалы
BANDS = (("sub 20-60", 20, 60), ("бас 60-250", 60, 250), ("низ-середина 250-500", 250, 500),
         ("середина 0.5-2k", 500, 2000), ("верх-середина 2-6k", 2000, 6000),
         ("воздух 6-12k", 6000, 12000), ("выше 12k", 12000, 24000))


def ffmpeg_path():
    cfg = os.environ.get("CLIPMAKER_CONFIG") or str(Path(__file__).resolve().parent.parent / "config" / "paths.json")
    try:
        with open(cfg, encoding="utf-8") as f:
            return json.load(f).get("ffmpeg") or "ffmpeg"
    except (OSError, ValueError):
        return "ffmpeg"


def run(cmd):
    return subprocess.run(cmd, capture_output=True)


def decode(path, ff):
    """Дорожка как float32 стерео 48 кГц: массив (n, 2)."""
    r = run([ff, "-v", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(SR), "-"])
    if r.returncode != 0 or not r.stdout:
        raise SystemExit("ffmpeg не прочитал файл: " + r.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, 2)


def stream_info(path, ff):
    err = run([ff, "-hide_banner", "-i", str(path)]).stderr.decode("utf-8", "replace")
    m = re.search(r"Audio: ([^\n]+)", err)
    return m.group(1).strip() if m else "?"


def ebur128(path, ff):
    err = run([ff, "-nostats", "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr.decode("utf-8", "replace")
    tail = err.split("Summary:")[-1]

    def pick(pat):
        m = re.search(pat, tail)
        return float(m.group(1)) if m else None

    return {"lufs_integrated": pick(r"I:\s+(-?[\d.]+) LUFS"), "lra": pick(r"LRA:\s+(-?[\d.]+) LU"),
            "true_peak_dbtp": pick(r"Peak:\s+(-?[\d.]+) dBFS")}


def db(x):
    return 20 * math.log10(max(float(x), 1e-9))


def windows_rms_db(mono, n=480):
    k = len(mono) // n
    w = mono[:k * n].reshape(k, n)
    return 20 * np.log10(np.sqrt(np.mean(w * w, axis=1)) + 1e-9)


def silences(mono):
    d = windows_rms_db(mono)            # окна по 10 мс
    loud = np.where(d > SILENCE_DB)[0]
    head = float(loud[0]) * 0.01 if len(loud) else float(len(d)) * 0.01
    tail = float(len(d) - 1 - loud[-1]) * 0.01 if len(loud) else float(len(d)) * 0.01
    gaps, start = [], None
    for i, v in enumerate(d):
        if v <= SILENCE_DB and start is None:
            start = i
        elif v > SILENCE_DB and start is not None:
            if i - start >= 100 and start > 0:
                gaps.append([round(start * 0.01, 2), round((i - start) * 0.01, 2)])
            start = None
    return round(head, 2), round(tail, 2), gaps


def spectrum(mono):
    n, hop = 8192, 8192
    win = np.hanning(n).astype(np.float32)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    acc = np.zeros(len(freqs))
    used = 0
    for i in range(0, len(mono) - n, hop):
        seg = mono[i:i + n]
        if np.sqrt(np.mean(seg * seg)) < 10 ** (SILENCE_DB / 20):
            continue
        acc += np.abs(np.fft.rfft(seg * win)) ** 2
        used += 1
    if not used:
        return {}
    total = acc.sum()
    return {name: round(10 * math.log10(max(acc[(freqs >= lo) & (freqs < hi)].sum() / total, 1e-12)), 1)
            for name, lo, hi in BANDS}


def clicks(mono):
    """Скачки сигнала, резко выше обычного для этой секунды: кандидаты на щелчок. Барабаны дают ложные."""
    d = np.abs(np.diff(mono))
    blk = SR
    nb = len(d) // blk
    if nb < 1:
        return []
    med = np.repeat(np.median(d[:nb * blk].reshape(nb, blk), axis=1), blk)
    med = np.concatenate([med, np.full(len(d) - len(med), med[-1])])
    idx = np.where((d > 0.35) & (d > 20 * np.maximum(med, 1e-4)))[0]
    out, last = [], -10 ** 9
    for i in idx:
        if i - last > 480:
            out.append([int(i), float(d[i])])
        elif d[i] > out[-1][1]:
            out[-1][1] = float(d[i])
        last = i
    return [[round(i / SR, 3), round(v, 3)] for i, v in out]


def analyse(path):
    ff = ffmpeg_path()
    x = decode(path, ff)
    mono = x.mean(axis=1)
    dur = len(x) / SR
    head, tail, gaps = silences(mono)
    sec = windows_rms_db(mono, SR)
    blocks = [round(float(np.mean(sec[i:i + 10])), 1) for i in range(0, len(sec), 10)]
    full = np.abs(x) >= CLIP_LEVEL
    runs = int(np.sum(np.diff(full.any(axis=1).astype(np.int8)) == 1))
    corr = float(np.corrcoef(x[:, 0], x[:, 1])[0, 1]) if x[:, 0].std() > 0 and x[:, 1].std() > 0 else 1.0
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    rep = {
        "file": str(path), "format": stream_info(path, ff), "duration_s": round(dur, 2),
        **ebur128(path, ff),
        "sample_peak_dbfs": round(db(np.abs(x).max()), 2),
        "clipped_samples": int(full.sum()), "clip_events": runs,
        "dc_offset": [round(float(x[:, 0].mean()), 5), round(float(x[:, 1].mean()), 5)],
        "silence_head_s": head, "silence_tail_s": tail, "silence_gaps_s": gaps,
        "stereo_corr": round(corr, 3),
        "side_to_mid_db": round(db(np.sqrt(np.mean(side ** 2))) - db(np.sqrt(np.mean(mid ** 2))), 1),
        "bands_db_of_total": spectrum(mono),
        "level_per_10s_dbfs": blocks,
        "click_candidates": clicks(mono),
    }
    return rep


def verdict(r):
    w = []
    if r["clipped_samples"]:
        w.append(f"[!] отсечённые пики: {r['clipped_samples']} отсчётов в {r['clip_events']} местах")
    tp = r.get("true_peak_dbtp")
    if tp is not None and tp > -1.0:
        w.append(f"[!] true peak {tp} dBTP выше −1 (площадки могут срезать)")
    if r["silence_head_s"] > 1.5:
        w.append(f"[!] тишина в начале {r['silence_head_s']} с")
    if r["silence_tail_s"] > 3.0:
        w.append(f"[!] тишина в конце {r['silence_tail_s']} с")
    for g in r["silence_gaps_s"]:
        w.append(f"[!] провал тишины внутри: с {g[0]} с, {g[1]} с")
    if max(abs(v) for v in r["dc_offset"]) > 0.005:
        w.append(f"[!] смещение нуля {r['dc_offset']}")
    if r["stereo_corr"] < 0.2:
        w.append(f"[!] каналы почти не совпадают, корреляция {r['stereo_corr']}")
    lufs = r.get("lufs_integrated")
    if lufs is not None and not (-16.0 <= lufs <= -9.0):
        w.append(f"[ориентир] громкость {lufs} LUFS вне −16…−9 (из сторонних обзоров, не гейт)")
    if r["click_candidates"]:
        w.append(f"[?] кандидатов на щелчок: {len(r['click_candidates'])} (барабаны дают ложные: слушать)")
    return w


def text(r):
    lines = [f"{Path(r['file']).name}: {r['format']}, {r['duration_s']} с",
             f"громкость {r['lufs_integrated']} LUFS, диапазон {r['lra']} LU, true peak {r['true_peak_dbtp']} dBTP, "
             f"пик по отсчётам {r['sample_peak_dbfs']} dBFS",
             f"края: тишина в начале {r['silence_head_s']} с, в конце {r['silence_tail_s']} с; "
             f"стерео: корреляция {r['stereo_corr']}, боковой к среднему {r['side_to_mid_db']} дБ",
             "полосы (дБ от общей энергии): " + "; ".join(f"{k} {v}" for k, v in r["bands_db_of_total"].items()),
             "уровень по 10 с, dBFS: " + " ".join(str(v) for v in r["level_per_10s_dbfs"])]
    top = sorted(r["click_candidates"], key=lambda c: -c[1])[:10]
    if top:
        lines.append("щелчки-кандидаты (с, скачок): " + "; ".join(f"{t} / {v}" for t, v in top))
    lines += verdict(r) or ["[ок] замечаний по измерениям нет (на слух не проверено)"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file")
    ap.add_argument("--out", help="куда записать JSON")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rep = analyse(Path(a.file))
    rep["warnings"] = verdict(rep)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(text(rep))


if __name__ == "__main__":
    main()
