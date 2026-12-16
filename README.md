# 💸 LINE 分帳小幫手 line-split-bot

[![CI](https://github.com/lunacymoon/line-split-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/lunacymoon/line-split-bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

出去玩、聚餐、合租，最麻煩的永遠是最後的「誰該付誰多少」。
把這隻 bot 拉進 LINE 群組，大家邊玩邊記（日圓、韓元也行），拍收據就能記帳，
最後打一句 **「結算」**，它會用最少的轉帳筆數幫你們結清，還有圖表儀表板可以看錢都花去哪了。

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
<td width="45%"><img src="docs/dashboard.jpg" alt="LIFF 儀表板：總花費、最少轉帳、每人收支長條圖、花費分類" width="320"></td>
</tr>
</table>

## 功能

| 指令 | 說明 |
|---|---|
| `加入` / `加入 小明 小華` | 把自己（或不在群組裡的朋友）加入分帳名單 |
| `記 午餐 600` | 我付的，全部成員平分 |
| `記 午餐 600 小明` | 我付的，我跟小明平分（支援 LINE 的 @提及） |
| `記 晚餐 1200 小明*2 小華` | 依份數分：小明吃兩份 |
| `記 晚餐 1200 付:小明` | 小明付的，全部平分 |
| `代墊 計程車 300 小明` | 我幫小明付，我自己不分攤 |
| `記 拉麵 ¥1200`、`記 門票 30 USD` | 外幣，用當下匯率換成台幣，**匯率跟著帳目存下來不再變動** |
| `幣別 JPY` | 出國模式：之後沒寫幣別的帳都當日圓；`幣別 TWD` 切回 |
| 📷 傳收據照片 | Claude 讀出店名、金額、幣別，回覆一鍵記帳按鈕（選用） |
| `帳目` / `刪 3` | 列出帳目 / 刪除第 3 筆 |
| `結算` | 算出誰該付誰、每人收支 |
| `儀表板` | 打開 LIFF 網頁：圖表、明細、直接在網頁上記帳刪帳 |
| `清帳 確認` | 結清後清空帳目（成員保留） |

- 金額寫法很寬鬆：`1,200`、`$350+250`、`800元`、`¥1,200`、`12.5USD`、`1200 日圓`
- 每個群組 / 聊天室 / 一對一各自一本帳
- 除不盡的零頭由付款人吸收，**每筆分攤加總永遠等於原金額**
- 群組閒聊時 bot 保持安靜，也不會為了閒聊去呼叫 LINE API；不是收據的照片也不會回話

## 30 秒試玩（不需要 LINE 帳號）

```bash
docker compose up
```

打開 <http://localhost:8000>，會看到一本「東京五天四夜」的示範帳本，右上角可以切換成不同人的視角。

想試聊天指令：

```bash
pip install -e .
python -m app.playground     # 輸入「名字: 訊息」模擬群組對話
```

## 架構

```mermaid
flowchart LR
    subgraph LINE
      G[群組聊天] -- webhook + 簽章 --> CB
      L[LIFF 儀表板] -- ID token --> API
    end
    CB[/callback/] --> SVC[SplitService]
    API[/api/ledgers/…/] -- 向 LINE 驗證 ID token<br/>且必須是帳本成員 --> SVC
    CB -- 收據照片 --> RC[Claude 收據辨識<br/>JSON schema 輸出]
    RC -- 一鍵記帳按鈕 --> G
    SVC --> P[parser<br/>文字 → 指令]
    SVC --> S[settle<br/>份數分攤 / 最少轉帳]
    SVC --> FX[匯率<br/>open.er-api.com 快取]
    SVC --> DB[(SQLite<br/>版本化 migration)]
```

```
app/
├── main.py        # FastAPI、LINE webhook、事件分派（可替換的 Messenger 介面）
├── api.py         # 儀表板 REST API 與權限檢查
├── auth.py        # LIFF ID token 驗證（含快取）
├── service.py     # 指令 → 帳本操作 → 回覆文字 / 結構化摘要（與 LINE 無關）
├── parser.py      # 純函式：文字解析成指令（金額、幣別、份數、付款人）
├── settle.py      # 純函式：份數分攤、淨額、結算演算法
├── rates.py       # 匯率來源與幣別別名
├── receipt.py     # Claude 收據辨識（選用）
├── categories.py  # 依項目名稱猜分類
├── store.py       # SQLite 儲存層與 schema 遷移
├── demo.py        # 示範帳本
├── playground.py  # 終端機模擬器
└── static/        # LIFF 儀表板（純 HTML/CSS/JS，不需建置）
```

### 設計重點

- **核心邏輯都是純函式**：解析、分攤、結算不碰網路與資料庫，可以完整單元測試；LINE、匯率、ID token 驗證、收據辨識都透過小介面注入，測試時換成假物件。
- **結算演算法**：先算每人淨額（付出 − 應付），再用貪婪法讓「欠最多的人」付給「被欠最多的人」，最多 n−1 筆轉帳。（求絕對最少筆數是 NP-hard，朋友分帳用貪婪法已經非常夠用。）測試用 30 組隨機帳本驗證每筆債務都會歸零。
- **匯率凍結**：記帳當下的匯率跟著帳目存下來，之後匯率變動不會讓已經對好的帳跑掉。
- **儀表板權限**：連結裡只有一組隨機的帳本代碼；後端還會向 LINE 驗證使用者的 ID token，而且只有曾在該群組對 bot 下過指令的人能看。
- **收據辨識不亂記帳**：模型輸出用 JSON schema 限制格式，再驗證金額 > 0、幣別合法；結果只是「建議」，要使用者按按鈕才會記，而按鈕送出的就是一般的記帳指令，走同一條流程。
- **資料庫可升級**：用 `PRAGMA user_version` 做 migration，舊版資料庫啟動時自動升級，有測試覆蓋。

## 部署

1. 在 [LINE Developers](https://developers.line.biz/) 同一個 Provider 底下建立：
   - **Messaging API channel**：記下 Channel secret、Channel access token，開啟「允許加入群組」
   - **LINE Login channel**：新增一個 LIFF app，Endpoint URL 設成 `https://<你的網域>/liff/`，Scope 勾 `openid`、`profile`
2. 複製 `.env.example` 成 `.env` 並填好。要開收據辨識，再填 `ANTHROPIC_API_KEY`。
3. 部署 Docker image（Render、Fly.io、Cloud Run…皆可），**記得掛持久磁碟給 `/srv/data`**：

   ```bash
   docker build -t line-split-bot .
   docker run -p 8000:8000 --env-file .env -v $(pwd)/data:/srv/data line-split-bot
   ```
4. Messaging API 的 Webhook URL 設成 `https://<你的網域>/callback`，開啟 Use webhook。

本機開發可以用 [ngrok](https://ngrok.com/) 把 `localhost:8000` 暴露給 LINE。

> 收據辨識會把照片傳給 Anthropic 的 Claude API 處理，並以 `claude-opus-5-5` 搭配伺服器端 fallback 執行。若不希望照片離開你的伺服器，不設定 `ANTHROPIC_API_KEY` 即可完全關閉。

## 開發

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'          # 收據辨識另外加 .[receipt]（需 Python 3.10+）
pytest
ruff check . && ruff format --check .
DEMO_MODE=true uvicorn app.main:app --reload   # http://localhost:8000
```

## License

MIT
