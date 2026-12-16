"""儀表板身分驗證：前端用 LIFF 拿到 ID token，後端向 LINE 驗證後得到 user id。"""

from __future__ import annotations

import hashlib
import time
from typing import Dict, Optional, Protocol, Tuple

import httpx

VERIFY_URL = "https://api.line.me/oauth2/v2.1/verify"


class AuthError(Exception):
    pass


class TokenVerifier(Protocol):
    async def verify(self, id_token: str) -> str:
        """回傳 LINE user id；無效則丟 AuthError。"""
        ...


class LineIdTokenVerifier:
    """呼叫 LINE 官方驗證端點，並快取到 token 到期為止（避免每個 API 請求都打 LINE）。"""

    def __init__(self, channel_id: str, timeout: float = 5.0) -> None:
        self.channel_id = channel_id
        self.timeout = timeout
        self._cache: Dict[str, Tuple[float, str]] = {}

    async def verify(self, id_token: str) -> str:
        key = hashlib.sha256(id_token.encode()).hexdigest()
        hit = self._cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(VERIFY_URL, data={"id_token": id_token, "client_id": self.channel_id})
        except httpx.HTTPError as exc:
            raise AuthError("無法連線到 LINE 驗證") from exc
        if resp.status_code != 200:
            raise AuthError("登入已過期，請重新打開儀表板")
        data = resp.json()
        user_id = str(data.get("sub", ""))
        if not user_id:
            raise AuthError("無效的身分")
        self._cache[key] = (float(data.get("exp", time.time() + 300)), user_id)
        if len(self._cache) > 5000:  # 簡單防止無限成長
            now = time.time()
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
        return user_id


class StaticVerifier:
    """測試用：token 就是 user id。"""

    def __init__(self, valid: Optional[Dict[str, str]] = None) -> None:
        self.valid = valid or {}

    async def verify(self, id_token: str) -> str:
        if id_token not in self.valid:
            raise AuthError("invalid token")
        return self.valid[id_token]
