// gate-marker.js — второй замок ClipMaker: платный запуск в папке клипа не идёт без маркера гейта.
//
// Первый замок — хук плагина (hook_guard.py): он останавливает команду до запуска. Но хук работает, только когда
// плагин включён, а в Codex ещё и доверен; без него генератор раньше просто тратил деньги. 20.12.2026 к той же
// рабочей среде подключается Codex, поэтому генератор сверяется с маркером и сам, как rendern.mjs у Karten-Atelier.
//
// Только папка клипа (в ней есть clip-memory/): другие проекты этого pipeline ClipMaker не касается.
// Заглушка Kie на этом компьютере (KIE_API_BASE → 127.0.0.1) — офлайн-тест, денег нет, замок не нужен.
'use strict';
const fs = require('fs');
const path = require('path');

const USED_MAX_MIN = 10;       // хук гасит preflight-ok и пишет preflight-used за секунду до запуска

function read(file) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '')); } catch (e) { return null; }
}

const ageMin = (m) => (Date.now() / 1000 - Number(m && m.at || 0)) / 60;

function stubApi() {
  try { return ['127.0.0.1', 'localhost'].includes(new URL(process.env.KIE_API_BASE || '').hostname); } catch (e) { return false; }
}

function isClip(dir) { return fs.existsSync(path.join(dir, 'clip-memory')); }

function refuse(text) {
  console.error('ГЕЙТ CLIPMAKER (второй замок): ' + text);
  process.exit(3);
}

/** Партия видео: предполёт этой партии пройден и ещё не потрачен. Маркер гасится, вторая партия просит новый. */
function requirePreflight(dir, { scenes, model }) {
  if (!isClip(dir) || stubApi()) return;
  const gates = path.join(dir, '.gates');
  const used = read(path.join(gates, 'preflight-used.json'));
  if (used && !used.started && ageMin(used) <= USED_MAX_MIN) {     // хук только что пропустил эту команду
    fs.writeFileSync(path.join(gates, 'preflight-used.json'), JSON.stringify({ ...used, started: Math.floor(Date.now() / 1000) }, null, 2));
    return;
  }
  const okFile = path.join(gates, 'preflight-ok.json');
  const ok = read(okFile);
  if (!ok || ageMin(ok) > (Number(ok.ttl_min) || 30)) {
    refuse(`съёмка без предполёта. Свежего .gates/preflight-ok.json нет в ${dir}.\n` +
      '  python "<plugin>/scripts/gate_preflight.py" --project "<папка клипа>" --provider api --only <сцены>');
  }
  if (ok.provider !== 'api') refuse('предполёт посчитан не для Kie (provider ' + ok.provider + ').');
  const extra = scenes.filter((s) => !(ok.scenes || []).includes(s));
  if (extra.length) refuse(`предполёт считал сцены ${(ok.scenes || []).join(', ')}, а снимать просят ещё ${extra.join(', ')}.`);
  if (ok.model && model && ok.model !== model) refuse(`предполёт считал модель ${ok.model}, а проект снимает ${model}.`);
  fs.writeFileSync(path.join(gates, 'preflight-used.json'),
    JSON.stringify({ cmd: process.argv.slice(1).join(' ').slice(0, 200), tool: 'gate-marker.js (хук не сработал)',
      at: Math.floor(Date.now() / 1000), started: Math.floor(Date.now() / 1000) }, null, 2));
  fs.unlinkSync(okFile);
}

/** Ближайший клип вверх от любой из папок: t2i и i2i запускают и из клипа, и с путём внутрь него. */
function clipOf(dirs) {
  for (const d of dirs) {
    for (let p = path.resolve(d); ; p = path.dirname(p)) {
      if (isClip(p)) return p;
      if (p === path.dirname(p)) break;
    }
  }
  return null;
}

/** Якоря: промпты проверены гейтом. Маркер не гасится, кандидатов якоря бывает несколько запусков. */
function requirePrompts(...dirs) {
  const dir = clipOf(dirs);
  if (!dir || stubApi()) return null;
  const ok = read(path.join(dir, '.gates', 'prompts-ok.json'));
  if (!ok || ageMin(ok) > 120) {
    refuse(`генерация картинок без проверки промптов. Свежего .gates/prompts-ok.json нет в ${dir}.\n` +
      '  python "<plugin>/scripts/gate_prompts.py" --project "<папка клипа>"');
  }
  return ok;
}

/** Кадры сцен: то же, и якоря уже залиты (R01), как в хуке. */
function requireFrames(dir) {
  const ok = requirePrompts(dir);
  const pending = (ok && ok.refs_pending) || [];
  if (pending.length) refuse(`кадры сцен без залитых якорей (R01): ${pending.join(', ')}. Сначала якоря, upload.js и снова gate_prompts.py.`);
}

module.exports = { requirePreflight, requirePrompts, requireFrames };
