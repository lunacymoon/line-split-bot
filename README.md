# 💸 line-split-bot: Bill Splitting for LINE Groups

[![CI](https://github.com/lunacymoon/line-split-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/lunacymoon/line-split-bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

> The bot speaks Traditional Chinese: it targets users in Taiwan, where [LINE](https://line.me/) is the dominant messaging app, so commands and replies below are shown exactly as the bot accepts and prints them.

Trips, group dinners, shared rent: the painful part is always working out who owes whom at the end.
Add this bot to a LINE group and everyone logs expenses as they go (in yen, won, or other currencies too), or just snaps a photo of the receipt.
When you're done, type **`結算`** ("settle up") and it settles everyone with the fewest possible transfers. A chart dashboard shows where the money went.

<table>
<tr>
<td width="55%">

```
小明> 幣別 JPY
🤖 ✈️ 出國模式：之後沒寫幣別的帳都當 JPY，
   結算時自動換成 TWD

小明> 記 燒肉 23,400 小華 大偉*2 阿美
🤖 ✅ #5 燒肉 ¥23,400（≈$4,797）
   💳 小明 付款
   👥 小明、小華、大偉、阿美
      （4 人，每人 $959~$1,918）
   💱 1 JPY = 0.2050 TWD

阿美> 📷 [收據照片]
🤖 🧾 辨識到 一蘭拉麵 ¥4,920
   點下面按鈕就會記成大家平分…
   [✅ 記這筆]

小明> 結算
🤖 🧮 結算（11 筆，共 $75,919）
   💸 大偉 → 小明  $17,456
   💸 阿美 → 小華  $9,769
   💸 阿美 → 小明  $6,501
   📈 圖表與明細：https://liff.line.me/…
```

</td>
<td width="45%"><img src="docs/dashboard.jpg" alt="LIFF dashboard: total spend, minimal transfers, per-person balance bar chart, spending by category" width="320"></td>
</tr>
</table>

## Features

| Command | Description |
|---|---|
| `加入` / `加入 小明 小華` | Add yourself (or friends who aren't in the group) to the split |
| `記 午餐 600` | I paid; split evenly among all members |
| `記 午餐 600 小明` | I paid; split between me and 小明 (LINE @mentions work too) |
| `記 晚餐 1200 小明*2 小華` | Split by shares: 小明 had two portions |
| `記 晚餐 1200 付:小明` | 小明 paid; split evenly among everyone |
| `代墊 計程車 300 小明` | I covered 小明's share; I'm not part of the split |
| `記 拉麵 ¥1200`, `記 門票 30 USD` | Foreign currency, converted to NT$ (TWD) at the current rate; **the rate is stored with the expense and never changes afterward** |
| `幣別 JPY` | Travel mode: expenses without a currency default to JPY from now on; `幣別 TWD` switches back |
| 📷 Send a receipt photo | Claude reads the merchant, amount, and currency, and replies with a one-tap button to log it (optional) |
| `帳目` / `刪 3` | List expenses / delete expense #3 |
| `結算` | Work out who pays whom, plus each person's balance |
| `儀表板` | Open the LIFF web dashboard: charts, line items, and adding/deleting expenses right in the page |
| `清帳 確認` | Clear the ledger after settling up (members are kept) |

- Amount parsing is forgiving: `1,200`, `$350+250`, `800元`, `¥1,200`, `12.5USD`, `1200 日圓`
- Each group, multi-person chat, and one-on-one chat has its own ledger
- Remainders that don't divide evenly are absorbed by the payer, so **the shares always add up exactly to the original amount**
- The bot stays quiet during ordinary group chatter and makes no LINE API calls for it; photos that aren't receipts get no reply either

## 30-second demo (no LINE account needed)

```bash
docker compose up
```

Open <http://localhost:8000> to see a sample ledger for a five-day Tokyo trip; the top-right corner lets you switch between participants' views.

To try the chat commands:

```bash
pip install -e .
python -m app.playground     # type "name: message" to simulate a group chat
```

## Architecture

```mermaid
flowchart LR
    subgraph LINE
      G[Group chat] -- webhook + signature --> CB
      L[LIFF dashboard] -- ID token --> API
    end
    CB[/callback/] --> SVC[SplitService]
    API[/api/ledgers/…/] -- verify ID token with LINE<br/>and require ledger membership --> SVC
    CB -- receipt photo --> RC[Claude receipt reading<br/>JSON schema output]
    RC -- one-tap log button --> G
    SVC --> P[parser<br/>text → command]
    SVC --> S[settle<br/>share splitting / minimal transfers]
    SVC --> FX[exchange rates<br/>open.er-api.com, cached]
    SVC --> DB[(SQLite<br/>versioned migrations)]
```

```
app/
├── main.py        # FastAPI, LINE webhook, event dispatch (pluggable Messenger interface)
├── api.py         # dashboard REST API and permission checks
├── auth.py        # LIFF ID token verification (with caching)
├── service.py     # command → ledger operation → reply text / structured summary (LINE-agnostic)
├── parser.py      # pure functions: parse text into commands (amount, currency, shares, payer)
├── settle.py      # pure functions: share splitting, net balances, settlement algorithm
├── rates.py       # exchange rate source and currency aliases
├── receipt.py     # Claude receipt reading (optional)
├── categories.py  # guess a category from the item name
├── store.py       # SQLite storage layer and schema migrations
├── demo.py        # demo ledger
├── playground.py  # terminal simulator
└── static/        # LIFF dashboard (plain HTML/CSS/JS, no build step)
```

### Design highlights

- **Core logic is pure functions**: parsing, splitting, and settlement never touch the network or database, so they are fully unit-testable. LINE, exchange rates, ID token verification, and receipt reading are injected through small interfaces and swapped for fakes in tests.
- **Settlement algorithm**: compute each person's net balance (paid − owed), then greedily have the person who owes the most pay the person who is owed the most, for at most n−1 transfers. (Finding the true minimum number of transfers is NP-hard; greedy is more than good enough for splitting bills among friends.) Tests verify on 30 randomized ledgers that every debt nets to zero.
- **Frozen exchange rates**: the rate at logging time is stored with the expense, so later rate changes can't throw off accounts that have already been reconciled.
- **Dashboard access control**: the link only contains a random ledger code; the backend also verifies the user's ID token with LINE, and only people who have sent the bot a command in that group can view it.
- **Receipt reading never logs on its own**: model output is constrained by a JSON schema, then validated (amount > 0, valid currency). The result is only a suggestion; nothing is logged until the user taps the button, and that button just sends a regular expense command through the same code path.
- **Upgradable database**: migrations use `PRAGMA user_version`, older databases are upgraded automatically on startup, and this is covered by tests.

## Deployment

1. In [LINE Developers](https://developers.line.biz/), create the following under the same Provider:
   - **Messaging API channel**: note the Channel secret and Channel access token, and enable "Allow bot to join group chats"
   - **LINE Login channel**: add a LIFF app with the Endpoint URL set to `https://<your-domain>/liff/` and the `openid` and `profile` scopes checked
2. Copy `.env.example` to `.env` and fill it in. To enable receipt reading, also set `ANTHROPIC_API_KEY`.
3. Deploy the Docker image (Render, Fly.io, Cloud Run, etc.). **Remember to mount a persistent volume at `/srv/data`**:

   ```bash
   docker build -t line-split-bot .
   docker run -p 8000:8000 --env-file .env -v $(pwd)/data:/srv/data line-split-bot
   ```
4. Set the Messaging API Webhook URL to `https://<your-domain>/callback` and turn on Use webhook.

For local development, [ngrok](https://ngrok.com/) can expose `localhost:8000` to LINE.

> Receipt reading sends photos to Anthropic's Claude API for processing, using `claude-opus-5-5` with server-side fallback. If you don't want photos to leave your server, leave `ANTHROPIC_API_KEY` unset to disable the feature entirely.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'          # add .[receipt] for receipt reading (requires Python 3.10+)
pytest
ruff check . && ruff format --check .
DEMO_MODE=true uvicorn app.main:app --reload   # http://localhost:8000
```

## License

MIT
