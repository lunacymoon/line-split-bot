"""不用 LINE 帳號也能玩：在終端機模擬群組對話。

python -m app.playground
> 小明: 加入
> 小華: 記 火鍋 1200
"""

from __future__ import annotations

from app.rates import OpenExchangeRates
from app.service import HELP_TEXT, SplitService
from app.store import LedgerStore


def main() -> None:
    service = SplitService(LedgerStore(":memory:"), OpenExchangeRates())
    print("🧪 分帳小幫手 playground — 輸入「名字: 訊息」，Ctrl-D 離開\n")
    print(HELP_TEXT, "\n")
    speaker = "我"
    while True:
        try:
            line = input(f"{speaker}> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        for sep in (":", "："):
            if sep in line:
                name, text = line.split(sep, 1)
                if name.strip() and " " not in name.strip():
                    speaker, line = name.strip(), text.strip()
                break
        reply = service.handle("playground", speaker, line)
        if reply:
            print("🤖", reply.replace("\n", "\n   "), "\n")


if __name__ == "__main__":
    main()
