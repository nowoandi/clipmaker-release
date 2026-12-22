// Сборка библиотек для scripts/logo_bang.html: three.js с нужными дополнениями и opentype.js одним файлом.
// Пересобрать (в папке с node_modules three@0.187, opentype.js@2.0.2, esbuild):
//   npx esbuild three-kit.src.js --bundle --minify --format=iife --legal-comments=eof --outfile=three-kit.js
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { MeshSurfaceSampler } from 'three/addons/math/MeshSurfaceSampler.js';
import * as opentype from 'opentype.js';
window.KIT = { THREE, EffectComposer, RenderPass, UnrealBloomPass, OutputPass, RoomEnvironment, MeshSurfaceSampler, opentype };
