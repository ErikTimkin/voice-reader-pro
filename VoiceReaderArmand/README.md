# Voice Reader Armand

Новая самостоятельная программа в папке \`VoiceReaderArmand/\`. Её код не импортирует, не заменяет и не редактирует старый пакет \`voice_reader\`. Старые исходники используются только как проверенный reference для совместимого локального TeraTTSv2 и нормализации чисел.

## Уже реализовано в ветке разработки

- Отдельный Python-пакет, настройки с префиксом \`ARMAND_*\` и desktop shell на Tkinter.
- Тёмное окно Windows-приложения: запуск/остановка, статус, адрес веб-интерфейса, журнал событий и копирование журнала.
- Отдельное окно настроек Discord: токен сохраняется в системном хранилище Windows через Keyring/Credential Manager; ID канала и выбранный голос хранятся в профиле пользователя без секрета.
- Локальная веб-панель: отправка текста по Enter, выбор одного из двух TeraTTS стилей, очередь и очистка ожидающих сообщений.
- HTTP API для статуса, очереди, добавления сообщений, изменения уровней звука и перезагрузки фоновой музыки.
- Защищённая персональная ссылка: случайный секрет создаётся при каждом запуске, API требует HttpOnly-сессию, сам секрет не записывается в лог.
- Временная публичная ссылка через Cloudflare Quick Tunnel: кнопка «Создать ссылку» поднимает туннель и копирует URL; остановка ссылки закрывает процесс.
- FIFO-очередь с ограничениями длины, размера очереди и сохранением текущего сообщения при очистке ожидающих.
- Реальный Discord voice gateway и PCM AudioSource: 48 kHz stereo / 20 ms frames.
- Микшер фоновой музыки и речи с плавным ducking, отдельной громкостью музыки и голоса.
- FFmpeg-проигрыватель циклической музыки. Музыка хранится в `%LOCALAPPDATA%\\VoiceReaderArmand\\music\\background.mp3`; файл можно заменить, затем нажать «Обновить музыку» — пересборка EXE не нужна.
- Локальный TeraTTSv2 ONNX adapter, подготовка двух стилей и отдельная нормализация чисел, дат, процентов, времени и телефонных номеров.
- Модель загружается в dictionary-only RUAccent-режиме: подготовщик скачивает словари, а не neural RUAccent ONNX графы, и переносит необязательные tokenizer imports внутрь нейронных классов, чтобы не тащить Transformers/Tokenizers/PyTorch в runtime.
- Unit/API тесты и отдельный GitHub Actions workflow для Armand.

## Что ещё не подтверждено и не должно считаться готовым

Это рабочая ветка разработки. Windows EXE собирается через GitHub Actions, а проверка TeraTTS выполняется отдельным inference smoke-test. До релиза всё ещё нужны запуск собранного EXE на пользовательской Windows, подключение к реальному Discord-серверу, проверка звука на реальном голосовом канале и длительный end-to-end тест с музыкой, речью и переподключением. Cloudflare Quick Tunnel предназначен для временного тестового доступа, не является постоянным хостингом. Сервер по умолчанию слушает только \`127.0.0.1\`; не выставляй его в интернет без авторизации.

## Зависимости и размер

Для синтеза используется ONNX Runtime CPU, а не PyTorch/Silero/Transformers. Это сокращает стек по сравнению со старой сборкой, размер EXE измеряется в каждом успешном Windows build workflow; итоговый размер зависит прежде всего от модели и FFmpeg. Скрипт \`tools/prepare_voices.py\` фиксирует ревизию скачанной модели в момент загрузки и проверяет обязательные файлы. Лицензии TeraTTSv2 и RUAccent сохраняются рядом с моделью; перед распространением сборки их условия нужно проверить.

## Разработка

Python 3.11+ и FFmpeg. Из папки \`VoiceReaderArmand\`:

\`\`\`powershell
py -3.11 -m venv .venv
.venv\\Scripts\\activate
python -m pip install -e ".[test,build]"
python -m pytest -q
python tools/prepare_voices.py --voices-dir voices
python tools/prepare_cloudflared.py
\`\`\`

Для Discord задай локальные переменные окружения, токен не добавляй в Git:

- \`ARMAND_DISCORD_TOKEN\`
- \`ARMAND_VOICE_CHANNEL_ID\`
- \`ARMAND_VOICE_STYLE\` (\`ru_m5\` или \`eng_m4\`)
- \`ARMAND_MUSIC_FILE\` (по умолчанию `%LOCALAPPDATA%\\VoiceReaderArmand\\music\\background.mp3`)
- \`ARMAND_MUSIC_VOLUME\`, \`ARMAND_SPEECH_VOLUME\`, \`ARMAND_DUCK_RATIO\`
- \`ARMAND_CLOUDFLARED\` (необязательно, по умолчанию \`bin/cloudflared.exe\` или \`cloudflared\` в PATH)

Cloudflare Quick Tunnel создаёт временный \`trycloudflare.com\` адрес; URL работает только пока запущен процесс \`cloudflared\`. Это тестовый канал, без SLA. Каждый запуск Armand создаёт новую персональную ссылку; любой, кто получит её, сможет пользоваться веб-панелью, поэтому делись ею только с нужными людьми.

Настройки хранятся в `%APPDATA%\\VoiceReaderArmand`, а заменяемая музыка и временные WAV — в `%LOCALAPPDATA%\\VoiceReaderArmand`. Это отделяет изменяемые данные от папки EXE и временной распаковки PyInstaller `_MEIPASS`. Модель и бинарные ресурсы в `_MEIPASS` используются только для чтения.\n\nСборка по spec-файлу: \`pyinstaller --noconfirm --clean build/windows.spec\`. Перед сборкой положи совместимый \`ffmpeg.exe\` в \`bin/ffmpeg.exe\`, при необходимости \`cloudflared.exe\` в \`bin/cloudflared.exe\`, и подготовь модель в \`voices/teratts/\`.

## Разделение модулей

\`config\`, \`queue\`, \`audio\`, \`music\`, \`tts\`, \`discord\`, \`web\`, \`desktop\` — изолированные зоны ответственности. Микшер тестируется отдельно от Discord, а музыка хранится вне исполняемого кода. Это позволяет заменять аудиофайл и настраивать уровни без пересборки.

Windows packaging validation uses PyInstaller archive inspection because the application is built as a one-file executable; TTS models and helper binaries are embedded and extracted at runtime.
