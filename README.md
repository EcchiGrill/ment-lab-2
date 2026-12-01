# ЛР2 — інвентаризація та перевірка контейнерної мережі ЛР1 (Python + SSH)

Скрипт через SSH працює з Linux-хостом, де розгорнуто проєкт ЛР1 (Compose-проєкт `lab1`: proxy → app → db).
У цій роботі хостом із ЛР1 є сама основна система (Arch Linux): підключення йде до sshd на 127.0.0.1.
Для окремої VM достатньо змінити `HostName` у `~/.ssh/config`.

## Підготовка

1. SSH-сервер і ключ:
   ```
   sudo pacman -S openssh
   sudo systemctl enable --now sshd
   ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519          # якщо ключа ще немає
   cat ~/.ssh/id_ed25519.pub >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys
   ListenAddress 127.0.0.1
   PasswordAuthentication no
   KbdInteractiveAuthentication no
   ```
2. Аліас у `~/.ssh/config`:
   ```
   Host lab-host
       HostName 127.0.0.1
       User <твій користувач>
       IdentityFile ~/.ssh/id_ed25519
   ```
   Один раз виконати `ssh lab-host true` і підтвердити ключ хоста (скрипт не підключається до хостів,
   яких немає в `~/.ssh/known_hosts`).
3. Користувач — у групі `docker`, ЛР1 запущено (`docker compose up -d`).
4. Залежності:
   ```
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```

## Запуск

```
python netaudit.py check     --target lab-host                 # docker info / compose version / compose ps
python netaudit.py inventory --target lab-host                 # results/inventory.json, results/report.csv
python netaudit.py monitor   --target lab-host --interval 10   # results/monitoring.csv, Ctrl+C — зупинка
```

Параметри: `--project lab1`, `--proxy-url http://127.0.0.1:8080/` (за замовчуванням береться HostName),
`--out-dir results`, `--allow-publish proxy`, `--pause-between N` (демонстрація зміни стану між опитуваннями).

Коди завершення: 0 — усі перевірки пройдено, 1 — є порушення/відмінності, 2 — вузол недоступний,
3 — помилка команди на хості, 4 — помилка Docker Engine API.

Паролі та приватні ключі в репозиторії не зберігаються: автентифікація — ключем через `~/.ssh/config` або ssh-agent.
