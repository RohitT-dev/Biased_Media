import httpx
import pytest

from nazariya_core.llm import ollama


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("192.168.1.50", "http://192.168.1.50:11434/v1"),
        (" 192.168.1.50:11500 ", "http://192.168.1.50:11500/v1"),
        ("http://gpu-pc.local:11434/v1/", "http://gpu-pc.local:11434/v1"),
        ("https://ollama.example.org", "https://ollama.example.org/v1"),
        ("[fe80::1]:11434", "http://[fe80::1]:11434/v1"),
    ],
)
def test_normalize_base_url(address: str, expected: str) -> None:
    assert ollama.normalize_base_url(address) == expected


@pytest.mark.parametrize("address", ["", "ftp://x", "http://u:p@host", "http://host/api", "http://host:99999"])
def test_normalize_rejects(address: str) -> None:
    with pytest.raises(ollama.OllamaError):
        ollama.normalize_base_url(address)


async def test_list_models() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": "qwen3:4b", "size": 2_500_000_000,
                 "details": {"family": "qwen3", "parameter_size": "4.0B"}},
                {"name": "bge-m3:latest", "size": 1_200_000_000, "details": {"family": "bert"}},
            ]})
        return httpx.Response(200, json={"version": "0.12.0"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        info = await ollama.list_models(client, "http://10.0.0.5:11434/v1")
    assert info["version"] == "0.12.0"
    assert [m["name"] for m in info["models"]] == ["bge-m3:latest", "qwen3:4b"]
    assert info["models"][0]["is_embedding"] and not info["models"][1]["is_embedding"]


async def test_list_models_unreachable() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ollama.OllamaError, match="OLLAMA_HOST"):
            await ollama.list_models(client, "http://10.0.0.5:11434/v1")


@pytest.mark.parametrize(
    "url", ["http://192.168.1.50:11434/v1", "http://10.0.0.5:11434/v1", "http://127.0.0.1:11434/v1",
            "http://100.101.102.103:11434/v1", "http://[fd00::5]:11434/v1"],
)
def test_ensure_lan_allows_private(url: str) -> None:
    ollama.ensure_lan(url)


@pytest.mark.parametrize(
    "url", ["http://169.254.169.254/v1", "http://8.8.8.8:11434/v1", "http://0.0.0.0:11434/v1",
            "http://[::ffff:169.254.169.254]/v1", "http://gpu-pc.lan:11434/v1", "http://evil.example/v1"],
)
def test_ensure_lan_blocks_public_and_metadata(url: str) -> None:
    with pytest.raises(ollama.OllamaError):
        ollama.ensure_lan(url)


async def test_list_models_refuses_public_host() -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ollama.OllamaError, match="local network"):
            await ollama.list_models(client, "http://1.1.1.1:11434/v1")
