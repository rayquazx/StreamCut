# Как собрать StreamCut

Инструкция для разработчика: от чистой Windows до установщика в папке `release/`. Займёт около часа, большая часть уходит на загрузки.

## 1. Что поставить один раз

Откройте PowerShell и выполните:

```powershell
winget install --id Git.Git -e
winget install --id OpenJS.NodeJS.LTS -e        # нужен Node.js 22.12 или новее
winget install --id Python.Python.3.11 -e
winget install --id Gyan.FFmpeg -e              # нужен для режима разработки и тестов
```

Закройте PowerShell и откройте новый, чтобы обновился PATH. Проверьте версии:

```powershell
git --version
node --version        # v22.12 или выше
py -3.11 --version    # Python 3.11.x
ffmpeg -version
```

Если какая-то команда не находится, перезагрузите компьютер: winget иногда обновляет PATH только после перезагрузки.

## 2. Код и запуск в режиме разработки

```powershell
git clone https://github.com/rayquazx/StreamCut.git
cd StreamCut
npm install          # зависимости приложения (~2 мин)
npm run setup        # создаёт engine\.venv на Python 3.11 и ставит движок (~5 мин)
npm run dev          # открывает окно приложения; движок запускается сам
```

При первом запуске открывается мастер настройки: язык, проверка системы, выбор модели и её загрузка. Ваши настройки, модели и логи лежат в `%APPDATA%\StreamCut`, проекты — в `~\Videos\StreamCut`.

Перед коммитом проверьте:

```powershell
npm test             # контракт API + тесты движка (pytest) + тесты приложения (vitest), ~6 мин
npm run typecheck    # проверка типов TypeScript
```

Если вы меняли схемы или маршруты движка (`engine/streamcut_engine/schemas/`, `api/`), выполните `npm run contract`: команда обновит `shared/`. Без этого `npm test` упадёт на проверке контракта.

## 3. Установщик для Windows

```powershell
npm run dist
```

Команда сама скачает и проверит по SHA-256 Python 3.11, FFmpeg и маленькие модели, соберёт приложение и положит в `release/`:

| Файл | Что это |
|---|---|
| `StreamCut-Setup-<версия>.exe` | установщик — **его и отправляйте людям** |
| `StreamCut-Portable-<версия>.exe` | один файл без установки, распаковывается при каждом запуске |
| `StreamCut-<версия>-win-x64.zip` | папка программы целиком |
| `win-unpacked\` | та же папка для проверки; `StreamCut.exe` из неё отдельно не работает |

Первая сборка идёт 15–30 минут, скачанное кэшируется в `.build-cache\`. Если менялся только код приложения, а не движок и не зависимости, быстрее так:

```powershell
npm run dist -- --skip-stage
```

Модель распознавания речи в установщик не входит (~0,5–1,6 ГБ): её скачивает мастер при первом запуске.

Установщик не подписан, поэтому Windows покажет «Windows защитила ваш компьютер» → «Подробнее» → «Выполнить в любом случае». Как подключить сертификат, написано в комментарии `win:` в `app/electron-builder.yml`.

## 4. Новая версия и автообновление

```powershell
npm run set-version -- 2.0.0-beta.9    # версия во всех package.json, движке и контракте
$env:GH_TOKEN = "github_pat_..."       # токен с доступом Contents: Read and write к репозиторию релизов
npm run release                        # сборка + черновик релиза на GitHub
```

Потом откройте черновик на GitHub и нажмите «Publish release». У пользователей появится плашка «Доступна новая версия». Как один раз настроить репозиторий релизов (`engine/config/app.yaml` → `release_repo`), описано в [README](../README.md#выпуск-новой-версии-и-автообновление).

## 5. macOS

Собирается на GitHub Actions (`.github/workflows/build.yml`) по тегу `v*` или вручную во вкладке Actions. Нужны переменные репозитория с архивом FFmpeg для каждой архитектуры: `FFMPEG_URL_mac_<arch>`, `FFMPEG_SHA256_mac_<arch>`, `FFMPEG_SOURCE_URL_mac_<arch>`. Локально на Mac: `npm run dist:mac`. Сборка под macOS ещё не проверялась на реальной машине.

## Частые проблемы

| Симптом | Что делать |
|---|---|
| `npm run setup`: «Python 3.11+ not found» | Поставьте Python 3.11 (шаг 1) и откройте новый PowerShell |
| `npm run dev`: движок не стартует, в логе `No module named …` | Повторите `npm run setup` |
| `npm test` падает на «Contract out of date» | `npm run contract` и закоммитьте изменения в `shared/` |
| `npm run dist` или первый запуск очень медленные, файлы пропадают | Антивирус проверяет Python и модели. Добавьте папку репозитория и `%LOCALAPPDATA%\Programs\StreamCut` в исключения |
| Ошибки в работе программы | Логи: `%APPDATA%\StreamCut\logs\main.log` и `engine.log`; «Настройки» → «Открыть папку логов» |

Подробнее об устройстве проекта — в [CLAUDE.md](../CLAUDE.md) (архитектура по этапам) и [README.md](../README.md).
