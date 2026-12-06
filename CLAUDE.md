# StreamCut — ТЗ и правила проекта

Этот файл Claude Code читает в начале каждой сессии. Здесь всё, что нужно знать о проекте.

## Что строим
Десктопное приложение: пользователь загружает VOD стрима (файл или ссылку на Twitch / YouTube / Kick). Приложение само находит **смешные, рейдж и грустные** моменты, режет их в вертикальные клипы 9:16, добавляет анимированные субтитры и даёт отредактировать клип перед экспортом. Всё обрабатывается локально, видео никуда не загружается.

Референс по функциональности и UX — open-source ViralCut (github.com/vanwild11/viralcut). Референс по интерфейсу — скриншоты в `docs/design/` (Источник, Моменты, Композиция, Редактор, Экспорт, Настройки, виджет системы). **Перед любой работой над UI открой и посмотри соответствующий скриншот.**

## Стек
- `app/` — Electron + React + TypeScript + Vite + Tailwind. Состояние — Zustand.
- `engine/` — Python 3.11+, FastAPI, отдельный процесс, который запускает Electron. Прогресс задач идёт в UI через WebSocket.
- `shared/` — схемы API и типы (OpenAPI → сгенерированные TS-типы). Контракт между app и engine меняется только здесь.
- Видео: ffmpeg/ffprobe, аппаратные энкодеры (NVENC / AMF / Quick Sync / VideoToolbox) с откатом на libx264.
- Речь: faster-whisper с таймкодами слов, модели small и medium, RU/EN, автоопределение языка.
- Загрузка: yt-dlp (+ скачивание чата Twitch VOD, если доступен).
- Платформы: Windows 10/11 x64, macOS 12+ (arm64 и x64).

## Поиск моментов (ядро продукта)
Категории: `funny`, `rage`, `sad` (+ фильтр «все»).

Сигналы — у каждого своя оценка, потом взвешенная сумма 0–100:
- **Аудио**: RMS/LUFS, пики громкости, детектор смеха / крика / аплодисментов (YAMNet или PANNs). Аудио читать блоками по 30 с — стримы бывают по 6+ часов.
- **Транскрипт**: плотность речи (слов/с), ключевые слова и мат, сентимент/эмоция текста (лёгкая локальная модель для RU/EN).
- **Чат Twitch**: всплески частоты сообщений и эмоутов в окне 10–20 с относительно среднего. Словари эмоутов по категориям: funny (KEKW, LUL, OMEGALUL, 🤣), rage (Madge, WutFace, 😡), sad (Sadge, BibleThump, F, 😢). Самый сильный сигнал, если чат есть.
- **Хук**: сильная реакция или фраза в первые 2–3 с.

Правила: длина клипа 15–90 с, границы по паузам в речи (не посреди слова), дубли и пересечения убирать. У каждого момента хранится **разбивка причин** («Чат ×4 к среднему +25», «Смех — 2 всплеска +18») — UI её показывает. Веса вынесены в конфиг.

## Экраны
Левая панель: проект, 4 шага (Источник → Моменты → Композиция → Экспорт), прогресс пачки, история, настройки, статус движка.
1. **Источник** — ссылка или drag-n-drop, метаданные до скачивания, выбор качества, недавние проекты.
2. **Моменты** — список с оценкой, таймкодом, превью и тегами; фильтры по категориям, сортировка, панель «Почему он в списке», итог отбора, «Собрать N клипов».
3. **Композиция** — формат (9:16 / 1:1 / 16:9 / свой); раскладки «Чистая», «Два видео» (лицо сверху, игра снизу), «PiP»; автокроп по лицу; библиотека фонов; оверлеи (субтитры, баннер-PNG, safe-зоны TikTok/Reels/Shorts с предупреждением). Координаты оверлеев хранить **в процентах**.
4. **Редактор клипа** — превью, таймлайн (Видео / Субтитры / Баннер), обрезка, разрез, правка текста реплик, drag субтитров и баннера в кадре, undo/redo, горячие клавиши.
5. **Экспорт** — очередь с прогрессом по каждому клипу, готовые файлы сразу в папке; mp4/mov/webm, 1080p/4K, 30/60 fps, −14 LUFS, пресеты площадок, шаблон имени `{номер}_{тема}.mp4`, пауза.
6. **Настройки** — язык, модель, папки, лимиты CPU/RAM (на лету), выбор GPU, обновления.
7. **Виджет системы** в шапке — CPU/RAM/GPU/диск, кто ест ресурсы, «Приостановить обработку».

## Субтитры
12+ стилей: Классика, Плотный, Караоке, Кинетика, Неон, Мем, Плашка, Тень, КАПС, Минимал, Рукописный, Обводка. Анимация по словам, 2–4 слова на экране, акцентное слово цветом. Шрифты с кириллицей. Рендер через ASS + libass. **Превью в редакторе должно совпадать с итоговым файлом.**

## Дизайн-система
Тёмная тема: фон `#0b0b0f`, карточки `#15151c`, акцентный градиент `#7c3aed → #ec4899`, скругления 16–20 px, шрифт Inter, моноширинный шрифт для цифр и таймкодов. Подсказки-плашки внизу экранов. UI на русском, i18n-ключи сразу (добавим English).

