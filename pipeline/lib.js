// lib.js — общая часть пайплайна: ключ, HTTP, баланс, сборка промпта, запись без BOM.
'use strict';
const fs = require('fs');
const path = require('path');
const https = require('https');
const settings = require('./settings');

// KIE_API_BASE / KIE_UPLOAD_BASE / KIE_API_KEY_OVERRIDE / KIE_POLL_FIRST_MS — только для офлайн-теста на заглушке
// сервера (test-video-parallel.js, 31.10.2026): без них всё идёт на настоящий Kie, как раньше.
const BASE = process.env.KIE_API_BASE || 'https://api.kie.ai';
const UPLOAD_BASE = process.env.KIE_UPLOAD_BASE || 'https://kieai.redpandaai.co';
const API = BASE + '/api/v1/jobs';
const CREDIT_URL = BASE + '/api/v1/chat/credit';

function loadKey() { return process.env.KIE_API_KEY_OVERRIDE || settings.kieKey(); }

// Предел тишины: сколько соединение может не передавать ни байта. До 30.12.2026 предела не было, и зависший запрос
// ждал вечно (заливка 11 МБ на этой машине встала намертво, тест стоял часами). Предел на тишину, а не на весь запрос:
// большой ролик качается долго, но байты идут. KIE_HTTP_IDLE_MS — только для теста (test-http.js).
const IDLE_MS = parseInt(process.env.KIE_HTTP_IDLE_MS || '120000', 10);

function request(url, options, body) {
  return new Promise((resolve, reject) => {
    const mod = String(url).startsWith('http:') ? require('http') : https;   // http — только заглушка в тесте
    // timeout — и до соединения: иначе действует предел агента Node 24 (5 с), и медленный поиск адреса обрывал запрос
    // через 5 с с надписью «нет ответа 120 с» (02.01.2027, test-http.js).
    const r = mod.request(url, { ...options, timeout: IDLE_MS }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        res.resume();
        return resolve(request(res.headers.location, { method: 'GET' }, null));
      }
      const c = []; res.on('data', d => c.push(d));
      res.on('error', reject);
      res.on('end', () => resolve({ status: res.statusCode, buf: Buffer.concat(c) }));
    });
    r.setTimeout(IDLE_MS, () => {
      reject(new Error(`нет ответа ${Math.round(IDLE_MS / 1000)} с: ${String(url).split('?')[0]}`));
      r.destroy();
    });
    r.on('error', reject);
    if (body) r.write(body);
    r.end();
  });
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function credit(key) {
  try {
    const r = await request(CREDIT_URL, { method: 'GET', headers: { Authorization: 'Bearer ' + key } }, null);
    return JSON.parse(r.buf.toString('utf8')).data;
  } catch (e) { return null; }
}

/** JSON без BOM — PowerShell любит его дописывать, и node потом падает. */
function readJson(file) {
  let t = fs.readFileSync(file, 'utf8');
  if (t.charCodeAt(0) === 0xFEFF) t = t.slice(1);
  return JSON.parse(t);
}
function writeJson(file, obj) {
  fs.writeFileSync(file, JSON.stringify(obj, null, 1), { encoding: 'utf8' });
}

/**
 * Промпт кадра. Порядок намеренный: сначала что в кадре, потом чем это ограничено.
 * must идёт ПОСЛЕ ref_rule — это то, что референс не удерживает сам.
 */
function framePrompt(cfg, sc) {
  const c = cfg.canon;
  const style = sc.style_override || c.style;
  const neg = sc.neg_add ? (c.neg + ' ' + sc.neg_add) : c.neg;
  return [sc.scene, c.ref_rule, c.must.join('\n'), style, neg].filter(Boolean).join('\n\n');
}

/**
 * Канон в режиме сцены (R27): та же подмена, что canonFor() в frames.js и canon_for() в gate_prompts.py.
 * До 28.11.2026 ролик брал только верхний canon.must: у сцены стоял canon_mode «только одна героиня»,
 * но в ролик ушло и описание платья второй, и Grok поставил в кадр лишнюю женщину в этом платье. Кадр того же плана режим учёл, а ролик нет.
 */
function canonFor(cfg, sc) {
  const modes = (cfg.canon && cfg.canon._canon_modes) || {};
  const m = sc && sc.canon_mode ? modes[sc.canon_mode] : null;
  if (!m || typeof m !== 'object') return cfg.canon;
  const merged = Object.assign({}, cfg.canon);
  for (const f of ['must', 'must_short', 'neg', 'neg_short']) if (f in m) merged[f] = m[f];
  return merged;
}

/** Промпт движения: тот же канон ограничений, иначе модель «раздевает» героиню в движении. */
function motionPrompt(cfg, sc) {
  const must = canonFor(cfg, sc).must;
  return [sc.motion, Array.isArray(must) ? must.join('\n') : must].filter(Boolean).join('\n\n');
}

