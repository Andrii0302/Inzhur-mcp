# inzhur-mcp

[English](README.md) | [Українська](README.uk.md)

MCP-сервер із доступом лише для читання (read-only) для [Inzhur](https://www.inzhur.reit/), побудований на базі `fastmcp` та `httpx`.

Усі грошові значення в UAH та USD нормалізуються з найменших одиниць API (копійки/центи) у основні грошові одиниці (наприклад, `156442.11` UAH).

## Структура проєкту

```text
src/inzhur_mcp/
├── __init__.py      # Експорти пакета (create_server, main, mcp)
├── __main__.py      # Точка входу `python -m inzhur_mcp`
├── config.py        # Завантаження конфігурації (.env / INZHUR_TOKEN)
├── client.py        # Асинхронний InzhurClient для api.inzhur.reit та www.inzhur.reit
├── formatting.py    # Нормалізація одиниць і відповідей каталогу
├── server.py        # Екземпляр FastMCP та read-only інструменти
└── main.py          # Точка входу для сумісності
tests/
└── test_inzhur_mcp.py
```

## Налаштування

Скопіюйте `.env_example` у `.env` в корені проєкту та вкажіть ваш JWT bearer-токен Inzhur:

```env
INZHUR_TOKEN=eyJ...
```

Опційні змінні середовища:
- `INZHUR_API_BASE_URL` (за замовчуванням: `https://api.inzhur.reit`)
- `INZHUR_WEB_BASE_URL` (за замовчуванням: `https://www.inzhur.reit`)
- `INZHUR_TIMEOUT_SECONDS` (за замовчуванням: `15.0`)

## Доступні інструменти

| Інструмент | Ендпоінт | Потрібна авторизація | Опис |
| --- | --- | --- | --- |
| `get_profile_status` | `GET /cms/api/users/me` | Так | Неконфіденційний статус акаунта та прапорці онбордингу |
| `get_broker_account` | `GET /core/api/v1/users/broker-account` | Так | Баланси брокерського рахунку та деталізація (UAH/USD) |
| `get_user_assets` | `GET /core/api/v1/user-assets` | Так | Придбані фонди й облігації, збагачені метаданими каталогу |
| `get_transactions` | `GET /core/api/v1/users/transactions` | Так | Історія транзакцій із пагінацією (`page_size`, опційно `page`) |
| `get_aggregated_incomes` | `GET /core/api/v1/users/incomes/aggregated` | Так | Сумарний дохід за останній місяць, квартал, рік та за весь час |
| `list_assets` | `GET /dashboard/_api/assets` | Ні | Фільтрований каталог фондів Inzhur та ОВДП |
| `get_asset_details` | `GET /dashboard/_api/assets` | Ні | Детальна інформація про актив за `asset_id`, `isin` або `slug` |

## Підключення до MCP-клієнта (Harness)

Сервер працює через **stdio**. Спочатку встановіть залежності в корені проєкту:

```powershell
uv sync
```

### Стандартна конфігурація `mcpServers` (Antigravity, Claude Desktop, Cursor, Windsurf тощо)

Додайте наступний блок у файл конфігурації MCP вашого клієнта (наприклад, `mcp_config.json`, `claude_desktop_config.json` або `~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "inzhur-readonly": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/inzhur-mcp",
        "run",
        "inzhur-mcp"
      ],
      "env": {
        "INZHUR_TOKEN": "eyJ..."
      }
    }
  }
}
```

Примітки:
- На Windows замініть `/path/to/inzhur-mcp` на абсолютний шлях (наприклад, `C:\\Users\\<user>\\Desktop\\inzhur-mcp`).
- Якщо ви вже зберегли `INZHUR_TOKEN` у файлі `.env` у каталозі проєкту (і клієнт запускає команду через `uv --directory ...`), блок `"env"` можна опустити. Майте на увазі, що `load_dotenv(override=True)` надає перевагу значенням із `.env` у робочій директорії над змінними середовища процесу.
- Якщо `uv` не знайдено у `PATH` клієнта, вкажіть повний шлях до виконуваного файлу `uv` (наприклад, `C:\\Users\\<user>\\.local\\bin\\uv.exe` або `~/.local/bin/uv`) або запускайте напряму Python із віртуального середовища проєкту:

```json
{
  "mcpServers": {
    "inzhur-readonly": {
      "command": "/path/to/inzhur-mcp/.venv/bin/python",
      "args": ["-m", "inzhur_mcp"],
      "env": {
        "INZHUR_TOKEN": "eyJ..."
      }
    }
  }
}
```

*(На Windows використовуйте `C:\\path\\to\\inzhur-mcp\\.venv\\Scripts\\python.exe`.)*

### VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "inzhur-readonly": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "--directory",
        "${workspaceFolder}",
        "run",
        "inzhur-mcp"
      ],
      "env": {
        "INZHUR_TOKEN": "${input:inzhur_token}"
      }
    }
  },
  "inputs": [
    {
      "id": "inzhur_token",
      "type": "promptString",
      "description": "Inzhur JWT bearer token",
      "password": true
    }
  ]
}
```

### Claude Code CLI

```bash
claude mcp add inzhur-readonly -e INZHUR_TOKEN=eyJ... -- uv --directory /path/to/inzhur-mcp run inzhur-mcp
```

Після додавання конфігурації перезапустіть або оновіть MCP-сервери у вашому клієнті та переконайтеся, що інструмент на кшталт `list_assets` або `get_broker_account` доступний.

## Запуск вручну

```powershell
uv run inzhur-mcp
```

Або через Python-модуль:

```powershell
uv run python -m inzhur_mcp
```

## Тестування

```powershell
uv run python -m unittest discover -s tests -v
```
