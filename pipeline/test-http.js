// test-http.js — запрос к Kie, когда сервер принял соединение и замолчал. Офлайн, на заглушке.   node test-http.js
// 30.12.2026: на этой машине заливка 11 МБ на локальную заглушку встала намертво, и тест стоял часами. С настоящим
// Kie так же: без предела зависший запрос ждёт вечно, а генератор вместе с ним.
'use strict';
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'httptest-'));
let n = 0, bad = 0;
const check = (name, ok, detail) => {
  n++; if (!ok) bad++;
  console.log((ok ? 'ok   ' : 'НЕТ  ') + name + (ok ? '' : '\n       ' + String(detail).slice(0, 500)));
};
// Свой предел на каждый запуск: если запрос снова ждёт вечно, тест падает, а не висит.
function node(args, env) {
  const clean = { ...process.env };
  for (const k of ['KIE_API_KEY_OVERRIDE', 'KIE_API_BASE', 'KIE_UPLOAD_BASE', 'KIE_HTTP_IDLE_MS', 'KIE_POLL_FIRST_MS']) delete clean[k];
  return new Promise(done => {
    const p = spawn(process.execPath, args, { cwd: tmp, env: { ...clean, ...env } });
    let out = '';
    const kill = setTimeout(() => { out += '\n[убит через 20 с: запрос так и ждёт]'; p.kill(); }, 20000);
    p.stdout.on('data', d => out += d); p.stderr.on('data', d => out += d);
    p.on('close', code => { clearTimeout(kill); done({ code, out }); });
  });
}
const listen = srv => new Promise(ok => srv.listen(0, '127.0.0.1', () => ok(`http://127.0.0.1:${srv.address().port}`)));
const L = JSON.stringify(path.join(__dirname, 'lib.js'));

(async () => {
  // Сервер принимает запрос и не отвечает никогда.
  const mute = http.createServer(() => {});
  const muteUrl = await listen(mute);
  const file = path.join(tmp, 'a.png');
  fs.writeFileSync(file, 'x');
  let t0 = Date.now();
  let r = await node([path.join(__dirname, 'upload.js'), file, 'a.png'],
    { KIE_API_KEY_OVERRIDE: 'k', KIE_UPLOAD_BASE: muteUrl, KIE_HTTP_IDLE_MS: '700' });
  check('сервер молчит — заливка обрывается с ошибкой «нет ответа», а не ждёт вечно',
    r.code === 1 && r.out.includes('нет ответа') && Date.now() - t0 < 15000, r.out);

  r = await node(['-e', `require(${L}).request(${JSON.stringify(muteUrl + '/x?taskId=1')},{method:'GET'},null)`
    + `.then(()=>console.log('ПРИШЛО'),e=>console.log('ERR '+e.message))`], { KIE_HTTP_IDLE_MS: '700' });
  check('в ошибке адрес без строки запроса', r.out.includes('ERR нет ответа') && !r.out.includes('taskId'), r.out);

  // Опрос задачи: первый ответ повисает, второй приносит ролик. Ролик на Kie оплачен, терять его нельзя.
  let polls = 0;
  const slow = http.createServer((q, s) => {
    if (++polls === 1) return;
    s.end(JSON.stringify({ data: { state: 'success', resultJson: JSON.stringify({ resultUrls: ['https://cdn/v.mp4'] }) } }));
  });
  const slowUrl = await listen(slow);
  t0 = Date.now();
  r = await node(['-e', `require(${L}).pollTask('k','t1','S01',15000).then(u=>console.log('URL '+u),e=>console.log('ERR '+e.message))`],
    { KIE_API_BASE: slowUrl, KIE_HTTP_IDLE_MS: '700', KIE_POLL_FIRST_MS: '50' });
  check('опрос повис — спрашивает ещё раз и забирает ролик', r.out.trim() === 'URL https://cdn/v.mp4' && polls === 2, r.out);

  // Сервер молчит всё время ожидания: выход по сроку модели, с причиной.
  t0 = Date.now();
  r = await node(['-e', `require(${L}).pollTask('k','t1','S02',2500).then(u=>console.log('URL '+u),e=>console.log('ERR '+e.message))`],
    { KIE_API_BASE: muteUrl, KIE_HTTP_IDLE_MS: '700', KIE_POLL_FIRST_MS: '50' });
  check('опрос молчит до конца срока — «таймаут ожидания» и последняя ошибка сети',
    r.out.includes('S02: таймаут ожидания') && r.out.includes('нет ответа') && Date.now() - t0 < 20000, r.out);

  // Адрес ищется дольше 5 с (02.01.2027: kie.invalid на этой машине искался 12 с). Node 24 по умолчанию обрывает
  // сокет, который за 5 с не соединился, и запрос падал с «нет ответа 120 с» через 5 с. Предел тишины — и до соединения.
  const fine = http.createServer((q, s) => s.end('{}'));
  const port = (await listen(fine)).split(':').pop();
  const lookup = "(h,o,cb)=>setTimeout(()=>o&&o.all?cb(null,[{address:'127.0.0.1',family:4}]):cb(null,'127.0.0.1',4),6000)";
  r = await node(['-e', `require(${L}).request('http://kie.test:${port}/x',{method:'GET',lookup:${lookup}},null)`
    + `.then(x=>console.log('ПРИШЛО '+x.status),e=>console.log('ERR '+e.message))`], {});
  check('адрес ищется 6 с — запрос дожидается ответа, а не обрывается через 5 с', r.out.trim() === 'ПРИШЛО 200', r.out);

  for (const s of [mute, slow, fine]) { s.closeAllConnections(); s.close(); }
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(`\n${n - bad} из ${n} верно`);
  process.exit(bad ? 1 : 0);
})().catch(e => { console.error('FATAL ' + e.stack); process.exit(1); });
