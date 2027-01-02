# Чужие библиотеки внутри плагина

`three-kit.js` — это three.js 0.187 с дополнениями (EffectComposer, RenderPass, UnrealBloomPass, OutputPass,
RoomEnvironment, MeshSurfaceSampler) и opentype.js 2.0.2, собранные в один файл. Обе библиотеки под лицензией MIT.
Файл читают `scripts/logo_bang.html` и `scripts/endless_ride.html`.

Библиотеки лежат в плагине, а не грузятся из сети, по двум причинам:
- Chrome без окна в `logo_bang.py` и `endless_ride.py` запрещает любые внешние запросы;
- ролик должен считаться одинаково и без интернета.

Как пересобрать, написано в первых строках `three-kit.src.js`.