## Правила работы
- Работаем **по этапам** (ниже). Перед этапом — план в plan mode, жди моего «ок».
- После каждого этапа: приложение запускается, тесты зелёные, коммит `feat(stage-N): ...`.
- Обработка не блокирует UI, все долгие задачи можно отменить.
- Проект автосохраняется (`project.json` в папке проекта) и открывается заново со всеми правками.
- Логи в файл; понятные ошибки (нет ffmpeg, нет места на диске, битая ссылка, приватный VOD).
- Для тестов держи короткие сэмплы в `engine/tests/fixtures/` (генерируй синтетику через ffmpeg, не коммить большие видео).
- Не добавляй тяжёлые зависимости без вопроса.

## Команды
Первый запуск: `npm install`, затем `npm run setup` (создаёт `engine/.venv` на Python 3.11 и ставит движок).
- `npm run dev` — запуск app (Electron сам поднимает engine на свободном порту)
- `npm test` — всё: проверка контракта + pytest движка + vitest приложения
- `npm run test:engine` — только pytest движка (аргументы пробрасываются: `npm run test:engine -- -k health`)
- `npm run test:app` — только vitest
- `npm run contract` — после изменения схем/роутов движка: обновить `shared/openapi.json` и `shared/src/api.gen.ts`
- `npm run typecheck` — проверка типов TS
- `npm run build` — typecheck + сборка в `app/out`
- `npm run dist:win` / `npm run dist:mac` — установщики в `release/` (см. README, раздел «Сборка из исходников»)
- `npm run notices` — пересобрать THIRD_PARTY_NOTICES.md

## Архитектура (Этап 1)
- Контракт: Pydantic-модели в `engine/streamcut_engine/schemas/` → `npm run contract` → `shared/`. App импортирует типы только из `@streamcut/shared`. Тесты падают, если `shared/` устарел.
- Electron (`app/src/main/engine.ts`) запускает `python -m streamcut_engine` на свободном порту 127.0.0.1, токен передаётся через env `STREAMCUT_ENGINE_TOKEN`; REST — заголовок `X-Engine-Token`, WS — `/ws?token=`. Движок завершается при закрытии stdin (не переживает Electron). Автоперезапуск после падения — до 3 раз.
- Долгие задачи: `TaskManager` в `engine/streamcut_engine/tasks/` — прогресс в WS (`WsTaskUpdate`), отмена `POST /tasks/{id}/cancel`.
- Ошибки: стабильные коды (`EngineError(code, ...)`) → i18n-ключ `errors.<code>` в UI.
- Логи: `%APPDATA%/StreamCut/logs/` (`main.log`, `engine.log`); токены в логах маскируются.
- Renderer: навигация — Zustand (`store/navigation.ts`), дизайн-токены — `@theme` в `styles/index.css`, UI-кит — `components/ui/`, строки — `i18n/ru.json`.
- Переопределения для отладки: `STREAMCUT_PYTHON`, `STREAMCUT_ENGINE_DIR`.

## Архитектура (Этап 2 — Источник)
- Engine: `source/platforms.py` (распознавание ссылок без сети; зеркало для чипов — `app/.../lib/platform.ts`), `source/ytdlp.py` (yt-dlp как библиотека, версия закреплена в `pyproject.toml`, коды ошибок через `map_ytdlp_error`), `source/chat.py` (чат Twitch VOD через GQL → `chat.json`), `source/service.py` (пайплайн: скачивание → ffprobe → `audio.wav` 16 кГц моно → `cache/poster.jpg`).
- `media/tools.py` ищет ffmpeg: env `STREAMCUT_FFMPEG`/`STREAMCUT_FFPROBE` → PATH → winget/Program Files/Homebrew. `media/ffmpeg.py` — блокирующие функции, вызывать через `run_in_thread` (отмена через `threading.Event`).
- Проекты: `projects/` — папка = id, `project.json` пишется атомарно; пути внутри проекта относительные, внешний импортированный файл — абсолютный (файл не копируется). Папка проектов: `~/Videos/StreamCut/проекты` (env `STREAMCUT_PROJECTS_DIR`). При старте движка «зависшие» проекты → `interrupted`.
- Докачка: частичные файлы yt-dlp остаются в папке проекта, `POST /projects/{id}/retry` продолжает загрузку. Место на диске проверяется ДО старта (`storage.ensure_free_space`, ошибка `disk_full` с `params`).
- `TaskInfo` несёт `stage`, `transfer` (байты/скорость/ETA), `ref` (id проекта), `error_code`. `ErrorResponse.params` — значения для i18n (`*_bytes` форматируются в UI).
- Постер отдаётся `GET /projects/{id}/poster?token=` (токен в query, потому что `<img>` не умеет заголовки).
- App: `store/project.ts` (текущий + недавние, последний проект запоминается), `store/source.ts` (ссылка/проба/качество), `hooks/useProjectSync.ts` (перечитывает проект по завершении задачи), `lib/sourceStatus.ts` (статус шага для сайдбара и шапки). Шаги 2–4 заблокированы, пока источник не `ready`.
- Сетевые тесты — маркер `network`, по умолчанию выключены: `npm run test:engine -- -m network`.

