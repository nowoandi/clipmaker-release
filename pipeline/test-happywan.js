// test-happywan.js — офлайн-проверка ветки HappyWan в съёмочном шаге на заглушке сервера Kie (11.12.2026).
// Деньги не тратятся, сеть не нужна.   node test-happywan.js
// Проверяет: режим референсов без кадра сцены (reference_task_type, reference_image_urls по порядку video_refs,
// duration целым числом, resolution заглавными, audio false, текст = motion + canon.must); без video_refs, без
// разрешения и с длиной вне 2–45 с задача в Kie не создаётся.
'use strict';
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync, spawn } = require('child_process');

const FF = require('./settings').ffmpeg() || 'ffmpeg';
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'hwtest-'));
const proj = path.join(tmp, 'proj');
fs.mkdirSync(path.join(proj, 'clip-memory'), { recursive: true });
fs.mkdirSync(path.join(proj, 'anchors'), { recursive: true });
for (const n of ['him', 'her', 'mittens']) fs.writeFileSync(path.join(proj, 'anchors', n + '.png'), PNG);
const pjson = path.join(proj, 'project.t.json');
function writeProject(video, scene) {
  fs.writeFileSync(pjson, JSON.stringify({
    project: 't', canon: { must: ['Exactly two people.', 'Lips closed.'], refs: {} },
    video: Object.assign({ provider: 'api', model: 'happywan/video', duration: 37, resolution: '480p', aspect_ratio: '9:16' }, video),
    scenes: [Object.assign({ id: 't01', block: 1, enabled: true, refs: [], scene: 's', motion: 'eight shots',
      video_refs: ['anchors/him.png', 'anchors/her.png', 'anchors/mittens.png'] }, scene)],
  }));
}

const mp4 = path.join(tmp, 'v.mp4');
if (spawnSync(FF, ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=480x854:d=1',
  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', mp4]).status !== 0) { console.error('нет ffmpeg для фикстур: ' + FF); process.exit(2); }
const MP4 = fs.readFileSync(mp4);

let sent = [];
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const send = (obj, raw) => { res.writeHead(200, { 'Content-Type': raw ? 'video/mp4' : 'application/json' }); res.end(raw || JSON.stringify(obj)); };
  let body = '';
  req.on('data', c => body += c);
  req.on('end', () => {
    const port = server.address().port;
    if (u.pathname === '/api/v1/chat/credit') return send({ code: 200, data: 1000 });
    if (u.pathname === '/api/file-base64-upload') {
      return send({ code: 200, data: { fileUrl: `http://127.0.0.1:${port}/up/${JSON.parse(body).fileName}` } });
    }
    if (u.pathname === '/api/v1/jobs/createTask') { sent.push(JSON.parse(body)); return send({ code: 200, data: { taskId: 'task-' + sent.length } }); }
    if (u.pathname === '/api/v1/jobs/recordInfo') {
      return send({ code: 200, data: { state: 'success', resultJson: JSON.stringify({ resultUrls: [`http://127.0.0.1:${port}/files/v.mp4`] }) } });
    }
    if (u.pathname.startsWith('/files/')) return send(null, MP4);
    res.writeHead(404); res.end('{}');
  });
});

function run(cb) {
  const env = Object.assign({}, process.env, {
    KIE_API_BASE: `http://127.0.0.1:${server.address().port}`, KIE_UPLOAD_BASE: `http://127.0.0.1:${server.address().port}`,
    KIE_API_KEY_OVERRIDE: 'test-key', KIE_POLL_FIRST_MS: '200', KIE_SUBMIT_GAP_MS: '20', FFMPEG: FF,
  });
  fs.rmSync(path.join(proj, 'clips'), { recursive: true, force: true });
  const p = spawn('node', [path.join(__dirname, 'video.js'), pjson, '--provider', 'api', '--force'], { cwd: tmp, env });
  let out = '';
  p.stdout.on('data', d => out += d);
  p.stderr.on('data', d => out += d);
  p.on('close', code => cb(code, out));
}

const results = [];
const rec = (desc, ok, detail) => { results.push(ok); console.log((ok ? 'ok   ' : 'FALSCH ') + desc + (ok ? '' : '\n      ' + String(detail).slice(-600))); };

server.listen(0, '127.0.0.1', () => {
  writeProject({}, {});
  sent = [];
  run((code, out) => {
    const b = sent[0] || {}, i = b.input || {};
    rec('без кадра сцены, с video_refs: задача создана одна, ролик в clips/t01.mp4, выход 0',
      sent.length === 1 && code === 0 && fs.existsSync(path.join(proj, 'clips', 't01.mp4')), out);
    rec('model happywan/video, reference_task_type reference', b.model === 'happywan/video' && i.reference_task_type === 'reference', JSON.stringify(b));
    rec('reference_image_urls — три картинки в порядке video_refs (him, her, mittens), image_urls нет',
      Array.isArray(i.reference_image_urls) && i.reference_image_urls.length === 3 &&
      /ref1\.png$/.test(i.reference_image_urls[0]) && /ref3\.png$/.test(i.reference_image_urls[2]) && !('image_urls' in i), JSON.stringify(i));
    rec('duration 37 числом, resolution 480P заглавными, aspect_ratio 9:16, audio false',
      i.duration === 37 && i.resolution === '480P' && i.aspect_ratio === '9:16' && i.audio === false, JSON.stringify(i));
    rec('текст = motion + пустая строка + canon.must', i.prompt === 'eight shots\n\nExactly two people.\nLips closed.', JSON.stringify(i.prompt));
    rec('полей Grok (mode, first_frame_url, enable_audio) нет', !('mode' in i) && !('first_frame_url' in i) && !('enable_audio' in i), JSON.stringify(i));
    const log = fs.readFileSync(path.join(proj, 'clips', 'tasks.jsonl'), 'utf8').trim().split('\n').map(l => JSON.parse(l));
    rec('в clips/tasks.jsonl записаны taskId и resolution 480P', log.length === 1 && log[0].taskId && log[0].resolution === '480P', JSON.stringify(log));

    writeProject({}, { video_refs: [] });
    sent = [];
    run((code2, out2) => {
      rec('без video_refs: выход 3, задачи нет', code2 === 3 && sent.length === 0 && /Нет scene\.video_refs/.test(out2), out2);

      writeProject({ resolution: '' }, {});
      sent = [];
      run((code3, out3) => {
        rec('без video.resolution: задачи нет (Kie взял бы 1080P), выход 4', code3 === 4 && sent.length === 0 && /HappyWan: video\.resolution/.test(out3), out3);

        writeProject({ duration: 46 }, {});
        sent = [];
        run((code4, out4) => {
          rec('длина 46 с: задачи нет, выход 4', code4 === 4 && sent.length === 0 && /от 2 до 45/.test(out4), out4);
          const bad = results.filter(r => !r).length;
          console.log(bad ? `\n${bad} из ${results.length} неверны` : `\nВсе ${results.length} проверок верны`);
          server.close();
          fs.rmSync(tmp, { recursive: true, force: true });
          process.exit(bad ? 1 : 0);
        });
      });
    });
  });
});
