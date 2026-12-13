# Immortal Zenith Bot

Автоматизатор боёв для **Immortal Zenith: Idle to Ascension** (Windows 11).

## Быстрый старт

### Способ 1 — GitHub Actions (рекомендуется, готовый EXE)
1. Создай публичный репозиторий на GitHub.
2. Загрузи все файлы из проекта.
3. Перейди во вкладку **Actions** → дождись завершения **Build Windows EXE**.
4. Скачай артефакт `ImmortalZenithBot-Windows` → внутри `ImmortalZenithBot.exe`.
5. Запускай.

### Способ 2 — локальный запуск
```bash
pip install -r requirements.txt
python app.py
