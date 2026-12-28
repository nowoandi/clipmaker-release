// frames.js — кадры сцен клипа через Kie. Общий скрипт на все проекты (R32).
//
//   node frames.js <project.json>            [--block N] [--only S03,S07] [--force] [--dry]
//   node frames.js --project "<папка клипа>" [--block N] [--only ...]    [--force] [--dry]
//   $env:CLIP_PROJECT="<папка клипа>"; node frames.js [--dry]
//
// Готовые кадры пропускаются (resume). Правка одной сцены = --only S07 --force.
// Промпты берутся из project.json ДОСЛОВНО. Править их здесь запрещено (R12):
// каждая правка промпта — новый файл рецепта в <проект>/prompts.
//
// ── Правка 12.08.2026 (инфраструктура; ни один текст промпта не изменён) ──────
// 1) R05 · КОРОТКИЙ КАНОН. Промпт собирался через lib.framePrompt, то есть полным
//    каноном. Замер gate_prompts.py на готовом клипе: полным каноном
//    1692–1716 симв. при пределе 900. Такая задача не падает — она виснет молча:
//    createTask отдаёт нормальный taskId, success не приходит никогда, 600 с
//    таймаута и кредиты в никуда. Собираем: scene + ref_rule_short
//    (только если у сцены есть refs) + must_short + style_short + neg_short.
//    Те же три сцены коротким каноном: 719 / 723 / 743 симв.
// 2) МОДЕЛЬ ПО НАЛИЧИЮ ЯКОРЯ. Поля cfg.image.model в новых проектах нет: есть
//    model_i2i (сцена с refs — image-to-image от якорей) и model_t2i (без refs).
//    Старое одиночное cfg.image.model осталось запасным для прежних проектов.
// 3) R32 · КУДА КЛАДЁМ. Было out/<project>/frames относительно cwd моста — кадр
//    ложился мимо проекта. Стало <папка проекта>/frames/<id>.png: оттуда и только
//    оттуда читает съёмочный скрипт (FRAMES = <проект> + '/frames').
// 4) R32 · ПАПКА ПРИХОДИТ СНАРУЖИ. Вшитых путей проекта в скрипте нет:
//    --project / позиционный аргумент / $CLIP_PROJECT.
'use strict';
const fs = require('fs');
const path = require('path');
const L = require('./lib');
const models = require('./models');

// paths.json: kie_prompt_max. Замерено 06.08.2026: 880 симв. проходит, 1076 виснет.
const LIMIT = 900;

function args() {
  const a = { pos: null, proj: null, block: 0, only: null, force: false, dry: false };
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i++) {
    const v = argv[i];
    if (v === '--project') a.proj = argv[++i];
    else if (v === '--block') a.block = parseInt(argv[++i], 10);
    else if (v === '--only') a.only = argv[++i].split(',').map(s => s.trim()).filter(Boolean);
    else if (v === '--force') a.force = true;
    else if (v === '--dry') a.dry = true;
    else if (!v.startsWith('--') && !a.pos) a.pos = v;
  }
  a.target = a.proj || a.pos || process.env.CLIP_PROJECT || null;
  if (!a.target) {
    console.error('Usage: node frames.js <project.json | папка проекта> [--project P] ' +
                  '[--block N] [--only IDs] [--force] [--dry]');
    console.error('Папка проекта приходит снаружи (R32): аргумент, --project или $CLIP_PROJECT.');
    process.exit(2);
  }
  return a;
}

/** Путь к проекту: файл project*.json или папка клипа. Возвращает {file, dir}. */
function resolveProject(target) {
  const p = path.resolve(target);
  let st;
  try { st = fs.statSync(p); } catch (e) { throw new Error('путь проекта не найден: ' + p); }
  if (st.isFile()) return { file: p, dir: path.dirname(p) };
  const hits = fs.readdirSync(p).filter(n => /^project.*\.json$/i.test(n));
  if (!hits.length) throw new Error('в папке нет project*.json: ' + p);
  if (hits.length > 1) throw new Error('в папке несколько файлов проекта (' + hits.join(', ') +
                                       ') — укажи файл явно: ' + p);
  return { file: path.join(p, hits[0]), dir: p };
}

