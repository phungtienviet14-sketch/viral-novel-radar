"""Client DeepSeek tối thiểu (tương thích OpenAI). Trả về hàm `llm(prompt) -> str` để tiêm vào các bước.
Có QuotaGuard (số lượt gọi/ngày, lưu bền) để lỗi lặp không đốt tiền."""
from __future__ import annotations
from typing import Callable
import httpx
from .quota import QuotaGuard

URL = "https://api.deepseek.com/chat/completions"


def deepseek_llm(api_key: str, client: httpx.Client | None = None, model: str = "deepseek-chat",
                 guard: QuotaGuard | None = None, max_tokens: int = 700,
                 json_mode: bool = True) -> Callable[[str], str]:
    http = client or httpx.Client(timeout=60)

    def call(prompt: str) -> str:
        if guard:
            guard.spend(1)
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                "temperature": 0.2 if json_mode else 0.8}
        if json_mode:       # chế độ JSON đòi chữ "json" trong lời nhắc; viết kịch bản thì phải tắt
            body["response_format"] = {"type": "json_object"}
        r = http.post(URL, headers={"Authorization": f"Bearer {api_key}"}, json=body)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    return call
