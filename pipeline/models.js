// models.js — сборка заказа Kie по общему списку моделей (models.json).
//
// До 27.12.2026 каждая модель была отдельной веткой в video.js, а незнакомая молча получала поля старого Grok.
// Теперь модель описана записью, и все проверки идут ДО оплаты: незнакомая модель, длина, разрешение, лишние
// картинки или чужие имена картинок в тексте останавливают заказ бесплатно.
'use strict';
const fs = require('fs');
const path = require('path');

const M = JSON.parse(fs.readFileSync(path.join(__dirname, 'models.json'), 'utf8').replace(/^\uFEFF/, ''));

function find(kind, model) {
  const spec = M[kind][model];
  if (!spec) throw new Error(`модели «${model}» нет в models.json (${kind}). Есть: ${Object.keys(M[kind]).join(', ')}`);
  return spec;
}

/** Из чего снимаем: video.start проекта, иначе первый режим модели. */
function startOf(spec, video) {
  const have = Object.keys(spec.modes);
  const start = (video && video.start) || have[0];
  if (!spec.modes[start]) throw new Error(`${spec.title}: режима video.start «${start}» нет, есть ${have.join(', ')}`);
  return start;
}

function pickResolution(spec, asked, field) {
  const res = String(asked || spec.default_resolution || '').toLowerCase();
  const sent = spec.resolutions[res];
  if (!sent) throw new Error(`${spec.title}: ${field} «${asked || ''}» — нужно ${Object.keys(spec.resolutions).join(', ')}`);
  return sent;
}

const NAMES = { '@image_1': /@image_\d/i, '@image1': /@image\d/i, 'Image1': /(^|[^@\w])Image\d/, '@first_frame': /@first_frame/i };

/**
 * Тело input. urls: { frame, refs: [], drive }. Те же проверки проходят и до заливки: тогда вместо ссылок
 * подставлены пути файлов, а результат не используется.
 */
function videoInput(model, video, { prompt, seconds, urls }) {
  const spec = find('video', model);
  const mode = spec.modes[startOf(spec, video)];
  const refs = urls.refs || [];
  const n = Number(seconds), lim = spec.duration;
  if (lim && (!(n >= lim.min && n <= lim.max) || (!lim.fraction && !Number.isInteger(n)))) {
    throw new Error(`${spec.title}: длительность ${seconds} — нужно ${lim.fraction ? '' : 'целое '}число секунд от ${lim.min} до ${lim.max}`);
  }
  if (refs.length > mode.refs_max) {
    throw new Error(`${spec.title}: картинок в video_refs ${refs.length}, модель берёт ${mode.refs_max}`
      + (spec.modes.refs && mode !== spec.modes.refs ? ' вместе с кадром (только картинки, без кадра: video.start = refs)' : ''));
  }
  if (spec.prompt_max && prompt.length > spec.prompt_max) {
    throw new Error(`${spec.title}: текст ${prompt.length} симв., предел ${spec.prompt_max}`);
  }
  if (mode.mention) {
    const alien = Object.keys(NAMES).filter(k => k !== mode.mention && NAMES[k].test(prompt));
    if (alien.length) throw new Error(`${spec.title}: в тексте картинки названы как ${alien.join(', ')}, а эта модель понимает ${mode.mention}`);
  }
  const aspect = (video && video.aspect_ratio) || '9:16';
  if (spec.aspects && !spec.aspects.includes(aspect)) {
    throw new Error(`${spec.title}: формат ${aspect} — нужно ${spec.aspects.join(', ')}`);
  }
  const values = {
    $prompt: prompt, $frame: urls.frame, $refs: refs, $frame_refs: [urls.frame, ...refs], $drive: urls.drive,
    $seconds: n, $seconds_text: String(seconds), $aspect: aspect,
    $resolution: pickResolution(spec, video && video.resolution, 'video.resolution'),
  };
  const put = (v) => {
    if (Array.isArray(v)) return v.map(put);
    if (typeof v !== 'string' || v[0] !== '$') return v;
    if (values[v] === undefined) throw new Error(`${spec.title}: для заказа нет ${v}`);
    return values[v];
  };
  return Object.fromEntries(Object.entries(mode.order).map(([k, v]) => [k, put(v)]));
}

/** Тело input кадра. */
function imageInput(model, img, prompt, refs) {
  const spec = find('image', model);
  const input = { prompt, aspect_ratio: img.aspect_ratio || '9:16', ...(spec.extra || {}) };
  if (spec.resolutions) input.resolution = pickResolution(spec, img.resolution, 'image.resolution');
  else if (img.resolution) input.resolution = img.resolution;
  if (refs.length) {
    if (!spec.refs_field) throw new Error(`${spec.title}: ${model} не берёт якоря, нужна модель image-to-image`);
    if (spec.refs_max && refs.length > spec.refs_max) throw new Error(`${spec.title}: якорей ${refs.length}, модель берёт ${spec.refs_max}`);
    input[spec.refs_field] = refs;
  }
  return input;
}

module.exports = { MODELS: M, find, startOf, videoInput, imageInput };
