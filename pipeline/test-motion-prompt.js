// test-motion-prompt.js — офлайн-проверка lib.motionPrompt (28.11.2026). Сеть и деньги не нужны.
//   node test-motion-prompt.js
// Проверяет: canon_mode сцены подменяет must в промпте ролика (в ролик одной героини ушло платье
// другой); сцена без режима берёт верхний must; must строкой не падает.
'use strict';
const assert = require('assert');
const L = require('./lib.js');

const cfg = {
  canon: {
    must: ['Grandmother: beige beret.', 'Friend: emerald dress.'],
    _canon_modes: { grandmother_only: { must: 'Grandmother: beige beret.' } },
  },
};
const only = L.motionPrompt(cfg, { motion: 'she checks tickets', canon_mode: 'grandmother_only' });
assert.ok(!/emerald/.test(only), 'режим grandmother_only: платья подруги в промпте быть не должно\n' + only);
assert.ok(/beige beret/.test(only), 'режим grandmother_only: берет бабушки должен остаться');

const both = L.motionPrompt(cfg, { motion: 'she speaks' });
assert.ok(/emerald/.test(both) && /beige beret/.test(both), 'без режима: весь верхний must\n' + both);

const unknown = L.motionPrompt(cfg, { motion: 'x', canon_mode: 'нет_такого' });
assert.strictEqual(unknown, both.replace('she speaks', 'x'), 'неизвестный режим: верхний must, как раньше');

const str = L.motionPrompt({ canon: { must: 'One line.' } }, { motion: 'm' });
assert.strictEqual(str, 'm\n\nOne line.', 'must строкой');

console.log('OK test-motion-prompt: 4 проверки');
