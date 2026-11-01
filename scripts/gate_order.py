# gate_order.py — быстрая полоса: заказ по готовым входам (31.10.2026).
#
# Зачем. Полный клип идёт цепочкой ролей (ресёрч, сценарий, оператор, художник, раскадровка, промпты, смета)
# и стоит часов: у <проект> 24,9 ч, из них две работы машины до питча. Когда Админ приносит
# готовые референсы и готовый текст движения, эта цепочка не нужна: 30.10.2026 «Тестовый заказ видео» дошёл
# до принятого ролика за 48 минут, пройдя только дешёвые ступени (кадр 6 кр., потом ролик 27–45 кр.).
# Админ 31.10.2026: «процедура разработки мне понравилась, это было очень быстро и качественно».
#
# Что делает. Заменяет два гейта полного пути, которые в заказе не имеют предмета, — плотность визуала
# против музыки (трека нет) и шот-лист по долям такта (раскадровки нет) — одной проверкой входов:
# у каждой сцены есть текст движения и кадр (готовый или с текстом для генерации), ссылки на референсы
# и картинки-референсы существуют, видео идёт через Kie. Маркеры density-ok и script-ok пишет с пометкой
# order: так хук пускает кадры и якоря, но остальные гейты (промпты, разбор кадра, предполёт) стоят как стояли.
#
# Чтобы не стать лазейкой для полного клипа в обход гейтов: потолки order_max_scenes и order_max_seconds
# из config/paths.json, и проект с настоящим шот-листом (form не order) этот гейт не принимает.
# Секунды потолка — сумма длительностей снимаемых сцен: у сцены своя duration (целые секунды) или общая video.duration.
#
# Заказ только из кадров (order.frames_only, 01.11.2026): раунд лица при смене героини — 3–4 портрета по 6 кр.,
# видео не заказывается. Без признака «нет снимаемых сцен» остаётся претензией: заказ, у которого забыли снять
# ref_only с единственной настоящей сцены, не должен молча стать заказом без видео. У ref_only-сцены текст движения
# не обязателен: ролик по ней не снимается, и ему некуда ложиться.
#
#   python gate_order.py --project <папка>
#
# Выход: 0 — входы приняты; 2 — есть претензии (чинить ДАННЫЕ проекта, а не гейт).
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

lib.setup_io()

SCENE_ID_RE = re.compile(r"^S\d{2,3}$")
MIN_TEXT = 20            # короче — не описание, а обрывок
ORDER_ASPECTS = {"9:16", "16:9", "1:1", "3:4", "4:3"}


def split_scenes(scenes):
    """(снимаемые видео, только кадры-референсы ref_only)."""
    return ([s for s in scenes if not s.get("ref_only")], [s for s in scenes if s.get("ref_only")])


