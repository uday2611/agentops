from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import load_only

from .api import executions_query, show
from .core import Session, aware, now
from .execution import TERMINAL
from .models import Alert, AlertRule, Evaluation, Execution, Notification, Score
from .schemas import AlertRuleInput, AlertUpdate
from .security import DB, WorkspaceAccess, audit, can_write, scoped

router = APIRouter()


def known_sum(values):
    values = [value for value in values if value is not None]
    return sum(values) if values else None


def mean(values):
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def token_total(row):
    if row.input_tokens is not None and row.output_tokens is not None:
        return row.input_tokens + row.output_tokens
    return None


def overview_group(rows, evaluations):
    completed = [row for row in rows if row.status == "COMPLETED"]
    errors = [row for row in rows if row.status in {"FAILED", "TIMED_OUT"}]
    cost = known_sum(row.estimated_cost for row in rows)
    successful_cost = known_sum(row.estimated_cost for row in completed)
    return {"total": len(rows), "successful": len(completed), "failed": len(errors),
            "latency_ms": mean(row.latency_ms for row in rows), "tokens": known_sum(token_total(row) for row in rows),
            "input_tokens": known_sum(row.input_tokens for row in rows),
            "output_tokens": known_sum(row.output_tokens for row in rows),
            "estimated_cost": cost, "average_tokens": mean(token_total(row) for row in rows),
            "cost_per_successful_task": successful_cost / len(completed) if completed and all(
                row.estimated_cost is not None for row in completed) else None,
            "score": mean(evaluations[row.id].score for row in rows if row.id in evaluations),
            "token_coverage": sum(token_total(row) is not None for row in rows),
            "cost_coverage": sum(row.estimated_cost is not None for row in rows)}


def analytics_data(db, workspace_id, agent, provider, model, status, start, end):
    query = executions_query(workspace_id, agent, status, provider, model, start, end)
    rows = list(db.scalars(query.options(load_only(Execution.id, Execution.created_at, Execution.agent_id,
        Execution.status, Execution.provider, Execution.model, Execution.latency_ms,
        Execution.input_tokens, Execution.output_tokens, Execution.estimated_cost)).order_by(Execution.created_at)))
    selected = query.with_only_columns(Execution.id).subquery()
    evaluated = db.scalars(select(Evaluation).join(selected, Evaluation.execution_id == selected.c.id)
                           .order_by(Evaluation.created_at.desc(), Evaluation.id.desc()))
    latest = {}
    for item in evaluated:
        latest.setdefault(item.execution_id, item)
    hallucinations = {}
    if latest:
        scores = db.execute(select(Score, Evaluation.execution_id).join(Evaluation, Score.evaluation_id == Evaluation.id)
                            .join(selected, Evaluation.execution_id == selected.c.id)
                            .where(Score.metric == "hallucination", Score.score.is_not(None)))
        hallucinations = {execution_id: score.score for score, execution_id in scores
                          if execution_id in latest and latest[execution_id].id == score.evaluation_id}
    summary = overview_group(rows, latest)
    summary["hallucination_rate"] = mean(1 - value for value in hallucinations.values())
    summary["hallucination_coverage"] = len(hallucinations)
    groups = {key: defaultdict(list) for key in ("daily", "monthly", "models", "agents")}
    latencies = Counter()
    for row in rows:
        date = aware(row.created_at).astimezone(timezone.utc).date().isoformat()
        for key, value in (("daily", date), ("monthly", date[:7]), ("models", f"{row.provider}/{row.model}"), ("agents", row.agent_id)):
            groups[key][value].append(row)
        latency = row.latency_ms
        if latency is not None:
            latencies["< 250 ms" if latency < 250 else "250 ms–1 s" if latency < 1_000 else "1–5 s" if latency < 5_000 else "5 s+"] += 1
    return {"summary": summary, **{key: [{"label": label, **overview_group(items, latest)}
            for label, items in values.items()] for key, values in groups.items()},
            "latency": [{"label": label, "total": latencies[label]} for label in ("< 250 ms", "250 ms–1 s", "1–5 s", "5 s+")],
            "recent": [show(row, "agent_id", "status", "provider", "model", "latency_ms") for row in rows[-8:][::-1]]}


@router.get("/analytics/overview")
@router.get("/analytics/cost")
@router.get("/analytics/performance")
def overview(db: DB, access: WorkspaceAccess, agent: str = "", provider: str = "", model: str = "", status: str = "",
             start: datetime | None = None, end: datetime | None = None):
    end = aware(end) if end else now()
    start = aware(start) if start else end - timedelta(days=30)
    if end <= start or end - start > timedelta(days=366):
        raise HTTPException(422, "Choose a valid date range of at most 366 days")
    return analytics_data(db, access[0].id, agent, provider, model, status, start, end)


