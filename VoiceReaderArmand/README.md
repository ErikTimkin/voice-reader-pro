# Voice Reader Armand

Voice Reader Armand — отдельное Windows-приложение для отправки текста в Discord voice channel с локальной озвучкой TeraTTSv2 и непрерывной фоновой музыкой.

Проект расположен в `VoiceReaderArmand/`. Он не импортирует, не заменяет и не редактирует старый пакет `voice_reader`.

## Что реализовано

- Отдельное desktop-приложение на Tkinter с запуском и остановкой сервисов, статусом, журналом и копированием логов.
- Настройки Discord: bot token хранится через Windows Credential Manager (Keyring), ID голосового канала и голосовой профиль — в пользовательском конфиге.
- Локальная веб-панель: отправка текста по Enter, выбор TTS-профиля, очередь, очистка ожидающих сообщений и настройки громкости.
- Временная защищённая публичная ссылка через Cloudflare Quick Tunnel. Ссылка действует, пока запущены приложение и туннель.
- FIFO-очередь с ограничениями длины сообщения и числа ожидающих элементов.
- Локальная TeraTTSv2 на ONNX Runtime CPU: профили `ru_m5` и `eng_m4`.
- Нормализация чисел, дат, процентов, времени и телефонных номеров перед синтезом.
- PCM-микшер 48 kHz stereo / 20 ms frames с независимой громкостью музыки и речи и плавным ducking.
- FFmpeg loop playback. Музыку можно заменить без пересборки EXE.
- Отдельные тесты очереди, API, авторизации, настроек, микшера, управления FFmpeg-процессом и остановки runtime при ошибке старта.

## Проверки GitHub Actions

Windows workflow выполняет:

1. Unit/API-тесты и проверку Python-исходников.
2. Проверку FFmpeg и кодирования Opus.
3. Реальное декодирование и чтение циклического PCM-потока FFmpeg.
4. Загрузку SHA256-проверенного Cloudflare Quick Tunnel binary.
5. Загрузку TeraTTSv2 и проверку обязательных файлов модели.
6. Реальную генерацию WAV для обоих профилей TTS с проверкой формата и измерением времени загрузки модели и синтеза.
7. Сборку one-file EXE и проверку наличия модели, FFmpeg и cloudflared внутри PyInstaller-архива.

WAV-примеры двух TTS-профилей публикуются отдельным небольшим GitHub artifact с именем `VoiceReaderArmand-TTS-smoke-samples`, отдельно от большого EXE.

**Важно:** успешные CI-тесты и проверка архива не равны полноценному тесту на реальном Discord-сервере. До релиза всё ещё требуется запуск EXE на пользовательской Windows, подключение реального Discord-бота к голосовому каналу, прослушивание речи вместе с музыкой, проверка переподключения и длительной сессии. CI не подтверждает качество голоса на слух и не доказывает 24/7 стабильность.

Cloudflare Quick Tunnel — временный тестовый доступ, а не постоянный хостинг. Любой, кто получит персональную ссылку, сможет отправлять текст в приложение; делись ею только с доверенными людьми.

## Пути и пользовательские данные

- Настройки: `%APPDATA%\\VoiceReaderArmand\\settings.json`.
- Музыка по умолчанию: `%LOCALAPPDATA%\\VoiceReaderArmand\\music\\background.mp3`.
- Временные WAV: `%LOCALAPPDATA%\\VoiceReaderArmand\\generated\\`.
- Discord token: Windows Credential Manager через Keyring, не JSON и не Git.
- Модель и встроенные бинарные ресурсы PyInstaller: `_MEIPASS`, только для чтения.

Изменяемые файлы хранятся в пользовательской папке, а не рядом с EXE и не во временной папке распаковки PyInstaller. Кнопка «Папка музыки» открывает папку, куда нужно положить `background.mp3`.

## Разработка и сборка

Требуется Python 3.11+ и FFmpeg. Из каталога `VoiceReaderArmand/`:

```powershell
py -3.11 -m venv .venv
.venv\\Scripts\\activate
python -m pip install -e ".[test,build]"
python -m pytest -q
python tools/prepare_cloudflared.py
python tools/prepare_voices.py --voices-dir voices
python tools/smoke_test_audio.py --ffmpeg bin/ffmpeg.exe
python tools/smoke_test_tts.py
pyinstaller --noconfirm --clean build/windows.spec
```

Windows build workflow автоматически подготавливает FFmpeg, SHA256-pinned cloudflared и TeraTTSv2 перед сборкой.

## Переменные окружения

- `ARMAND_DISCORD_TOKEN` — токен бота (для локальной разработки; в релизе используй окно настроек).
- `ARMAND_VOICE_CHANNEL_ID` — ID голосового канала.
- `ARMAND_VOICE_STYLE` — `ru_m5` или `eng_m4`.
- `ARMAND_MUSIC_FILE` — альтернативный путь к музыкальному файлу.
- `ARMAND_MUSIC_VOLUME`, `ARMAND_SPEECH_VOLUME`, `ARMAND_DUCK_RATIO` — начальные уровни звука.
- `ARMAND_CLOUDFLARED` — альтернативный путь к cloudflared.

По умолчанию веб-сервер слушает только `127.0.0.1`. Не открывай его напрямую в интернет без авторизации.

## Разделение со старым проектом

Все изменения Armand должны оставаться в `VoiceReaderArmand/` и в отдельных Armand workflow-файлах. Не изменяй старый Voice Reader Pro, `stable-text-tts`, `main`, старые голоса и сборку 348.
