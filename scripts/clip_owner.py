# clip_owner.py — какой агент сейчас ведёт клип: Claude или Codex.
#
#   python clip_owner.py show    --project <папка>
#   python clip_owner.py take    --project <папка> --agent claude|codex --why "причина"
#   python clip_owner.py release --project <папка>
#
# Зачем. 18.12.2026 Админ решил подключить Codex к той же рабочей среде, что у Claude: те же проекты,
# канон, якоря и книга расходов. Учёт сессий Claude Codex не видит, и два агента могли бы снимать один
# клип по разным якорям — оплатив обе партии. Владелец лежит в самом клипе: .gates/owner.json.
#
# Хук (hook_guard.py) закрепляет клип за агентом сам, когда пропускает платный шаг, и не пускает платный
# шаг второго, пока владение свежее (owner_ttl_min в config/paths.json). Здесь — посмотреть, передать
# после записи в clip-memory/01-handoff.md (release) или взять по слову Админа (take с причиной).
#
# Выход: 0 — сделано; 2 — нет папки клипа или причины.
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

NAMES = {"claude": "Claude", "codex": "Codex"}


def line(pdir, cfg=None):
    """Строка о владельце для сводки проекта; "" — никто не закреплён или владение погасло."""
    ttl = (cfg or lib.load_config()).get("owner_ttl_min", 120)
    own = lib.read_marker(pdir, "owner.json", ttl)
    if not own or not own.get("agent"):
        return ""
    mins = max(0, int(time.time()) - int(own.get("at", 0))) // 60
    why = f", {own['why']}" if own.get("why") else ""
    return (f"сейчас ведёт {NAMES.get(own['agent'], own['agent'])}: {own.get('task') or 'шаг не назван'}, "
            f"{mins} мин назад{why} (гаснет через {ttl} мин без платных шагов)")


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="Кто сейчас ведёт клип")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("show", "take", "release"):
        s = sub.add_parser(name)
        s.add_argument("--project", default=None)
        if name == "take":
            s.add_argument("--agent", required=True, choices=sorted(NAMES))
            s.add_argument("--why", default="")
    args = ap.parse_args()
    pdir = Path(lib.project_dir(args.project))
    if not (pdir / "clip-memory").is_dir():
        lib.fail(f"{pdir} — не папка клипа: нет clip-memory/.")
    path = pdir / ".gates" / "owner.json"
    if args.cmd == "take":
        if len(args.why.strip()) < 5:
            lib.fail("take — только с причиной: --why \"слова Админа или что передано\".")
        lib.write_marker(pdir, "owner.json", {"agent": args.agent, "task": "взят вручную", "why": args.why.strip()})
        lib.ok(f"клип закреплён за {NAMES[args.agent]}: {args.why.strip()}")
    elif args.cmd == "release":
        path.unlink(missing_ok=True)
        lib.ok("клип свободен: платный шаг может начать любой агент.")
    else:
        print(line(pdir) or "никто не закреплён: клип свободен.")


if __name__ == "__main__":
    main()