## Архитектура (Этап 3A — Анализ)
- `analysis/pipeline.py`: шаги transcribe → audio → text → chat → timeline, каждый пишет `analysis/<шаг>.json` с отпечатком (версия шага + конфиг + подписи входных файлов). Зависимые шаги смотрят на фактические файлы вышестоящих. Задача `analysis` идёт через TaskManager: `stage` = шаг, `eta_s` — оставшееся время.
- Транскрипция (`analysis/transcribe.py`): куски по `chunk_s` с разрезом в самой тихой точке, каждый кусок дописывается в `transcript.partial.jsonl` → продолжение после отмены. Если VAD выкинул почти всю речь (музыка/игра), кусок перепрогоняется без VAD; галлюцинации whisper фильтруются (`drop_phrases`).
- Модели (`models/`): каталог + докачиваемая загрузка в `%APPDATA%/StreamCut/models` (env `STREAMCUT_MODELS_DIR`): whisper-small (~480 МБ), whisper-medium (по выбору), yamnet (~15 МБ, sha256), sentiment (distilbert multilingual int8, ~136 МБ).
- Конфиги в `engine/config/` (env `STREAMCUT_CONFIG_DIR`): `analysis.yaml`, `emotes.yaml`, `lexicons/{ru,en}/{profanity,funny,rage,sad}.txt` (`*` — префикс, строка с пробелом — фраза).
- Тесты: фейковые движки в `tests/analysis_fakes.py`; настоящие модели — маркер `model` (`npm run test:engine -- -m model`).

## Архитектура (Этап 3B — Оценка и нарезка)
- `analysis/scoring.py`: признаки → сигналы 0..1 → баллы по категориям (веса в `engine/config/scoring.yaml`, без чата веса чата перераспределяются) → пики → окно → границы по паузам между словами (никогда внутри слова), 15–90 с → хук (начало сдвигается к реакции) → оценка = Σ вес × максимум сигнала в клипе + бонус хука → причины по шаблонам → дедупликация по перекрытию → топ-40 → название (самая яркая фраза).
- Шаг пайплайна `scoring` пишет `analysis/scoring.json`. Правки пользователя (`moment_edits`: отбор, 👍/👎, ручные границы) и `scoring_overrides` (веса) — в `project.json`; при пересчёте правки переносятся на новый момент с наибольшим перекрытием (`analysis/moments.py`).
- Эндпоинты: `GET /projects/{id}/moments`, `PATCH .../moments/{mid}`, `POST .../moments/rescore` (без транскрипции), `GET .../moments/{mid}/thumb` (кадр в пике, кэш `analysis/thumbs/`).
- Калибровка (по прогону на реальном стриме): пороги сигналов адаптивные (`adaptive: [p_lo, p_hi]` — срабатывают только на редких для этого стрима значениях; `lo/hi` — минимально правдоподобные), счётные признаки (мат) суммируются по окну (`agg: sum`), у категорий есть «ворота» (`gates`: без специфичного признака оценка × 0.4). Склонения в причинах: `{count:всплеск|всплеска|всплесков}`.

## Архитектура (Этап 3C — Экран «Моменты»)
- Видео в рендерере — через custom protocol `streamcut-media://project/<id>/video` (`app/src/main/media.ts`): путь к файлу main берёт у движка (`GET /projects/{id}`), из URL путь не читается; Range-запросы для перемотки. CSP: `media-src streamcut-media:`.
- Renderer: `store/moments.ts` (список, фильтры, сортировка, оптимистичные PATCH, селекторы `filterAndSort` / `categoryCounts` / `selectionSummary`), `hooks/useMomentsSync.ts` (перезагрузка по завершении задачи `analysis`), `lib/analysis.ts` (этапы движка → 4 шага UI), `store/settings.ts` (модель whisper, localStorage), экран `screens/moments/*`.
- Модели: `GET /models`, `POST /models/{id}/download` (предзагрузка medium из Настроек).
- Отладка UI без мыши: `npx electron-vite dev -- --remote-debugging-port=9333` → Chrome DevTools Protocol.

