"""Run an example script unchanged, with httpx's network layer replaced by a fake provider.

The SDKs, endofmodel's hooks and the real URLs (api.openai.com, api.anthropic.com,
openrouter.ai) all stay in place; only the bytes on the wire are simulated.

    python fake_api.py path/to/example.py
"""

import json
import os
import runpy
import sys

import httpx

RETIRED = {"gpt-4o-2024-05-13"}
CALLS = []


def _model(request):
    try:
        return json.loads(request.content or b"{}").get("model", "")
    except ValueError:
        return ""


def fake(request, Response=httpx.Response):
    path = request.url.path
    model = _model(request)
    CALLS.append(f"{request.method} {request.url.host}{path} model={model}")
    if model in RETIRED:
        return Response(404, request=request, json={"error": {
            "message": f"The model `{model}` does not exist or you do not have access to it.",
            "type": "invalid_request_error", "code": "model_not_found"}})
    if path.endswith("/chat/completions"):
        return Response(200, request=request, json={
            "id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": model,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "[fake reply]"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    if path.endswith("/responses"):
        return Response(200, request=request, json={
            "id": "resp_1", "object": "response", "created_at": 0, "status": "completed",
            "model": model, "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
            "output": [{"type": "message", "id": "msg_1", "status": "completed",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "[fake reply]",
                                     "annotations": []}]}]})
    if path.endswith("/messages"):
        return Response(200, request=request, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": model,
            "content": [{"type": "text", "text": "[fake reply]"}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}})
    return Response(404, request=request, json={"error": {"message": "unknown path"}})


def _patch(mod):
    def _sync(self, request):
        request.read()
        return fake(request, mod.Response)

    async def _async(self, request):
        await request.aread()
        return fake(request, mod.Response)

    mod.HTTPTransport.handle_request = _sync
    mod.AsyncHTTPTransport.handle_async_request = _async
    return _async


_patch(httpx)
try:  # newer OpenAI / Anthropic SDKs ship their own httpx fork
    import httpx2
    _patch(httpx2)
except ImportError:
    pass
try:  # LiteLLM's async path uses an aiohttp-based transport
    from litellm.llms.custom_httpx import aiohttp_transport as _aio

    async def _aio_handle(self, request):
        await request.aread()
        return fake(request, httpx.Response)

    for _name in dir(_aio):
        _cls = getattr(_aio, _name)
        if isinstance(_cls, type) and hasattr(_cls, "handle_async_request"):
            _cls.handle_async_request = _aio_handle
except ImportError:
    pass

for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.setdefault(key, "sk-fake-for-testing")

script = sys.argv[1]
sys.argv = [script]
try:
    runpy.run_path(script, run_name="__main__")
finally:
    print("\n--- HTTP calls made ---", file=sys.stderr)
    for c in CALLS:
        print(c, file=sys.stderr)
