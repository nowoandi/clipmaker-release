# motion_prices.py — цена движения (картинка -> видео) в кредитах Kie из config/paths.json.
#
# Зачем отдельный модуль. До 29.10.2026 движение снималось бесплатным мостом Grok, и смета считала
# его в процентах недельной квоты, а деньги Kie за видео держала только вручную написанная смета.
# Когда мост кончился, цену секунды пришлось бы каждый раз вычислять в уме — а ограничение
# ресурса должно жить в коде (R08). Таблица одна: её читают предполёт (gate_preflight.py) и
# расчёт сметы (motion_cost.py), чтобы две цены одной модели не разошлись.
#
# Формат записи motion_prices[<модель>]:
#   {"per_sec": 4.5}                  — цена секунды, ролик = секунды × цена
#   {"per_clip": {"8": 30}}           — цена ролика по длительности в секундах (Veo, Omni)
#   status: замер | страница          — снято с нашего аккаунта или взято с прайса (R23)
#   source: откуда и когда
#   max_sec: самый длинный ролик, который модель снимает за один раз
#   checked: дата последней сверки цены (ГГГГ-ММ-ДД), url: страница, где её смотреть
#   by_resolution: {"720p": {"per_sec": 20, "status": "страница"}} — цена секунды зависит от разрешения
#                  (HappyWan: 480p 10, 720p 20, 1080p 40). Статус у каждого разрешения свой: замер 480p
#                  ничего не говорит о 720p (R23). per_sec записи остаётся ценой, когда разрешение не названо.
#   resolution: "720p"                — для какого разрешения верна per_sec, если by_resolution нет
#
# 27.12.2026: compare() — сколько стоит тот же заказ на каждой модели, которой умеет снимать конвейер. Какая модель
# подключена, из чего снимает и какие длины берёт, говорит models.json конвейера (config/paths.json → pipeline).
#
# 27.11.2026, «Golf». Смета вышла 3719 кр.: 71 ролик по 6 с при планах в 2,3 с. Модель
# на 15 с с той же ценой секунды уже была, исследование о длинных дублях лежало в _research, но в
# таблицу и в смету не попало. Админ: «при начале какого-то проекта исследования опять делать, как
# изменились цены … какое количество секунд можно снимать». Поэтому свежесть цены (price_age_days)
# и доля оплаченных секунд, идущих в монтаж (used_share), считаются здесь, а не держатся в памяти роли.
import datetime
import json
from pathlib import Path


class NoPrice(Exception):
    """Модель в таблице есть, а этой длительности у неё нет."""


def kie_models(cfg):
    """Модели видео, которыми умеет снимать video.js: models.json конвейера. Нет файла — пусто."""
    path = Path(str(cfg.get("pipeline") or "")) / "models.json"
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")).get("video") or {}
    except (OSError, ValueError):
        return {}


def compare(cfg, durations, start=None, model=None):
    """Цена одной съёмки этих длительностей на каждой подключённой модели, дешёвые сверху.

    start — из чего снимаем: frame (кадр), refs (картинки без кадра), dance (видео движения); не назван —
    первый режим модели проекта, иначе frame. Модель, которая таких длин не берёт, стоит в конце с причиной."""
    models = kie_models(cfg)
    if not start:
        start = next(iter((models.get(model) or {}).get("modes") or {"frame": 0}))
    durs = [float(d) for d in durations]
    rows = []
    for name, spec in models.items():
        entry = (cfg.get("motion_prices") or {}).get(name)
        if start not in (spec.get("modes") or {}) or not entry:
            continue
        lim = spec.get("duration") or {}
        low, high = float(lim.get("min") or 0), float(entry.get("max_sec") or lim.get("max") or 0)
        why = ""
        if min(durs) < low:
            why = f"не короче {low:g} с"
        elif high and max(durs) > high:
            why = f"не длиннее {high:g} с"
        elif lim and not lim.get("fraction") and any(d != int(d) for d in durs):
            why = "только целые секунды"
        for res in (entry.get("by_resolution") or {entry.get("resolution"): None}):
            row = {"model": name, "title": spec.get("title") or name, "resolution": res, "why": why, "start": start,
                   "tried": spec.get("tried") or "", "credits": None, "status": "", "stale": bool(price_stale(cfg, name))}
            if not why:
                found = [lookup(cfg, name, d, res) for d in durs]
                row["credits"] = round(sum(p["credits_per_clip"] for p in found), 2)
                row["status"] = found[0]["status"]
            rows.append(row)
    return sorted(rows, key=lambda r: (r["credits"] is None, r["credits"] or 0))


