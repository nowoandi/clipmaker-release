// test-gate-marker.js — второй замок ClipMaker (gate-marker.js). Без сети: замок стоит до обращения к Kie.
// node test-gate-marker.js
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const now = () => Math.floor(Date.now() / 1000);
let n = 0, bad = 0;
function check(name, ok, detail) {
  n++; if (!ok) bad++;
  console.log((ok ? 'ok   ' : 'НЕТ  ') + name + (ok ? '' : '\n       ' + String(detail).slice(0, 400)));
}

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'gmtest-'));
function clip(name, { gates = {}, memory = true } = {}) {
  const dir = path.join(tmp, name);
  fs.mkdirSync(path.join(dir, 'frames'), { recursive: true });
  if (memory) fs.mkdirSync(path.join(dir, 'clip-memory'));
  fs.mkdirSync(path.join(dir, '.gates'));
  for (const [k, v] of Object.entries(gates)) fs.writeFileSync(path.join(dir, '.gates', k), JSON.stringify(v));
  fs.writeFileSync(path.join(dir, 'frames', 'S01.png'), 'x');
  fs.writeFileSync(path.join(dir, 'project.json'), JSON.stringify({ project: name, canon: { must: [] }, scenes: [{ id: 'S01' }],
    video: { provider: 'api', model: 'grok-imagine/image-to-video', duration: 6 } }));
  fs.mkdirSync(path.join(dir, 'prompts'));
  fs.writeFileSync(path.join(dir, 'prompts', 'anchor-v1.json'), JSON.stringify({ id: 'anchor-v1', model: 'gpt-image-2',
    SUBJECT: 'x', order: [], variants: [] }));
  return dir;
}
// Адрес, которого не существует, ключ-пустышка и PATH без python (запасная заливка кадров): если замок пропустит,
// запуск падает на первом же запросе, в Kie ничего не уходит.
const env = { ...process.env, KIE_API_KEY_OVERRIDE: 'test-key', KIE_API_BASE: 'http://kie.invalid',
  KIE_UPLOAD_BASE: 'http://kie.invalid', PATH: path.dirname(process.execPath), Path: path.dirname(process.execPath) };
const run = (script, dir, ...args) => spawnSync('node', [path.join(__dirname, script), ...args], { cwd: dir, env, encoding: 'utf8', timeout: 60000 });
const LOCK = 'второй замок';

let d = clip('no-marker');
let r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
check('съёмка в папке клипа без предполёта — отказ, код 3', r.status === 3 && r.stderr.includes(LOCK), r.stdout + r.stderr);

d = clip('old-used', { gates: { 'preflight-used.json': { at: now() - 3600 } } });
r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
check('предполёт, который хук погасил час назад, второй партии не даёт', r.status === 3 && r.stderr.includes(LOCK), r.stdout + r.stderr);

d = clip('hook-just-passed', { gates: { 'preflight-used.json': { at: now() } } });
r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
const used = JSON.parse(fs.readFileSync(path.join(d, '.gates', 'preflight-used.json'), 'utf8'));
check('хук пропустил команду секунду назад — замок пропускает и отмечает запуск', !r.stderr.includes(LOCK) && used.started > 0, r.stdout + r.stderr);
r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
check('та же отметка второй раз не годится', r.status === 3 && r.stderr.includes(LOCK), r.stdout + r.stderr);

d = clip('no-hook', { gates: { 'preflight-ok.json': { at: now(), provider: 'api', ttl_min: 30, scenes: ['S01'], model: 'grok-imagine/image-to-video' } } });
r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
check('хука нет, но предполёт свежий — пропускает и гасит маркер', !r.stderr.includes(LOCK) && !fs.existsSync(path.join(d, '.gates', 'preflight-ok.json')), r.stdout + r.stderr);

d = clip('wrong-scenes', { gates: { 'preflight-ok.json': { at: now(), provider: 'api', scenes: ['S02'] } } });
r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
check('предполёт считал другие сцены — отказ', r.status === 3 && r.stderr.includes('S01'), r.stdout + r.stderr);

d = clip('not-a-clip', { memory: false });
r = run('video.js', d, path.join(d, 'project.json'), '--only', 'S01');
check('папка без clip-memory (не клип) — замок молчит', !r.stderr.includes(LOCK), r.stdout + r.stderr);

d = clip('anchors-no-prompts');
r = run('anchor.js', d, 'anchor-v1');
check('якоря в папке клипа без гейта промптов — отказ', r.status === 3 && r.stderr.includes(LOCK), r.stdout + r.stderr);
d = clip('anchors-ok', { gates: { 'prompts-ok.json': { at: now() } } });
r = run('anchor.js', d, 'anchor-v1');
check('якоря после гейта промптов — замок пропускает', !r.stderr.includes(LOCK), r.stdout + r.stderr);

fs.rmSync(tmp, { recursive: true, force: true });
console.log(bad ? `\nНе сошлось ${bad} из ${n}` : `\nВсе ${n} проверок верны`);
process.exit(bad ? 1 : 0);
