from __future__ import annotations

from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Messaging API channel
    line_channel_secret: str = ""
    line_channel_access_token: str = ""

    # LIFF 儀表板（LINE Login channel）
    liff_id: str = ""
    line_login_channel_id: str = ""

    database_path: str = "data/ledger.db"
    base_currency: str = "TWD"
    log_level: str = "INFO"

    # 收據辨識：有 ANTHROPIC_API_KEY 且安裝 .[receipt] 才會開啟
    anthropic_api_key: Optional[str] = None
    receipt_in_groups: bool = True

    # 本機展示用：允許用 X-Demo-User header 代替 LINE 登入，並建立示範帳本。正式環境務必關閉！
    demo_mode: bool = False

    def dashboard_url(self, share_token: str) -> Optional[str]:
        if self.liff_id:
            return f"https://liff.line.me/{self.liff_id}?t={share_token}"
        return None
