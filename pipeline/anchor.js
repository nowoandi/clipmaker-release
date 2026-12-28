// anchor.js — кандидаты в якорь героини через Kie gpt-image-2.
// Без референсов (как 03.08, anchor-v1…v5): text-to-image — существующие кадры несли
// просвечивающее платье, а вход держит одежду сильнее слов (проверено 02.08 на цепочке).
// С референсами (правка 18.09.2026): если в рецепте есть "refs" —
// публичные URL (upload.js), идёт image-to-image с input_urls. Нужно, когда лицо обязано
// быть ТЕМ САМЫМ, а платье — решённым 03.08: лицо и платье приходят
// разными картинками, и порядок картинок называется в промпте словами.
// node anchor.js [anchor-v1] [A1,A2,...]
//
// 11.12.2026: gpt-image-2-image-to-image думал у Kie 15 мин и упал сам (failCode 500, upstream
// timeout, creditsConsumed 0), а скрипт ждал 10 мин, вышел по «таймаут ожидания» и напечатал «потрачено 6.0» —
// удержание, которое Kie потом вернул; в книгу оно легло тратой. Теперь ожидание 30 мин (рецепт: wait_min),
// taskId пишется в <out_dir>/tasks.jsonl сразу после createTask, а при таймауте строка баланса не называет
// падение тратой: задача ещё у Kie, её состояние и creditsConsumed — по recordInfo.
'use strict';
const fs = require('fs');
const path = require('path');
const L = require('./lib');

(async () => {
  const ver = process.argv[2] || 'anchor-v1';
  const r = L.readJson('prompts/' + ver + '.json');
  const only = process.argv[3] ? process.argv[3].split(',') : null;
  const vars = r.variants.filter(v => !only || only.includes(v.id));
  // out_dir в рецепте — куда класть; по умолчанию anchors/variants папки, из которой запущено.
  const outDir = r.out_dir || 'anchors/variants';
  fs.mkdirSync(outDir, { recursive: true });
  const refs = Array.isArray(r.refs) ? r.refs.filter(Boolean) : [];
  const model = refs.length ? (r.model_i2i || r.model) : r.model;

  // Второй замок (gate-marker.js, 20.12.2026): в папке клипа якоря — только после гейта промптов.
  require('./gate-marker').requirePrompts(process.cwd(), outDir);
  const key = L.loadKey();
  const before = await L.credit(key);
  console.log(`рецепт ${r.id} · ${model} · референсов ${refs.length} · кандидатов ${vars.length} · БАЛАНС ДО ${before}`);

  const waitMs = Math.round((Number(r.wait_min) || 30) * 60000);
  const tasksLog = path.join(outDir, 'tasks.jsonl');
  const timedOut = [];
  const done = [];
  for (const v of vars) {
    const dest = `${outDir}/${v.id}.png`;
    if (fs.existsSync(dest) && fs.statSync(dest).size > 0) { console.log(v.id + ' уже есть'); continue; }
    const prompt = (r.order || []).map(k => (k === '' ? '' : (r[k] || ''))).join('\n')
                     .replace(r.SUBJECT, r.SUBJECT + ' ' + v.add);
    if (r.max_chars && prompt.length > r.max_chars) {
      console.error(`${v.id} СТОП: промпт ${prompt.length} знаков > ${r.max_chars} — задача зависнет (R05)`);
      continue;
    }
    try {
      const input = { prompt, aspect_ratio: '9:16', resolution: '1K' };
      if (refs.length) input.input_urls = refs;
      const taskId = await L.createTask(key, model, input, v.id);
      fs.appendFileSync(tasksLog, JSON.stringify({ at: new Date().toISOString(), recipe: r.id, variant: v.id,
        taskId, model }) + '\n');
      console.log(v.id + ' task ' + taskId + ' · ' + prompt.length + ' знаков');
      const url = await L.pollTask(key, taskId, v.id, waitMs);
      const bytes = await L.download(url, dest);
      console.log(v.id + ' ✓ ' + bytes + ' байт');
      done.push({ id: v.id, file: dest, prompt });
    } catch (e) {
      console.error(v.id + ' ОШИБКА ' + e.message);
      if (/таймаут ожидания/.test(e.message)) timedOut.push(v.id);
    }
  }
  const after = await L.credit(key);
  const drop = before != null && after != null ? (before - after).toFixed(1) : '?';
  if (timedOut.length) {
    console.log(`БАЛАНС ПОСЛЕ ${after} · баланс упал на ${drop} кр., но это ещё не трата: ${timedOut.join(', ')} ` +
      `не дождались (${waitMs / 60000} мин), задачи у Kie. Провал Kie вернёт удержание, успех спишет. ` +
      `В книгу не писать, пока recordInfo по taskId из ${tasksLog} не скажет state и creditsConsumed.`);
    process.exitCode = 4;
  } else {
    console.log(`БАЛАНС ПОСЛЕ ${after} · потрачено ${drop} кр.`);
  }
  // Манифест на рецепт, а не один на папку: иначе новый прогон затирает историю прошлых.
  const manifest = path.join(outDir, `manifest-${r.id}.json`);
  L.writeJson(manifest, { recipe: r.id, date: r.date, model, refs, done });
})().catch(e => { console.error('FATAL: ' + e.message); process.exit(1); });
