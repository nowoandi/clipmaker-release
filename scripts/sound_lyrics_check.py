#!/usr/bin/env python3
"""Сверка спетого с текстом песни: whisper (ru, слова со временем) против Lyrics.

Подсказка, а не приговор: на пении whisper ошибается и сам подгоняет слова к норме, поэтому «не совпало»
значит «послушать это место», а «совпало» не значит «спето правильно» (shared/suno/studio/01-plan.md).

    python sound_lyrics_check.py <файл.wav|mp3> <lyrics.txt> [--out отчёт.json] [--model medium] [--vocal]

--vocal — на входе дорожка вокала (стем из Studio, Download .WAV): режет по голосу и ничего не отбрасывает. Так точнее,
чем по полному миксу: «Foxtrot», 23.11.2026 — сходство 0,963 и ни одной пропавшей строки против 0,919 и четырёх.
Строки в квадратных скобках (метки разделов и указания) из текста выбрасываются.
Нужен faster-whisper.

Что показал первый прогон («Foxtrot», 23.11.2026): на тихом вокале whisper пропускает целые строки («не спето»),
а с текстом в подсказке выдаёт их обратно, подтягивая слова из подсказки; «лишнее» в самом конце файла — выдумка модели
на музыке без слов («редактор субтитров …»). Подозрительный участок перепроверять отдельно и слушать, а не верить отчёту.
"""
import argparse
import difflib
import json
import re
import sys
from pathlib import Path

WORD = re.compile(r"[a-zа-яё0-9]+(?:-[a-zа-яё0-9]+)*", re.I)


def norm(s):
    return [w.lower().replace("ё", "е") for w in WORD.findall(s)]


def lyric_words(path):
    words, lines = [], []
    for ln, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        raw = raw.strip()
        if not raw or (raw.startswith("[") and raw.endswith("]")):
            continue
        for w in norm(raw):
            words.append(w)
            lines.append((ln, raw))
    return words, lines


def transcribe(audio, model_name, vocal=False):
    from faster_whisper import WhisperModel
    m = WhisperModel(model_name, device="cpu", compute_type="int8")
    # vocal: на входе дорожка вокала (стем). 23.11.2026, «Foxtrot»: весь файл целиком терял первый куплет
    # (11-32 с) и бридж, даже без порогов тишины; тот же участок, вырезанный отдельно, распознан целиком
    # (no_speech_prob 0,09). Поэтому режем по голосу (VAD) и не отбрасываем неуверенные куски.
    opts = dict(vad_filter=True, no_speech_threshold=None, log_prob_threshold=None) if vocal else {}
    segs, _ = m.transcribe(str(audio), language="ru", word_timestamps=True, beam_size=5,
                           condition_on_previous_text=False, **opts)
    out = []
    for s in segs:
        for w in s.words:
            for token in norm(w.word):
                out.append((token, round(w.start, 2), round(w.end, 2)))
    return out


def compare(ref, ref_lines, hyp):
    hw = [h[0] for h in hyp]
    sm = difflib.SequenceMatcher(None, ref, hw, autojunk=False)
    diffs, per_line = [], {}
    for i, w in enumerate(ref):
        per_line.setdefault(ref_lines[i], [0, 0])[1] += 1
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for i in range(i1, i2):
                per_line[ref_lines[i]][0] += 1
            continue
        t = hyp[j1][1] if j1 < len(hyp) else (hyp[-1][2] if hyp else 0.0)
        diffs.append({"kind": {"replace": "заменено", "delete": "не спето", "insert": "лишнее"}[tag], "time_s": t,
                      "text": " ".join(ref[i1:i2]), "heard": " ".join(hw[j1:j2]),
                      "line": ref_lines[i1][1] if i1 < len(ref) else ""})
    lines = [{"line_no": k[0], "text": k[1], "matched": v[0], "of": v[1]} for k, v in sorted(per_line.items())]
    return round(sm.ratio(), 3), diffs, lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("audio")
    ap.add_argument("lyrics")
    ap.add_argument("--out")
    ap.add_argument("--model", default="medium")
    ap.add_argument("--vocal", action="store_true", help="на входе дорожка вокала: резать по голосу, ничего не отбрасывать")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ref, ref_lines = lyric_words(a.lyrics)
    hyp = transcribe(a.audio, a.model, a.vocal)
    ratio, diffs, lines = compare(ref, ref_lines, hyp)
    rep = {"audio": a.audio, "lyrics": a.lyrics, "model": a.model, "words_in_text": len(ref), "words_heard": len(hyp),
           "similarity": ratio, "differences": diffs, "lines": lines}
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"слов в тексте {len(ref)}, распознано {len(hyp)}, сходство {ratio}")
    weak = [x for x in lines if x["of"] and x["matched"] / x["of"] < 0.7]
    print(f"строк с совпадением ниже 70 %: {len(weak)} из {len(lines)}")
    for x in weak:
        print(f"  стр. {x['line_no']}: {x['matched']}/{x['of']}  {x['text']}")
    for d in diffs[:60]:
        print(f"  {d['time_s']:>6} с  {d['kind']}: «{d['text']}» ← слышно «{d['heard']}»")


if __name__ == "__main__":
    main()
