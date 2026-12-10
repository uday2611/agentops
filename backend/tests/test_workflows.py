import time
from datetime import timedelta

from app.core import Session, now
from app.providers import OpenAI, ProviderError
from app.analytics import monitor


def register(client, email="dev@example.com"):
    session = client.post("/api/v1/auth/register", json={"name": "Dev", "email": email, "password": "testing-password"})
    assert session.status_code == 201, session.text
    headers = {"Authorization": f"Bearer {session.json()['access_token']}"}
    workspace = client.get("/api/v1/workspaces", headers=headers).json()[0]
    return {**headers, "X-Workspace-ID": workspace["id"]}


def request(client, headers, method, path, status=200, **kwargs):
    response = client.request(method, "/api/v1" + path, headers=headers, **kwargs)
    assert response.status_code == status, response.text
    return response.json() if response.content and "application/json" in response.headers.get("content-type", "") else response


def demo_workspace(client, headers):
    demo = request(client, headers, "POST", "/workspaces", 201, json={"name": "Demo", "demo": True})
    return {**headers, "X-Workspace-ID": demo["id"]}


def wait_for(client, headers, path, condition):
    for _ in range(120):
        detail = request(client, headers, "GET", path)
        if condition(detail):
            return detail
        time.sleep(.08)
    raise AssertionError("Asynchronous work did not finish")


def test_auth_rotation_and_isolation(client):
    user = register(client)
    agent = request(client, demo_workspace(client, user), "GET", "/agents")[0]
    assert request(client, user, "GET", f"/agents/{agent['id']}", 404)
    refreshed = request(client, {}, "POST", "/auth/refresh")
    assert request(client, user, "GET", "/profile", 401)
    access = {"Authorization": f"Bearer {refreshed['access_token']}"}
    assert request(client, access, "GET", "/profile")["name"] == "Dev"
    request(client, access, "POST", "/auth/logout", 204)
    request(client, access, "GET", "/profile", 401)
    request(client, {}, "POST", "/auth/login", json={"email": "dev@example.com", "password": "testing-password"})


def test_workspace_membership_and_viewer_permissions(client):
    admin = demo_workspace(client, register(client, "admin@example.com"))
    viewer = register(client, "viewer@example.com")
    shared = {**viewer, "X-Workspace-ID": admin["X-Workspace-ID"]}
    request(client, shared, "GET", "/agents", 404)
    member = request(client, admin, "PUT", "/workspaces/members", json={"email": "viewer@example.com", "role": "viewer"})
    assert len(request(client, shared, "GET", "/agents")) == 3
    request(client, shared, "POST", "/datasets", 403, json={"name": "Unauthorized"})
    request(client, admin, "DELETE", "/workspaces/members/" + member["id"], 204)
    request(client, shared, "GET", "/agents", 404)


def test_demo_agent_trace_and_exports(client):
    headers = demo_workspace(client, register(client))
    agent = request(client, headers, "POST", "/agents", 201, json={
        "name": "Tool tester", "provider": "demo", "model": "demo-grounded", "kind": "tools", "tools": ["calculator"]})
    duplicated = request(client, headers, "POST", f"/agents/{agent['id']}/duplicate", 201)
    request(client, headers, "DELETE", f"/agents/{duplicated['id']}", 204)
    execution = request(client, headers, "POST", "/executions", 202, json={
        "agent_id": agent["id"], "case": {"prompt": "Calculate 7 * 6", "reference": "42",
            "context": ["42"], "expected_tools": [{"tool": "calculator", "arguments": {"expression": "7 * 6"}}]}})
    id = execution["id"]
    with client.websocket_connect(f"/api/v1/ws/executions/{id}") as socket:
        socket.send_json({"token": headers["Authorization"].split()[1], "workspace_id": headers["X-Workspace-ID"]})
        snapshot = socket.receive_json()
        while snapshot["status"] not in {"COMPLETED", "FAILED", "TIMED_OUT"}:
            snapshot = socket.receive_json()
    assert snapshot["status"] == "COMPLETED", snapshot
    assert snapshot["output"] == "42"
    assert snapshot["estimated_cost"] > 0
    assert {item["type"] for item in snapshot["events"]} >= {"request_received", "tool_called", "evaluation_completed"}
    metrics = {item["metric"]: item for item in snapshot["evaluations"][0]["metrics"]}
    assert metrics["tool_accuracy"]["score"] == 1
    assert metrics["hallucination"]["evidence"]

    run = request(client, headers, "GET", "/models/compare")[0]
    detail = wait_for(client, headers, f"/models/compare/{run['id']}", lambda item: item["summary"]["finished"] == 10)
    assert len(detail["models"]) == 2
    for format, content in (("pdf", b"%PDF"), ("csv", b"workspace"), ("json", b"{")):
        response = client.get(f"/api/v1/reports/{run['id']}/download?format={format}", headers=headers)
        assert response.status_code == 200
        assert response.content.startswith(content)
    overview = request(client, headers, "GET", "/analytics/overview")
    assert overview["summary"]["successful"] >= 11


