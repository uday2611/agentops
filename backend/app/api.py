import asyncio
import csv
import io
import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import Field, ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from .core import aware, cipher, notify_execution, now, redis_client
from .evaluators import calculate, store_evaluation
from .execution import TERMINAL, enqueue, event
from .models import (Agent, AgentVersion, Benchmark, Dataset, Evaluation, Execution, ExecutionEvent, ModelConfiguration,
                     Price, Provider, Result, Score, TestCase, ToolCall)
from .providers import adapter
from .schemas import AgentConfig, BenchmarkInput, CaseInput, DatasetInput, EvaluationConfig, ExecuteInput, Input, Name, ProviderInput
from .security import DB, WorkspaceAccess, audit, can_write, owner, scoped
from .starters import seed_starters, starter_sample

router = APIRouter()
PAGE_LIMIT = Query(100, ge=1, le=500)
PAGE_OFFSET = Query(0, ge=0)


def show(row, *fields):
    return {key: getattr(row, key) for key in ("id", "created_at", *fields)}


def agent_payload(agent):
    sample = starter_sample(agent)
    return {**agent.config, **show(agent, "revision"), **({"sample": sample} if sample else {})}


def execution_payload(row):
    return show(row, "agent_id", "correlation_id", "status", "provider", "model", "case", "output", "error",
                "started_at", "finished_at", "latency_ms", "input_tokens", "output_tokens", "estimated_cost")


def evaluation_payload(db, item):
    scores = db.scalars(select(Score).where(Score.evaluation_id == item.id).order_by(Score.metric))
    return {**show(item, "execution_id", "score", "passed", "config"),
            "metrics": [show(score, "metric", "score", "explanation", "method", "evidence") for score in scores]}


def agent_in(db, workspace_id, id):
    item = scoped(db, Agent, workspace_id, id)
    if item.archived:
        raise HTTPException(404, "Agent not found")
    return item


def validate_config(db, workspace, config):
    adapter(db, workspace, config.provider, config.model)
    if config.dataset_id:
        scoped(db, Dataset, workspace.id, config.dataset_id)
    validate_evaluation(db, workspace, config.evaluation)


def validate_evaluation(db, workspace, config):
    for choice in (config.judge, config.embedding):
        if choice:
            if choice.provider == "demo":
                raise HTTPException(422, "Demo models do not support judging or embeddings")
            adapter(db, workspace, choice.provider, choice.model)


def new_agent(db, workspace_id, config, *, id=None):
    item = Agent(id=id, workspace_id=workspace_id, name=config.name, config=config.model_dump())
    db.add(item)
    db.flush()
    db.add(AgentVersion(workspace_id=workspace_id, agent_id=item.id, revision=1, config=item.config))
    return item


def signal_worker():
    client = redis_client()
    if client:
        try:
            client.publish("agentops:jobs", "queued")
        except Exception:
            pass  # The worker also polls the durable queue.


@router.get("/providers")
def providers(db: DB, access: WorkspaceAccess):
    workspace = access[0]
    if workspace.demo:
        return [{"provider": "demo", "models": ["demo-grounded", "demo-baseline"], "configured": True}]
    rows = db.scalars(select(Provider).where(Provider.workspace_id == workspace.id))
    return [{"provider": row.provider, "models": row.models, "configured": row.provider == "ollama" or bool(row.encrypted_key)}
            for row in rows]


