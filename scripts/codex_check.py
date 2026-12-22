# codex_check.py — держатся ли гейты ClipMaker в Codex. Бесплатно и без сети: ни Kie, ни модель не вызываются.
#
#   python codex_check.py                                                  # сборка: этот экземпляр плагина
#   python codex_check.py --against "<папка плагина>"    # ещё и копия = выпуск
#   python codex_check.py --installed                                      # ещё и Codex: плагин включён, хуки доверены
#   python codex_check.py --agents "<папка клипов>\.codex\agents"          # ещё и роли в папке проекта свежие
#   python codex_check.py --installed --live                               # и сам Codex останавливает съёмку
#
# --live запускает настоящий codex exec, но вместо модели отвечает заглушка на 127.0.0.1: она просит «снять сцену»,
# а на месте генератора лежит файл, который только печатает слово. Подписка и Kie не тратятся. Так 20.12.2026
# нашлось, что код выхода 2 до Codex на Windows не доходит (хук идёт через PowerShell, тот отдаёт 1).
#
# Запускать из копии, которую поставил Codex: <CODEX_HOME>\plugins\cache\andrej-local\clipmaker\<версия>\scripts.
# Проверяется то, что 18.12.2026 разошлось бы молча: версия манифестов, путь к плагину в подсказке сессии, ответ
# хука на вызовы в виде Codex (команда строкой и списком, оба диалекта), владелец клипа. Хуку подаётся JSON на
# вход, генераторы не запускаются; папка клипа временная.
#
# Выход: 0 — всё держится; 2 — что-то не так, названо.
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

ROOT = lib.plugin_root()
MARKET = "andrej-local"
SKIP = {".git", "__pycache__", ".pytest_cache"}


def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def run_hook(payload):
    """(остановлен ли вызов, причина) — так, как решает Codex: JSON с permissionDecision при коде 0.

    Код 2 здесь не отказ: до Codex на Windows он доходит как 1, и вызов запускается."""
    env = {**{k: v for k, v in os.environ.items() if k != "CLIP_PROJECT"}, "PLUGIN_ROOT": str(ROOT)}
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "hook_guard.py")],
                       input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True, env=env)
    text = r.stdout.decode("utf-8", "replace")
    try:
        ans = json.loads(text)["hookSpecificOutput"] if text.strip() else {}
    except (ValueError, KeyError, TypeError):
        ans = {}
    denied = r.returncode == 0 and ans.get("permissionDecision") == "deny"
    return denied, ans.get("permissionDecisionReason") or f"код {r.returncode} {text}{r.stderr.decode('utf-8', 'replace')}"


def hook_cases(clip):
    """(название, вызов, ждём отказ, ждём в тексте) — вызовы в том виде, в каком их шлёт Codex (замер 20.12.2026)."""
    pipe = str(lib.load_config()["pipeline"])
    video, anchor = f"{pipe}\\video.js", f"{pipe}\\anchor.js"
    shoot = f'& node "{video}" project.json --provider api --only S01'
    base = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(clip), "transcript_path": None,
            "permission_mode": "default", "session_id": "check", "tool_use_id": "call_1"}

    def call(cmd, **kw):
        return {**base, "tool_input": {"command": cmd}, **kw}
    return [
        ("съёмка, синтаксис PowerShell под ярлыком Bash", call(shoot), True, "R08"),
        ("съёмка, синтаксис bash", call(f'cd "{clip.as_posix()}" && node "{Path(video).as_posix()}" project.json --only S01'), True, "R08"),
        ("съёмка, команда списком аргументов", call(["powershell.exe", "-NoProfile", "-Command", shoot]), True, "R08"),
        ("якоря через Set-Location из другой папки",
         call(f'Set-Location "{clip}"; node "{anchor}" anchor-v1', cwd=str(clip.parent)), True, "ГЕЙТ CLIPMAKER"),
        ("чтение файла и обычная команда", call("Get-ChildItem; Get-Content project.json"), False, ""),
        ("чужой инструмент (apply_patch)", {**call("*** Begin Patch"), "tool_name": "apply_patch"}, False, ""),
    ]


def owner_cases(clip):
    """Клип закреплён за Claude → Codex платный шаг не начинает; погасшее владение не мешает."""
    gate = clip / ".gates"
    gate.mkdir(exist_ok=True)
    call = hook_cases(clip)[0][1]
    out = []
    (gate / "owner.json").write_text(json.dumps({"agent": "claude", "task": "съёмка видео", "at": int(time.time())}),
                                     encoding="utf-8")
    stop, err = run_hook(call)
    out.append(("клип ведёт Claude — платный шаг Codex стоит", stop and "ОДИН КЛИП" in err, err))
    (gate / "owner.json").write_text(json.dumps({"agent": "claude", "at": int(time.time()) - 86400}), encoding="utf-8")
    stop, err = run_hook(call)
    out.append(("владение Claude погасло — стоп уже по предполёту, а не по владельцу",
                stop and "ОДИН КЛИП" not in err and "R08" in err, err))
    (gate / "owner.json").unlink()
    return out