def test_dataset_upload_is_atomic_and_benchmark(client):
    headers = demo_workspace(client, register(client))
    agent = request(client, headers, "GET", "/agents")[0]
    dataset = request(client, headers, "POST", "/datasets", 201, json={"name": "Uploaded cases"})
    path = f"/datasets/{dataset['id']}"
    request(client, headers, "POST", path + "/upload", 422, files={"file": ("cases.jsonl",
        b'{"prompt":"ok"}\n{"unknown":true}')})
    assert request(client, headers, "GET", path)["cases"] == []
    request(client, headers, "POST", path + "/upload", 201, files={"file": ("cases.csv", b"prompt,reference\nCount things,Two\n")})
    assert request(client, headers, "GET", path)["case_count"] == 1
    run = request(client, headers, "POST", "/benchmarks/run", 202,
                  json={"agent_id": agent["id"], "dataset_id": dataset["id"]})
    detail = wait_for(client, headers, f"/benchmarks/{run['id']}", lambda item: item["summary"]["finished"] == 1)
    assert len(detail["results"]) == 1


def test_real_adapter_failure_and_alert(monkeypatch, client):
    async def fail(*_, **__):
        raise ProviderError("Provider returned HTTP 503", True)
    monkeypatch.setattr(OpenAI, "complete", fail)
    headers = register(client)
    configured = request(client, headers, "PUT", "/providers/openai",
        json={"api_key": "fake-test-key", "models": ["mock-model"]})
    assert "api_key" not in configured
    agent = request(client, headers, "POST", "/agents", 201, json={
        "name": "Live", "provider": "openai", "model": "mock-model", "retries": 1})
    rule = request(client, headers, "POST", "/alerts/rules", 201,
                   json={"name": "Outage", "metric": "provider_outage", "threshold": 0})
    execution = request(client, headers, "POST", "/executions", 202,
                       json={"agent_id": agent["id"], "case": {"prompt": "Hello"}})
    detail = wait_for(client, headers, f"/traces/{execution['id']}", lambda row: row["status"] == "FAILED")
    assert detail["estimated_cost"] is None
    assert sum(event["type"] == "model_error" for event in detail["events"]) == 2
    monitor()
    alerts = request(client, headers, "GET", "/alerts")["alerts"]
    assert alerts[0]["rule_id"] == rule["id"]
    request(client, headers, "PATCH", f"/alerts/{alerts[0]['id']}", json={"status": "RESOLVED"})


def test_provider_setup_adds_starters_once(client):
    headers = register(client)
    assert request(client, headers, "GET", "/agents") == []
    body = {"models": ["local-test-model"]}
    request(client, headers, "PUT", "/providers/ollama", json=body)
    agents = request(client, headers, "GET", "/agents")
    assert {agent["name"] for agent in agents} == {
        "Note summarizer", "Action item extractor", "Documentation assistant",
    }
    assert all(agent["model"] == body["models"][0] and agent["sample"]["prompt"] for agent in agents)
    archived, *remaining = agents
    request(client, headers, "DELETE", f"/agents/{archived['id']}", 204)
    request(client, headers, "PUT", "/providers/ollama", json=body)
    assert {agent["id"] for agent in request(client, headers, "GET", "/agents")} == {
        agent["id"] for agent in remaining
    }


def test_model_cost_missing_usage():
    from app.execution import price_for
    from app.models import Execution, Price, Workspace
    with Session.begin() as db:
        workspace = Workspace(name="Prices")
        db.add(workspace)
        db.flush()
        row = Execution(workspace_id=workspace.id, provider="ollama", model="local", started_at=now())
        db.add(Price(workspace_id=workspace.id, provider="ollama", model="local", effective_at=now()-timedelta(days=1),
                     input_per_million=2, output_per_million=4))
        assert price_for(db, row, 1000, 500)[0] == .004
        assert price_for(db, row, None, 500) == (None, None)