@router.put("/providers/{provider}")
def configure_provider(provider: Literal["openai", "gemini", "ollama"], body: ProviderInput, db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    if workspace.demo:
        raise HTTPException(422, "Provider credentials belong in a live workspace")
    record = db.scalar(select(Provider).where(Provider.workspace_id == workspace.id, Provider.provider == provider))
    if record is None:
        record = Provider(workspace_id=workspace.id, provider=provider)
        db.add(record)
    if provider != "ollama" and body.api_key:
        record.encrypted_key = cipher().encrypt(body.api_key.encode())
    if provider != "ollama" and not record.encrypted_key:
        raise HTTPException(422, "Provide an API key")
    record.models = list(dict.fromkeys(body.models))
    db.execute(delete(ModelConfiguration).where(ModelConfiguration.workspace_id == workspace.id,
                                                 ModelConfiguration.provider == provider))
    db.add_all(ModelConfiguration(workspace_id=workspace.id, provider=provider, model=model) for model in record.models)
    if record.models:
        seed_starters(db, workspace.id, provider, record.models[0])
    audit(db, access, "provider.configured", provider)
    db.commit()
    return {"provider": provider, "models": record.models, "configured": True}


@router.delete("/providers/{provider}", status_code=204)
def remove_provider(provider: str, db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    for cls in (Provider, ModelConfiguration):
        db.execute(delete(cls).where(cls.workspace_id == workspace.id, cls.provider == provider))
    audit(db, access, "provider.removed", provider)
    db.commit()


@router.get("/agents")
def agents(db: DB, access: WorkspaceAccess, limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    rows = db.scalars(select(Agent).where(Agent.workspace_id == access[0].id, Agent.archived.is_(False))
                      .order_by(Agent.created_at.desc()).offset(offset).limit(limit))
    return [agent_payload(item) for item in rows]


@router.post("/agents", status_code=201)
def create_agent(body: AgentConfig, db: DB, access: WorkspaceAccess):
    workspace = can_write(access)
    validate_config(db, workspace, body)
    item = new_agent(db, workspace.id, body)
    audit(db, access, "agent.created", item.id)
    db.commit()
    return agent_payload(item)


@router.get("/agents/{id}")
def get_agent(id: str, db: DB, access: WorkspaceAccess):
    return agent_payload(agent_in(db, access[0].id, id))


@router.put("/agents/{id}")
def update_agent(id: str, body: AgentConfig, db: DB, access: WorkspaceAccess):
    workspace = can_write(access)
    validate_config(db, workspace, body)
    item = db.scalar(select(Agent).where(Agent.id == id, Agent.workspace_id == workspace.id,
                                        Agent.archived.is_(False)).with_for_update())
    if item is None:
        raise HTTPException(404, "Agent not found")
    item.name, item.config, item.revision = body.name, body.model_dump(), item.revision + 1
    db.add(AgentVersion(workspace_id=workspace.id, agent_id=id, revision=item.revision, config=item.config))
    audit(db, access, "agent.updated", id)
    db.commit()
    return agent_payload(item)


@router.post("/agents/{id}/duplicate", status_code=201)
def duplicate_agent(id: str, db: DB, access: WorkspaceAccess):
    workspace = can_write(access)
    source = agent_in(db, workspace.id, id)
    body = AgentConfig.model_validate({**source.config, "name": f"{source.name[:93]} copy"})
    return create_agent(body, db, access)


@router.delete("/agents/{id}", status_code=204)
def archive_agent(id: str, db: DB, access: WorkspaceAccess):
    item = agent_in(db, can_write(access).id, id)
    item.archived = True
    audit(db, access, "agent.archived", id)
    db.commit()


@router.post("/executions", status_code=202)
def submit(body: ExecuteInput, db: DB, access: WorkspaceAccess):
    workspace = can_write(access)
    agent = agent_in(db, workspace.id, body.agent_id)
    adapter(db, workspace, agent.config["provider"], agent.config["model"])
    case = body.case.model_dump()
    if body.previous_id:
        previous = scoped(db, Execution, workspace.id, body.previous_id)
        if not agent.config["memory"] or previous.agent_id != agent.id or previous.status != "COMPLETED":
            raise HTTPException(422, "A completed execution of this memory-enabled agent is required")
        history = previous.case.get("history", [])[-4:]
        case["history"] = [*history, {"role": "user", "content": previous.case["prompt"][:8000]},
                           {"role": "assistant", "content": (previous.output or "")[:8000]}]
    item = enqueue(db, agent, case)
    db.commit()
    signal_worker()
    return execution_payload(item)


def executions_query(workspace_id, agent=None, status=None, provider=None, model=None, start=None, end=None):
    query = select(Execution).where(Execution.workspace_id == workspace_id)
    for column, value in ((Execution.agent_id, agent), (Execution.status, status), (Execution.provider, provider), (Execution.model, model)):
        if value:
            query = query.where(column == value)
    if start:
        query = query.where(Execution.created_at >= start)
    if end:
        query = query.where(Execution.created_at < end)
    return query


@router.get("/executions")
@router.get("/traces")
def executions(db: DB, access: WorkspaceAccess, agent: str = "", status: str = "", provider: str = "", model: str = "",
               q: str = Query("", max_length=200), slow_ms: int | None = Query(None, ge=0),
               sort: Literal["newest", "oldest", "slowest"] = "newest",
               limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    query = executions_query(access[0].id, agent, status, provider, model)
    if slow_ms is not None:
        query = query.where(Execution.latency_ms >= slow_ms)
    if q:
        from sqlalchemy import or_
        query = query.where(or_(Execution.id.icontains(q, autoescape=True), Execution.model.icontains(q, autoescape=True),
                                Execution.output.icontains(q, autoescape=True),
                                Execution.case["prompt"].as_string().icontains(q, autoescape=True)))
    ordering = {"newest": Execution.created_at.desc(), "oldest": Execution.created_at,
                "slowest": Execution.latency_ms.desc().nulls_last()}
    return [execution_payload(row) for row in db.scalars(query.order_by(ordering[sort], Execution.id).limit(limit).offset(offset))]


def trace_payload(db, execution):
    events = db.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == execution.id)
                       .order_by(ExecutionEvent.created_at, ExecutionEvent.id))
    evaluations = db.scalars(select(Evaluation).where(Evaluation.execution_id == execution.id)
                            .order_by(Evaluation.created_at.desc()))
    return {**execution_payload(execution), "config": execution.config,
            "events": [show(row, "type", "status", "details", "duration_ms") for row in events],
            "evaluations": [evaluation_payload(db, row) for row in evaluations]}


@router.get("/executions/{id}")
@router.get("/traces/{id}")
def trace_detail(id: str, db: DB, access: WorkspaceAccess):
    return trace_payload(db, scoped(db, Execution, access[0].id, id))


@router.post("/executions/{id}/cancel")
def cancel(id: str, db: DB, access: WorkspaceAccess):
    row = scoped(db, Execution, can_write(access).id, id)
    changed = db.execute(update(Execution).where(Execution.id == row.id, Execution.status.not_in(TERMINAL))
                         .values(status="CANCELLED", finished_at=now(), error="Cancelled by user"))
    if not changed.rowcount:
        raise HTTPException(409, "Execution has already finished")
    event(db, row, "execution_finalized", {"status": "CANCELLED"})
    audit(db, access, "execution.cancelled", id)
    db.commit()
    notify_execution(row.workspace_id, row.id)
    return execution_payload(row)


class EvaluationInput(Input):
    execution_id: str = Field(max_length=36)
    config: EvaluationConfig


@router.post("/evaluations/run", status_code=201)
def re_evaluate(body: EvaluationInput, db: DB, access: WorkspaceAccess):
    workspace = can_write(access)
    row = scoped(db, Execution, workspace.id, body.execution_id)
    if row.status != "COMPLETED":
        raise HTTPException(409, "Select a completed execution")
    validate_evaluation(db, workspace, body.config)
    calls = list(db.scalars(select(ToolCall).where(ToolCall.execution_id == row.id).order_by(ToolCall.created_at)))
    value = store_evaluation(db, row, *asyncio.run(calculate(db, row, body.config.model_dump(), calls)))
    event(db, row, "evaluation_completed", {"score": value.score})
    db.commit()
    return evaluation_payload(db, value)


@router.get("/evaluations")
def evaluations(db: DB, access: WorkspaceAccess, limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    return [evaluation_payload(db, row) for row in db.scalars(select(Evaluation)
            .where(Evaluation.workspace_id == access[0].id).order_by(Evaluation.created_at.desc()).limit(limit).offset(offset))]


@router.get("/evaluations/{id}")
def get_evaluation(id: str, db: DB, access: WorkspaceAccess):
    return evaluation_payload(db, scoped(db, Evaluation, access[0].id, id))


def dataset_payload(db, item):
    from sqlalchemy import func
    count = db.scalar(select(func.count(TestCase.id)).where(TestCase.dataset_id == item.id))
    return {**show(item, "name", "description"), "case_count": count}


@router.get("/datasets")
def datasets(db: DB, access: WorkspaceAccess, limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    return [dataset_payload(db, row) for row in db.scalars(select(Dataset).where(Dataset.workspace_id == access[0].id)
                                                        .order_by(Dataset.created_at.desc()).limit(limit).offset(offset))]


@router.post("/datasets", status_code=201)
def create_dataset(body: DatasetInput, db: DB, access: WorkspaceAccess):
    item = Dataset(workspace_id=can_write(access).id, **body.model_dump())
    db.add(item)
    db.flush()
    audit(db, access, "dataset.created", item.id)
    db.commit()
    return dataset_payload(db, item)


@router.post("/datasets/sample", status_code=201)
def import_sample(db: DB, access: WorkspaceAccess):
    from .demo import create_sample_dataset
    item = create_sample_dataset(db, can_write(access).id)
    audit(db, access, "dataset.sample_imported", item.id)
    db.commit()
    return dataset_payload(db, item)


@router.get("/datasets/{id}")
def get_dataset(id: str, db: DB, access: WorkspaceAccess, limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    item = scoped(db, Dataset, access[0].id, id)
    rows = db.scalars(select(TestCase).where(TestCase.dataset_id == item.id).order_by(TestCase.created_at, TestCase.id)
                      .limit(limit).offset(offset))
    return {**dataset_payload(db, item), "cases": [{**show(row), **row.data} for row in rows]}


@router.put("/datasets/{id}")
def edit_dataset(id: str, body: DatasetInput, db: DB, access: WorkspaceAccess):
    item = scoped(db, Dataset, can_write(access).id, id)
    item.name, item.description = body.name, body.description
    audit(db, access, "dataset.updated", id)
    db.commit()
    return dataset_payload(db, item)


@router.delete("/datasets/{id}", status_code=204)
def remove_dataset(id: str, db: DB, access: WorkspaceAccess):
    item = scoped(db, Dataset, can_write(access).id, id)
    assigned = db.scalars(select(Agent).where(Agent.workspace_id == item.workspace_id,
                                            Agent.config["dataset_id"].as_string() == id).with_for_update())
    for agent in assigned:
        agent.config = {**agent.config, "dataset_id": None}
        agent.revision += 1
        db.add(AgentVersion(workspace_id=agent.workspace_id, agent_id=agent.id, revision=agent.revision, config=agent.config))
    db.delete(item)
    audit(db, access, "dataset.deleted", id)
    db.commit()


@router.post("/datasets/{id}/test-cases", status_code=201)
def add_case(id: str, body: CaseInput, db: DB, access: WorkspaceAccess):
    item = scoped(db, Dataset, can_write(access).id, id)
    row = TestCase(dataset_id=item.id, workspace_id=item.workspace_id, data=body.model_dump())
    db.add(row)
    db.commit()
    return {**show(row), **row.data}


def scoped_case(db, access, dataset_id, case_id):
    row = scoped(db, TestCase, can_write(access).id, case_id)
    if row.dataset_id != dataset_id:
        raise HTTPException(404, "Test case not found")
    return row


@router.put("/datasets/{id}/test-cases/{case_id}")
def edit_case(id: str, case_id: str, body: CaseInput, db: DB, access: WorkspaceAccess):
    row = scoped_case(db, access, id, case_id)
    row.data = body.model_dump()
    db.commit()
    return {**show(row), **row.data}


@router.delete("/datasets/{id}/test-cases/{case_id}", status_code=204)
def remove_case(id: str, case_id: str, db: DB, access: WorkspaceAccess):
    db.delete(scoped_case(db, access, id, case_id))
    db.commit()


def parse_upload(filename, data):
    try:
        source = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "Use a UTF-8 encoded file") from None
    filename = (filename or "").lower()
    if filename.endswith(".jsonl"):
        records = ((index, line) for index, line in enumerate(source.splitlines(), 1) if line.strip())
    elif filename.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(source), strict=True)
        if not reader.fieldnames or "prompt" not in reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise HTTPException(422, "CSV requires a unique prompt header")
        if set(reader.fieldnames) - set(CaseInput.model_fields):
            raise HTTPException(422, "CSV contains unknown column names")
        records = enumerate(reader, 2)
    else:
        raise HTTPException(422, "Upload a .csv or .jsonl file")
    cases = []
    try:
        for index, value in records:
            if len(cases) >= 500:
                raise HTTPException(422, "Upload at most 500 cases per file")
            try:
                if isinstance(value, str):
                    value = json.loads(value)
                elif filename.endswith(".csv"):
                    if None in value:
                        raise ValueError
                    value = {key: data for key, data in value.items() if data not in (None, "")}
                    for key in {"context", "expected_tools", "schema_definition", "metadata"} & value.keys():
                        value[key] = json.loads(value[key])
                cases.append(CaseInput.model_validate(value).model_dump())
            except (ValidationError, ValueError, TypeError):
                raise HTTPException(422, f"Invalid case at row {index}") from None
    except csv.Error:
        raise HTTPException(422, "Invalid CSV file") from None
    if not cases:
        raise HTTPException(422, "File contains no cases")
    return cases


@router.post("/datasets/{id}/upload", status_code=201)
def upload_cases(id: str, db: DB, access: WorkspaceAccess, file: UploadFile = File()):
    item = scoped(db, Dataset, can_write(access).id, id)
    data = file.file.read(2_000_001)
    if len(data) > 2_000_000:
        raise HTTPException(413, "Dataset upload exceeds 2 MB")
    cases = parse_upload(file.filename, data)
    db.add_all(TestCase(workspace_id=item.workspace_id, dataset_id=id, data=case) for case in cases)
    audit(db, access, "dataset.uploaded", id)
    db.commit()
    return {"imported": len(cases)}


@router.get("/datasets/{id}/export")
def export_dataset(id: str, db: DB, access: WorkspaceAccess):
    from fastapi.responses import StreamingResponse
    item = scoped(db, Dataset, access[0].id, id)

    def lines():
        from .core import Session
        with Session() as reader:
            cases = reader.scalars(select(TestCase).where(TestCase.dataset_id == item.id)
                                   .order_by(TestCase.created_at).execution_options(yield_per=100))
            for row in cases:
                yield json.dumps(row.data, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="dataset-{item.id}.jsonl"'})


def prepare_benchmark(db, agent, dataset, cases, models, evaluation, kind):
    item = Benchmark(workspace_id=agent.workspace_id, agent_id=agent.id, dataset_id=dataset.id,
                     name=f"{agent.name[:95]} · {dataset.name[:95]}", kind=kind,
                     config={"models": models, "evaluation": evaluation, "dataset": dataset.name,
                             "agent": agent.name, "revision": agent.revision})
    db.add(item)
    db.flush()
    for case in cases:
        for model in models:
            row = enqueue(db, agent, case.data, {**agent.config, **model, "evaluation": evaluation}, item.id)
            db.add(Result(workspace_id=agent.workspace_id, benchmark_id=item.id, execution_id=row.id, case_key=case.id))
    return item


def start_benchmark(body, db, access, kind):
    workspace = can_write(access)
    agent = agent_in(db, workspace.id, body.agent_id)
    dataset_id = body.dataset_id or agent.config.get("dataset_id")
    if not dataset_id:
        raise HTTPException(422, "Choose a dataset")
    dataset = scoped(db, Dataset, workspace.id, dataset_id)
    cases = list(db.scalars(select(TestCase).where(TestCase.dataset_id == dataset.id)
                            .order_by(TestCase.created_at, TestCase.id).limit(501)))
    if not cases or len(cases) > 500:
        raise HTTPException(422, "Benchmarks require 1–500 cases")
    models = [model.model_dump() for model in body.models] or [{"provider": agent.config["provider"], "model": agent.config["model"]}]
    if len({(model["provider"], model["model"]) for model in models}) != len(models):
        raise HTTPException(422, "Choose distinct comparison models")
    if kind == "comparison" and len(models) < 2:
        raise HTTPException(422, "Choose at least two models")
    evaluation = body.evaluation or EvaluationConfig.model_validate(agent.config["evaluation"])
    validate_evaluation(db, workspace, evaluation)
    for model in models:
        adapter(db, workspace, **model)
    item = prepare_benchmark(db, agent, dataset, cases, models, evaluation.model_dump(), kind)
    audit(db, access, f"{kind}.queued", item.id)
    db.commit()
    signal_worker()
    return show(item, "name", "kind", "config")


@router.post("/benchmarks/run", status_code=202)
def run_benchmark(body: BenchmarkInput, db: DB, access: WorkspaceAccess):
    return start_benchmark(body, db, access, "benchmark")


@router.post("/models/compare", status_code=202)
def compare(body: BenchmarkInput, db: DB, access: WorkspaceAccess):
    return start_benchmark(body, db, access, "comparison")


def listing(db, access, kind, limit, offset):
    return [show(item, "name", "kind", "config") for item in db.scalars(select(Benchmark)
            .where(Benchmark.workspace_id == access[0].id, Benchmark.kind == kind)
            .order_by(Benchmark.created_at.desc()).limit(limit).offset(offset))]


@router.get("/benchmarks")
def benchmarks(db: DB, access: WorkspaceAccess, limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    return listing(db, access, "benchmark", limit, offset)


@router.get("/models/compare")
def comparisons(db: DB, access: WorkspaceAccess, limit: int = PAGE_LIMIT, offset: int = PAGE_OFFSET):
    return listing(db, access, "comparison", limit, offset)


def benchmark_detail(db, item):
    from .analytics import mean, known_sum
    rows = list(db.execute(select(Execution, Result).join(Result, Result.execution_id == Execution.id)
                           .where(Result.benchmark_id == item.id).order_by(Result.case_key, Execution.provider, Execution.model)))
    eval_by_execution = {}
    score_by_evaluation = {}
    pairs = db.execute(select(Evaluation, Score).outerjoin(Score, Score.evaluation_id == Evaluation.id)
                       .join(Result, Result.execution_id == Evaluation.execution_id).where(Result.benchmark_id == item.id)
                       .order_by(Evaluation.created_at, Evaluation.id))
    for evaluation, score in pairs:
        eval_by_execution.setdefault(evaluation.execution_id, evaluation)
        if score:
            score_by_evaluation.setdefault(evaluation.id, []).append(score)
    data = []
    grouped = {}
    for row, result in rows:
        evaluated = eval_by_execution.get(row.id)
        record = {**execution_payload(row), "case_key": result.case_key,
                  "score": evaluated.score if evaluated else None, "passed": evaluated.passed if evaluated else None,
                  "metrics": [show(score, "metric", "score", "method", "explanation", "evidence")
                              for score in score_by_evaluation.get(evaluated.id, [])] if evaluated else []}
        data.append(record)
        grouped.setdefault((row.provider, row.model), []).append(record)

    def aggregate(records):
        terminal = [record for record in records if record["status"] in TERMINAL]
        errors = sum(record["status"] in {"FAILED", "TIMED_OUT"} for record in terminal)
        return {"total": len(records), "cases": len({record["case_key"] for record in records}), "finished": len(terminal),
                "passed": sum(record["passed"] is True for record in records),
                "failed": errors + sum(record["passed"] is False for record in records),
                "unscored": sum(record["status"] == "COMPLETED" and record["passed"] is None for record in records),
                "cancelled": sum(record["status"] == "CANCELLED" for record in records),
                "failure_rate": errors / len(terminal) if terminal else None,
                "latency_ms": mean(record["latency_ms"] for record in records),
                "elapsed_ms": (max(aware(record["finished_at"]) for record in terminal if record["finished_at"]) -
                               min(aware(record["created_at"]) for record in records)).total_seconds() * 1000 if terminal else None,
                "score": mean(record["score"] for record in records),
                **{field: known_sum(record[field] for record in records)
                   for field in ("input_tokens", "output_tokens", "estimated_cost")},
                **{metric: mean(score["score"] for record in records for score in record["metrics"] if score["metric"] == metric)
                   for metric in ("correctness", "relevance", "faithfulness")}}

    summaries = [{"provider": provider, "model": model, **aggregate(records)} for (provider, model), records in grouped.items()]
    summaries.sort(key=lambda summary: (summary["score"] is None, -(summary["score"] or 0)))
    return {**show(item, "name", "kind", "config"), "summary": aggregate(data), "models": summaries, "results": data}


@router.get("/benchmarks/{id}")
@router.get("/models/compare/{id}")
def get_benchmark(id: str, db: DB, access: WorkspaceAccess):
    return benchmark_detail(db, scoped(db, Benchmark, access[0].id, id))


class PricingInput(Input):
    provider: Literal["openai", "gemini", "ollama", "demo"]
    model: Name
    effective_at: datetime
    input_per_million: float = Field(ge=0, le=1_000_000)
    output_per_million: float = Field(ge=0, le=1_000_000)


@router.get("/pricing")
def pricing(db: DB, access: WorkspaceAccess):
    return [show(row, "provider", "model", "effective_at", "input_per_million", "output_per_million")
            for row in db.scalars(select(Price).where(Price.workspace_id == access[0].id)
                                  .order_by(Price.effective_at.desc()).limit(500))]


@router.post("/pricing", status_code=201)
def add_price(body: PricingInput, db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    if (body.provider == "demo") != workspace.demo:
        raise HTTPException(422, "Pricing must match the workspace mode")
    data = body.model_dump()
    data["effective_at"] = aware(body.effective_at)
    row = Price(workspace_id=workspace.id, **data)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "This model already has a price at that date") from None
    audit(db, access, "pricing.added", row.id)
    db.commit()
    return show(row, "provider", "model", "effective_at", "input_per_million", "output_per_million")