## Архитектура (Этап 4 — Композиция)
- Данные в `project.json`: `composition` (на пачку: формат, раскладка, фон, баннер, платформа safe-зон, тумблеры) и `clip_compositions[moment_id]` (на клип: параметры раскладки, режим кропа, область вебки/второй файл, оверлеи `subtitles`/`banner` в **% кадра** — смена формата не ломает положение, свой баннер). Клипы пачки = отобранные моменты по времени.
- `composition/faces.py`: YuNet ONNX (~230 КБ, sha256 в каталоге `models/`, декодировка как в OpenCV FaceDetectorYN). `composition/track.py`: ключевые кадры раз в `sample_every_s` → треки лиц (следуем за **устойчивым** лицом — вебкой, а не за мелькающими в игре) → заполнение пропусков, медиана, ограничение скорости панорамы, прореживание (RDP); область вебки = рамка лица × `facecam_scale`; кэш `analysis/crops/<mid>.json`.
- **Геометрия — только `composition/geometry.py`** (`plan()`): окна кропа, «вписать», «Два видео», PiP в px итогового кадра; исходник = декодированный кадр с учётом поворота и SAR (`probe_source`, кэш по подписи файла), математика пропорций в display-px, кроп в storage-px (один crop + один scale lanczos, `setsar=1`), все размеры и смещения чётные (половины вверх: 607,5 → 608). Превью и прокси = кадр экспорта, уменьшенный в конце графа (`RenderSpec.scale_to`). UI не считает кроп сам: берёт `view.geometry` (окна в относительных координатах + куда они легли в кадре) и `view.notices` (`upscale`, `no_facecam`). Ручной кроп: `manual_x/manual_y/zoom` (перетаскивание и колесо в превью, рамка на «Исходном кадре» `GET …/source-frame`), «вписать»: `fit_y/fit_zoom`, `sharpen`, PiP `border/rounded`; «Применить ко всем клипам» — `POST …/composition/apply-all`. Проверка: `python -m tests.geometry_lab <папка>` (синтетика 1080p/720p/4K/анаморф/1366×768/повёрнутый телефон × 13 режимов → кадры превью↔экспорт).
- Баннер: файл в `<проект>/assets/`, ссылка — `composition.banner_asset` (во всех клипах) или `clip.banner_asset` (свой); `clip.banner_off` = «в этом клипе баннера нет, даже если он есть у пачки». Какой баннер реально у клипа — только `CompositionService.banner_name` (зеркало `lib/composition.bannerAssetOf`), им пользуются view, превью, редактор и экспорт. Удаление `DELETE …/clips/{mid}/banner?scope=clip|all` убирает только ссылки и возвращает снимок `undo` (`POST …/banner/restore`; в UI — история Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z в `store/composition.ts` → `bannerHistory`). Файл остаётся в библиотеке баннеров проекта (`GET /projects/{id}/banners` с числом ссылок, `POST …/banners/{name}/use`); с диска его удаляет только `DELETE …/banners/{name}` и только без ссылок (`banner_in_use`). Новый общий баннер сбрасывает `banner_off` у всех клипов.
- `composition/render.py`: один граф ffmpeg для превью-кадра и рендера. Кроп по лицу — кусочно-линейное выражение от `t` в `crop`; «Два видео» = игра по центру + вебка (vstack, доля настраивается); PiP = игра по центру + окно вебки; «Вписать на фон» — размытый клип / сгенерированная петля / цвет / свой файл. Баннер — PNG с альфой через overlay. `GRAPH_VERSION` входит в ключ кэша превью (`analysis/previews/`) — поднимать при изменении графа.
- Фоны: `engine/config/backgrounds.json` (встроенные — генерируются ffmpeg при первом использовании, сток не поставляется), свои — `%APPDATA%/StreamCut/assets/backgrounds/user/` (env `STREAMCUT_ASSETS_DIR`). Баннер копируется в `<проект>/assets/`, проверка альфы через ffprobe.
- Safe-зоны: `engine/config/safezones.yaml` (px на 1080×1920, для других форматов — масштаб и пометка «примерно»); проверка в движке (`warnings`) и зеркально в UI (`lib/composition.ts`) для мгновенной реакции при перетаскивании. Экспорт не блокируется.
- Эндпоинты: `GET/PUT /projects/{id}/composition`, `GET/PUT /projects/{id}/clips/{mid}/composition`, `POST .../autocrop`, `GET .../preview?t=`, `GET/POST /backgrounds`, `GET /backgrounds/{bid}/thumb`, `POST /projects/{id}/banner`, `GET /projects/{id}/assets/{name}`, `GET /safezones`.
- App: `store/composition.ts` (оптимистичные правки, сохранение с задержкой 300 мс, превью перерисовывается только при изменениях картинки — оверлеи это HTML поверх), экран `screens/composition/*`; перетаскивание и поля X/Y/отступы работают через одно состояние в %.

## Архитектура (Этап 5 — Субтитры и редактор)
- **Превью = экспорт**: движок строит один ASS-скрипт (`subtitles/ass.py`). ffmpeg вшивает его фильтром `subtitles` (libass), а редактор и холст Композиции рисуют тот же текст через JASSUB (libass в WebAssembly, `components/AssCanvas.tsx`) по `GET …/subtitles.ass`. Шрифты с кириллицей (OFL) лежат в `engine/assets/fonts/` (env `STREAMCUT_FONTS_DIR`): ffmpeg получает их через `fontsdir`, JASSUB — через `GET /fonts/{file}`.
- Анимации заданы не тегами времени, а отдельным событием ASS на каждое состояние фразы (какое слово звучит сейчас). Караоке — `\kf`. Так одинаково работает в обоих libass и корректно переживает вырезы.
- `subtitles/cues.py`: слова из `analysis/transcribe.json` → фразы по 2–4 слова (разрыв на паузе > 0,35 с, на конце предложения и по ширине строки). Акцентное слово — из словарей `lexicons/*`, иначе самое длинное. Стили — в `engine/config/subtitle_styles.yaml` (12 штук). Стиль пачки — `composition.subtitle_style`, стиль клипа и правки — `clip_edits[mid]`.
- Время: в `ClipEdit` всё хранится **в секундах исходника** (фразы, вырезы `cuts`, `banner_range`). Обрезка = границы момента (`moment_edits`, общие с экраном «Моменты»). `subtitles/timemap.py` (зеркало — `lib/editor.ts`) переводит исходник ↔ результат. Рендер с вырезами — `trim`/`atrim` + `concat`; точки кропа и ASS пересчитываются через карту времени.
- `editor/service.py`: вид и сохранение правок, ASS, хук `CompositionService.decorate`. Хук добавляет субтитры, вырезы и интервал баннера в `RenderSpec`, поэтому превью Композиции, прокси и рендер идут одним путём. Прокси для плеера (540 px, без оверлеев) — задача `proxy`, кэш `analysis/proxies/<mid>-<key>.mp4`; ключ не зависит от текста и стиля. Отдаётся через `streamcut-media://project/<id>/proxy/<mid>/<key>`. Тестовый рендер — задача `render` → `<проект>/renders/<mid>.mp4`.
- Эндпоинты: `GET/PUT /projects/{id}/clips/{mid}/edit`, `GET …/subtitles.ass`, `POST …/proxy`, `POST …/render`, `GET /subtitle-styles`, `GET /fonts`, `GET /fonts/{file}`. Превью-кадр: `?subtitles=true` вшивает субтитры, по умолчанию их рисует приложение.
- App: `store/editor.ts` — документ `{edit, start, end, splits, subtitles, banner}`; undo/redo снимками (до 100 шагов, жесты в пределах 0,8 с склеиваются); сохранение через 300 мс. Экран `screens/editor/*`: плеер, таймлайн «Видео / Субтитры / Баннер» в секундах исходника, панель стилей (образцы — CSS с теми же TTF через FontFace), реплики. Горячие клавиши — по `e.code`, работают в любой раскладке. Vite: `optimizeDeps.exclude: ['jassub']`; CSP: `wasm-unsafe-eval`, `worker-src blob:`.

