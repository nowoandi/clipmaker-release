# gate_product.py — паспорт товара принят, можно придумывать ролик (рекламная ветка, шаг A).
#
# Зачем. В клипе героя придумывает студия, а канон решает её воля. В рекламе героем служит
# реальная вещь, и ошибка стоит иначе: героиня с чуть другим лицом — плохой клип, сумка с
# чуть другой пряжкой — товар, которого покупатель не получит. Поэтому до сценария и якоря
# должно быть записано, ЧТО обязано совпасть с оригиналом и ЧЕГО нельзя обещать, и должны
# лежать реальные фото. Без этого приёмке нечем судить, а якорю не из чего собираться.
#
# Что проверяется (контракт — shared/ads/product-template.json):
#   1. паспорт есть и читается;
#   2. format — card или ad; name заполнено;
#   3. фото: минимум одно, все существуют и это картинки; меньше трёх — предупреждение;
#   4. must_match: минимум одна строка; меньше трёх — предупреждение;
#   5. platforms: непусто, имена из списка;
#   6. длительность: число; длиннее предела формата — предупреждение;
#   7. для ad: слоган и крючок обязательны;
#   8. aspect — формат кадра (3:4 по умолчанию, 1:1, 9:16) и согласие с project.json: паспорт решает,
#      project.json исполняет, расхождение значит, что кадры уйдут в генерацию не в том формате;
#   9. price (необязательно): обычная цена и скидка ровно одним способом — новая цена, процент или
#      сумма; остальные числа считает гейт; срок акции не прошёл;
#  10. rating (необязательно): оценка до 5, число отзывов, ссылка на страницу и дата, когда сняли.
#
# Пункты 9 и 10 добавлены 28.11.2026: схемам «цена» и «оценка» (shared/ads/06-scene-schemes.md) числа
# было брать неоткуда. Админ в тот день: «перепроверь ещё раз, закрылись все проблемы или нет, и
# доделывай»; сами поля и их правила — вывод сессии, не его требование. Блок пуст — гейт его не трогает.
# Блок заполнен — проверяется строго: число в кадре, которое расходится с магазином, хуже ролика без числа.
#
#   python gate_product.py --project <папка> [--apply-aspect]
#
# --apply-aspect приводит project.json к формату паспорта (только image/video.aspect_ratio и render).
#
# Успех пишет маркер .gates/product-ok.json. Провал — exit 2.
import argparse
import datetime
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

