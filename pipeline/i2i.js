// i2i.js — правка готовой картинки через gpt-image-2-image-to-image.
// node i2i.js <публичный-url> <id> "<что изменить>" [outDir]        (outDir по умолчанию anchors/variants)
// Хвост промпта общий: что не названо в правке, остаётся как на картинке. Деталь, которую просят убрать, в хвосте
// называть нельзя: прежний скрипт одновременно просил убрать полосу на подоле и сохранить её.
'use strict';
const L = require('./lib');

(async () => {
  const [url, id, change, outDir = 'anchors/variants'] = process.argv.slice(2);
  if (!url || !id || !change) { console.error('Usage: node i2i.js <url> <id> "<что изменить>" [outDir]'); process.exit(2); }
  require('./gate-marker').requirePrompts(process.cwd(), outDir);
  const key = L.loadKey();
  const before = await L.credit(key);
  const prompt = change + '\n\nKeep everything else exactly as in the reference image: the same person, the same face, '
    + 'the same hair, the same clothes, the same pose, the same light and colour, the same background and the same '
    + 'framing. Change nothing except what is asked above.';
  const taskId = await L.createTask(key, 'gpt-image-2-image-to-image', { prompt, input_urls: [url], aspect_ratio: '9:16' }, id);
  console.log(id + ' task ' + taskId);
  const dest = outDir + '/' + id + '.png';
  const bytes = await L.download(await L.pollTask(key, taskId, id, 600000), dest);
  const after = await L.credit(key);
  console.log(`${id} OK ${bytes} байт -> ${dest} · потрачено ${before != null && after != null ? (before - after).toFixed(1) : '?'} кр.`);
})().catch(e => { console.error('FATAL: ' + e.message); process.exit(1); });