## Архитектура (Этап 6 — Экспорт, настройки, ресурсы)
- Настройки движка: `settings.py` + `schemas/system.py` (`AppSettings`) → `<data dir>/settings.json` (env `STREAMCUT_SETTINGS_FILE`), `GET/PUT /settings`, применяются без перезапуска. Язык, модель whisper (перенесена из localStorage), папки проектов и экспорта (по умолчанию `~/Videos/StreamCut/клипы`, env `STREAMCUT_EXPORT_DIR`), энкодер, лимиты, параллельность экспорта, проверка обновлений yt-dlp при старте (PyPI; `STREAMCUT_OFFLINE` выключает).
- `resources/` — `governor`: потоки из лимита CPU (`-threads` у ffmpeg, ONNX, whisper), приоритет процессов на лету, мягкий лимит RAM (`wait_for_memory` держит тяжёлую задачу), глобальная пауза. Каждый ffmpeg регистрируется в `_run_ffmpeg`, на паузе приостанавливается через psutil `suspend`/`resume`; транскрипция и аудио ждут ворота между кусками. `TaskInfo.paused` в WS. `resources/metrics.py` — снимок CPU/RAM/диск/GPU (`nvidia-smi`) и процессы StreamCut с меткой задачи (contextvar `task_label`, копируется в потоки в `run_in_thread`; Electron передаёт `STREAMCUT_APP_PID`). WS-сообщение `system` раз в 1,5 с; `GET /system`, `POST /system/pause|resume`.
- `media/encoders.py`: проба аппаратных энкодеров на 0,5 с синтетики (кэш на сессию), `auto` = NVENC → AMF → QSV → VideoToolbox → CPU; если аппаратный упал на клипе — пересборка на CPU (`fell_back`). `GET /encoders`.
- `export/`: `service.py` — одна задача `export` на пачку, прогресс по клипам в `TaskInfo.items`; параллельность из настроек (читается на лету); отмена и повтор одного клипа; `.part` → переименование; `report.json` в папке экспорта; последние результаты — `<проект>/export.json`. Рендер — тот же `CompositionService.spec()` + `render_clip` (аргументы энкодера, fps, контейнер, аудиофильтр в графе → `[afin]`). `loudness.py` — двухпроходный `loudnorm` до −14 LUFS / −1 dBTP с учётом вырезов. `naming.py` — шаблон `{номер}_{тема}` (+ `{категория}`, `{проект}`, `{дата}` и английские синонимы), очистка имён, без перезаписи (` (2)`). Пресеты площадок — `engine/config/presets.yaml`; настройки экспорта — `project.json` → `export`. 4K = короткая сторона 2160. Место на диске проверяется до старта.
- App: `store/settings.ts` (движок, сохранение через 400 мс, язык через `i18n.changeLanguage`), `store/export.ts` (пресет заполняет поля, ручная правка → «свои»; живой прогресс из `task.items`), экраны `screens/export/*`, `screens/SettingsCards.tsx`, виджет `components/header/SystemWidget.tsx` (поповер «Кто ест ресурсы», пауза), `i18n/en.json` (тест сверяет ключи и `{{переменные}}` с ru). IPC `pickFolder`.

