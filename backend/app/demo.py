from datetime import timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, select

from .api import prepare_benchmark, signal_worker
from .core import now
from .models import Agent, AlertRule, Benchmark, Dataset, Execution, Price, TestCase
from .schemas import CaseInput
from .security import DB, WorkspaceAccess, audit, owner
from .starters import DEMO_STARTERS, seed_starters, starter_id

router = APIRouter()
FACTS = [
    ("What does HTTP 429 indicate?", "The client has sent too many requests in a given amount of time."),
    ("What is in a DNS A record?", "A DNS A record maps a hostname to an IPv4 address."),
    ("What does an SQL primary key enforce?", "A primary key uniquely identifies each row in a table."),
    ("What is the purpose of an HTTP ETag?", "An ETag identifies a specific version of an HTTP resource."),
    ("What does Git cherry-pick do?", "Git cherry-pick applies changes from a selected commit to the current branch."),
    ("What is a database transaction rollback?", "A rollback discards uncommitted changes in the transaction."),
    ("What does a checksum verify?", "A checksum can detect changes or accidental corruption in data."),
    ("What is a WebSocket?", "A WebSocket is a persistent connection supporting two-way messages."),
    ("What does a load balancer do?", "A load balancer distributes traffic across multiple backends."),
    ("What is a foreign key?", "A foreign key links values in one table to a key in another table."),
    ("What is a process exit code of zero conventionally used for?", "An exit code of zero conventionally indicates success."),
    ("What is horizontal scaling?", "Horizontal scaling increases capacity by adding more instances."),
    ("What does UTC stand for?", "UTC stands for Coordinated Universal Time."),
    ("What does a trace span represent?", "A trace span represents a timed operation within a distributed trace."),
    ("What is an idempotent operation?", "Repeating an idempotent operation has the same intended effect as performing it once."),
    ("What is the role of a message queue?", "A message queue buffers messages between producers and consumers."),
    ("What is exponential backoff?", "Exponential backoff increases the delay between retries by a fixed multiplicative factor."),
    ("What is a dead letter queue?", "A dead letter queue stores messages that could not be processed successfully."),
    ("What does a reverse proxy do?", "A reverse proxy receives client requests and forwards them to upstream servers."),
    ("What is database replication?", "Database replication copies data between database instances."),
]


def create_sample_dataset(db, workspace_id):
    dataset = Dataset(workspace_id=workspace_id, name="Developer fundamentals",
                      description="Twenty reference-backed questions covering HTTP, databases and infrastructure.")
    db.add(dataset)
    db.flush()
    db.add_all(TestCase(dataset_id=dataset.id, workspace_id=workspace_id, data=CaseInput(
        prompt=prompt, reference=answer, context=[answer], output_format="text").model_dump()) for prompt, answer in FACTS)
    return dataset


def seed_demo(db, workspace):
    dataset = create_sample_dataset(db, workspace.id)
    seed_starters(db, workspace.id, "demo", "demo-grounded", DEMO_STARTERS, dataset.id)
    first = db.get(Agent, starter_id(workspace.id, "document-qa"))
    for model in ("demo-grounded", "demo-baseline"):
        db.add(Price(workspace_id=workspace.id, provider="demo", model=model,
                     effective_at=now() - timedelta(days=1), input_per_million=2, output_per_million=5))
    cases = list(db.scalars(select(TestCase).where(TestCase.dataset_id == dataset.id).order_by(TestCase.created_at)))
    models = [{"provider": "demo", "model": "demo-grounded"}, {"provider": "demo", "model": "demo-baseline"}]
    evaluation = first.config["evaluation"]
    prepare_benchmark(db, first, dataset, cases[:5], models, evaluation, "comparison")
    prepare_benchmark(db, first, dataset, cases, models[:1], evaluation, "benchmark")


@router.post("/demo/reset")
def reset_demo(db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    if not workspace.demo:
        raise HTTPException(422, "Select a demo workspace")
    for model in (Benchmark, Execution, AlertRule, Agent, Dataset, Price):
        db.execute(delete(model).where(model.workspace_id == workspace.id))
    seed_demo(db, workspace)
    audit(db, access, "demo.reset", workspace.id)
    db.commit()
    signal_worker()
    return {"reset": True}