FORMATS = {"card", "ad"}
PLATFORMS = {"wb", "ozon", "instagram", "tiktok", "youtube", "other"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
# Предел длины — ориентир, не закон: источники для него — внешний разбор и ТЗ Админа
# 10.10.2026 («короткие вставки»). Превышение — предупреждение.
SOFT_MAX_SEC = {"card": 15, "ad": 30}
# Оценка на площадке меняется. Порог свежести — ориентир, не замер; старше — предупреждение.
RATING_FRESH_DAYS = 30


def _filled(block):
    """Блок паспорта заполнен, если в нём есть хоть одно непустое значение.
    Скаффолд кладёт в паспорт пустой каркас из шаблона — блоком он не считается."""
    return isinstance(block, dict) and any(v not in (None, "", [], {}) for v in block.values())


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _day(text):
    """«2026-12-01» или «2026-12-01T23:59:00+01:00» → date; None, если дата не разобралась."""
    try:
        return datetime.date.fromisoformat(str(text).strip()[:10])
    except ValueError:
        return None


def price_numbers(pr):
    """Числа цены из блока price: (числа или None, проблемы, предупреждения).

    Все числа выводятся из одной обычной цены: новая цена, процент и экономия в кадре не могут
    разойтись. Метод — схема 4 в shared/ads/06-scene-schemes.md (источник: OpenMotion, sale-promo)."""
    problems, warnings = [], []
    was = pr.get("was")
    if not _num(was) or was <= 0:
        return None, [f"price.was: «{was}» — нужна обычная цена, положительное число"], warnings
    given = [k for k in ("now", "percent", "amount") if pr.get(k) not in (None, "")]
    if len(given) != 1:
        return None, [f"price: скидка задана {len(given)} способами ({', '.join(given) or 'ни одним'}) — нужен "
                      f"ровно один из now, percent, amount; остальное считает гейт, иначе числа в кадре разойдутся"], warnings
    key, val = given[0], pr[given[0]]
    if not _num(val):
        return None, [f"price.{key}: «{val}» — нужно число"], warnings
    if key == "percent":
        if not 1 <= val <= 95:
            return None, [f"price.percent: {val:g} — допустимо от 1 до 95"], warnings
        now, percent = round(was * (100 - val) / 100, 2), val
        warnings.append(f"новая цена {now:.2f} посчитана из процента: сверь с ценой в магазине до цента "
                        f"(надёжнее записать её в price.now)")
    else:
        now = val if key == "now" else round(was - val, 2)
        if not 0 < now < was:
            return None, [f"price.{key}: новая цена {now:g} должна быть больше нуля и меньше обычной {was:g}"], warnings
        # Процент округляется ВНИЗ: скидку нельзя показать больше настоящей.
        percent = math.floor((was - now) / was * 100 + 1e-9)
        if percent < 1:
            warnings.append("скидка меньше 1 %: в кадре показывать сумму, а не процент")

    cur = str(pr.get("currency") or "").strip()
    if not re.fullmatch(r"[A-Z]{3}", cur):
        problems.append(f"price.currency: «{cur}» — нужен код валюты из трёх заглавных букв (EUR, RUB)")
    code = str(pr.get("code") or "").strip()
    if code and not re.fullmatch(r"[A-Z0-9-]{3,16}", code):
        problems.append(f"price.code: «{code}» — от 3 до 16 знаков: заглавные латинские буквы, цифры, дефис")
    deadline = str(pr.get("deadline") or "").strip()
    if not deadline:
        warnings.append("price.deadline пусто: скидка без срока. Проверь, что это постоянная цена, а не акция")
    else:
        day = _day(deadline)
        if day is None:
            problems.append(f"price.deadline: «{deadline}» — нужна дата ГГГГ-ММ-ДД")
        elif day < datetime.date.today():
            problems.append(f"price.deadline: {day.isoformat()} уже прошёл — ролик звал бы на закончившуюся акцию")
    if not str(pr.get("source") or "").strip():
        warnings.append("price.source пусто: не записано, откуда цена (ссылка на карточку или дата прайса)")
    if problems:
        return None, problems, warnings
    return ({"was": was, "now": now, "percent": percent, "saving": round(was - now, 2), "currency": cur},
            problems, warnings)


def rating_problems(rt):
    """(проблемы, предупреждения) для блока rating. Оценка без ссылки и даты — обещание, а не факт."""
    problems, warnings = [], []
    value = rt.get("value")
    if not _num(value) or not 0 < value <= 5:
        problems.append(f"rating.value: «{value}» — нужна оценка больше 0 и не больше 5, как на площадке, "
                        f"без округления")
    count = rt.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        problems.append(f"rating.count: «{count}» — нужно целое число отзывов, от одного")
    if not str(rt.get("source") or "").strip():
        problems.append("rating.source: пусто — нужна ссылка на страницу с оценкой. Оценка без подтверждения — "
                        "обещание, а не факт")
    day, today = _day(rt.get("date") or ""), datetime.date.today()
    if day is None:
        problems.append(f"rating.date: «{rt.get('date')}» — нужна дата, когда оценку сняли с площадки (ГГГГ-ММ-ДД)")
    elif day > today:
        problems.append(f"rating.date: {day.isoformat()} — дата в будущем")
    elif (today - day).days > RATING_FRESH_DAYS:
        warnings.append(f"оценка снята {(today - day).days} дн. назад: на площадке она могла измениться, "
                        f"сними заново перед сборкой")
    return problems, warnings


def check(pdir):
    """Вернуть (problems, warnings) для паспорта в папке проекта."""
    problems, warnings = [], []
    path = Path(pdir) / "clip-memory" / "product" / "product.json"
    if not path.exists():
        return [f"нет {path}. Паспорт товара не заведён — ролик придумывать не из чего."], []
    try:
        p = lib.read_json(path)
    except Exception as e:
        return [f"{path.name} не читается: {e}"], []
    if not isinstance(p, dict):
        return [f"{path.name}: ожидался объект"], []

    fmt = p.get("format")
    if fmt not in FORMATS:
        problems.append(f"format: «{fmt}» — допустимо {sorted(FORMATS)}")
    if not str(p.get("name") or "").strip():
        problems.append("name: не заполнено — что именно рекламируем")

    photos = p.get("photos") or []
    if not isinstance(photos, list) or not photos:
        problems.append("photos: нет ни одного фото товара — якорь собирать не из чего, "
                        "а рисовать товару то, чего у него нет, нельзя")
    else:
        for rel in photos:
            f = Path(pdir) / str(rel)
            if f.suffix.lower() not in IMAGE_EXT:
                problems.append(f"photos: «{rel}» — не картинка ({', '.join(sorted(IMAGE_EXT))})")
            elif not f.exists():
                problems.append(f"photos: файла нет — {rel}")
        if len(photos) < 3:
            warnings.append(f"фото {len(photos)} из желательных 3+: лист-якорь с несколькими ракурсами "
                            f"и крупными деталями из одного фото не собрать (cinema/05, «Якорь-ЛИСТ»)")

    must = [str(x).strip() for x in (p.get("must_match") or []) if str(x).strip()]
    if not must:
        problems.append("must_match: пусто — приёмке нечего сверять с оригиналом (цвет, фурнитура, "
                        "логотип, пропорции). Это главное поле паспорта")
    elif len(must) < 3:
        warnings.append(f"must_match: {len(must)} строк; 3 и больше надёжнее — иначе совпадение "
                        f"проверяется по одному признаку")

    if not [x for x in (p.get("must_not_claim") or []) if str(x).strip()]:
        warnings.append("must_not_claim пусто: обещания и сравнения не проверялись. Допустимо, "
                        "но это сознательное «нечего запрещать», а не забытое поле")

    plats = p.get("platforms") or []
    if not plats:
        problems.append("platforms: не указано, где ролик будет жить — формат, длина и запреты у площадок разные")
    else:
        bad = [x for x in plats if x not in PLATFORMS]
        if bad:
            problems.append(f"platforms: {bad} вне списка {sorted(PLATFORMS)}")

    # Формат кадра. Админ 10.10.2026: «по карточкам … лучше три на четыре, это более универсальный
    # формат … высокие нам точно не нужны» — умолчание 3:4; 9:16 только по явному решению.
    aspect, dims = lib.ad_aspect(p)
    if dims is None:
        problems.append(f"aspect: «{aspect}» — допустимо {sorted(lib.AD_ASPECTS)}; по умолчанию "
                        f"{lib.AD_ASPECT_DEFAULT} (карточки WB и Ozon), 9:16 — только для ленты")
    else:
        if not p.get("aspect"):
            warnings.append(f"aspect не записан в паспорте: берётся {lib.AD_ASPECT_DEFAULT} (решение Админа "
                            f"10.10.2026). Впиши явно — тогда видно, что выбор сделан")
        mismatch = lib.ad_frame_problems(pdir, p)
        if mismatch:
            problems.append("формат кадра расходится с project.json: " + "; ".join(mismatch) +
                            ". Кадры сгенерировались бы не в том формате. "
                            "Привести: python gate_product.py --project <папка> --apply-aspect")

    dur = p.get("duration_sec")
    if not isinstance(dur, (int, float)) or isinstance(dur, bool) or dur <= 0:
        problems.append(f"duration_sec: «{dur}» — нужно положительное число секунд")
    elif fmt in SOFT_MAX_SEC and dur > SOFT_MAX_SEC[fmt]:
        warnings.append(f"duration_sec {dur:g} с длиннее ориентира {SOFT_MAX_SEC[fmt]} с для формата {fmt}: "
                        f"это короткая вставка, а не ролик на минуту")

    if fmt == "ad":
        offer = p.get("offer") or {}
        for key, why in (("slogan", "слоган — то, ради чего ролик существует"),
                         ("hook", "крючок — что происходит в первые секунды ролика")):
            if not str(offer.get(key) or "").strip():
                problems.append(f"offer.{key}: пусто — для рекламного ролика обязателен ({why})")

    for key in ("price", "rating"):
        if p.get(key) is not None and not isinstance(p.get(key), dict):
            problems.append(f"{key}: ожидался блок с полями, как в shared/ads/product-template.json")
    if _filled(p.get("price")):
        _, pp, pw = price_numbers(p["price"])
        problems += pp
        warnings += pw
    if _filled(p.get("rating")):
        rp, rw = rating_problems(p["rating"])
        problems += rp
        warnings += rw
    return problems, warnings


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=None)
    ap.add_argument("--apply-aspect", action="store_true",
                    help="привести project.json к формату кадра из паспорта (image/video.aspect_ratio, render)")
    args = ap.parse_args()

    pdir = lib.project_dir(args.project)
    if args.apply_aspect:
        pp = Path(pdir) / "clip-memory" / "product" / "product.json"
        if not pp.exists():
            lib.fail(f"нет {pp}: формат брать неоткуда")
        try:
            changed = lib.apply_ad_aspect(pdir, lib.read_json(pp))
        except ValueError as e:
            lib.fail(f"aspect в паспорте: {e}")
        print("project.json приведён к паспорту: " + ("; ".join(changed) if changed else "уже сходилось"))
    problems, warnings = check(pdir)
    for w in warnings:
        print(f"[~] {w}", file=sys.stderr)
    if problems:
        print("ГЕЙТ ТОВАРА не пройден. Ролик не придумывается:", file=sys.stderr)
        for pr in problems:
            print(f"  · {pr}", file=sys.stderr)
        print("\nЧинить паспорт (clip-memory/product/product.json), не скрипт.", file=sys.stderr)
        raise SystemExit(2)
    p = lib.read_json(Path(pdir) / "clip-memory" / "product" / "product.json")
    lib.write_marker(pdir, "product-ok.json",
                     {"gate": "product", "format": p.get("format"), "photos": len(p.get("photos") or []),
                      "aspect": lib.ad_aspect(p)[0]})
    extra = ""
    if _filled(p.get("price")):
        n = price_numbers(p["price"])[0]
        extra += (f" Цена: было {n['was']:.2f}, стало {n['now']:.2f} {n['currency']}, скидка {n['percent']:g} %, "
                  f"экономия {n['saving']:.2f}.")
    if _filled(p.get("rating")):
        r = p["rating"]
        extra += f" Оценка: {r['value']:g} из 5, отзывов {r['count']}, снята {str(r['date']).strip()[:10]}."
    lib.ok(f"паспорт товара принят: {p.get('name')} · {p.get('format')} · {lib.ad_aspect(p)[0]} · "
           f"{len(p.get('photos') or [])} фото. Можно придумывать ролик.{extra}")


if __name__ == "__main__":
    main()