/**
 * Канон в режиме сцены (R27) — та же подмена, что canon_for() в gate_prompts.py.
 * Правка 18.09.2026: гейт мерил промпт в режиме сцены (canon_mode: free / shoes / detail),
 * а генератор режимов не знал — роль кадров переписывала канон в project.json перед
 * каждой партией руками. Разъезд гейта и генератора — ровно та дыра, из-за которой
 * «зелёный гейт не означал готовности» (прогон 15.08). Текст промптов не менялся.
 */
function canonFor(cfg, sc) {
  const modes = (cfg.canon && cfg.canon._canon_modes) || {};
  const m = sc && sc.canon_mode ? modes[sc.canon_mode] : null;
  if (!m || typeof m !== 'object') return cfg.canon;
  const merged = Object.assign({}, cfg.canon);
  for (const f of ['must', 'must_short', 'neg', 'neg_short']) if (f in m) merged[f] = m[f];
  return merged;
}

/** Короткая версия строки канона; длинная — только если короткой нет (R05). */
function short(cfg, k, sc) {
  const c = canonFor(cfg, sc);
  const v = c[k + '_short'] || c[k];
  return Array.isArray(v) ? v.join('\n') : v;
}

/**
 * Промпт кадра коротким каноном. Порядок намеренный: сначала что в кадре,
 * потом чем это ограничено. ref_rule идёт только у сцен с якорем — сцене без
 * якоря нечего «держать как на референсе».
 */
function buildPrompt(cfg, sc) {
  const withRef = !!(sc.refs && sc.refs.length);
  const style = sc.style_override || short(cfg, 'style', sc);
  const negBase = short(cfg, 'neg', sc);
  const neg = sc.neg_add ? (negBase + ' ' + sc.neg_add) : negBase;
  return [
    sc.scene,
    withRef ? short(cfg, 'ref_rule', sc) : null,
    short(cfg, 'must', sc),
    style,
    neg,
  ].filter(Boolean).join('\n\n');
}

/**
 * URL якорей сцены. Объявлен якорь, которого нет в canon.refs — это СТОП, а не
 * тихий откат на t2i: молчаливый откат стоит кредита и даёт кадр мимо канона (R01).
 */
function resolveRefs(cfg, sc) {
  const names = sc.refs || [];
  const refs = (cfg.canon && cfg.canon.refs) || {};
  const missing = names.filter(n => !String(refs[n] || '').trim());
  if (missing.length) throw new Error(sc.id + ': якорь не залит в canon.refs — ' + missing.join(', ') + ' (R01)');
  return names.map(n => refs[n]);
}

function pickModel(img, hasRefs) {
  const m = hasRefs ? (img.model_i2i || img.model) : (img.model_t2i || img.model);
  if (!m) throw new Error('в cfg.image нет модели: нужен ' + (hasRefs ? 'model_i2i' : 'model_t2i'));
  return m;
}

