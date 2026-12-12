"""扩散模型客户端纯函数回归: 尺寸映射 / URL 编码 / multipart 构造 / provider 探测。

这些函数不发网络请求, 但直接决定请求体是否被服务端接受; 旧实现 multipart
结束分隔符前多了一个 CRLF (严格解析器会看到空 part)。
"""
from __future__ import annotations

from tuan_cli.media.diffusion_client import (
    DiffusionClient,
    _build_multipart,
    _nearest_openai_size,
    _urlenc,
    detect_provider,
)


def test_nearest_openai_size_snaps_to_supported():
    assert _nearest_openai_size(1024, 1024) == "1024x1024"
    assert _nearest_openai_size(1000, 1000) == "1024x1024"
    assert _nearest_openai_size(1500, 1000) == "1536x1024"
    assert _nearest_openai_size(1000, 1500) == "1024x1536"
    assert _nearest_openai_size(1800, 1000) == "1792x1024"
    assert _nearest_openai_size(0, 0) == "1024x1024"


def test_urlenc_escapes_reserved_chars():
    assert _urlenc("a b") == "a%20b"
    assert _urlenc("a/b?c=d") == "a%2Fb%3Fc%3Dd"
    assert _urlenc("青小团") == "%E9%9D%92%E5%B0%8F%E5%9B%A2"


def test_multipart_structure():
    body, ctype = _build_multipart(
        {"prompt": "a cat", "steps": "20"},
        "init_image", "img.png", b"\x89PNG\r\n\x1a\n", "image/png",
    )
    assert ctype.startswith("multipart/form-data; boundary=")
    boundary = ctype.split("boundary=", 1)[1].encode()
    assert body.startswith(b"--" + boundary)
    assert body.endswith(b"--" + boundary + b"--\r\n")
    # 结束分隔符紧跟文件内容的 CRLF, 不允许出现空 part
    assert b"\r\n\r\n--" + boundary + b"--" not in body
    assert b'name="prompt"' in body and b"a cat" in body
    assert b'name="init_image"; filename="img.png"' in body
    assert b"Content-Type: image/png" in body


def test_detect_provider_prefer_wins(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert detect_provider("stability") == "stability"


def test_detect_provider_env_order(monkeypatch):
    for k in ("TOGETHER_API_KEY", "STABILITY_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    assert detect_provider() == ""
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert detect_provider() == "openai"
    monkeypatch.setenv("STABILITY_API_KEY", "x")
    assert detect_provider() == "stability"
    monkeypatch.setenv("TOGETHER_API_KEY", "x")
    assert detect_provider() == "together"


def test_text_to_image_without_key_returns_error_dict(monkeypatch):
    for k in ("TOGETHER_API_KEY", "STABILITY_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    out = DiffusionClient().text_to_image("", "m", "p")
    assert "error" in out and "provider" in out["error"]
