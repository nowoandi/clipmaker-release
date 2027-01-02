// test-settings.js — настройки, ключ, заливка и второй замок картинок. Офлайн, на заглушке Kie.   node test-settings.js
'use strict';
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sttest-'));
const w = (rel, v) => {
  const f = path.join(tmp, rel);
  fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f, typeof v === 'string' || Buffer.isBuffer(v) ? v : JSON.stringify(v));
  return f;
};
let n = 0, bad = 0;
const check = (name, ok, detail) => {
  n++; if (!ok) bad++;
  console.log((ok ? 'ok   ' : 'НЕТ  ') + name + (ok ? '' : '\n       ' + String(detail).slice(0, 500)));
};
function node(args, env, cwd = tmp) {
  const clean = { ...process.env };
  for (const k of ['CLIPMAKER_CONFIG', 'CLIPMAKER_HOME', 'KIE_API_KEY', 'KIE_API_KEY_OVERRIDE', 'KIE_API_BASE', 'KIE_UPLOAD_BASE']) delete clean[k];
  return new Promise(done => {
    const p = spawn(process.execPath, args, { cwd, env: { ...clean, ...env } });
    let out = '';
    p.stdout.on('data', d => out += d); p.stderr.on('data', d => out += d);
    p.on('close', code => done({ code, out }));
  });
}
const S = JSON.stringify(path.join(__dirname, 'settings.js'));
const key = (env) => node(['-e', `try{console.log(require(${S}).kieKey())}catch(e){console.log('ERR '+e.message)}`], env);