(async () => {
  const a = args();
  const { file: pfile, dir: pdir } = resolveProject(a.target);
  const cfg = L.readJson(pfile);
  const img = cfg.image || {};
  const OUT = path.join(pdir, 'frames');
  fs.mkdirSync(OUT, { recursive: true });

  let scenes = L.pickScenes(cfg, a.block);
  if (a.only) scenes = scenes.filter(s => a.only.includes(s.id));
  if (!scenes.length) { console.log('Нечего генерировать'); return; }

  console.log('Проект: ' + pfile);
  console.log('Кадры:  ' + OUT);

  if (a.dry) {
    let over = 0, t2i = 0, i2i = 0;
    for (const s of scenes) {
      const p = buildPrompt(cfg, s);
      const urls = resolveRefs(cfg, s);
      urls.length ? i2i++ : t2i++;
      models.imageInput(pickModel(img, urls.length > 0), img, p, urls);   // ошибка заказа видна уже в --dry
      const kind = urls.length ? 'i2i(' + s.refs.join('+') + ')' : 't2i';
      const flag = p.length > LIMIT ? '  ← ДЛИННО, задача зависнет' : '';
      if (p.length > LIMIT) over++;
      console.log('='.repeat(70));
      console.log(`${s.id} | блок ${s.block} | ${s.t ? s.t[0] + '–' + s.t[1] + ' с' : '?'} | ` +
                  `${kind} | ${pickModel(img, urls.length > 0)} | ${p.length} симв.${flag}`);
      console.log(`--- файл: ${path.join(OUT, s.id + '.png')}`);
      for (const u of urls) console.log('--- вход: ' + u);
      console.log(p);
      console.log('--- motion ---');
      console.log(s.motion || '(нет)');
    }
    console.log('='.repeat(70));
    console.log(`Сцен: ${scenes.length} · t2i ${t2i} · i2i ${i2i} · слишком длинных: ${over}`);
    console.log(`Ориентировочно ${scenes.length * (img.cost_hint || 6)} кредитов`);
    if (over) console.log('СТОП: длинные промпты резать в project.json (R05/R12), не в скрипте.');
    return;
  }

  // Второй замок, как у video.js и anchor.js: до 28.12.2026 кадры его не имели.
  require('./gate-marker').requireFrames(pdir);
  const key = L.loadKey();
  const before = await L.credit(key);
  console.log(`БАЛАНС ДО: ${before} · сцен к генерации: ${scenes.length}`);

  let done = 0, skipped = 0;
  const failed = [];
  for (const s of scenes) {
    const dest = path.join(OUT, s.id + '.png');
    if (!a.force && fs.existsSync(dest) && fs.statSync(dest).size > 0) {
      console.log(`${s.id} уже есть, пропуск`); skipped++; continue;
    }
    try {
      const prompt = buildPrompt(cfg, s);
      if (prompt.length > LIMIT) {
        throw new Error(`промпт ${prompt.length} симв. > ${LIMIT} — задача зависнет, кредит в никуда (R05)`);
      }
      const urls = resolveRefs(cfg, s);
      const model = pickModel(img, urls.length > 0);
      // Поля заказа каждой модели, в том числе как зовутся ссылки на якоря, — models.json (27.12.2026).
      // Кадры через Grok — решение Админа 05.12.2026: «Надо делать всё через гроко. Эти референсы тоже.»
      const input = models.imageInput(model, img, prompt, urls);

      const taskId = await L.createTask(key, model, input, s.id);
      console.log(`${s.id} ${urls.length ? 'i2i' : 't2i'} ${model} task ${taskId}`);
      const url = await L.pollTask(key, taskId, s.id, 600000);
      const bytes = await L.download(url, dest);
      console.log(`${s.id} сохранён ${bytes} байт → ${dest}`);
      done++;
    } catch (e) {
      console.error(`${s.id} ОШИБКА ` + e.message);
      failed.push(s.id);
    }
  }

  const after = await L.credit(key);
  console.log(`БАЛАНС ПОСЛЕ: ${after}`);
  console.log(`Сгенерировано ${done}, пропущено ${skipped}, ошибок ${failed.length}` +
              (failed.length ? ' → ' + failed.join(',') : ''));
  if (before != null && after != null) console.log(`Потрачено: ${(before - after).toFixed(1)} кр.`);
  if (failed.length) {
    console.log('Повторить: node frames.js --project "' + pdir + '" --only ' + failed.join(','));
  }
})().catch(e => { console.error('FATAL: ' + e.message); process.exit(1); });
