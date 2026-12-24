# inzhur-mcp

[English](README.md) | [Українська](README.uk.md)

MCP-сервер із доступом лише для читання (read-only) для [Inzhur](https://www.inzhur.reit/), побудований на базі `fastmcp` та `httpx`.

Усі грошові значення в UAH та USD нормалізуються з найменших одиниць API (копійки/центи) у основні грошові одиниці (наприклад, `156442.11` UAH).

## Структура проєкту

```text
src/inzhur_mcp/
├── __init__.py      # Експорти пакета (create_server, main, mcp)
├── __main__.py      # Точка входу `python -m inzhur_mcp`
├── config.py        # Завантаження конфігурації та збереження токенів у .env
├── auth.py          # Допоміжні функції перевірки терміну дії JWT
├── client.py        # Асинхронний InzhurClient із автооновленням токенів і каталогом
├── formatting.py    # Нормалізація одиниць і відповідей каталогу
├── server.py        # Екземпляр FastMCP та read-only інструменти
└── main.py          # Точка входу для сумісності
tests/
└── test_inzhur_mcp.py
```

## Налаштування

Скопіюйте `.env_example` у `.env` в корені проєкту та вкажіть ваш JWT bearer-токен Inzhur (а також опційний `INZHUR_REFRESH_TOKEN` для автоматичного оновлення токена):

```env
INZHUR_TOKEN=eyJ...
INZHUR_REFRESH_TOKEN=...
```

Як працює життєвий цикл токенів:
- Якщо задано `INZHUR_REFRESH_TOKEN` (значення cookie `refreshToken` із браузера на `inzhur.reit`), сервер автоматично оновлює прострочений або майже прострочений JWT через `POST /auth/api/v1/auth/refresh` перед запитом (або при повторі після `401`/`403`) і зберігає оновлені токени назад у `.env`, якщо файл існує.
- Сервер також може стартувати лише з `INZHUR_REFRESH_TOKEN`, а ручні зміни у `.env` на диску підхоплюються автоматично без перезапуску MCP-сервера.
- Явні змінні середовища (наприклад, із блоку `env` вашого MCP-клієнта) мають пріоритет над `.env` під час запуску.

Опційні змінні середовища:
- `INZHUR_REFRESH_TOKEN` (значення cookie для автоматичного оновлення `INZHUR_TOKEN`)
- `INZHUR_API_BASE_URL` (за замовчуванням: `https://api.inzhur.reit`)
- `INZHUR_WEB_BASE_URL` (за замовчуванням: `https://www.inzhur.reit`)
- `INZHUR_TIMEOUT_SECONDS` (за замовчуванням: `15.0`)
- `INZHUR_TOKEN_LEEWAY_SECONDS` (за замовчуванням: `60` — завчасне оновлення за стільки секунд до `exp`)
- `INZHUR_CATALOG_CACHE_TTL_SECONDS` (за замовчуванням: `120` — як довго публічний каталог активів кешується та спільно використовується інструментами; `0` вимикає кеш)
- `INZHUR_PERSIST_TOKENS` (за замовчуванням: `true`, якщо існує `.env` — зберігати оновлені токени у `.env`)
- `INZHUR_ENV_FILE` (опційний явний шлях до `.env`)

## Доступні інструменти

| Інструмент | Ендпоінт | Потрібна авторизація | Опис |
| --- | --- | --- | --- |
| `get_auth_status` | Локально / `.env` | Ні | Неконфіденційний статус терміну дії токена та автооновлення |
| `refresh_auth` | `POST /auth/api/v1/auth/refresh` | Refresh cookie | Примусове оновлення `INZHUR_TOKEN` через `INZHUR_REFRESH_TOKEN` |
| `get_profile_status` | `GET /cms/api/users/me` | Так | Неконфіденційний статус акаунта та прапорці онбордингу |
| `get_broker_account` | `GET /core/api/v1/users/broker-account` | Так | Баланси брокерського рахунку та деталізація (UAH/USD) |
| `get_user_assets` | `GET /core/api/v1/user-assets` | Так | Придбані фонди й облігації, збагачені метаданими каталогу |
| `get_transactions` | `GET /core/api/v1/users/transactions` | Так | Транзакції з клієнтською пагінацією (`page`, `page_size`; API підтримує лише `pageSize`), фільтрами (`asset_id`, `tx_type`, `date_from`, `date_to`) та підсумками (внески, покупки, дивіденди брутто/нетто, податок) |
| `get_aggregated_incomes` | `GET /core/api/v1/users/incomes/aggregated` | Так | Сумарний дохід за останній місяць, квартал, рік та за весь час |
| `get_portfolio_summary` | Core + каталог | Так | Підсумки портфеля, нереалізований P&L (UAH/USD/%), реалізований дохід, розподіл за класами активів, зважена дохідність облігацій |
| `get_upcoming_payouts` | Core + каталог | Так | Хронологічний календар купонів/погашень облігацій та очікуваних дивідендів (`from_date`, `to_date`) |
| `forecast_portfolio` | Core + каталог | Так | Прогноз вартості портфеля та сукупних виплат до `target_date` з урахуванням податків і режиму виплат |
| `list_assets` | `GET /dashboard/_api/assets` | Ні | Каталог фондів та ОВДП із `sort_by` (yield/maturity/price), `min_yield`, `max_maturity_date`, `only_available`, `compact`, `limit` |
| `simulate_investment` | `GET /dashboard/_api/assets` | Ні | Лише читання: скільки одиниць можна купити на `amount_uah`, залишок і очікувані виплати/дохідність |
| `get_asset_details` | `GET /dashboard/_api/assets` | Ні | Детальна інформація про актив за `asset_id`, `isin` або `slug` |

## Промпти та ресурси

| Назва | Тип | Опис |
| --- | --- | --- |
| `portfolio_checkup` | Промпт | Повний чекап: дохідність, розподіл, ризики, виплати на 90 днів |
| `bond_ladder_review` | Промпт | Огляд «драбини» погашень ОВДП та кандидати для заповнення прогалин (`horizon_months`, за замовчуванням 24) |
| `reinvestment_plan` | Промпт | Варіанти реінвестування, пораховані через `simulate_investment` (опційно `amount_uah`) |
| `inzhur://portfolio/snapshot` | Ресурс | Поточний підсумок портфеля у JSON для додавання в контекст |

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
        "INZHUR_TOKEN": "eyJ...",
        "INZHUR_REFRESH_TOKEN": "..."
      }
    }
  }
}
```

Примітки:
- На Windows замініть `/path/to/inzhur-mcp` на абсолютний шлях (наприклад, `C:\\Users\\<user>\\Desktop\\inzhur-mcp`).
- Якщо ви вже зберегли `INZHUR_TOKEN` і `INZHUR_REFRESH_TOKEN` у файлі `.env` у каталозі проєкту (і клієнт запускає команду через `uv --directory ...`), блок `"env"` можна опустити. Явні змінні в `"env"` клієнта мають пріоритет над `.env` при старті (`load_dotenv(override=False)`), а `.env` використовується як резервний варіант і оновлюється після refresh.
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