function resolveRefs(cfg, sc) {
  const names = sc.refs && sc.refs.length ? sc.refs : ['character', 'location'];
  const urls = names.map(n => cfg.canon.refs[n]).filter(Boolean);
  if (!urls.length) throw new Error(sc.id + ': не найдено ни одного референса ' + JSON.stringify(names));
  return urls;
}

/** Поллинг задачи Kie до success/fail. */
async function pollTask(key, taskId, id, timeoutMs) {
  let delay = parseInt(process.env.KIE_POLL_FIRST_MS || '4000', 10);
  const deadline = Date.now() + (timeoutMs || 600000);
  let netErr = '';
  while (Date.now() < deadline) {
    await sleep(delay);
    delay = Math.min(20000, Math.round(delay * 1.4));
    // Сбой сети на опросе не повод бросать задачу: она на Kie идёт и оплачена. Спросить ещё раз, до срока модели.
    let got;
    try {
      got = await request(API + '/recordInfo?taskId=' + encodeURIComponent(taskId),
        { method: 'GET', headers: { Authorization: 'Bearer ' + key } }, null);
    } catch (e) { netErr = e.message; continue; }
    let rec; try { rec = JSON.parse(got.buf.toString('utf8')); } catch (e) { continue; }
    const d = rec.data || {};
    if (d.state === 'fail') throw new Error(id + ' fail: ' + (d.failCode || '') + ' ' + (d.failMsg || ''));
    if (d.state === 'success') {
      const urls = (JSON.parse(d.resultJson || '{}').resultUrls) || [];
      if (!urls.length) throw new Error(id + ': success без resultUrls');
      return urls[0];
    }
  }
  throw new Error(id + ': таймаут ожидания' + (netErr ? ' (последняя ошибка сети: ' + netErr + ')' : ''));
}

async function createTask(key, model, input, id) {
  const body = JSON.stringify({ model, input });
  const r = await request(API + '/createTask', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json',
               'Content-Length': Buffer.byteLength(body) },
  }, body);
  const p = JSON.parse(r.buf.toString('utf8'));
  if (p.code !== 200) throw new Error(id + ' createTask: ' + JSON.stringify(p).slice(0, 400));
  return p.data.taskId;
}

async function download(url, dest) {
  const r = await request(url, { method: 'GET' }, null);
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, r.buf);
  return r.buf.length;
}

const MIME = { '.png': 'image/png', '.mp4': 'video/mp4', '.mov': 'video/quicktime', '.webp': 'image/webp' };
const BASE64_MAX = 10 * 1024 * 1024;      // предел Kie для заливки строкой, больше — только потоком

/** Файл → публичная ссылка на CDN Kie. Больше 10 МБ или строкой не прошло — потоком (multipart). */
async function uploadFile(key, file, name, uploadPath = 'images/user-uploads') {
  const raw = fs.readFileSync(file);
  const mime = MIME[path.extname(name).toLowerCase()] || 'image/jpeg';
  const send = async (route, type, body) => {
    const r = await request(UPLOAD_BASE + route, { method: 'POST',
      headers: { Authorization: 'Bearer ' + key, 'Content-Type': type, 'Content-Length': Buffer.byteLength(body) } }, body);
    const text = r.buf.toString('utf8');
    let p; try { p = JSON.parse(text); } catch (e) { p = {}; }
    const url = p.data && (p.data.fileUrl || p.data.downloadUrl);
    if (!url) throw new Error('в ответе нет URL: ' + text.slice(0, 160));
    return url;
  };
  if (raw.length <= BASE64_MAX) {
    try {
      return await send('/api/file-base64-upload', 'application/json', JSON.stringify({
        base64Data: `data:${mime};base64,` + raw.toString('base64'), uploadPath, fileName: name }));
    } catch (e) { console.error(`  заливка ${name}: ${e.message.slice(0, 160)} — пробую потоком`); }
  }
  const mark = '----clipmaker' + Date.now().toString(16) + Math.random().toString(16).slice(2);
  const field = (k, v) => `--${mark}\r\nContent-Disposition: form-data; name="${k}"\r\n\r\n${v}\r\n`;
  return send('/api/file-stream-upload', 'multipart/form-data; boundary=' + mark, Buffer.concat([
    Buffer.from(field('uploadPath', uploadPath) + field('fileName', name)
      + `--${mark}\r\nContent-Disposition: form-data; name="file"; filename="${name}"\r\nContent-Type: ${mime}\r\n\r\n`),
    raw, Buffer.from(`\r\n--${mark}--\r\n`)]));
}

/** Сцены блока. block=0 или undefined → все включённые. */
function pickScenes(cfg, block) {
  return cfg.scenes.filter(s => s.enabled !== false && (!block || s.block === block));
}

module.exports = { loadKey, request, sleep, credit, readJson, writeJson,
                   framePrompt, motionPrompt, resolveRefs, pollTask, createTask,
                   download, pickScenes, uploadFile };
