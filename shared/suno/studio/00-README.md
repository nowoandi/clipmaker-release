# Suno: правка песни и Studio — что есть, где, сколько стоит

Админ, 23.11.2026: «я подключил полную версию вместе со студией Suno. Теперь мы можем песни, прежде чем сгружать,
сначала полностью редактировать, чистить, улучшать, там специальный есть редактор. Тебе нужно изучить этот вопрос
сначала тщательно, потом составить какой-то план, как работать, чтоб в последующем … это можно было использовать
постоянно.» План работы — `01-plan.md`. Здесь только факты.

Метки: **[вживую]** — увидено 23.11.2026 в аккаунте Админа, ничего не запускалось; **[справка]** — написано в
help.suno.com или блоге Suno, вживую не проверено; **[гипотеза]** — вывод студии. Цены Suno меняются: число с экрана
перед нажатием главнее числа отсюда.

## Три места правки

| Где | Как открыть | Что это |
|---|---|---|
| Меню песни | страница песни → «⋯» → **Edit** | точечные правки готовой песни [вживую] |
| Редактор песни (Song Editor) | Edit → **Open in Editor** (метка Pro) | волна с секциями: заменить, дописать, вырезать [вживую + справка] |
| **Studio 2.0** | Edit → **Open in Studio** (метка New) или `suno.com/studio` | многодорожечная студия: стемы, эффекты, автоматизация, MIDI, экспорт [вживую + справка] |

## Меню песни [вживую]

Страница песни → «⋯» (рядом с лайком):
- **Remix ▸** Cover · Reuse prompt · Mashup · Sample this song · Use as inspiration (Pro).
- **Edit ▸** Edit lyrics · Extend · Crop · Remove section · Reverse · Adjust speed · Find a collaborator ·
  Fade in (Pro) · Fade out (Pro) · Replace section (Pro) · Get stems / MIDI (Pro) · Remaster (Pro) ·
  Open in Studio (New) · Open in Editor (Pro).
- Publish · Share · **Create visual ▸** Cover art · Video clip · Download (без подменю) ·
  **Manage ▸** Song details · Allow remixes · Allow comments · Pin to profile · Move to workspace ·
  Add to queue · Add to playlist · Song radio · Report · Move to trash.
- Под обложкой: «Edit» (данные песни), «Edit displayed lyrics» (текст на странице, бесплатно).
- Не выяснено, что из Edit создаёт новую песню в библиотеке, а что правит эту; что из Edit стоит кредитов.

## Studio 2.0 [вживую]

- Стартовый экран «How do you want to start?»: **Edit your song** (открыть песню из библиотеки) · Drum & bass demo
  (готовый трек «поиграть и разобрать») · Upload audio · Video tutorial · Empty project · «Browse Studio projects».
  Окно «My Projects»: вкладки Projects и **Recently Deleted** (удалённое восстановимо).
- Меню проекта: New Project · Open Project · Rename · **Duplicate Project** · **Version History** · Share Project ·
  Open a copy in v1 · Studio Settings (Ctrl+Shift+,) · Show Quick Start again. Автосохранение, кнопки «Сохранить» нет.
- Верх: Undo/Redo, Metronome, Back to Start, Record, Play, Loop, Follow Playhead, Tempo (120 BPM по умолчанию),
  Time Signature, Project key, **Export** («Export menu»), Library.
- Низ: Plugins · Automation · Clip editor · Take lanes · Playable keyboard · **Video** · Zoom out / Fit to content /
  Zoom in · Learn. На выбранной дорожке цепочка эффектов (в демо: EQ, Reverb, Stereo Utility, Delay, Compressor, «+»).
- Дорожки: имя, Mute, Solo, цвет, громкость и панорама, «Add new track»; внизу общая дорожка **Main**.
- **Magic Bar** (чат-строка, «Ask Studio»): текст-команда («Add a warm reverb to this track»), чип выбранной дорожки,
  выбор модели: **v6 Pro** (по умолчанию), v6-wild (Pro), v6-mini (бесплатная); «Create Custom Model (Beta)» — **100 кредитов**.
- Меню клипа (правый клик): Copy · Paste · Duplicate · Delete · **Heal Edits** · Split (Ctrl+E) · Rename · Clip Info ·
  Clip Color · **Get Stems** · **Download .WAV** · **Get MIDI** · Remove FX · Toggle Video Preview (Shift+V).
- Панель «Clip Settings» (кнопка Clip editor): Volume (дБ), Loop, Reverse, Pitch (полутона и центы); ниже есть ещё поля,
  экран их не показал.
- «Video» открывает окно «Video preview» («No video under the playhead»): видео кладётся на таймлайн, звук правится
  по картинке [вживую: окно; как класть видео — не пробовалось].