(async () => {
  // Ключ: файл из настроек → личный .env → переменная. Настройки везде подменены, настоящий ключ не читается.
  // Личная папка — CLIPMAKER_HOME (по умолчанию ~\.clipmaker); прежняя %LOCALAPPDATA%\ClipMaker только читается (29.12.2026).
  const full = w('full.json', { kie_env_file: w('a/.env', 'KIE_API_KEY="from-config"\n') });
  const none = w('none.json', {});
  w('home/.env', 'KIE_API_KEY=from-home\n');
  const home = path.join(tmp, 'home'), empty = path.join(tmp, 'empty'), noLegacy = path.join(tmp, 'no-legacy');
  let r = await key({ CLIPMAKER_CONFIG: full, CLIPMAKER_HOME: home, LOCALAPPDATA: noLegacy, KIE_API_KEY: 'from-env' });
  check('ключ: первым идёт файл из настроек', r.out.trim() === 'from-config', r.out);
  r = await key({ CLIPMAKER_CONFIG: none, CLIPMAKER_HOME: home, LOCALAPPDATA: noLegacy, KIE_API_KEY: 'from-env' });
  check('ключ: без него — личный .env', r.out.trim() === 'from-home', r.out);
  w('legacy/ClipMaker/.env', 'KIE_API_KEY=from-legacy\n');
  r = await key({ CLIPMAKER_CONFIG: none, CLIPMAKER_HOME: empty, LOCALAPPDATA: path.join(tmp, 'legacy'), KIE_API_KEY: 'from-env' });
  check('ключ: в личной папке нет — прежний .env из %LOCALAPPDATA%\\ClipMaker', r.out.trim() === 'from-legacy', r.out);
  r = await key({ CLIPMAKER_CONFIG: none, CLIPMAKER_HOME: empty, LOCALAPPDATA: noLegacy, KIE_API_KEY: 'from-env' });
  check('ключ: без файлов — переменная KIE_API_KEY', r.out.trim() === 'from-env', r.out);
  r = await key({ CLIPMAKER_CONFIG: none, CLIPMAKER_HOME: empty, LOCALAPPDATA: noLegacy });
  check('ключа нет — отказ и путь к файлу в личной папке, куда его вписать', r.out.startsWith('ERR') && r.out.includes('empty'), r.out);
  w('home2/config.json', { batch_max: 77 });
  r = await node(['-e', `const c=require(${S}).load();console.log(c.batch_max, !!c.motion_prices)`], { CLIPMAKER_HOME: path.join(tmp, 'home2'), LOCALAPPDATA: noLegacy });
  check('личный config.json ложится поверх настроек плагина, цены остаются из плагина', r.out.trim() === '77 true', r.out);

  // Заливка
  const seen = [];
  const srv = http.createServer((q, s) => {
    const c = [];
    q.on('data', d => c.push(d));
    q.on('end', () => {
      const b = Buffer.concat(c);
      seen.push({ url: q.url, type: q.headers['content-type'], b });
      if (q.url.includes('base64') && b.includes('broken')) return s.end('{"code":500,"msg":"no"}');
      s.end(JSON.stringify({ code: 200, data: { downloadUrl: 'https://cdn/x' } }));
    });
  });
  await new Promise(ok => srv.listen(0, '127.0.0.1', ok));
  const env = { KIE_API_KEY_OVERRIDE: 'k', KIE_UPLOAD_BASE: `http://127.0.0.1:${srv.address().port}` };
  const up = (f, name) => node([path.join(__dirname, 'upload.js'), f, name], env);
  r = await up(w('s.png', 'small'), 's.png');
  check('маленький файл — строкой, ответ «имя -> ссылка»',
    r.out.trim() === 's.png -> https://cdn/x' && seen.length === 1 && seen[0].url.includes('base64'), r.out);
  seen.length = 0;
  const big = Buffer.alloc(11 * 1024 * 1024, 7);
  r = await up(w('b.mp4', big), 'b.mp4');
  check('файл 11 МБ — сразу потоком, дошёл целиком', r.code === 0 && seen.length === 1 && seen[0].url.includes('stream')
    && seen[0].b.includes(big) && /multipart/.test(seen[0].type) && seen[0].b.includes('Content-Type: video/mp4'), r.out);
  seen.length = 0;
  r = await up(w('c.png', 'x'), 'broken.png');
  check('строкой не прошло — повтор потоком', r.code === 0 && seen.length === 2 && seen[1].url.includes('stream'), r.out);
  srv.close();

  // Второй замок картинок: адрес Kie несуществующий, пропуск виден по сетевой ошибке.
  const dead = { KIE_API_KEY_OVERRIDE: 'k', KIE_API_BASE: 'http://kie.invalid', KIE_UPLOAD_BASE: 'http://kie.invalid' };
  const LOCK = 'второй замок', NET = /ENOTFOUND|EAI_AGAIN/, now = Math.floor(Date.now() / 1000);
  const clip = (name, marker) => {
    w(name + '/clip-memory/x', '');
    if (marker) w(name + '/.gates/prompts-ok.json', marker);
    w(name + '/p.txt', 'a cat');
    w(name + '/project.json', { canon: { must: 'm', style: 's', neg: 'n' }, image: { model: 'gpt-image-2-text-to-image' },
      scenes: [{ id: 'S01', scene: 'a street' }] });
    return path.join(tmp, name);
  };
  const js = (f) => path.join(__dirname, f);
  const c0 = clip('no'), c1 = clip('ok', { at: now }), c2 = clip('pend', { at: now, refs_pending: ['hero'] });
  r = await node([js('frames.js'), '--project', c0], dead);
  check('кадры без гейта промптов — отказ', r.code === 3 && r.out.includes(LOCK), r.out);
  r = await node([js('frames.js'), '--project', c0, '--dry'], dead);
  check('кадры --dry без гейта — печатаются, это бесплатно', r.code === 0 && !r.out.includes(LOCK), r.out);
  r = await node([js('frames.js'), '--project', c1], dead);
  check('кадры после гейта — замок пропускает', !r.out.includes(LOCK) && NET.test(r.out), r.out);
  r = await node([js('frames.js'), '--project', c2], dead);
  check('кадры при незалитых якорях — отказ', r.code === 3 && r.out.includes('hero'), r.out);
  r = await node([js('t2i.js'), 'p.txt', 'a'], dead, c0);
  check('t2i из папки клипа без гейта — отказ', r.code === 3 && r.out.includes(LOCK), r.out);
  r = await node([js('t2i.js'), path.join(c0, 'p.txt'), 'a', path.join(c0, 'anchors')], dead);
  check('t2i снаружи, но с путём внутрь клипа — тоже отказ', r.code === 3 && r.out.includes(LOCK), r.out);
  r = await node([js('i2i.js'), 'https://x/a.png', 'a', 'red hat'], dead, c0);
  check('i2i из папки клипа без гейта — отказ', r.code === 3 && r.out.includes(LOCK), r.out);
  r = await node([js('i2i.js'), 'https://x/a.png', 'a', 'red hat'], dead, c2);
  check('i2i после гейта — пропускает и при незалитых якорях', !r.out.includes(LOCK) && NET.test(r.out), r.out);

  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(bad ? `\nНе сошлось ${bad} из ${n}` : `\nВсе ${n} проверок верны`);
  process.exit(bad ? 1 : 0);
})();
