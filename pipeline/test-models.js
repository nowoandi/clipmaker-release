// test-models.js — офлайн-проверка общего списка моделей (models.json) на заглушке сервера Kie (27.12.2026).
// Деньги не тратятся, сеть не нужна.   node test-models.js
// Каждая модель и каждый её режим проходят через настоящий video.js (кадры — через frames.js): в Kie уходят ровно те
// поля, которые названы в её документации, а неверный заказ останавливается до оплаты.
'use strict';
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync, spawn } = require('child_process');
const { MODELS } = require('./models');

const FF = require('./settings').ffmpeg() || 'ffmpeg';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'mdtest-'));
function mk(name, args) {
  const f = path.join(tmp, name);
  if (spawnSync(FF, ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', ...args, f]).status !== 0) { console.error('нет ffmpeg для фикстур: ' + FF); process.exit(2); }
  return f;
}
const TALL = mk('tall.png', ['-i', 'color=c=red:s=360x640', '-frames:v', '1']);
const WIDE = mk('wide.png', ['-i', 'color=c=red:s=640x360', '-frames:v', '1']);
const MP4 = mk('v.mp4', ['-i', 'testsrc2=s=360x640:d=5', '-c:v', 'libx264', '-pix_fmt', 'yuv420p']);
const RESULT = fs.readFileSync(MP4), IMAGE = fs.readFileSync(TALL);

const sent = {};       // имя проекта → [тела createTask]
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const [, proj, ...rest] = u.pathname.split('/');
  const p = '/' + rest.join('/');
  const base = `http://127.0.0.1:${server.address().port}/${proj}`;
  const send = (obj, raw) => { res.writeHead(200); res.end(raw || JSON.stringify(obj)); };
  let body = '';
  req.on('data', c => body += c);
  req.on('end', () => {
    if (p === '/api/v1/chat/credit') return send({ code: 200, data: 1000 });
    if (p === '/api/file-base64-upload') {
      const b = JSON.parse(body);
      return send({ code: 200, data: { fileUrl: `up:${b.fileName}:${b.base64Data.slice(5, 14)}` } });
    }
    if (p === '/api/v1/jobs/createTask') { (sent[proj] = sent[proj] || []).push(JSON.parse(body)); return send({ code: 200, data: { taskId: 't' } }); }
    if (p === '/api/v1/jobs/recordInfo') return send({ code: 200, data: { state: 'success', resultJson: JSON.stringify({ resultUrls: [base + '/file'] }) } });
    if (p === '/file') return send(null, sent[proj][0].model in MODELS.image ? IMAGE : RESULT);
    res.writeHead(404); res.end('{}');
  });
});

function run(name, script, { video, image, scene, frame = TALL, extra = [] }) {
  const dir = path.join(tmp, name);
  for (const d of ['clip-memory', 'frames', 'anchors']) fs.mkdirSync(path.join(dir, d), { recursive: true });
  for (const a of ['a.png', 'b.png']) fs.copyFileSync(TALL, path.join(dir, 'anchors', a));
  fs.copyFileSync(MP4, path.join(dir, 'anchors', 'dance.mp4'));
  if (frame && script === 'video.js') fs.copyFileSync(frame, path.join(dir, 'frames', 'S01.png'));
  const pj = path.join(dir, 'project.json');
  fs.writeFileSync(pj, JSON.stringify({
    project: name,
    canon: { must: ['Two people.'], style: 'film', neg: 'no text', ref_rule: 'same face', refs: { hero: 'https://x/hero.png' } },
    video: { provider: 'api', duration: 5, resolution: '720p', aspect_ratio: '9:16', ...video },
    image: { aspect_ratio: '9:16', ...image },
    scenes: [{ id: 'S01', block: 1, scene: 'a street', motion: 'he walks', ...scene }],
  }));
  const base = `http://127.0.0.1:${server.address().port}/${name}`;
  const env = { ...process.env, KIE_API_BASE: base, KIE_UPLOAD_BASE: base, KIE_API_KEY_OVERRIDE: 'k',
    KIE_POLL_FIRST_MS: '50', KIE_SUBMIT_GAP_MS: '5', FFMPEG: FF };
  return new Promise(ok => {
    const c = spawn('node', [path.join(__dirname, script), pj, ...extra], { cwd: tmp, env });
    let out = '';
    c.stdout.on('data', d => out += d); c.stderr.on('data', d => out += d);
    c.on('close', code => ok({ code, out, sent: sent[name] || [] }));
  });
}