def problems_for(pdir, project, cfg):
    """Список претензий к заказу; пустой — входы приняты."""
    probs = []
    order = project.get("order") or {}
    if order.get("mode") != "order":
        probs.append("в project.json нет order.mode = \"order\": это не заказ по готовым входам. "
                     "Заводить так: python clip_order.py init ...")
        return probs
    sl = pdir / "clip-memory" / "script" / "shotlist.json"
    if sl.exists():
        try:
            form = lib.read_json(sl).get("form")
        except Exception:
            form = "?"
        if form != "order":
            probs.append(f"в проекте есть шот-лист формы «{form}»: это полный клип, у него гейты плотности и "
                         "шот-листа не отменяются. Быстрая полоса заводится отдельным проектом.")

    scenes = [s for s in project.get("scenes", []) if s.get("enabled") is not False]
    shoot, refs_only = split_scenes(scenes)
    max_scenes = int(cfg.get("order_max_scenes", 8))
    max_seconds = float(cfg.get("order_max_seconds", 60))
    max_ref_scenes = int(cfg.get("order_max_ref_scenes", 12))
    video = project.get("video") or {}
    # У снимаемой сцены может быть своя длительность (scene.duration, 01.11.2026: цепочка планов 7, 10 и 6 с):
    # потолок секунд считает сумму длительностей, а не число сцен × одну длительность.
    for s in shoot:
        if s.get("duration") is not None:
            bad = lib.duration_problem(s["duration"])
            if bad:
                probs.append(f"{s.get('id')}: duration {bad}")
    try:
        durs = [lib.scene_seconds(s, video) for s in shoot]
    except (TypeError, ValueError):
        durs = [6.0 for _ in shoot]            # нечитаемую длительность уже назвала претензия выше
        probs.append(f"video.duration «{video.get('duration')}» — не число секунд")
    total = sum(durs)
    # Потолки считают то, что снимается видео. Сцены ref_only — картинки-референсы (R39: лист видов, образец
    # костюма, пустое место), ролик по ним не заказывается (clip_order._shoot_ids их исключает), и 31.10.2026
    # <проект> (2 ролика по 10 с + 6 референсов) упёрся в «80 с при потолке 60». Референсам свой
    # потолок order_max_ref_scenes: кадр стоит денег, и полным клипом они не становятся, но безлимитными не будут.
    if not scenes:
        probs.append("нет ни одной включённой сцены")
    elif not shoot and not order.get("frames_only"):
        probs.append("нет снимаемых сцен: все помечены ref_only, а по ним видео не заказывается. Заказ только из кадров "
                     "(раунд портретов) заводится признаком \"frames_only\": true в order.json")
    if len(shoot) > max_scenes:
        probs.append(f"снимаемых сцен {len(shoot)} при потолке {max_scenes} (order_max_scenes): столько заказывается полным путём")
    if total > max_seconds:
        what = (f"{len(shoot)} снимаемых сцен по {durs[0]:g} с" if len(set(durs)) == 1
                else f"{len(shoot)} снимаемых сцен ({' + '.join(f'{d:g}' for d in durs)} с)")
        probs.append(f"{what} = {total:g} с при потолке {max_seconds:g} "
                     "(order_max_seconds): столько заказывается полным путём")
    if len(refs_only) > max_ref_scenes:
        probs.append(f"кадров-референсов (ref_only) {len(refs_only)} при потолке {max_ref_scenes} (order_max_ref_scenes)")

    if video.get("provider") != "api":
        probs.append(f"video.provider «{video.get('provider')}»: заказ идёт через Kie (api); мост Grok с "
                     "29.10.2026 включается только явно и только полным путём")
    if not video.get("model"):
        probs.append("нет video.model")
    else:
        # Цена каждой длительности должна быть в таблице: иначе смету не посчитать (модель с ценой за ролик —
        # только перечисленные длительности).
        import motion_prices
        for d in sorted(set(durs)):
            try:
                if motion_prices.lookup(cfg, video["model"], d) is None:
                    probs.append(f"модели {video['model']} нет в motion_prices (config/paths.json): цену не посчитать")
                    break
            except motion_prices.NoPrice as e:
                probs.append(str(e))
    asp = video.get("aspect_ratio")
    if asp not in ORDER_ASPECTS:
        probs.append(f"video.aspect_ratio «{asp}»: допустимо {sorted(ORDER_ASPECTS)}")

    refs = (project.get("canon") or {}).get("refs") or {}
    ids = [s.get("id") for s in scenes]
    seen = set()
    for s in scenes:
        sid = s.get("id")
        if not SCENE_ID_RE.match(str(sid)):
            probs.append(f"сцена «{sid}»: id должен быть вида S01")
            continue
        if sid in seen:
            probs.append(f"{sid}: id повторяется")
        seen.add(sid)
        if not s.get("ref_only") and len((s.get("motion") or "").strip()) < MIN_TEXT:
            probs.append(f"{sid}: нет текста движения (motion) — заказ без него не имеет предмета")
        frame_ready = (pdir / "frames" / f"{sid}.png").exists()
        if not frame_ready and len((s.get("scene") or "").strip()) < MIN_TEXT:
            probs.append(f"{sid}: нет ни готового кадра frames/{sid}.png, ни текста сцены (scene) для его генерации")
        for name in s.get("refs") or []:
            if name not in refs:
                probs.append(f"{sid}: референс «{name}» не залит в canon.refs")
        for rel in s.get("video_refs") or []:
            p = pdir / rel
            m = re.match(r"^frames/(S\d{2,3})\.png$", str(rel).replace("\\", "/"))
            if p.exists():
                continue
            if m and m.group(1) in ids:
                continue          # кадр-референс сцены, который будет снят на этапе кадров
            probs.append(f"{sid}: video_refs «{rel}» не существует и не кадр сцены проекта")
    return probs


def main():
    ap = argparse.ArgumentParser(description="Гейт быстрой полосы: входы заказа по готовым референсам")
    ap.add_argument("--project", default=None)
    ap.add_argument("--file", default=None, help="явный путь к project.json")
    args = ap.parse_args()

    pdir = lib.project_dir(args.project)
    project = lib.read_json(lib.find_project_json(pdir, args.file))
    cfg = lib.load_config()
    probs = problems_for(pdir, project, cfg)
    if probs:
        lib.fail("заказ по готовым входам не принят:\n  · " + "\n  · ".join(probs))

    scenes = [s for s in project.get("scenes", []) if s.get("enabled") is not False]
    shoot, refs_only = split_scenes(scenes)
    video = project.get("video") or {}
    durs = [lib.scene_seconds(s, video) for s in shoot]
    note = "заказ по готовым входам: трека и раскадровки нет, плотность и шот-лист к предмету не относятся"
    lib.write_marker(pdir, "order-ok.json", {"gate": "order", "scenes": len(shoot), "seconds": sum(durs),
                                             "ref_scenes": len(refs_only), "frames_only": not shoot})
    lib.write_marker(pdir, "density-ok.json", {"gate": "order", "order": True, "reason": note})
    lib.write_marker(pdir, "script-ok.json", {"gate": "order", "order": True, "reason": note})
    if not shoot:
        lib.ok(f"входы заказа приняты: только кадры, {len(refs_only)} кадров-референсов (frames_only), видео не заказывается. "
               "Плотность и шот-лист заменены этим гейтом; промпты и разбор кадров стоят как стояли.")
        return 0
    how = (f"по {durs[0]:g} с" if len(set(durs)) == 1 else f"({' + '.join(f'{d:g}' for d in durs)} = {sum(durs):g} с)")
    lib.ok(f"входы заказа приняты: {len(shoot)} снимаемых сцен {how}"
           + (f" и {len(refs_only)} кадров-референсов (ref_only, видео по ним не заказывается)" if refs_only else "")
           + ". Плотность и шот-лист заменены этим гейтом; промпты, разбор кадров и предполёт стоят как стояли.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