## Архитектура (Этап 7 — Сборка и релиз)
- Установщик: `npm run dist:win` / `dist:mac` → `scripts/notices.mjs` (THIRD_PARTY_NOTICES.md) → `scripts/stage-runtime.mjs` → `app/build-resources/<os>-<arch>/{python, engine, ffmpeg, models, licenses}` → electron-builder (`app/electron-builder.yml`, NSIS + ZIP / DMG + ZIP) → `release/`. Python — python-build-standalone 3.11 (закреплён по sha256) с зависимостями из `pyproject.toml`; движок запускается так же, как в dev (`python -m streamcut_engine`), поэтому «Обновить yt-dlp» через pip работает и в установленном приложении. Офлайн-вариант: `--python-dir / --ffmpeg-dir / --models-dir` (копия уже установленных компонентов). macOS — GitHub Actions `.github/workflows/build.yml` (по тегу `v*`).
- `app/src/main/runtime.ts`: пути dev / установленного приложения (env `STREAMCUT_FFMPEG`, `STREAMCUT_FFPROBE`, `STREAMCUT_BUNDLED_MODELS_DIR`), общая папка данных (`%APPDATA%\StreamCut`, `~/Library/Application Support/StreamCut`; там же логи), ключ GPU для Chromium из settings.json до `ready`. Модели: сначала встроенная папка (только чтение), загрузки — в папку пользователя. Видео по умолчанию — `~/Videos`, на macOS `~/Movies`.
- 7.0 (дополнения Этапа 6): пресет YouTube и битрейты в `presets.yaml`; `export/command.py` — чистая сборка команды ffmpeg (тесты на каждый пресет); монитор в отдельном потоке (1,5 с, пики 5 мин, температура GPU, собственная стоимость); выбор GPU Авто/Встроенная/Дискретная (`media/gpus.py`, строгий); общая папка кэша (`cache.py`, `GET /cache`, `POST /cache/clear`) и перенос папок задачей (`folders.py`, `POST /folders/move`); язык речи; проверка обновлений по GitHub Releases (`updates.py`, `engine/config/app.yaml` → `release_repo`); рендер в трее при закрытом окне; «Идёт рендер · N из M» в шапке.
- Фрагментированный MP4 (Twitch HLS, OBS 30+) после загрузки/импорта перепаковывается в обычный MP4 (`media/ffmpeg.is_fragmented_mp4` + `remux_indexed`, шаг `index` пайплайна источника): иначе каждое открытие 11-ГБ файла стоило ~15 с. Свои загрузки — на месте, импорт пользователя — копией в проект.
- Чистая Windows: VC++ runtime (`msvcp140*.dll` и др.) ставится рядом с `python.exe` из закреплённого колеса `msvc-runtime` (только при сборке, не в `pyproject.toml`); `scripts/check_runtime_dlls.py` роняет сборку, если какой-то `.dll/.pyd` не находит свою VC-библиотеку. В установленном приложении env движка изолирован (`engineEnv`: без `PYTHONHOME/PYTHONPATH`, `PYTHONNOUSERSITE=1`). `app/src/main/startup.ts`: диалоги падения (`uncaughtException`, `render-process-gone`, движок сдался — `onGiveUp`) с путём к логам и проверка при запуске (встроенные инструменты, папки на запись). Таймаут старта движка в установленной версии — 90 с.
- Надёжность: откат на CPU только при падении аппаратного энкодера на старте (< 3 %), убитый посреди рендера ffmpeg = ошибка клипа; анализ, прерванный закрытием приложения, продолжается сам при старте движка.
- Лицензии: ffmpeg — GPL-сборка (libx264/libx265) как отдельная программа, `ffmpeg/LICENSE.txt` + `SOURCE.txt` + `BUILDCONF.txt`; GPL-полифил `rvfc-polyfill` из JASSUB заменён пустым модулем (alias в `electron.vite.config.ts`), в бандл не попадает.

## Архитектура (Phase 1 — стабильность, 2.0.0-beta.4)
- **Карта модулей движка**: ingest = `source/`; `transcribe/` (Whisper, язык по кускам); `signals/` (`audio`, `yamnet`, `text`, `sentiment`, `chat_signals`); `detect/` (`scoring`, `moments`, `base.py` — протокол `Detector`, выбор `scoring.yaml` → `detector: heuristic`, неизвестное имя → `invalid_config`); `analysis/` — только оркестрация (`pipeline`, `cache`, `config`, `timeline`, `wav`); render = `composition/` + `subtitles/`; `editor/`; `export/`. Пути `analysis/transcribe.py`, `analysis/scoring.py` и т. п. в разделах выше читать как новые модули.
- **Очередь задач** (`tasks/__init__.py`): полосы `LANES` (download/import → `network`, analysis → `heavy`, export → `export`, остальное без лимита); лимиты читаются на лету из настроек (`max_parallel_downloads` 1–3, `max_parallel_analyses` 1–2, export = 1), `settings.on_change → redispatch()`. Ждущая задача — `queued` с `TaskInfo.queue_position`; `promote(id)` / `POST /tasks/{id}/promote`; отмена ждущей снимает её из очереди. `on_finished` → `main._chain_analysis`: готовый источник с `Project.auto_analyze` сам ставит анализ. Отдельного `queue.json` нет: порядок после перезапуска восстанавливается из состояния проектов.
- **Восстановление**: `ProjectStore.mark_interrupted()` заполняет `interrupted_sources` (по `updated_at`) и `interrupted_analyses` (по `analysis.started_at`); lifespan вызывает `SourceService.retry` и `AnalysisService.start` в этом порядке (ошибка → проект остаётся `interrupted`). Экспорт: `export.json` пишется при старте пачки и после каждого клипа; незаконченные (`queued`/`running` на диске без живого запуска) → `ExportState.interrupted`; `ExportService.resume()` перерисовывает только их с исходными `index`, удаляет `*.part.<ext>` в папке экспорта. Автоматически не стартует.
- **Логи и ошибки**: `logging_setup.log_job` (ContextVar, ставит `TaskManager._run`) → `[kind:id]` в каждой строке; `register_secret()` маскирует значения в `RedactTokenFilter`. Renderer: `lib/notify.ts` `notifyError(err, context, {silent, once, detail})` — лог в `main.log` через IPC `log:write` + тост (`store/notifications.ts`, `components/Notifications.tsx` с диалогом «Подробнее»); `logWarn` — только лог. Пустой `catch {}` запрещён: либо `notifyError`/`logWarn`, либо комментарий, почему безопасно. `hooks/useTaskFailureToasts.ts` — тост на каждую упавшую фоновую задачу.
- **GPU для Whisper**: `AppSettings.ai_device` (auto/cuda/cpu) → `AnalysisService.ai_device` → `cfg.transcribe.device` (не входит в отпечаток). `models/cuda.py`: каталог `cuda-runtime` = закреплённое колесо `nvidia-cublas-cu12` 12.9.2.10 (sha256), из него распаковываются только `cublas64_12.dll` и `cublasLt64_12.dll` (`ModelSpec.extract`) — CT2 Whisper не нужен cuDNN (проверено на RTX 5070: тёплый прогон ×3,7 к CPU int8, первый запуск в процессе ~13 с на прогрев). `prepare()` → `os.add_dll_directory` + PATH. auto = GPU только при скачанном рантайме; cuda = пробовать при видимой видеокарте. `last_used` → `GET /ai-device`. Только Windows (`cuda_unsupported`).
- **ИИ-ключ** (выключено по умолчанию): `AppSettings.llm_provider/llm_base_url/llm_model`; ключ — только в main (`app/src/main/secrets.ts`, `SecretVault` + Electron `safeStorage` → `<data dir>/secrets.bin`), передаётся движку `PUT /secrets` после каждого запуска движка (`onStatus` running) и после изменения; движок хранит в памяти (`llm.LlmKeys`). Renderer видит только `{available, llmKey}` (IPC `secrets:status`, `secrets:set-llm-key`). `POST /llm/check` — список моделей (`llm_off`, `llm_no_key`, `llm_auth`, `llm_failed`, `network`). Ни одна функция ключ пока не использует.