def print_compare(cfg, durations, start=None, model=None, resolution=None):
    """Таблица «тот же заказ на других моделях» для смет."""
    rows = compare(cfg, durations, start, model)
    if not rows:
        return
    what = {"frame": "от кадра", "refs": "по картинкам, без кадра", "dance": "танец по видео"}
    print(f"── ТОТ ЖЕ ЗАКАЗ НА ДРУГИХ МОДЕЛЯХ · {what.get(rows[0]['start'], rows[0]['start'])} · {len(durations)} рол., "
          f"{sum(float(d) for d in durations):g} с, одна съёмка ──")
    for r in rows:
        here = r["model"] == model and _res_key(r["resolution"]) in ("", _res_key(resolution))
        price = f"{r['credits']:>8g} кр.  ${usd(cfg, r['credits']):<6.2f}" if r["credits"] is not None else f"  не берёт: {r['why']}"
        note = "" if r["credits"] is None else (
            f"{r['tried']}, цена: {r['status']}" + (", давно не сверялась" if r["stale"] else ""))
        print(f"  {'→' if here else ' '} {r['title']:<18}{r['resolution'] or '':<7}{price}  {note}  [{r['model']}]")
    print("  Дешевле видно здесь, лучше — только пробой одной и той же сцены. Сменить: video.model и video.resolution, "
          "затем новая смета.")


def usd_per_credit(cfg):
    return float(cfg.get("kie_usd_per_credit") or 0.005)


def usd(cfg, credits):
    return round(float(credits) * usd_per_credit(cfg), 2)


def takes_factor(cfg):
    return float(cfg.get("video_takes_factor") or 1.0)


def _dur_key(duration):
    d = float(duration)
    return str(int(d)) if d == int(d) else str(d)


def _res_key(resolution):
    return str(resolution or "").strip().lower()


def lookup(cfg, model, duration, resolution=None):
    """Цена ролика этой модели и длительности.

    Возвращает {"credits_per_clip", "credits_per_sec" (или None), "status", "source"};
    None — модели нет в таблице; NoPrice — модель есть, но такой длительности или такого разрешения
    она не продаёт.

    resolution — video.resolution проекта. Если у модели цена зависит от разрешения (by_resolution),
    берётся цена и статус этого разрешения, в ответе оно стоит в "resolution". Разрешение не названо —
    цена записи, как прежде, а "needs_resolution" говорит, что она условна.
    """
    entry = (cfg.get("motion_prices") or {}).get(model)
    if not entry:
        return None
    status = entry.get("status", "")
    by_res = {_res_key(k): v for k, v in (entry.get("by_resolution") or {}).items()}
    res = _res_key(resolution) if by_res else ""
    if res:
        if res not in by_res:
            have = ", ".join(sorted(by_res, key=lambda k: int("".join(c for c in k if c.isdigit()) or 0)))
            raise NoPrice(f"у модели {model} цена задана для разрешений {have}, а в проекте video.resolution "
                          f"«{resolution}»: другое разрешение — другая цена, сначала внеси её в motion_prices "
                          f"(config/paths.json) из прайса Kie или замера")
        per_sec = float(by_res[res]["per_sec"])
        status = by_res[res].get("status", "страница")
        clip = round(per_sec * float(duration), 2)
    elif entry.get("per_sec") is not None:
        per_sec = float(entry["per_sec"])
        clip = round(per_sec * float(duration), 2)
    else:
        table = entry.get("per_clip") or {}
        key = _dur_key(duration)
        if key not in table:
            have = ", ".join(f"{k} с" for k in sorted(table, key=float))
            raise NoPrice(f"у модели {model} цена задана для длительностей {have}, а нужно {key} с: "
                          f"другая длительность — другая цена, сначала внеси её в motion_prices "
                          f"(config/paths.json) из прайса Kie или замера")
        clip = float(table[key])
        per_sec = None
    max_sec = entry.get("max_sec")
    return {"credits_per_clip": clip, "credits_per_sec": per_sec,
            "status": status, "source": entry.get("source", ""),
            "max_sec": max_sec, "checked": entry.get("checked", ""), "url": entry.get("url", ""),
            "resolution": res or None, "needs_resolution": bool(by_res) and not res}


