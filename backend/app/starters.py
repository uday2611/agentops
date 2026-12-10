from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .models import Agent, Provider, Workspace
from .schemas import AgentConfig


@dataclass(frozen=True)
class Starter:
    name: str
    description: str
    prompt: str
    instructions: str = ""
    kind: str = "chat"
    tools: tuple[str, ...] = ()
    context: tuple[str, ...] = ()
    reference: str | None = None


DOCUMENTATION = Starter(
    "Documentation assistant", "Answer a question using a supplied passage.",
    "When do support tickets go to the on-call team?",
    "Answer using only the supplied context. If it does not answer the question, say what information is missing.",
    kind="rag",
    context=("Critical support tickets go to the on-call team outside business hours.",),
    reference="Critical support tickets go to the on-call team outside business hours.",
)
ARITHMETIC = Starter(
    "Arithmetic assistant", "Calculate an expression and inspect the tool call.",
    "Calculate 7 * 6", kind="tools", tools=("calculator",), reference="42",
)
WORD_COUNT = Starter(
    "Word counter", "Count the words in a line of text.",
    "Count words: The team shipped the update on Friday.",
    kind="tools", tools=("word_count",), reference="7",
)
SUMMARIZER = Starter(
    "Note summarizer", "Turn rough notes into a short summary.",
    "Summarize these notes:\n\nThe pilot reached 24 users. Most could finish setup without help. "
    "Two users could not find the export button. The team will improve its placement before the next pilot.",
    "Summarize the supplied notes in up to three short bullets. Keep important numbers and decisions. "
    "Do not add facts that are absent from the notes.",
)
ACTION_ITEMS = Starter(
    "Action item extractor", "Find follow-ups, owners, and deadlines in notes.",
    "Extract the action items:\n\nLee will send the launch draft by Friday. Priya will review the checklist. "
    "The team agreed to meet again next week.",
    "List the action items as bullets. Include each owner and deadline when stated. "
    "Use ‘Unspecified’ for missing owners or deadlines, and do not invent commitments.",
)

LIVE_STARTERS = {"summarize": SUMMARIZER, "action-items": ACTION_ITEMS, "document-qa": DOCUMENTATION}
DEMO_STARTERS = {"document-qa": DOCUMENTATION, "word-count": WORD_COUNT, "arithmetic": ARITHMETIC}


def starter_id(workspace_id, key):
    return str(uuid5(NAMESPACE_URL, f"agentops/starter/{workspace_id}/{key}"))


def starter_sample(agent):
    for order, (key, starter) in enumerate((DEMO_STARTERS if agent.config["provider"] == "demo" else LIVE_STARTERS).items()):
        legacy_demo = agent.config["provider"] == "demo" and key in {"document-qa", "arithmetic"}
        if agent.id == starter_id(agent.workspace_id, key) or (legacy_demo and agent.name == starter.name):
            return {"order": order, "prompt": starter.prompt, "context": starter.context, "reference": starter.reference}
    return None


def seed_starters(db, workspace_id, provider, model, starters=LIVE_STARTERS, dataset_id=None):
    from .api import new_agent

    for key, starter in starters.items():
        id = starter_id(workspace_id, key)
        if db.get(Agent, id) is not None:
            continue
        config = AgentConfig(name=starter.name, description=starter.description, instructions=starter.instructions,
                             provider=provider, model=model, kind=starter.kind, tools=starter.tools,
                             dataset_id=dataset_id if key == "document-qa" else None)
        try:
            with db.begin_nested():
                new_agent(db, workspace_id, config, id=id)
        except IntegrityError:
            if db.get(Agent, id) is None:
                raise


def backfill_starters(db):
    for workspace_id in db.scalars(select(Workspace.id).where(Workspace.demo.is_(True))).all():
        seed_starters(db, workspace_id, "demo", "demo-grounded", {"word-count": WORD_COUNT})

    providers = db.scalars(select(Provider).order_by(Provider.created_at.desc())).all()
    choices = {}
    for provider in providers:
        if provider.models and (provider.provider == "ollama" or provider.encrypted_key):
            choices.setdefault(provider.workspace_id, {})[provider.provider] = provider.models

    for workspace_id, models in choices.items():
        active_agents = db.scalars(select(Agent).where(Agent.workspace_id == workspace_id, Agent.archived.is_(False))
                                  .order_by(Agent.created_at.desc()))
        choice = next(((agent.config["provider"], agent.config["model"]) for agent in active_agents
                       if agent.config["model"] in models.get(agent.config["provider"], ())), None)
        if choice is None:
            provider = next(iter(models))
            choice = (provider, models[provider][0])
        seed_starters(db, workspace_id, *choice)