## Архитектура (Phase 2 — поиск моментов по смыслу)
- Категории `funny/rage/sad/hype/wholesome`. `detect/candidates.py` (`config/candidates.yaml`): кривая интереса = взвешенные семьи признаков чат/звук/речь (робастный z-score к этому VOD) + кривые правил → кандидаты с пакетом доказательств (evidence).
- `detect/llm_detector.py`: шаг пайплайна `classify` → `analysis/classify.json` (кэш по `PROMPT_VERSION` в `detect/prompt.py` + язык; продолжение; 3 сбоя подряд → правила). `llm/`: `OllamaClient` (бесплатно, по умолчанию при `llm_provider: auto`, если Ollama запущена и модель есть) и `OpenAICompatClient`; облачный провайдер сам не выбирается. `clean_title()` — без хэштегов, один эмодзи, ≤ 60 символов; для ru/en CJK-текст отбрасывается.
- `detect/sanity.py` — общие проверки для ИИ и правил (F/RIP без смеха → не смешное), `confidence`, `needs_review`, `flags`.
- Профили стримеров: `<data dir>/profiles/<platform>-<channel>/` (эмоуты, базовые громкость/скорость чата, `feedback.jsonl`); последние исправления — few-shot в промпте. `POST /projects/{id}/analysis {reclassify: true}`.
- Ручные моменты `Project.manual_moments` (пропущенные и склейки); разметка `POST /projects/{id}/labels` → `labels.json`; `python -m streamcut_engine.eval` / `npm run eval` (IoU ≥ 0,3, P/R/F1 по категориям).

## Архитектура (Phase 3 — редактор и субтитры, 2.0.0-beta.5)
- **Принцип прежний — превью = экспорт.** Всё, что видно в редакторе, рисуется тем же механизмом, что и в файле: текстовое — в одном ASS (`subtitles/ass.py`: субтитры, стиль `Hook`, стиль `Bar` c анимацией `\t(\clip)`), картинки — по координатам, которые считает движок (HTML поверх прокси ↔ `overlay` в графе). `GRAPH_VERSION` 7.
- Таймлайн: `editor/tracks.py` (волна из `audio.wav` 50 точек/с, чат из `timeline.json`, границы слов) → `GET /projects/{id}/tracks?start=&end=` (≤ 900 с); app `hooks/useClipTracks.ts`, привязка `lib/editor.snapToWord` (0,25 с, Shift — без неё).
- Склейка: `POST /projects/{id}/moments/merge {ids}` → ручной момент `merged-*` (`merged_from`, `peak`), промежуток → `ClipEdit.cuts`, ≤ 90 с (`merge_too_long`); части снимаются с отбора, удаление склейки возвращает их.
- Оверлеи (Композиция, на пачку): `hook_enabled/hook_duration`, `progress {enabled,color,height,position}`, `watermark_asset/watermark_opacity` + боксы клипа `hook`/`watermark` в %. Текст хука — `ClipEdit.hook_text` (null = название момента). Вотермарк — `assets/watermark-*.png`, в библиотеку баннеров не попадает; `POST/DELETE /projects/{id}/watermark`.
- Музыка: `ClipEdit.music {asset, volume, duck_db, offset}`, файл `assets/music-*` (`editor/music.py`: `import_music`, проба ffprobe). Приглушение по словам в выходном времени: `speech_intervals` → `envelope` (точки для превью, `ClipEditView.music_envelope`) и `volume_expr` (плоская сумма трапеций для ffmpeg) — из одних интервалов. Граф: `music_parts` (`atrim`, `volume=eval=frame`, `amix normalize=0`), им же пользуется `export/loudness.measure` — −14 LUFS по смеси. Прокси без музыки (громкость не требует нового прокси); в редакторе `<audio>` (`screens/editor/MusicTrack.tsx`) через `streamcut-media://project/<id>/music/<asset>` (main спрашивает путь у `GET /projects/{id}/music-file`).
- Стиль: `StyleOverrides` — font, bold, size, цвета, outline(+цвет), shadow(+цвет), uppercase, animation, `words_per_line` 2–5, `max_lines` 1–2 (по умолчанию 1 — старые клипы не меняются). Фраза = `words_per_line × max_lines` слов; разрыв `\N` — `cues.line_break` (самые ровные строки по ширине поля субтитров); `cues.max_chars` откалиброван по встроенным шрифтам (кап. 0,56, строчн. 0,5 кегля). Пересборка фраз при смене слов/строк.
- Пресеты: встроенные в `config/subtitle_styles.yaml` (+ «Жирный акцент», «Блокбастер»), свои — `<data dir>/subtitle_presets.json` (env `STREAMCUT_SUBTITLE_PRESETS_FILE`), `SubtitleStyle.user`; `list_styles()` отдаёт оба, поэтому `style_id` пресета работает везде; `POST /subtitle-presets`, `DELETE /subtitle-presets/{id}` (возвращает все стили; клипы с удалённым пресетом → стиль по умолчанию).
- Эмодзи: `ClipEdit.emoji_auto` (выкл.), `Cue.emoji` (null = авто, `""` = нет, иначе выбор пользователя). `subtitles/emoji.py`: словарь `config/emoji.yaml` (синтаксис лексиконов + `categories`), ≤ 1 на фразу, `min_gap_s` 2; `place()` — над фразой (1–2 строки) → `RenderSpec.emoji` (один зацикленный вход на файл, `split`, `enable=between`) и `ClipEditView.emoji_events` в % (HTML в `Player.tsx`). PNG — `engine/assets/emoji/` (Twemoji 15.1.0, CC BY 4.0, `LICENSE.txt`; env `STREAMCUT_EMOJI_DIR`), каждый эмодзи словаря обязан иметь файл (тест). `GET /emoji`, `GET /emoji/{file}`.
- `.srt`: `ExportSettings.srt` → `subtitles/srt.py` (`build_srt`: те же фразы и `TimeMap`, `line_break`, исходный регистр) → `<имя клипа>.srt` атомарно, `ExportJob.srt_file`; не поле пресета.

