"""Client DeepSeek tối thiểu (tương thích OpenAI). Trả về hàm `llm(prompt) -> str` để tiêm vào các bước.
Có QuotaGuard (số lượt gọi/ngày, lưu bền) để lỗi lặp không đốt tiền.

Tên model cũ `deepseek-chat` / `deepseek-reasoner` đã bị DeepSeek gỡ (24/07/2026); model hiện hành là `deepseek-flash`.
Chế độ suy nghĩ (thinking) của model mới BẬT sẵn và tính tiền token suy nghĩ như output, nên mọi lời gọi ở đây tắt rõ.
"""
from __future__ import annotations
from typing import Callable
import httpx
from .quota import QuotaGuard

URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"


def chat(api_key: str, prompt: str, *, http: httpx.Client, model: str = MODEL, max_tokens: int = 700,
         temperature: float = 0.2, json_mode: bool = True) -> tuple[str, dict]:
    """Một lượt gọi, trả (nội dung, usage). usage là nguyên khối `usage` DeepSeek trả về (để tính tiền thật)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
            "temperature": temperature, "thinking": {"type": "disabled"}}
    if json_mode:       # chế độ JSON đòi chữ "json" trong lời nhắc; viết kịch bản thì phải tắt
        body["response_format"] = {"type": "json_object"}
    r = http.post(URL, headers={"Authorization": f"Bearer {api_key}"}, json=body)
    r.raise_for_status()
    data = r.json()
    return data["choices"][0]["message"]["content"], data.get("usage") or {}


def deepseek_llm(api_key: str, client: httpx.Client | None = None, model: str = MODEL,
                 guard: QuotaGuard | None = None, max_tokens: int = 700,
                 json_mode: bool = True) -> Callable[[str], str]:
    http = client or httpx.Client(timeout=60)

    def call(prompt: str) -> str:
        if guard:
            guard.spend(1)
        return chat(api_key, prompt, http=http, model=model, max_tokens=max_tokens,
                    temperature=0.2 if json_mode else 0.8, json_mode=json_mode)[0]

    return call
