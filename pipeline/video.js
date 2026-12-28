// video.js — движение из готовых кадров.
// node video.js <project.json> [--block N] [--only S03] [--force] [--provider api|bridge] [--parallel N]
//
// api    — Kie, модель из project.json → video.model. Партия идёт ПАРАЛЛЕЛЬНО: --parallel N (по умолчанию 5, это же
//          потолок партии R11), --parallel 1 — по одной, как было до 31.10.2026. Цену и потолок держит предполёт
//          (gate_preflight.py), не этот файл.
// bridge — Grok Desktop через CDP-мост, бесплатно, но упирается в квоту аккаунта.
//          Признак исчерпанной квоты: клип не приходит 600 с при живом композере.
//
// Что изменилось 31.10.2026 (Админ: «работа слишком долго происходит»; замер: сцена 70–110 с, цикл ждал каждую по очереди):
//  1) сцены партии снимаются одновременно, заливки кадров не блокируют процесс (раньше — синхронный python на каждый кадр);
//  2) taskId пишется в <клипы>/tasks.jsonl СРАЗУ после ответа Kie: 29.07.2026 потеряли оплаченный ролик за 60 кр.,
//     потому что taskId нигде не остался;
//  3) кадры берутся из <папка проекта>/frames, ролики кладутся в <папка проекта>/clips (папка проекта = та, где лежит
//     project.json), как у frames.js. С переносом в плагин (28.12.2026) out/<project>/ относительно cwd больше нет:
//     cwd здесь — папка установленной версии, и ролики пропали бы с её обновлением;
//  4) после скачивания размер ролика сверяется с заказом: 30.10.2026 пришёл 1280x720 вместо 9:16, увидели вручную;
//  5) createTask, на который Kie ответил «подождите» (429), повторяется: задача не создана, деньги не списаны.
// 27.12.2026: поля заказа каждой модели лежат в models.json (общий список), здесь веток по моделям больше нет.
// Выход: 0 — всё снято; 4 — были ошибки по сценам; 5 — ролик не того формата (платный, но не годится).
'use strict';
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');
const L = require('./lib');
const models = require('./models');
const settings = require('./settings');

const DEFAULT_PARALLEL = 5;
const SUBMIT_GAP_MS = parseInt(process.env.KIE_SUBMIT_GAP_MS || '600', 10);   // Kie: ~20 запросов за 10 с
const RETRY_BASE_MS = parseInt(process.env.KIE_RETRY_BASE_MS || '5000', 10);  // пауза перед повтором после 429

function args() {
  const a = { file: process.argv[2], block: 0, only: null, force: false, provider: null, parallel: DEFAULT_PARALLEL };
  for (let i = 3; i < process.argv.length; i++) {
    const v = process.argv[i];
    if (v === '--block') a.block = parseInt(process.argv[++i], 10);
    else if (v === '--only') a.only = process.argv[++i].split(',').map(s => s.trim());
    else if (v === '--force') a.force = true;
    else if (v === '--provider') a.provider = process.argv[++i];
    else if (v === '--parallel') a.parallel = parseInt(process.argv[++i], 10);
  }
  if (!a.file) { console.error('Usage: node video.js <project.json> [--block N] [--only IDs] [--force] [--provider api|bridge] [--parallel N]'); process.exit(2); }
  if (!(a.parallel >= 1)) { console.error('--parallel: целое число от 1'); process.exit(2); }
  return a;
}

let lastSubmit = 0;
async function throttle() {
  const wait = lastSubmit + SUBMIT_GAP_MS - Date.now();
  lastSubmit = Math.max(Date.now(), lastSubmit + SUBMIT_GAP_MS);
  if (wait > 0) await L.sleep(wait);
}

/** createTask с повтором только на «подождите» (429): задача не создана, кредиты не списаны. Любая другая ошибка — наверх. */
async function createTaskSafe(key, model, input, id) {
  for (let i = 0; ; i++) {
    await throttle();
    try { return await L.createTask(key, model, input, id); }
    catch (e) {
      if (!/429|rate.?limit|too many/i.test(e.message) || i >= 3) throw e;
      const wait = RETRY_BASE_MS * (i + 1);
      console.log(`${id}: Kie просит подождать (${e.message.slice(0, 100)}), задача НЕ создана, повтор через ${wait / 1000} с`);
      await L.sleep(wait);
    }
  }
}