- **Песня в Studio** (замер 23.11.2026, «Foxtrot»): Edit → Open in Studio открывает окно с выбором:
  **Single-track** («Use the full mix», бесплатно) или **Multi-track** («Separate stems (50 credits)», 50 кредитов).
  Выбран Single-track: песенные кредиты 9 814 и скачивания 58 не изменились. Проект называется как песня и сохраняется
  сам; одна дорожка с цельным клипом; Studio сам определил темп 86 BPM, 4/4, тональность D♯ minor (в стиле песни было
  «84 BPM»: сетку тактов брать с файла, не из подписи). Внизу кнопка «Add Track Effects». Подсказки меню клипа: Get Stems —
  «Extract stems and add them to the project as tracks» (цены не показывает), Get MIDI — «(10 credits)», Download .WAV —
  «Render the selection and download it as a WAV file».
- **Стемы через Multi-track** (замер 23.11.2026, «Foxtrot», по «да» Админа): списано ровно 50 кредитов
  (9 814 → 9 764), скачивания не тронуты (58). Готово примерно за минуту. Проект: дорожка 1 — исходная песня, Studio сам
  её глушит; дальше 12 стемов по одной дорожке: Woodwinds, Brass, FX, Synth, Strings, Percussion, Keyboard, Guitar, Bass,
  Drums, Backing_Vocals, Vocals (клипы «<песня> (Vocals)» и т. п.). Набор всегда 12, даже если инструмента в песне нет:
  у этой песни Woodwinds и Brass почти пустые, FX и Synth почти пустые. Проект сохранился и открылся снова.
- **Урок, 23.11.2026:** Single-track-проект, из которого ушли через ≈10 с после открытия, сохранился пустым (темп 120 BPM,
  ни одной дорожки). Прежде чем уходить со страницы Studio, дождаться, пока клипы отрисуются, и подождать ещё ≈10 с.
- **Скачать стем** (замер 23.11.2026, «Foxtrot», Vocals): правый клик по клипу → Download .WAV. Файл
  «<проект> [0m00s-3m36s].wav» в папку загрузок Chrome, 16 бит / 48 кГц / стерео (не 32 бит). **Скачиванием не считается**:
  счётчик 58 → 58, кредиты те же. Clip Info показывает, что стем — отдельная запись библиотеки «<песня> (Vocals)», 3:37,
  «Stemmed from» исходная песня.
- **Stretch mode — ловушка** (замер 23.11.2026): в Clip Settings у каждого клипа включён «Stretch mode» («Time-stretch the
  clip to stay in time with your song's tempo»; режимы On Beat · Transients · Start and End; Formant; Speed ½ / ×2;
  Quantize). Studio подгоняет клип под темп проекта (86 BPM). Стем, скачанный так, на 0,8 с короче оригинала и уплывает
  от него неравномерно (сдвиг 75 мс на 15 с, 650 мс на 185 с), наложить его на WAV из меню Download нельзя. С выключенным
  Stretch mode тот же стем совпал с оригиналом точно: 217,2 с, сдвиг 0 отсчётов, коэффициент в миксе 1,05. Порядок:
  клип → Clip editor → Stretch mode выкл → Download .WAV → Stretch mode вкл обратно (проект остаётся как был).
- Демо-проект: 17 дорожек (клавиши, пианино, медь, вокальные нарезки, басы, струнные, эффекты, барабаны). Открыт 23.11.2026
  для осмотра; в списке проектов Админа остался «Drum & Bass Demo».

## Свой голос (Voice) и форма Create [вживую, 23.11.2026]

- **Download .WAV в Studio кладёт клип в библиотеку**: после двух скачиваний стема в «My Songs» появились две записи
  «Foxtrot [0m00s-3m36s]» с меткой STUDIO. Ими можно пользоваться дальше (как источником голоса).
- **Create a Voice (Beta)**: Create → Voice → Create Voice → Record · Upload Audio · Select from library; «at least 10 seconds».
  Select from library не просит загрузки и условий. Suno сам выделяет вокал и сжимает паузы (стем 3:37 стал 2:15,8) и
  даёт выбрать участок «Select the part of the vocals you like the best» (поля From/To правятся вводом). Поля: имя, стиль,
  описание, **переключатель Public включён по умолчанию** — выключать. Save бесплатно (кредиты 9 714 → 9 714).
- С подключённым Voice модель остаётся **v6** (справка Voices про «только v5.5» устарела).
- Audio → Browse выбирает песню из библиотеки как источник Cover; форма сама подставляет её текст, стиль, исключения;
  Audio Influence по умолчанию 25 %. Upload своего файла открывает окно «Agree to terms» (что загружаемое ваше) — только
  по слову Админа.
- **Max Mode**: подсказка «…compute to maximize consistency throughout the song. Costs 2x credits per song». Цена на кнопке
  Create не показана. Замер 23.11.2026 (Cover + Voice, v6): обычная пара — 10 кредитов (9 714 → 9 704), пара в Max Mode —
  20 (9 704 → 9 684). Генерация занимает около минуты; Variety High переписывает стиль у каждой песни по-своему.

## Тариф и счётчики [вживую, suno.com/account, 23.11.2026]