@router.get("/alerts")
def alerts(db: DB, access: WorkspaceAccess):
    workspace_id = access[0].id
    rules = db.scalars(select(AlertRule).where(AlertRule.workspace_id == workspace_id).order_by(AlertRule.created_at.desc()).limit(100))
    rows = db.scalars(select(Alert).where(Alert.workspace_id == workspace_id).order_by(Alert.created_at.desc()).limit(100))
    return {"rules": [show(row, "name", "metric", "threshold", "window_minutes", "severity", "enabled") for row in rules],
            "alerts": [show(row, "rule_id", "value", "status") for row in rows]}


@router.get("/notifications")
def notifications(db: DB, access: WorkspaceAccess):
    rows = db.scalars(select(Notification).join(Alert, Notification.alert_id == Alert.id)
                      .where(Notification.workspace_id == access[0].id, Alert.status == "OPEN")
                      .order_by(Notification.created_at.desc()).limit(30))
    return [show(row, "message", "alert_id") for row in rows]


@router.post("/alerts/rules", status_code=201)
def create_rule(body: AlertRuleInput, db: DB, access: WorkspaceAccess):
    row = AlertRule(workspace_id=can_write(access).id, **body.model_dump())
    db.add(row)
    db.flush()
    audit(db, access, "alert_rule.created", row.id)
    db.commit()
    return show(row, "name", "metric", "threshold", "window_minutes", "severity", "enabled")


@router.put("/alerts/rules/{id}")
def edit_rule(id: str, body: AlertRuleInput, db: DB, access: WorkspaceAccess):
    row = scoped(db, AlertRule, can_write(access).id, id)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    audit(db, access, "alert_rule.updated", id)
    db.commit()
    return show(row, "name", "metric", "threshold", "window_minutes", "severity", "enabled")


@router.patch("/alerts/{id}")
def update_alert(id: str, body: AlertUpdate, db: DB, access: WorkspaceAccess):
    row = scoped(db, Alert, can_write(access).id, id)
    if row.status == "RESOLVED":
        raise HTTPException(409, "Alert is already resolved")
    row.status = body.status
    audit(db, access, "alert.status_changed", id)
    db.commit()
    return show(row, "rule_id", "value", "status")


def alert_value(db, rule, at):
    start = at - timedelta(minutes=rule.window_minutes)
    workspace_rows = select(Execution).where(Execution.workspace_id == rule.workspace_id).options(load_only(
        Execution.id, Execution.provider, Execution.status, Execution.error, Execution.latency_ms,
        Execution.input_tokens, Execution.output_tokens, Execution.estimated_cost))
    current = list(db.scalars(workspace_rows.where(Execution.created_at >= start)))
    if not current:
        return None
    if rule.metric == "latency":
        return mean(row.latency_ms for row in current)
    if rule.metric == "budget":
        return known_sum(row.estimated_cost for row in current)
    if rule.metric == "failure_rate":
        terminal = [row for row in current if row.status in TERMINAL and row.status != "CANCELLED"]
        return 100 * sum(row.status in ("FAILED", "TIMED_OUT") for row in terminal) / len(terminal) if terminal else None
    if rule.metric == "provider_outage":
        failures = Counter(row.provider for row in current if row.error and (
            "Provider connection failed" in row.error or row.error.startswith("Provider returned HTTP 5")))
        return max(failures.values(), default=0)
    previous_start = start - timedelta(minutes=rule.window_minutes)
    previous = list(db.scalars(workspace_rows.where(Execution.created_at >= previous_start, Execution.created_at < start)))
    if rule.metric == "token_spike":
        before, after = known_sum(token_total(row) for row in previous), known_sum(token_total(row) for row in current)
        return 100 * (after - before) / before if before and after is not None else None

    def scores(rows):
        if not rows:
            return None
        latest = {}
        selected = db.scalars(select(Evaluation).where(Evaluation.execution_id.in_([row.id for row in rows]))
                              .order_by(Evaluation.created_at.desc(), Evaluation.id.desc()))
        for item in selected:
            latest.setdefault(item.execution_id, item.score)
        return mean(latest.values())

    before, after = scores(previous), scores(current)
    return before - after if before is not None and after is not None else None


def monitor():
    with Session.begin() as db:
        rules = db.scalars(select(AlertRule).where(AlertRule.enabled.is_(True)).with_for_update(skip_locked=True))
        for rule in rules:
            value = alert_value(db, rule, now())
            if value is None or value <= rule.threshold:
                continue
            existing = db.scalar(select(Alert.id).where(Alert.rule_id == rule.id, Alert.status != "RESOLVED").limit(1))
            if existing:
                continue
            row = Alert(workspace_id=rule.workspace_id, rule_id=rule.id, value=value)
            db.add(row)
            db.flush()
            db.add(Notification(workspace_id=rule.workspace_id, alert_id=row.id,
                                message=f"{rule.name}: {value:.4g} exceeded {rule.threshold:.4g}"))
