// settings.js — пути машины, ffmpeg и ключ Kie. Своих путей у генераторов нет, всё из настроек плагина.
//
// Порядок тот же, что load_config() в scripts/clip_lib.py и kie_key() в scripts/clip_ledger.py: правим обе или ни одной.
//   1. CLIPMAKER_CONFIG — полный файл настроек, если задан;
//   2. иначе config/paths.json плагина и поверх него личный файл %LOCALAPPDATA%\ClipMaker\config.json (только свои поля).
// Ключ Kie в плагине не лежит никогда: папка плагина попадает в git, в сборку и в кэш каждой версии.
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const HOME = path.join(process.env.LOCALAPPDATA || os.homedir(), 'ClipMaker');

function readJson(file) { return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '')); }

function load() {
  if (process.env.CLIPMAKER_CONFIG) return readJson(process.env.CLIPMAKER_CONFIG);
  const cfg = readJson(path.join(__dirname, '..', 'config', 'paths.json'));
  const own = path.join(HOME, 'config.json');
  return fs.existsSync(own) ? Object.assign(cfg, readJson(own)) : cfg;
}

/** ffmpeg: переменная FFMPEG, настройки, PATH. null — не найден. */
function ffmpeg() {
  for (const p of [process.env.FFMPEG, process.env.CLIPMAKER_FFMPEG, load().ffmpeg]) if (p && fs.existsSync(p)) return p;
  return spawnSync('ffmpeg', ['-version']).status === 0 ? 'ffmpeg' : null;
}

/** Ключ Kie: файл kie_env_file из настроек, %LOCALAPPDATA%\ClipMaker\.env, переменная KIE_API_KEY. Не печатать. */
function kieKey() {
  const files = [load().kie_env_file, path.join(HOME, '.env')].filter(Boolean);
  for (const f of files) {
    let text; try { text = fs.readFileSync(f, 'utf8'); } catch (e) { continue; }
    for (const line of text.replace(/^\uFEFF/, '').split(/\r?\n/)) {
      const m = line.match(/^\s*KIE_API_KEY\s*=\s*(.*)$/);
      const v = m && m[1].trim().replace(/^["']|["']$/g, '');
      if (v) return v;
    }
  }
  if (process.env.KIE_API_KEY) return process.env.KIE_API_KEY.trim();
  throw new Error('ключ KIE_API_KEY не найден. Впиши его в файл ' + files[files.length - 1] + ' строкой KIE_API_KEY=…');
}

module.exports = { load, ffmpeg, kieKey, HOME };