def too_long(cfg, model, duration):
    """Текст, если модель не снимает ролик такой длины, иначе пустая строка."""
    max_sec = ((cfg.get("motion_prices") or {}).get(model) or {}).get("max_sec")
    if max_sec and float(duration) > float(max_sec):
        return (f"модель {model} снимает ролик не длиннее {max_sec:g} с (motion_prices → max_sec), "
                f"а заказано {_dur_key(duration)} с")
    return ""


def price_age_days(cfg, model, today=None):
    """Сколько дней назад сверяли цену модели; None — даты нет или она не читается."""
    entry = (cfg.get("motion_prices") or {}).get(model) or {}
    try:
        d = datetime.date.fromisoformat(str(entry.get("checked") or ""))
    except ValueError:
        return None
    return ((today or datetime.date.today()) - d).days


def price_stale(cfg, model, today=None):
    """Текст предупреждения, если цену пора сверить, иначе пустая строка."""
    ttl = int(cfg.get("price_ttl_days") or 30)
    age = price_age_days(cfg, model, today)
    if age is not None and age <= ttl:
        return ""
    entry = (cfg.get("motion_prices") or {}).get(model) or {}
    when = "ни разу не сверялась" if age is None else f"сверялась {age} дн. назад"
    return (f"цена {model} {when} (порог {ttl} дн.). Сверь по shared/money/price-check.md: "
            f"открой {entry.get('url') or 'https://kie.ai/pricing'}, проверь цену секунды и самую длинную "
            f"длительность, запиши в motion_prices цену, max_sec и checked = сегодня.")


def longest_model(cfg):
    """(модель, max_sec) с самым длинным роликом среди свежих записей с ценой за секунду."""
    best = (None, 0)
    for m, e in (cfg.get("motion_prices") or {}).items():
        if e.get("per_sec") is not None and float(e.get("max_sec") or 0) > best[1]:
            best = (m, float(e["max_sec"]))
    return best


def used_share(pdir, paid_seconds):
    """Доля оплаченных секунд одной съёмки, которая идёт в монтаж: длина планов шот-листа / снятое.

    None — шот-листа нет или в нём нет таймингов (быстрая полоса, hook без раскадровки)."""
    path = Path(pdir) / "clip-memory" / "script" / "shotlist.json"
    if not path.exists() or not paid_seconds:
        return None
    try:
        shots = json.loads(path.read_text(encoding="utf-8-sig")).get("shots") or []
    except Exception:
        return None
    cut = 0.0
    for sh in shots:
        t = sh.get("track_s")
        if isinstance(t, (list, tuple)) and len(t) == 2:
            try:
                cut += max(0.0, float(t[1]) - float(t[0]))
            except (TypeError, ValueError):
                pass
    return round(cut / float(paid_seconds), 3) if cut else None


def used_share_problem(cfg, share):
    """Текст, если в монтаж идёт слишком мало оплаченного, иначе пустая строка."""
    floor = float(cfg.get("used_share_min") or 0.6)
    if share is None or share >= floor:
        return ""
    m, sec = longest_model(cfg)
    return (f"в монтаж идёт {share:.0%} оплаченных секунд, порог {floor:.0%}: планы короче роликов, "
            f"остальное оплачено и выброшено. Собери планы одного места в длинные дубли"
            + (f" (до {sec:g} с умеет {m})" if m else "")
            + " и режь их в монтаже: shared/money/price-check.md, раздел «Длинный дубль».")