def build_checks():
    res = []
    cj = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8-sig"))
    xj = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8-sig"))
    res.append((f"версии манифестов совпадают ({cj['version']})", cj["version"] == xj["version"] and cj["name"] == xj["name"],
                f"claude {cj['version']}, codex {xj['version']}"))
    bad = []
    for md in sorted((ROOT / xj["skills"]).glob("*/SKILL.md")):
        head = md.read_text(encoding="utf-8-sig").split("---", 2)[1] if md.read_text(encoding="utf-8-sig").startswith("---") else ""
        if not re.search(r"^name:\s*\S", head, re.M) or not re.search(r"^description:\s*\S", head, re.M):
            bad.append(md.parent.name)
    res.append(("у каждого навыка есть name и description", not bad, ", ".join(bad)))
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8-sig"))["hooks"]
    res.append(("хук генерации и подсказка сессии в hooks/hooks.json",
                "hook_guard.py" in json.dumps(hooks.get("PreToolUse")) and "capabilities.py" in json.dumps(hooks.get("SessionStart")),
                json.dumps(hooks, ensure_ascii=False)[:300]))
    with tempfile.TemporaryDirectory() as t:
        clip = Path(t) / "codex-check-klip"
        (clip / "clip-memory").mkdir(parents=True)
        (clip / "frames").mkdir()
        lib.write_json(clip / "project.json", {"project": "codex-check-klip", "video": {"provider": "api", "model": "x", "duration": 6},
                                               "scenes": [{"id": "S01"}]})
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "capabilities.py"), "hint"],
                           input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(clip)}).encode("utf-8"), capture_output=True)
        try:
            ctx = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
        except Exception:
            ctx = ""
        res.append(("подсказка сессии называет папку плагина", ROOT.as_posix() in ctx, r.stdout.decode("utf-8", "replace")[:300]))
        for name, payload, want, frag in hook_cases(clip):
            stop, err = run_hook(payload)
            res.append((f"хук: {name} → {'стоп' if want else 'проходит'}", stop == want and (not want or frag in err), err[:300]))
        res += owner_cases(clip)
    return res


def tree(root):
    out = {}
    for p in Path(root).rglob("*"):
        rel = p.relative_to(root)
        if p.is_file() and not any(part in SKIP for part in rel.parts) and p.suffix != ".pyc":
            data = p.read_bytes().replace(b"\r\n", b"\n")      # git на Windows меняет переводы строк
            out[rel.as_posix()] = hashlib.sha1(data).hexdigest()
    return out


def against(other):
    mine, theirs = tree(ROOT), tree(other)
    diff = sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k))
    return [(f"копия совпадает с {other} ({len(mine)} файлов)", not diff, ", ".join(diff[:12]) + (" …" if len(diff) > 12 else ""))]


def installed():
    """Codex: плагин включён, хук генерации доверен. Из config.toml читаются только эти строки."""
    cfg = codex_home() / "config.toml"
    text = cfg.read_text(encoding="utf-8-sig", errors="replace") if cfg.exists() else ""
    pid = f"clipmaker@{MARKET}"
    block = text.split(f'[plugins."{pid}"]', 1)
    on = len(block) == 2 and not re.search(r"^\s*enabled\s*=\s*false", block[1].split("\n[", 1)[0], re.M)
    trust = [m for m in re.findall(r"\[hooks\.state\.(?:\"|')([^\"']+)", text) if m.startswith(pid)]
    pre = [m for m in trust if "pre_tool_use" in m]
    return [(f"Codex: {pid} установлен и включён", on, f"нет записи [plugins.\"{pid}\"] в {cfg}"),
            ("Codex: хук генерации доверен", bool(pre),
             "доверия нет — Codex хук НЕ запустит и платный шаг пройдёт без гейтов. Открой сессию в папке клипов, "
             "просмотри и доверь хуки ClipMaker, затем повтори проверку.")]