/** Размер и длина ролика или картинки по ffmpeg. null — ffmpeg не найден. */
function probe(file) {
  const ff = settings.ffmpeg();
  if (!ff) return null;
  const err = spawnSync(ff, ['-hide_banner', '-i', file], { encoding: 'utf8' }).stderr || '';
  const m = /Video:.*?,\s*(\d{2,5})x(\d{2,5})(?=[\s,\[])/.exec(err);
  const d = /Duration: (\d+):(\d+):([\d.]+)/.exec(err);
  return { w: m ? +m[1] : 0, h: m ? +m[2] : 0, secs: d ? +d[1] * 3600 + +d[2] * 60 + +d[3] : 0 };
}

function wrongRatio(w, h, aspect) {
  const [pa, pb] = String(aspect || '9:16').split(':').map(Number);
  const want = pa / pb;
  return !!want && Math.abs(w / h - want) / want > 0.03;
}

/** Размер ролика против заказа. Авторитетная проверка — clip_order.py check; здесь, чтобы увидеть брак сразу после скачивания. */
function checkFormat(file, video) {
  const p = probe(file);
  if (!p) return { skipped: true };
  if (!p.w) return { problem: 'формат не прочитан: файл битый или не видео' };
  if (wrongRatio(p.w, p.h, video.aspect_ratio)) {
    return { w: p.w, h: p.h, problem: `пришло ${p.w}x${p.h}, заказано ${video.aspect_ratio || '9:16'}` };
  }
  return { w: p.w, h: p.h };
}

async function runPool(items, limit, worker) {
  const results = new Array(items.length);
  let next = 0;
  async function lane() {
    for (;;) {
      const i = next++;
      if (i >= items.length) return;
      results[i] = await worker(items[i]);
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane));
  return results;
}

(async () => {
  const a = args();
  const cfg = L.readJson(a.file);
  const provider = a.provider || cfg.video.provider || 'api';
  const projDir = path.dirname(path.resolve(a.file));
  const clipsDir = path.join(projDir, 'clips');
  fs.mkdirSync(clipsDir, { recursive: true });
  const frameFor = (id) => {
    const p = path.join(projDir, 'frames', `${id}.png`);
    return fs.existsSync(p) ? p : null;
  };

  let scenes = L.pickScenes(cfg, a.block);
  if (a.only) scenes = scenes.filter(s => a.only.includes(s.id));

  // Модель и режим съёмки — из models.json: frame (кадр сцены), refs (картинки scene.video_refs без кадра, HappyWan
  // с 11.12.2026), dance (кадр + видео движения scene.drive). Мост умеет только Grok и только от кадра.
  const model = cfg.video.model;
  let spec = null, start = 'frame';
  if (provider === 'bridge') {
    spec = models.MODELS.video[model];
    if (spec && !spec.bridge) {
      console.error(`${spec.title} снимается только через Kie (--provider api): у моста Grok этой модели нет`);
      process.exit(2);
    }
  } else {
    try { spec = models.find('video', model); start = models.startOf(spec, cfg.video); }
    catch (e) { console.error('СТОП: ' + e.message); process.exit(2); }
  }
  const missing = scenes.filter(s => (start === 'refs' ? !(s.video_refs || []).length : !frameFor(s.id)));
  if (missing.length) {
    console.error(start === 'refs'
      ? `Нет scene.video_refs (картинок-референсов ${spec.title}): ` + missing.map(s => s.id).join(',') + ' — сначала якоря'
      : 'Нет кадров: ' + missing.map(s => s.id).join(',') + ' — сначала frames.js');
    process.exit(3);
  }

  if (provider === 'bridge') {
    const jobs = scenes.map(s => ({
      id: s.id,
      frame: frameFor(s.id).replace(/\//g, '\\'),
      motion: L.motionPrompt(cfg, s) + '\nSound: ambient.',
    }));
    const out = path.join(clipsDir, 'bridge-jobs.json');
    L.writeJson(out, jobs);
    console.log(`Записано ${jobs.length} заданий → ${out}`);
    console.log('Отдай этот файл мосту Grok (config/paths.json → grok_bridge)');
    console.log('Мост бесплатен, но при исчерпанной квоте зависает на 600 с — тогда --provider api');
    return;
  }

  // 01.11.2026: у сцены может быть своя длительность (scene.duration, цепочка планов 7, 10 и 6 с);
  // нет поля — общая video.duration. Смета и предполёт clipmaker читают её тем же порядком.
  const secondsOf = (s) => s.duration || cfg.video.duration || 6;
  const inputFor = (s, urls) => models.videoInput(model, cfg.video, { prompt: L.motionPrompt(cfg, s), seconds: secondsOf(s), urls });
  const isShot = (s) => {
    const dest = path.join(clipsDir, `${s.id}.mp4`);
    return !a.force && fs.existsSync(dest) && fs.statSync(dest).size > 0;
  };

  // Заказ проверяется целиком до предполётного маркера, заливки и оплаты: ошибка здесь ничего не стоит.
  const bad = [];
  for (const s of scenes.filter(x => !isShot(x))) {
    try {
      const refs = (s.video_refs || []).map(rel => path.resolve(projDir, rel));
      const drive = start === 'dance' && s.drive ? path.resolve(projDir, s.drive) : undefined;
      for (const f of [...refs, drive].filter(Boolean)) if (!fs.existsSync(f)) throw new Error('нет файла ' + f);
      if (start === 'dance' && !drive) throw new Error(`${spec.title}: нет scene.drive (видео движения)`);
      inputFor(s, { frame: frameFor(s.id) || undefined, refs, drive });
      if (drive) {
        // Танец оплачивается по длине видео движения, а смета считает scene.duration.
        const p = probe(drive);
        if (!p || !p.secs) throw new Error(`${spec.title}: длина видео движения не прочитана (ffmpeg), цену не проверить`);
        if (p.secs > Number(secondsOf(s)) + 0.1) throw new Error(`${spec.title}: видео движения ${p.secs} с, а смета считала ${secondsOf(s)} с`);
      }
      if (start === 'frame' && spec.ratio_from_frame) {
        const p = probe(frameFor(s.id));
        if (p && p.w && wrongRatio(p.w, p.h, cfg.video.aspect_ratio)) {
          throw new Error(`${spec.title}: формат ролика берётся с кадра, а кадр ${p.w}x${p.h}, заказано ${cfg.video.aspect_ratio || '9:16'}`);
        }
      }
    } catch (e) { bad.push(s.id); console.error(`ОШИБКА ${s.id}: ${e.message}`); }
  }
  if (bad.length) {
    console.error(`Заказ не отправлен, денег не потрачено: ${bad.join(',')}`);
    process.exit(4);
  }

  // Второй замок (gate-marker.js, 20.12.2026): без предполёта ClipMaker в папке клипа платная партия не идёт, даже
  // если хук плагина не сработал.
  require('./gate-marker').requirePreflight(projDir, { scenes: scenes.map(s => s.id), model });
  const key = L.loadKey();
  const before = await L.credit(key);
  console.log(`БАЛАНС ДО: ${before} · клипов: ${scenes.length} · ролики → ${clipsDir}`);

  const tasksLog = path.join(clipsDir, 'tasks.jsonl');
  const todo = [];
  let skipped = 0;
  for (const s of scenes) {
    if (isShot(s)) {
      console.log(`${s.id} уже есть, пропуск`); skipped++; continue;
    }
    todo.push(s);
  }
  const lanes = Math.min(a.parallel, todo.length);
  if (todo.length) console.log(`Съёмка: ${todo.length} сцен, одновременно ${lanes}` + (lanes === 1 ? ' (по одной)' : ''));

  const wall0 = Date.now();
  async function shoot(s) {
    const t0 = Date.now();
    const dest = path.join(clipsDir, `${s.id}.mp4`);
    try {
      const url = start === 'refs' ? undefined : await L.uploadFile(key, frameFor(s.id), `${cfg.project}-${s.id}.png`);
      // 30.10.2026 (референсы со всех сторон): у сцены может быть video_refs — пути картинок
      // от папки проекта. Тогда в Kie уходит список [кадр, ...refs]; в промпте они зовутся @image1, @image2…
      // по порядку списка. Нет поля — поведение прежнее, одна картинка.
      const refUrls = [];
      for (const [i, rel] of (s.video_refs || []).entries()) {
        refUrls.push(await L.uploadFile(key, path.resolve(projDir, rel),
          `${cfg.project}-${s.id}-ref${i + 1}${path.extname(rel)}`));
      }
      const driveUrl = start === 'dance'
        ? await L.uploadFile(key, path.resolve(projDir, s.drive), `${cfg.project}-${s.id}-drive${path.extname(s.drive)}`) : undefined;
      const input = inputFor(s, { frame: url, refs: refUrls, drive: driveUrl });
      const taskId = await createTaskSafe(key, model, input, s.id);
      fs.appendFileSync(tasksLog, JSON.stringify({ at: new Date().toISOString(), scene: s.id, taskId,
        model, duration: secondsOf(s), resolution: input.resolution || cfg.video.resolution }) + '\n');
      console.log(`${s.id} task ${taskId}`);
      // Сколько ждать, у каждой модели своё (wait_min). HappyWan, замер 11.12.2026: 37 с на 480P пришли через 37 мин.
      // После таймаута задача на Kie всё равно доходит и оплачивается, а повторный запуск заказал бы её второй раз.
      // taskId уже на диске (tasks.jsonl).
      const res = await L.pollTask(key, taskId, s.id, spec.wait_min * 60000);
      const bytes = await L.download(res, dest);
      const secs = Math.round((Date.now() - t0) / 1000);
      const fmt = checkFormat(dest, cfg.video);
      console.log(`${s.id} сохранён ${bytes} байт за ${secs} с` + (fmt.w ? ` · ${fmt.w}x${fmt.h}` : '')
        + (fmt.skipped ? ' · формат не проверен (нет ffmpeg), проверит clip_order.py check' : ''));
      if (fmt.problem) console.error(`!!! ФОРМАТ ${s.id}: ${fmt.problem}. Ролик оплачен, но не годится.`);
      return { id: s.id, ok: true, secs, formatProblem: fmt.problem || null };
    } catch (e) {
      console.error(`ОШИБКА ${s.id}: ${e.message}`);
      return { id: s.id, ok: false, secs: Math.round((Date.now() - t0) / 1000) };
    }
  }
  const results = todo.length ? await runPool(todo, a.parallel, shoot) : [];

  const failed = results.filter(r => !r.ok).map(r => r.id);
  const badFormat = results.filter(r => r.ok && r.formatProblem).map(r => r.id);
  const done = results.filter(r => r.ok).length;
  const after = await L.credit(key);
  console.log(`БАЛАНС ПОСЛЕ: ${after}`);
  console.log(`Готово ${done}, пропущено ${skipped}, ошибок ${failed.length}` +
              (failed.length ? ' → ' + failed.join(',') : '') +
              (badFormat.length ? `, не того формата ${badFormat.length} → ${badFormat.join(',')}` : ''));
  if (before != null && after != null) console.log(`Потрачено: ${(before - after).toFixed(1)} кр.`);
  if (todo.length) {
    const wall = Math.round((Date.now() - wall0) / 1000);
    const seq = results.reduce((x, r) => x + r.secs, 0);
    console.log(`Время партии: ${wall} с (сумма времён сцен ${seq} с: по одной вышло бы около этого)`);
  }
  process.exitCode = failed.length ? 4 : (badFormat.length ? 5 : 0);
})().catch(e => { console.error('FATAL: ' + e.message); process.exit(1); });