const P = 'he walks\n\nTwo people.';
const F = (n) => `up:${n}-S01.png:image/png`;
const D = (n) => `up:${n}-S01-drive.mp4:video/mp4`;
const rr = (n) => [1, 2].map(i => `up:${n}-S01-ref${i}.png:image/png`);
const refs = { video_refs: ['anchors/a.png', 'anchors/b.png'] };
const happy = (n) => ({ prompt: P, reference_task_type: 'reference', reference_image_urls: rr(n), duration: 5, resolution: '720P', aspect_ratio: '9:16', audio: false });
const kref = (n, res = '720p') => ({ prompt: P, image_urls: rr(n), duration: 5, resolution: res, aspect_ratio: '9:16' });
const kframe = (n, res = '720p') => ({ prompt: P, first_frame_url: F(n), duration: 5, resolution: res });
const dance = (n) => ({ prompt: P, input_urls: [F(n)], video_urls: [D(n)], mode: '720p', character_orientation: 'video' });
const drive = { drive: 'anchors/dance.mp4' };
// [модель, режим, ожидаемое тело, поля video, поля scene]
const ORDERS = [
  ['grok-imagine/image-to-video', 'frame', n => ({ image_urls: [F(n), ...rr(n)], prompt: P, mode: 'normal', duration: '5', resolution: '720p', aspect_ratio: '9:16' }), {}, refs],
  ['grok-imagine-video-1-5-preview', 'frame', n => ({ image_urls: [F(n)], first_frame_url: F(n), prompt: P, duration: 5, resolution: '720p', aspect_ratio: '9:16', enable_audio: false })],
  ['happywan/video', 'refs', happy, {}, refs],
  ['happywan/video-prime', 'refs', happy, {}, refs],
  ['google/gemini-omni-flash-1-2', 'frame', n => ({ prompt: P, first_frame_url: F(n), duration: 5, resolution: '720p', aspect_ratio: '9:16' })],
  ['google/gemini-omni-flash-1-2', 'refs', n => kref(n), { start: 'refs' }, refs],
  ['kling-4.0/flash-keyframe-to-video', 'frame', n => kframe(n)],
  ['kling-4.0/flash-reference-to-video', 'refs', n => kref(n), {}, refs],
  ['kling-4.0/keyframe-to-video', 'frame', n => kframe(n, '1080p'), { resolution: '1080p' }],
  ['kling-4.0/reference-to-video', 'refs', n => kref(n), {}, refs],
  ['kling-4.5-preview/image-to-video', 'frame', n => kframe(n, '1080p'), { resolution: '1080p' }],
  ['kling-4.5-preview/reference-to-video', 'refs', n => kref(n, '480p'), { resolution: '480p' }, refs],
  ['kling-2.6/motion-control', 'dance', dance, {}, drive],
  ['kling-3.0/motion-control', 'dance', dance, {}, drive],
];
const OMNI = 'google/gemini-omni-flash-1-2', FLASH = 'kling-4.0/flash-keyframe-to-video';
// [что не так, код выхода, слова в ответе, параметры]
const STOPS = [
  ['незнакомая модель', 2, /нет в models\.json/, { video: { model: 'x/y' } }],
  ['режим, которого у модели нет', 2, /режима video\.start/, { video: { model: FLASH, start: 'dance' } }],
  ['Omni 16 с', 4, /от 3 до 15/, { video: { model: OMNI, duration: 16 } }],
  ['Omni 5,5 с', 4, /целое число/, { video: { model: OMNI, duration: 5.5 } }],
  ['Omni без разрешения', 4, /video\.resolution/, { video: { model: OMNI, resolution: '' } }],
  ['Kling 4.5 в 720p', 4, /480p, 1080p/, { video: { model: 'kling-4.5-preview/image-to-video' } }],
  ['Omni: кадр вместе с референсами', 4, /video\.start = refs/, { video: { model: OMNI }, scene: refs }],
  ['Kling 4.5: 10 картинок', 4, /картинок в video_refs 10, модель берёт 9/, { video: { model: 'kling-4.5-preview/reference-to-video', resolution: '480p' }, scene: { video_refs: Array(10).fill('anchors/a.png') } }],
  ['Kling: картинка названа по-гроковски', 4, /@image1.*понимает @image_1/, { video: { model: 'kling-4.0/reference-to-video' }, scene: { ...refs, motion: '@image1 walks' } }],
  ['Kling: лежачий кадр при заказе 9:16', 4, /формат ролика берётся с кадра/, { video: { model: FLASH }, frame: WIDE }],
  ['танец без видео движения', 4, /нет scene\.drive/, { video: { model: 'kling-3.0/motion-control' } }],
  ['видео движения длиннее сметы', 4, /смета считала 4 с/, { video: { model: 'kling-3.0/motion-control', duration: 4 }, scene: drive }],
  ['нет файла референса', 4, /нет файла/, { video: { model: 'happywan/video' }, scene: { video_refs: ['anchors/none.png'] } }],
  ['мост Grok не снимает Omni', 2, /только через Kie/, { video: { model: OMNI }, extra: ['--provider', 'bridge'] }],
];
const IM = { prompt: 'a street\n\nsame face\n\nTwo people.\n\nfilm\n\nno text', aspect_ratio: '9:16' };
const HERO = ['https://x/hero.png'];
const IMAGES = [
  ['gpt-image-2-image-to-image', {}, { ...IM, input_urls: HERO }],
  ['grok-imagine-image-2-0/image-edit', {}, { ...IM, image_urls: HERO }],
  ['nano-banana-3', {}, { ...IM, image_input: HERO, resolution: '1K', output_format: 'png' }],
  ['nano-banana-3', { resolution: '2K' }, { ...IM, image_input: HERO, resolution: '2K', output_format: 'png' }],
  ['nano-banana-3', { resolution: '4K' }, null],
  ['x/y', {}, null],
];

