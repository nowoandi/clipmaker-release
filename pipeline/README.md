# Генераторы: якоря, кадры, видео через Kie

С 28.12.2026 лежат в плагине. Сторонних библиотек нет, нужны Node.js и ffmpeg. Все шаги, кроме `--dry`, платные.

| Файл | Что делает |
|---|---|
| `t2i.js` | текст → картинка: `node t2i.js <prompt.txt> <id> [папка]` |
| `i2i.js` | правка готовой картинки: `node i2i.js <url> <id> "<что изменить>" [папка]` |
| `anchor.js` | несколько кандидатов в якорь по рецепту `prompts/<рецепт>.json` в папке клипа |
| `upload.js` | файл → публичная ссылка для `canon.refs` |
| `frames.js` | кадры сцен по `project.json`: `node frames.js --project "<клип>" [--dry] [--only S07 --force]` |
| `video.js` | ролики из кадров: `node video.js "<клип>/project.json" --provider api --only S01,S02` |
| `models.json` | список моделей: поля заказа, длины, разрешения. Новая модель = запись здесь + цена в `config/paths.json`, поле `motion_prices` |
| `models.js` | собирает заказ по списку и останавливает неверный до оплаты |
| `gate-marker.js` | второй замок: в папке клипа без маркера гейта платный запуск не идёт |
| `settings.js` | настройки, ffmpeg, ключ |

Якоря кладутся в `anchors/variants`, кадры в `frames`, ролики в `clips` папки клипа. В папку плагина ничего не
пишется: она меняется с каждой версией.

## Ключ

Ищется по порядку: файл `kie_env_file` из настроек, личный `~\.clipmaker\.env` (прежний `%LOCALAPPDATA%\ClipMaker\.env` ещё читается), переменная `KIE_API_KEY`.
В папку плагина ключ не класть.

## Проверки без денег и сети

Каждая запускается отдельно: `node test-settings.js`, `test-http.js`, `test-models.js`, `test-gate-marker.js`, `test-video-parallel.js`,
`test-happywan.js`, `test-motion-prompt.js`. Все вместе их гоняет `scripts/gate_selbsttest.py`.

`test-video-parallel.js` мерит время партии: на загруженной машине строка «быстрее последовательной» может не сойтись.
