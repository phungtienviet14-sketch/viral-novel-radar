import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Cấm mọi kết nối mạng thật trong test; dùng httpx.MockTransport."""
    def blocked(*a, **k):
        raise RuntimeError("test không được gọi mạng thật")
    monkeypatch.setattr(socket.socket, "connect", blocked)