let bad = 0, total = 0;
const rec = (desc, ok, detail) => {
  total++; if (!ok) bad++;
  console.log((ok ? 'ok   ' : 'FALSCH ') + desc + (ok ? '' : '\n      ' + String(detail).slice(-700)));
};
const sorted = (o) => JSON.stringify(Object.entries(o || {}).sort());

server.listen(0, '127.0.0.1', async () => {
  const jobs = [];
  ORDERS.forEach(([model, start, want, video, scene], i) => jobs.push(async () => {
    const n = 'o' + i, r = await run(n, 'video.js', { video: { model, ...video }, scene, frame: start === 'refs' ? null : TALL });
    rec(`${model} · ${start}: заказ по документации, ролик скачан`, r.code === 0 && r.sent.length === 1 && r.sent[0].model === model
      && sorted(r.sent[0].input) === sorted(want(n)), JSON.stringify(r.sent) + '\n' + r.out);
  }));
  STOPS.forEach(([desc, code, words, o], i) => jobs.push(async () => {
    const r = await run('s' + i, 'video.js', o);
    rec(`СТОП до оплаты: ${desc}`, r.code === code && words.test(r.out) && !r.sent.length, `код ${r.code}\n${r.out}`);
  }));
  IMAGES.forEach(([model, image, want], i) => jobs.push(async () => {
    const r = await run('i' + i, 'frames.js', { image: { model_i2i: model, ...image }, scene: { refs: ['hero'] } });
    rec(`кадр ${model} ${image.resolution || ''}: ${want ? 'заказ по документации' : 'СТОП до оплаты'}`,
      want ? r.sent.length === 1 && sorted(r.sent[0].input) === sorted(want)
        : !r.sent.length && /models\.json|image\.resolution/.test(r.out), JSON.stringify(r.sent) + r.out);
  }));
  const seen = new Set(ORDERS.map(o => o[0] + '·' + o[1]));
  const all = Object.entries(MODELS.video).flatMap(([m, s]) => Object.keys(s.modes).map(k => m + '·' + k));
  rec('каждая модель и каждый режим списка проверены заказом', all.every(k => seen.has(k)), all.filter(k => !seen.has(k)));
  let next = 0;
  await Promise.all(Array.from({ length: 6 }, async () => { while (next < jobs.length) await jobs[next++](); }));
  console.log(bad ? `\n${bad} из ${total} неверны` : `\nВсе ${total} проверок верны`);
  server.close();
  fs.rmSync(tmp, { recursive: true, force: true });
  process.exit(bad ? 1 : 0);
});
