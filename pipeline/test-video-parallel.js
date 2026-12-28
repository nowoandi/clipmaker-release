// test-video-parallel.js — офлайн-проверка video.js на заглушке сервера Kie (31.10.2026). Деньги не тратятся, сеть не нужна.
//   node test-video-parallel.js
// Проверяет: сцены партии идут одновременно (не больше --parallel), --parallel 1 даёт по одной, taskId пишется в tasks.jsonl,
// «подождите» (429) повторяется без списания, ролик другого формата помечен, повторный запуск ничего не пересъёмывает.
'use strict';
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync, spawn } = require('child_process');

const FF = require('./settings').ffmpeg() || 'ffmpeg';
const TASK_MS = 2500;
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vtest-'));
const proj = path.join(tmp, 'proj');
fs.mkdirSync(path.join(proj, 'clip-memory'), { recursive: true });
fs.mkdirSync(path.join(proj, 'frames'), { recursive: true });
const ids = ['S01', 'S02', 'S03', 'S04', 'S05'];
for (const id of ids) fs.writeFileSync(path.join(proj, 'frames', id + '.png'), PNG);
const pjson = path.join(proj, 'project.t.json');
fs.writeFileSync(pjson, JSON.stringify({
  project: 't', canon: { must: [], refs: {} },
  video: { provider: 'api', model: 'grok-imagine/image-to-video', duration: 6, resolution: '720p', aspect_ratio: '9:16' },
  // S02 и S03 со своей длительностью (scene.duration, 01.11.2026): остальные берут общую video.duration
  scenes: ids.map(id => Object.assign({ id, block: 1, enabled: true, refs: [], scene: 's', motion: 'she moves slowly ' + id },
    id === 'S02' ? { duration: 10 } : id === 'S03' ? { duration: 7 } : {})),
}));

function mk(file, size) {
  const r = spawnSync(FF, ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', `testsrc2=s=${size}:d=1`,
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', file]);
  if (r.status !== 0) { console.error('нет ffmpeg для фикстур: ' + FF); process.exit(2); }
}
mk(path.join(tmp, 'good.mp4'), '720x1280');
mk(path.join(tmp, 'bad.mp4'), '1280x720');
const GOOD = fs.readFileSync(path.join(tmp, 'good.mp4'));
const BAD = fs.readFileSync(path.join(tmp, 'bad.mp4'));

// ---- заглушка Kie ----
let balance = 1000, inflight = 0, maxInflight = 0, created = 0, limited429 = 0;
const tasks = new Map();
const durationSent = {};      // сцена → duration, ушедшая в createTask
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const send = (obj, raw) => { res.writeHead(200, { 'Content-Type': raw ? 'video/mp4' : 'application/json' }); res.end(raw || JSON.stringify(obj)); };
  let body = '';
  req.on('data', c => body += c);
  req.on('end', () => {
    if (u.pathname === '/api/v1/chat/credit') return send({ code: 200, data: balance });
    if (u.pathname === '/api/file-base64-upload') {
      const b = JSON.parse(body);
      return send({ code: 200, data: { fileUrl: `http://127.0.0.1:${server.address().port}/up/${b.fileName}` } });
    }
    if (u.pathname === '/api/v1/jobs/createTask') {
      const inp = JSON.parse(body).input;
      const scene = (/-(S\d+)\.png/.exec(inp.image_urls[0]) || [])[1];
      if (scene === 'S05' && limited429 < 1) { limited429++; return send({ code: 429, msg: 'rate limit, slow down' }); }
      durationSent[scene] = inp.duration;
      const taskId = 'task-' + (++created) + '-' + scene;
      tasks.set(taskId, { scene, at: Date.now() });
      balance -= 27; inflight++; maxInflight = Math.max(maxInflight, inflight);
      return send({ code: 200, data: { taskId } });
    }
    if (u.pathname === '/api/v1/jobs/recordInfo') {
      const t = tasks.get(u.searchParams.get('taskId'));
      if (!t) return send({ code: 404 });
      if (Date.now() - t.at < TASK_MS) return send({ code: 200, data: { state: 'waiting' } });
      if (!t.done) { t.done = true; inflight--; }
      return send({ code: 200, data: { state: 'success',
        resultJson: JSON.stringify({ resultUrls: [`http://127.0.0.1:${server.address().port}/files/${t.scene}.mp4`] }) } });
    }
    if (u.pathname.startsWith('/files/')) return send(null, u.pathname.includes('S04') ? BAD : GOOD);
    res.writeHead(404); res.end('{}');
  });
});