## Этапы
1. Каркас: монорепо, Electron ↔ FastAPI ↔ WebSocket, экраны-заглушки, дизайн-система, левая панель.
2. Источник: файл и ссылка, метаданные, скачивание с прогрессом, кэш.
3. Анализ: транскрипция, аудио-сигналы, чат, оценка и категории, экран «Моменты».
4. Композиция: 9:16, автокроп лица, раскладки, фоны, баннер, safe-зоны.
5. Субтитры (стили, анимации) + редактор клипа с таймлайном.
6. Экспорт-очередь, настройки, лимиты ресурсов, виджет системы.
7. Сборка установщиков (ffmpeg + Python-рантайм внутри), оптимизация, прогон на 3-часовом VOD.

## Текущий статус
Phase 3 (редактор и субтитры) завершена в ветке `phase-3-editor` (от `phase-2-detection`), версия 2.0.0-beta.5: таймлайн с волной/чатом и привязкой к словам, склейка моментов, хук/прогресс-бар/вотермарк, музыка с приглушением под речь, полная настройка стиля и свои пресеты, 2 строки, эмодзи, `.srt`. Тесты: 378 движка, 192 приложения. Phase 2 (поиск моментов по смыслу, локальная модель Ollama, профили, разметка и eval) — в ветке `phase-2-detection`, PR в main ещё не открыт. Phase 1 (стабильность, 2.0.0-beta.4) — ветка `phase-1-stability`. Предыдущая проверка беты (2.0.0-beta.1): Windows x64 подтверждена для NSIS и ZIP, комплект и SHA-256 в `release/verified-2026-11-27/`; на VOD 3:21:16 холодный анализ Whisper Small CPU int8 — 22:44,5. Чистая Windows и macOS arm64/x64 остаются открытыми; подпись и нотарификация macOS не проверены. Подробности в [отчёте беты](docs/beta-verification.md).

Проверено по ТЗ Этапа 3 (тест или ручной прогон на реальном 30-мин VOD с чатом):
- 3A ✅ транскрипция faster-whisper (слова с таймкодами, VAD + откат без VAD, автоопределение RU/EN, small по умолчанию / medium по выбору, куски с докачкой, % и ETA по WS); ✅ аудио блоками по 30 с: RMS, LUFS, пики к скользящей медиане, YAMNet (смех/крик/аплодисменты/плач); ✅ текст: плотность речи, паузы, словари мата/ключевых слов в файлах, тональность ONNX; ✅ чат: сообщения/с, всплески в окне 15 с к 5-мин базе, эмоуты из `emotes.yaml`; ✅ шкала «секунда → признаки»; ✅ кэш `analysis/*.json` + продолжение после отмены. ⚠️ CUDA — отложено по договорённости (нужно ~1 ГБ cuBLAS/cuDNN), сейчас CPU int8; в конфиге `device: auto|cuda` с откатом на CPU.
- 3B ✅ кандидаты по пикам, границы по паузам (не посреди слова), 15–90 с, хук; ✅ funny/rage/sad + вторичная категория; ✅ оценка 0–100 и причины «Чат ×N к среднему…»; ✅ дедупликация, топ-40, название из фразы; ✅ веса/пороги в `scoring.yaml`; ✅ эндпоинты: запуск/статус анализа, список, отбор, ручные границы, пересчёт без транскрипции, превью-кадр.
- 3C ✅ этапы анализа с прогрессом, ETA, «Отмена», фоновая работа; ✅ список (оценка, таймкод, кадр, название, теги, длительность, «В композицию»/«✓ В композиции», полоса отбора); ✅ фильтры-чипы с количеством, сортировка, «Показать ещё», «Пересчитать»; ✅ превью-плеер через `streamcut-media://` с ручками обрезки; ✅ «Почему он в списке»; ✅ «Отбор» → «Собрать N клипов»; ✅ 👍/👎 в project.json; ✅ плашка-подсказка; ✅ сайдбар «Моменты — N · отобрано K».
- Известные ограничения: калибровка весов сделана на одном стриме (макс. оценка ~46); перетаскивание ручек обрезки проверено компонентными тестами и кодом, но не мышью в живом окне.