- Premier, годовой, следующее списание 23.11.2027. 10 000 песенных кредитов в месяц, **осталось 9 814**.
  Визуальных кредитов 450. **Скачиваний 59 из 60 в месяц**: каждое скачивание — расход, скачивать надо один раз.
- Кредиты подписки не переносятся на следующий месяц; докупленные не сгорают.
- **Download** (меню песни, замер 23.11.2026 на «Foxtrot»): окно с форматами M4A · MP3 · WAV · MP4 video asset ·
  «Stems & MIDI → Manage»; форматы отмечаются галочками, несколько сразу можно (по умолчанию стоит MP3); кнопка
  «Unlock & Download». Скачан один WAV: **pcm_s16le, 48 кГц, стерео, 16 бит**, 41,7 МБ на 3:37. Счётчик скачиваний
  59 → 58, песенные кредиты 9 814 → 9 814: скачивание кредитов не берёт. Файл Chrome кладёт в папку загрузок
  (у Админа `E:\Downloads`). Блог обещает 32 бит/48 кГц для экспорта из Studio: в WAV из меню Download этого нет.
- В Premier: Studio, 3 типа стемов (Auto · Split from mix · Advanced split), загрузка аудио до 30 мин, Add vocals,
  Add instrumental, Custom Models, Pro-правка (Crop, Fade, Replace/Add section, Extract stems).

## Что известно о цене [справка]

- Open in Studio → Multi-track (стемы при открытии) — **50 кредитов** [вживую]; Single-track — 0 [вживую].
- Get MIDI из стема или клипа — **10 кредитов** [справка и подсказка в Studio]. Новый плагин через Chat bar — без кредитов «на запуске» (может измениться).
- Остальное справка не называет: Replace section, Extend, Remaster, Split Stems, Advanced split, Adjust speed, Crop.
  Сторонние сайты цифр не дают. Цену читать с экрана перед нажатием и называть Админу.

## Что умеет Studio 2.0 [справка]

- Требования: Premier (шапка статьи: «Premier and Platinum»), Chrome, экран от 768 px, 4 ГБ ОЗУ; Safari без Web MIDI.
- Стемы: правый клик по клипу → Split Stems → тип. Стемы ложатся на новые дорожки в такт; оригинал заглушить.
- Take Lanes (раньше Alternates): две версии на генерацию, переключение стрелками, Commit.
- Эффекты: Compressor, Convolution, Delay, Distortion, EQ, Gate, Reverb (+ sidechain в блоге). VST и Audio Units нет.
  Свои плагины описываются в Chat bar и сохраняются в личной библиотеке.
- Автоматизация: кривые громкости, панорамы и параметров плагинов; MIDI Learn.
- MIDI: дорожки, piano roll, синтезатор Wavetable, звук с клавиатуры, аудио → MIDI перетаскиванием клипа.
- Экспорт: Full Song · Selected Time Range · Multitrack; WAV (по блогу 32-бит/48 кГц, «без ограничений» для Premier);
  «Full Song» и «Selected Time Range» по статье для v1 сохраняются в библиотеку Suno, «Multitrack» скачивается.
  Правый клик по клипу → Download .WAV.
- Загрузка: WAV, mp3, MIDI. Старые проекты Studio 1.x открываются копией; обратно 2.0-правки не переносятся.
- Предупреждение справки: часть генераций может идти чуть раньше или позже доли, проверять метрономом и Solo.

## Что умеет редактор песни [справка]

Replace Section (выделить участок → новый текст → Replace; варианты в «Edits Library», граница двигается на волне) ·
Edit Lyrics · Extend (плюс справа или Quick Extend) · Crop/Remove (выделить → Delete) · Fade in/out (углы клипа) ·
перенос секций · Split · стемы до 12 штук · загрузка до 8 мин (по блогу 2025; в тарифе сейчас 30 мин).
Обратимость Crop и Replace справка не называет; варианты Replace хранятся до Commit.

## Расхождения источников [справка]

- Тариф Studio 2.0: «Premier and Platinum» (шапка) против «Premier» (FAQ и блог). Тарифная страница вживую: оба.
- Формат экспорта: «32-bit WAV or MP3» (2.0) против «WAV» (экспорт) против «32-bit/48 kHz» (блог).
- Вход в стемы: Split Stems по правому клику (2.0) против панели Stems (v1) против значка стемов в редакторе.
- Studio 1.x: «устареет в начале сентября 2026» — дата прошла, состояние не проверено; в меню проекта есть «Open a copy in v1».

## Источники

help.suno.com: 13670529 (Studio 2.0), 7940161 (Studio v1), 13925249 и 8128193 (экспорт), 6141505 (редактор песни);
suno.com/blog/studio-2 (13.08.2026), suno.com/blog/songeditor (03.06.2025), suno.com/release-notes/introducing-suno-studio
(25.09.2025). Вживую — аккаунт Админа, 23.11.2026.
