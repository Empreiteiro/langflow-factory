import asyncio
import json

import openai
import pytest
from pydantic import SecretStr

from components.llm.greenpt import GreenPTComponent

# Match the HTTP transport used by the installed OpenAI SDK.
if hasattr(openai, "DefaultHttpx2Client"):
    import httpx2 as httpx
else:
    import httpx


@pytest.mark.parametrize("model", ["deepseek-v4.1-flash-1214", "glm-5.4"])
@pytest.mark.parametrize("key", [" test-key ", SecretStr("test-key")])
def test_chat_endpoint(monkeypatch: pytest.MonkeyPatch, model: str, key: str | SecretStr) -> None:
    async def send(_client: httpx.AsyncClient, request: httpx.Request, **kwargs: object) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://api.greenpt.ai/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == model
        assert body["messages"] == [{"role": "user", "content": "Hello"}]
        choice = {"index": 0, "message": {"role": "assistant", "content": "Hi"}, "finish_reason": "stop"}
        return httpx.Response(
            200,
            request=request,
            json={"id": "test", "object": "chat.completion", "created": 1, "model": model, "choices": [choice]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    component = GreenPTComponent(model=model, api_key=key, input_value="Hello", stream=False)
    assert asyncio.run(component.text_response()).text == "Hi"


def test_stream_and_validation() -> None:
    component = GreenPTComponent(api_key="test-key", stream=True)
    assert component.build_model().streaming
    with pytest.raises(ValueError, match="API key"):
        GreenPTComponent(api_key="   ").build_model()
    with pytest.raises(ValueError, match="model"):
        GreenPTComponent(api_key="test-key", model="unknown").build_model()
