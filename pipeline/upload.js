// upload.js — заливка файла на CDN Kie: якорь или кадр должен лежать по публичной ссылке.
// node upload.js <файл> <имя-на-cdn> [uploadPath]
// Строку «имя -> ссылка» разбирает scripts/ref_library.py: формат не менять.
'use strict';
const path = require('path');
const L = require('./lib');

(async () => {
  const [file, name = path.basename(file || ''), up] = process.argv.slice(2);
  if (!file) { console.error('Usage: node upload.js <файл> <имя-на-cdn> [uploadPath]'); process.exit(2); }
  console.log(name + ' -> ' + await L.uploadFile(L.loadKey(), file, name, up));
})().catch(e => { console.error('FATAL: ' + e.message); process.exit(1); });
