import asyncio

from app.providers import OpenAI
from test_workflows import register, request, wait_for


def test_running_execution_can_be_cancelled_and_cannot_finalize_again(monkeypatch, client):
    async def stalled(*args, **kwargs):
        await asyncio.sleep(60)

    monkeypatch.setattr(OpenAI, "complete", stalled)
    headers = register(client)
    request(client, headers, "PUT", "/providers/openai", json={"api_key": "fixture", "models": ["slow-model"]})
    agent = request(client, headers, "POST", "/agents", 201, json={"name": "Cancellable", "provider": "openai",
        "model": "slow-model", "timeout": 2})
    start = {"agent_id": agent["id"], "case": {"prompt": "Test cancellation."}}
    execution = request(client, headers, "POST", "/executions", 202, json=start)
    path = "/executions/" + execution["id"]
    wait_for(client, headers, path, lambda item: item["status"] == "RUNNING")
    assert request(client, headers, "POST", path + "/cancel")["status"] == "CANCELLED"
    request(client, headers, "POST", path + "/cancel", 409)
    assert request(client, headers, "GET", path)["evaluations"] == []

    timed_out = request(client, headers, "POST", "/executions", 202, json=start)
    detail = wait_for(client, headers, "/traces/" + timed_out["id"], lambda item: item["status"] == "TIMED_OUT")
    assert detail["error"] == "Execution exceeded its timeout"
    assert detail["events"][-1]["type"] == "execution_finalized"