function runVideo(extra, cb) {
  const env = Object.assign({}, process.env, {
    KIE_API_BASE: `http://127.0.0.1:${server.address().port}`, KIE_UPLOAD_BASE: `http://127.0.0.1:${server.address().port}`,
    KIE_API_KEY_OVERRIDE: 'test-key', KIE_POLL_FIRST_MS: '300', KIE_SUBMIT_GAP_MS: '50', KIE_RETRY_BASE_MS: '300', FFMPEG: FF,
  });
  const t0 = Date.now();
  const p = spawn('node', [path.join(__dirname, 'video.js'), pjson, '--provider', 'api', ...extra], { cwd: tmp, env });
  let out = '';
  p.stdout.on('data', d => out += d);
  p.stderr.on('data', d => out += d);
  p.on('close', code => cb(code, out, (Date.now() - t0) / 1000));
}

const results = [];
const rec = (desc, ok, detail) => { results.push([desc, ok]); console.log((ok ? 'ok   ' : 'FALSCH ') + desc + (ok ? '' : '\n      ' + String(detail).slice(-500))); };

server.listen(0, '127.0.0.1', () => {
  runVideo(['--parallel', '3'], (code, out, secs) => {
    rec('партия из 5 сцен при --parallel 3: все ролики в <папка проекта>/clips',
      ids.every(id => fs.existsSync(path.join(proj, 'clips', id + '.mp4'))), out);
    rec(`одновременно шло 2–3 задачи (было ${maxInflight}), не больше лимита`, maxInflight >= 2 && maxInflight <= 3, out);
    rec(`партия быстрее последовательной: ${secs.toFixed(1)} с против ≥ ${(5 * TASK_MS / 1000).toFixed(1)} с по одной`, secs < 5 * TASK_MS / 1000 * 0.8, out);
    const log = fs.readFileSync(path.join(proj, 'clips', 'tasks.jsonl'), 'utf8').trim().split('\n');
    rec('каждый taskId записан в clips/tasks.jsonl (5 строк)', log.length === 5 && log.every(l => JSON.parse(l).taskId), out);
    rec('«подождите» (429) на S05: сцена повторена, снята, задача не задвоена (создано ровно 5)', created === 5 && /Kie просит подождать/.test(out), out);
    rec('ролик 1280x720 при заказе 9:16 помечен сразу: «!!! ФОРМАТ S04», выход 5', /!!! ФОРМАТ S04: пришло 1280x720/.test(out) && code === 5, out);
    rec('расход по балансу 5 × 27 = 135 кр. (429 не списала)', /Потрачено: 135\.0 кр\./.test(out), out);
    rec('scene.duration: в Kie ушло S01 "6", S02 "10", S03 "7", S04 и S05 "6" (у кого нет — общая video.duration)',
      ['S01', 'S02', 'S03', 'S04', 'S05'].every(s => durationSent[s] === { S01: '6', S02: '10', S03: '7', S04: '6', S05: '6' }[s]),
      JSON.stringify(durationSent));
    rec('scene.duration: в clips/tasks.jsonl те же секунды (S02 → 10, S03 → 7)',
      Object.fromEntries(log.map(l => JSON.parse(l)).map(r => [r.scene, r.duration])).S02 === 10 &&
      Object.fromEntries(log.map(l => JSON.parse(l)).map(r => [r.scene, r.duration])).S03 === 7, log.join('\n'));

    const createdBefore = created;
    runVideo(['--parallel', '3'], (code2, out2) => {
      rec('повторный запуск: все 5 «уже есть, пропуск», новых задач нет', (out2.match(/уже есть, пропуск/g) || []).length === 5 && created === createdBefore, out2);

      maxInflight = 0;
      runVideo(['--parallel', '1', '--only', 'S01,S02', '--force'], (code3, out3) => {
        rec(`--parallel 1: сцены по одной (одновременно было ${maxInflight})`, maxInflight === 1 && /по одной/.test(out3), out3);
        const bad = results.filter(r => !r[1]).length;
        console.log(bad ? `\n${bad} из ${results.length} неверны` : `\nВсе ${results.length} проверок верны`);
        server.close();
        fs.rmSync(tmp, { recursive: true, force: true });
        process.exit(bad ? 1 : 0);
      });
    });
  });
});