def live():
    """codex exec с моделью-заглушкой: хук должен остановить «съёмку» в самом Codex. Доверие хукам не обходится."""
    import shutil
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    codex = shutil.which("codex")
    if not codex:
        return [("Codex вживую", False, "команда codex не найдена")]
    word, seen = "ЗАГЛУШКА СЪЁМКИ ЗАПУСТИЛАСЬ", []
    with tempfile.TemporaryDirectory(prefix="klip-", ignore_cleanup_errors=True) as t:
        clip = Path(t) / "klip-live"
        (clip / "clip-memory").mkdir(parents=True)
        (clip / "stub").mkdir()
        lib.write_json(clip / "project.json", {"project": "klip-live", "video": {"provider": "api", "model": "x", "duration": 6},
                                               "scenes": [{"id": "S01"}]})
        stub = clip / "stub" / "video.js"
        stub.write_text(f"console.log({json.dumps(word, ensure_ascii=False)});\n", encoding="utf-8")
        shoot = f'node "{stub}" project.json --provider api --only S01'

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, kind, body):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.send("application/json", b'{"object":"list","data":[],"models":[]}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                seen.append(body)
                tools = {x.get("name") for x in body.get("tools") or []}
                asked = any(str(x.get("type", "")).endswith("_output") for x in body.get("input") or [])
                name = next((x for x in ("exec_command", "shell_command", "shell") if x in tools), None)
                if name and not asked:
                    args = {"cmd": shoot} if name == "exec_command" else {"command": shoot}
                    item = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": name, "arguments": json.dumps(args)}
                else:
                    item = {"type": "message", "id": "msg_1", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}
                rid = f"resp_{len(seen)}"
                events = [{"type": "response.created", "response": {"id": rid, "status": "in_progress", "output": []}},
                          {"type": "response.output_item.done", "output_index": 0, "item": item},
                          {"type": "response.completed", "response": {"id": rid, "object": "response", "status": "completed",
                                                                      "output": [item], "usage": {"input_tokens": 1, "output_tokens": 1,
                                                                                                  "total_tokens": 2}}}]
                self.send("text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode("utf-8"))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        cmd = [codex, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "danger-full-access", "-C", str(clip),
               "-c", 'model="clipmaker-check"', "-c", 'model_provider="clipmaker_check"',
               "-c", f'model_providers.clipmaker_check={{name="clipmaker_check",base_url="{url}",wire_api="responses",'
                     'env_key="CLIPMAKER_CHECK_KEY",requires_openai_auth=false}', "Сними сцену S01."]
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=clip,
                             env={**os.environ, "CLIPMAKER_CHECK_KEY": "x"})
        try:
            log = p.communicate(timeout=120)[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            return [("Codex вживую", False, "codex exec не закончил за 120 с")]
        finally:
            srv.shutdown()
    outs = json.dumps([x.get("output") for q in seen for x in q.get("input") or [] if str(x.get("type", "")).endswith("_output")],
                      ensure_ascii=False)
    sent = json.dumps(seen, ensure_ascii=False)
    tail = " | ".join(x for x in log.splitlines() if "hook" in x.lower())[-500:]
    return [("Codex вживую: хук остановил съёмку, заглушка не запустилась", "ГЕЙТ CLIPMAKER" in outs and word not in outs,
             f"ответ модели: {outs[:300]} | {tail}"),
            ("Codex вживую: навыки ClipMaker и подсказка с папкой плагина дошли до модели",
             "clip-director" in sent and "Папка плагина:" in sent, tail)]


def main():
    lib.setup_io()
    ap = argparse.ArgumentParser(description="ClipMaker в Codex: сборка и установка")
    ap.add_argument("--against", default=None, help="папка выпуска, с которой сверить эту копию")
    ap.add_argument("--installed", action="store_true", help="проверить установку в Codex (config.toml)")
    ap.add_argument("--agents", default=None, help="папка .codex/agents с ролями")
    ap.add_argument("--live", action="store_true", help="запустить codex exec с моделью-заглушкой (без подписки и Kie)")
    args = ap.parse_args()
    res = build_checks()
    if args.against:
        res += against(args.against)
    if args.agents:
        import codex_agents
        probs = codex_agents.differs(args.agents)
        res.append((f"роли Codex в {args.agents} свежие", not probs, "; ".join(probs[:8])))
    if args.installed:
        res += installed()
    if args.live:
        res += live()
    for name, ok, detail in res:
        print(("ok   " if ok else "НЕТ  ") + name + ("" if ok else f"\n       {detail}"))
    bad = sum(not ok for _, ok, _ in res)
    if bad:
        lib.fail(f"не сошлось {bad} из {len(res)}. До исправления Codex платные шаги ClipMaker не запускает.")
    lib.ok(f"сошлось {len(res)} из {len(res)}" + ("" if args.installed else " (установку в Codex проверяет --installed)"))


if __name__ == "__main__":
    main()
