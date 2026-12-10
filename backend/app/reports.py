import csv
import io
import json
import textwrap
from typing import Literal

from fastapi import APIRouter, Response
from fastapi.encoders import jsonable_encoder
from pydantic import Field
from reportlab.pdfgen.canvas import Canvas

from .api import benchmark_detail
from .models import Benchmark
from .schemas import Input
from .security import DB, WorkspaceAccess, scoped

router = APIRouter()


class ReportInput(Input):
    benchmark_id: str = Field(max_length=36)
    format: Literal["pdf", "csv", "json"]


def recommendations(detail):
    items = []
    if any(row["status"] in {"FAILED", "TIMED_OUT"} for row in detail["results"]):
        items.append("Inspect failed or timed-out traces for provider errors and invocation duration.")
    if any(row["passed"] is False for row in detail["results"]):
        items.append("Review the individual metric explanations for failed cases and refine the agent instructions or supplied context.")
    if any(row["score"] is None for row in detail["results"]):
        items.append("Review unscored cases for missing references, unavailable evaluators or executions still in progress.")
    return items


@router.post("/reports/generate", status_code=201)
def generate_report(body: ReportInput, db: DB, access: WorkspaceAccess):
    item = scoped(db, Benchmark, access[0].id, body.benchmark_id)
    return {"id": item.id, "download_url": f"/api/v1/reports/{item.id}/download?format={body.format}"}


def pdf_report(detail):
    output = io.BytesIO()
    canvas = Canvas(output)
    canvas.setTitle("AgentOps evaluation report")
    y = 790

    def line(label):
        nonlocal y
        for text in textwrap.wrap(str(label), 100, replace_whitespace=True) or [""]:
            if y < 50:
                canvas.showPage()
                y = 790
            canvas.setFont("Helvetica", 10)
            canvas.drawString(42, y, text)
            y -= 15

    line("AgentOps evaluation report")
    for key in ("workspace", "name", "created_at"):
        line(f"{key}: {detail[key]}")
    for key, value in detail["config"].items():
        line(f"{key}: {value}")
    for key, value in detail["summary"].items():
        line(f"{key}: {value if value is not None else 'Unavailable'}")
    for recommendation in detail["recommendations"]:
        line(recommendation)
    for result in detail["results"]:
        line("")
        line(f"{result['provider']}/{result['model']} · {result['status']} · {result['id']}")
        line(f"Prompt: {result['case']['prompt']}")
        line(f"Overall: {result['score']} | Passed: {result['passed']} | Latency: {result['latency_ms']} ms")
        line(f"Tokens: {result['input_tokens']} in / {result['output_tokens']} out | Estimated USD: {result['estimated_cost']}")
        if result["error"]:
            line(f"Failure: {result['error']}")
        for metric in result["metrics"]:
            line(f"{metric['metric']}: {metric['score']} ({metric['method']}) · {metric['explanation']}")
    canvas.save()
    return output.getvalue()


def csv_report(detail):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["workspace", "benchmark", "agent", "dataset", "execution_id", "provider", "model", "prompt", "status",
                     "score", "passed", "latency_ms", "input_tokens", "output_tokens", "estimated_usd", "error",
                     "evaluation_config", "metric_details", "recommendations"])

    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    for row in detail["results"]:
        writer.writerow(map(cell, [detail["workspace"], detail["name"], detail["config"]["agent"], detail["config"]["dataset"],
            row["id"], row["provider"], row["model"], row["case"]["prompt"], row["status"], row["score"], row["passed"],
            row["latency_ms"], row["input_tokens"], row["output_tokens"], row["estimated_cost"], row["error"],
            json.dumps(detail["config"]["evaluation"]), json.dumps(jsonable_encoder(row["metrics"])),
            " ".join(detail["recommendations"])]))
    return output.getvalue()


@router.get("/reports/{id}/download")
def download_report(id: str, db: DB, access: WorkspaceAccess, format: Literal["pdf", "csv", "json"] = "json"):
    item = scoped(db, Benchmark, access[0].id, id)
    detail = benchmark_detail(db, item)
    detail["workspace"] = access[0].name
    detail["recommendations"] = recommendations(detail)
    detail["cost_basis"] = "Estimated USD from the workspace pricing registry"
    exporters = {"pdf": (pdf_report, "application/pdf"), "csv": (csv_report, "text/csv"),
                 "json": (lambda data: json.dumps(jsonable_encoder(data), ensure_ascii=False, indent=2), "application/json")}
    export, content_type = exporters[format]
    return Response(export(detail), media_type=content_type,
                    headers={"Content-Disposition": f'attachment; filename="agentops-{item.id}.{format}"'})
