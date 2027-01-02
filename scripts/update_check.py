# update_check.py — сообщение о новой версии ClipMaker тем, кто поставил публичную сборку с GitHub.
#
# Зачем. Админ, 02.01.2027: «Нужно какую-то иметь возможность сообщать о том, что появилось обновление в самом
# плагине, потому что это не установочная программа, у неё самостарта нет» и «если кто-то устанавливал, надо
# предупредить или спросить: хотите ли вы получать сообщения об обновлении, да или нет». Claude Code сам о новой
# версии не говорит: у маркетплейса с GitHub автообновление по умолчанию выключено, и включить его за человека нельзя.
#
# Устройство. Зовёт capabilities.py hint (хук SessionStart): только в папках ClipMaker и только в Claude Code.
# - Вопрос update_notices объявлен в userConfig публичной сборки (его вписывает build_release.py). В рабочей копии
#   вопроса нет, и проверка молчит: автору сообщать о его же версии незачем.
# - Ответ приходит в CLAUDE_PLUGIN_OPTION_UPDATE_NOTICES: "true" (замер 02.01.2027, Claude Code 2.1.358). Без ответа
#   переменной нет вовсе; плагин при этом включён и хуки работают, даже если вопрос обязательный.
# - Ответа нет: один раз просим агента спросить человека; ответ пишет claude plugin configure.
# - «Да»: не чаще раза в день читаем номер версии публичной сборки (3 с, без сети молчим). Новее — говорим, какая
#   вышла и как обновить. systemMessage человек видит в терминале сам (замер 02.01.2027); строка агенту — потому что
#   в других окнах (приложение, VS Code) systemMessage может быть не виден.
# Состояние — в CLAUDE_PLUGIN_DATA: эту папку Claude Code хранит между обновлениями плагина.
import json
import os
import sys
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_lib as lib

SOURCE = "https://raw.githubusercontent.com/nowoandi/clipmaker-release/main/.claude-plugin/plugin.json"
OPTION = "update_notices"
ENV = "CLAUDE_PLUGIN_OPTION_UPDATE_NOTICES"
STATE = "update-check.json"
TIMEOUT = 3


def manifest(root):
    try:
        return lib.read_json(Path(root) / ".claude-plugin" / "plugin.json")
    except Exception:
        return {}


def plugin_id(root):
    """plugin@marketplace. Установка с GitHub лежит в plugins/cache/<маркетплейс>/<плагин>/<версия>."""
    root = Path(root)
    name = manifest(root).get("name") or "clipmaker"
    if root.parent.parent.parent.name == "cache":
        return f"{root.parent.name}@{root.parent.parent.name}"
    return f"{name}@clipmaker"


def version_key(v):
    try:
        return tuple(int(x) for x in str(v).strip().split("."))
    except (TypeError, ValueError):
        return None


def newer(latest, mine):
    a, b = version_key(latest), version_key(mine)
    return bool(a and b and a > b)


def fetch_latest(url=SOURCE):
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            return str(json.loads(r.read().decode("utf-8-sig"))["version"]).strip() or None
    except Exception:
        return None


def notice(root, env=None, today=None, fetch=fetch_latest):
    """(строка человеку, строка агенту) или None — сказать нечего."""
    env = os.environ if env is None else env
    data = env.get("CLAUDE_PLUGIN_DATA")
    meta = manifest(root)
    if env.get("PLUGIN_ROOT") or not data or OPTION not in (meta.get("userConfig") or {}):
        return None   # Codex, запуск не из хука, рабочая копия без вопроса
    path = Path(data) / STATE
    try:
        state = lib.read_json(path)
        state = state if isinstance(state, dict) else {}
    except Exception:
        state = {}
    today = today or date.today().isoformat()
    pid = plugin_id(root)
    answer = str(env.get(ENV) or "").strip().lower()
    if not answer:
        if state.get("asked"):
            return None
        state["asked"] = today
        lib.write_json(path, state)
        cmd = f"echo '{{\"{OPTION}\":\"true\"}}' | claude plugin configure {pid} --values-stdin"
        return ("ClipMaker: сообщать о новых версиях? Раз в день плагин сверяет свою версию с GitHub, больше ничего "
                f"не отправляет. Включить или выключить: /plugin configure {pid}",
                "ClipMaker спрашивает один раз: сообщать ли человеку о новых версиях плагина (раз в день хук читает номер "
                "версии с GitHub, больше ничего не отправляет). Спроси его коротко, да или нет, и запиши ответ командой: "
                f"{cmd} (для «нет» — \"false\"). Ответ подействует со следующего запуска Claude Code.")
    if answer != "true" or state.get("checked") == today:
        return None
    latest = fetch()
    state["checked"] = today   # и без сети: второй чат дня не ждёт ответа GitHub ещё раз
    if latest:
        state["latest"] = latest
    lib.write_json(path, state)
    mine = meta.get("version")
    if not newer(latest, mine):
        return None
    market = pid.split("@", 1)[1]
    steps = f"claude plugin marketplace update {market}, потом claude plugin update {pid}"
    return (f"ClipMaker: вышла версия {latest}, у вас {mine}. Обновить: {steps} и перезапустить Claude Code.",
            f"Вышла новая версия ClipMaker {latest}, установлена {mine}. В конце первого ответа одной строкой скажи об "
            f"этом человеку и предложи обновить: {steps}; подействует после перезапуска Claude Code. "
            "Сам без его «да» не обновляй.")
