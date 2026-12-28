// t2i.js — текст → картинка через Kie (gpt-image-2-text-to-image).
// node t2i.js <prompt.txt> <id> [outDir] [model]
// Промпт берётся из файла целиком, ничего не дописывается — что в файле, то и уйдёт.
'use strict';
const fs = require('fs');
const path = require('path');
const L = require('./lib');

(async () => {
  const file = process.argv[2], id = process.argv[3];
  const outDir = process.argv[4] || 'anchors/variants';
  const model = process.argv[5] || 'gpt-image-2-text-to-image';
  if (!file || !id) { console.error('Usage: node t2i.js <prompt.txt> <id> [outDir] [model]'); process.exit(2); }
  const prompt = fs.readFileSync(path.resolve(file), 'utf8').trim();
  fs.mkdirSync(outDir, { recursive: true });
  const dest = outDir + '/' + id + '.png';
  if (fs.existsSync(dest) && fs.statSync(dest).size > 0) { console.log(id + ' уже есть, пропуск'); return; }

  require('./gate-marker').requirePrompts(process.cwd(), outDir, path.dirname(path.resolve(file)));
  const key = L.loadKey();
  const before = await L.credit(key);
  console.log(`${id} · промпт ${prompt.length} симв. · БАЛАНС ДО ${before}`);
  const taskId = await L.createTask(key, model, { prompt, aspect_ratio: '9:16', resolution: '1K' }, id);
  console.log(id + ' task ' + taskId);
  const url = await L.pollTask(key, taskId, id, 600000);
  const bytes = await L.download(url, dest);
  const after = await L.credit(key);
  console.log(`${id} OK ${bytes} байт -> ${dest} · потрачено ${before != null && after != null ? (before - after).toFixed(1) : '?'} кр.`);
  fs.writeFileSync(outDir + '/' + id + '.json', JSON.stringify({ id, model, prompt }, null, 1));
})().catch(e => { console.error('FATAL: ' + e.message); process.exit(1); });
