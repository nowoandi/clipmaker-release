# kie_tasks.py — задачи Kie, от которых нет ролика: увидеть и забрать без новой оплаты.
#
#   python kie_tasks.py --project <папка> [--only S01,S02]            # состояние задач без ролика
#   python kie_tasks.py --project <папка> [--only S01,S02] --collect  # готовое скачать в clips/
#
# Зачем. 11.12.2026, hook «Hotel»: video.js ждал HappyWan 45 минут и вышел по таймауту, а задача
# на Kie шла дальше и оплачивается. Ролика нет, книга расходов о задаче не знает, баланс мог ещё не
# упасть — предполёт пропустил бы повторный запуск, и та же сцена была бы оплачена второй раз.
# taskId лежит в clips/tasks.jsonl: video.js пишет его сразу после createTask. Здесь по нему
# спрашивается состояние, а готовый результат скачивается. Задач скрипт не создаёт и денег не тратит.
#
# Смотрим только последнюю задачу сцены не старше WATCH_HOURS: за это время задача дошла или
# провалилась. Результат считается забранным, если в clips/ (с подпапками) лежит <сцена>.mp4 новее
# задачи — так ролик прошлого этапа, убранный в подпапку, не выглядит потерянным.
#
# Выход: 0 — открытых задач нет или всё готовое забрано; 3 — есть задача, которая ещё идёт или
# готова, но не забрана; 2 — состояние не снято или скачать не вышло.
import argparse
import datetime
import io
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib
import clip_ledger

KIE_RECORD_URL = "https://api.kie.ai/api/v1/jobs/recordInfo"   # тот же адрес, что у pollTask в pipeline/lib.js
WATCH_HOURS = 48


def last_tasks(clips_dir):
    """сцена → последняя запись clips/tasks.jsonl с taskId."""
    out = {}
    log = Path(clips_dir) / "tasks.jsonl"
    if log.exists():
        with io.open(log, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("scene") and rec.get("taskId"):
                    out[str(rec["scene"])] = rec
    return out


def task_time(rec):
    """Когда задача создана, секунды эпохи; None — время не читается."""
    try:
        return datetime.datetime.fromisoformat(str(rec.get("at") or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def collected(clips_dir, scene, since):
    """Лежит ли в clips/ (с подпапками) <сцена>.mp4 новее задачи."""
    for p in Path(clips_dir).rglob(f"{scene}.mp4"):
        try:
            if p.stat().st_size > 0 and p.stat().st_mtime >= since:
                return True
        except OSError:
            continue
    return False


def state(cfg, task_id):
    """(состояние, data ответа Kie, ошибка). Состояния Kie: waiting, queuing, generating, success, fail."""
    key = clip_ledger.kie_key(cfg)
    if not key:
        return None, {}, "KIE_API_KEY не найден (python scripts/setup.py покажет, куда его вписать)"
    req = urllib.request.Request(KIE_RECORD_URL + "?taskId=" + urllib.parse.quote(str(task_id)),
                                 headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = (json.loads(r.read().decode("utf-8")) or {}).get("data") or {}
    except Exception as e:
        return None, {}, f"{type(e).__name__}: {e}"
    st = data.get("state")
    return (str(st), data, None) if st else (None, data, "в ответе Kie нет state")


def open_tasks(cfg, pdir, scenes, now=None):
    """Задачи по сценам, от которых нет ролика и которые Kie не назвал проваленными.

    → [{"scene", "taskId", "at", "state" (None — не снято), "error", "data"}]. Проваленная задача (fail)
    не списывается и в список не идёт. Чтение состояния — запрос в Kie, поэтому он делается только для
    свежей задачи без ролика."""
    clips = Path(pdir) / "clips"
    now = now if now is not None else datetime.datetime.now().timestamp()
    tasks, out = last_tasks(clips), []
    for sid in scenes:
        rec = tasks.get(sid)
        made = task_time(rec) if rec else None
        if not rec or made is None or now - made > WATCH_HOURS * 3600 or collected(clips, sid, made):
            continue
        st, data, err = state(cfg, rec["taskId"])
        if st == "fail":
            continue
        out.append({"scene": sid, "taskId": str(rec["taskId"]), "at": str(rec.get("at") or ""),
                    "state": st, "error": err, "data": data})
    return out


def result_url(data):
    try:
        urls = json.loads(data.get("resultJson") or "{}").get("resultUrls") or []
    except ValueError:
        urls = []
    return urls[0] if urls else None


def fetch(url, dest):
    """Скачать результат в dest; → размер в байтах."""
    dest = Path(dest)
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(urllib.request.Request(url), timeout=120) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    size = tmp.stat().st_size
    if not size:
        tmp.unlink()
        raise IOError("скачан пустой файл")
    tmp.replace(dest)
    return size


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Задачи Kie без ролика: состояние и сбор готового")
    ap.add_argument("--project", default=None)
    ap.add_argument("--file", default=None, help="явный путь к project.json")
    ap.add_argument("--only", default=None, help="сцены через запятую; по умолчанию все включённые")
    ap.add_argument("--collect", action="store_true", help="готовый результат скачать в clips/<сцена>.mp4")
    args = ap.parse_args()

    cfg = lib.load_config()
    pdir = lib.project_dir(args.project)
    project = lib.read_json(lib.find_project_json(pdir, args.file))
    scenes = [s.get("id") for s in project.get("scenes", []) if s.get("enabled") is not False and s.get("id")]
    if args.only:
        only = [x.strip() for x in args.only.split(",") if x.strip()]
        scenes = [sid for sid in scenes if sid in only]
    clips = Path(pdir) / "clips"
    found = open_tasks(cfg, pdir, scenes)
    print(f"── ЗАДАЧИ KIE БЕЗ РОЛИКА · {project.get('project', Path(pdir).name)} · сцен проверено {len(scenes)} "
          + "─" * 6)
    if not found:
        lib.ok(f"открытых задач нет: у последних задач не старше {WATCH_HOURS} ч ролики на месте или Kie их провалил.")
        return
    flying, bad = 0, 0
    for t in found:
        head = f"  {t['scene']}: задача {t['taskId']} от {t['at']}"
        if t["state"] is None:
            bad += 1
            print(f"{head} — состояние не снято ({t['error']})")
        elif t["state"] != "success":
            flying += 1
            print(f"{head} — ещё идёт («{t['state']}»). Kie её оплатит; новую по этой сцене не заказывать.")
        elif not args.collect:
            flying += 1
            print(f"{head} — готова и оплачена, ролика в clips/ нет. Забрать: тот же вызов с --collect.")
        else:
            url = result_url(t["data"])
            dest = clips / f"{t['scene']}.mp4"
            if dest.exists():      # прежний дубль не затираем
                dest = clips / f"{t['scene']}_{t['taskId'][:8]}.mp4"
            try:
                if not url:
                    raise IOError("success без resultUrls")
                size = fetch(url, dest)
                print(f"{head} — скачано {size} байт → {dest}")
            except Exception as e:
                bad += 1
                print(f"{head} — готова, но не скачалась ({type(e).__name__}: {e})")
    if bad:
        raise SystemExit(2)
    if flying:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
