from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Name = Annotated[str, Field(min_length=1, max_length=100)]
ProviderName = Literal["openai", "gemini", "ollama", "demo"]
Metric = Literal["correctness", "relevance", "faithfulness", "context_precision", "context_recall",
                 "hallucination", "semantic_similarity", "tool_accuracy", "task_completion", "format"]
METRICS = ["correctness", "relevance", "faithfulness", "context_precision", "context_recall",
           "hallucination", "semantic_similarity", "tool_accuracy", "task_completion", "format"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ModelChoice(Input):
    provider: ProviderName
    model: Name


class EvaluationConfig(Input):
    metrics: list[Metric] = Field(default_factory=lambda: METRICS.copy(), max_length=10)
    weights: dict[Metric, Annotated[float, Field(ge=0, le=100)]] = Field(default_factory=dict)
    threshold: float = Field(70, ge=0, le=100)
    judge: ModelChoice | None = None
    embedding: ModelChoice | None = None

    @field_validator("metrics")
    @classmethod
    def unique_metrics(cls, metrics):
        return list(dict.fromkeys(metrics))


class AgentConfig(ModelChoice):
    name: Name
    description: str = Field("", max_length=2000)
    instructions: str = Field("", max_length=12000)
    kind: Literal["chat", "rag", "tools", "graph"] = "chat"
    temperature: float = Field(0.2, ge=0, le=2)
    max_tokens: int = Field(1024, ge=1, le=32768)
    timeout: int = Field(60, ge=2, le=300)
    retries: int = Field(0, ge=0, le=3)
    tools: list[Literal["calculator", "word_count"]] = Field(default_factory=list, max_length=2)
    knowledge: list[Annotated[str, Field(min_length=1, max_length=12000)]] = Field(default_factory=list, max_length=30)
    memory: bool = False
    evaluation: EvaluationConfig = Field(default_factory=EvaluationConfig)
    dataset_id: str | None = Field(None, max_length=36)


class ExpectedTool(Input):
    tool: Literal["calculator", "word_count"]
    arguments: dict


class CaseInput(Input):
    prompt: str = Field(min_length=1, max_length=24000)
    reference: str | None = Field(None, max_length=24000)
    context: list[Annotated[str, Field(min_length=1, max_length=24000)]] = Field(default_factory=list, max_length=30)
    output_format: Literal["text", "json"] | None = None
    schema_definition: dict | None = None
    expected_tools: list[ExpectedTool] | None = Field(None, max_length=10)
    metadata: dict = Field(default_factory=dict)

    @field_validator("schema_definition")
    @classmethod
    def valid_schema(cls, value):
        from jsonschema import Draft202012Validator
        from jsonschema.exceptions import SchemaError

        def inspect(value, depth=0):
            if depth > 20:
                raise ValueError("JSON schema is nested too deeply")
            if not isinstance(value, dict):
                return
            if any(key in value for key in ("$ref", "$dynamicRef", "$recursiveRef", "pattern", "patternProperties", "format")):
                raise ValueError("Schema references, formats and regular expressions are disabled")
            for key in ("properties", "$defs", "dependentSchemas"):
                children = value.get(key)
                if isinstance(children, dict):
                    for child in children.values():
                        inspect(child, depth + 1)
            for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
                children = value.get(key)
                if isinstance(children, list):
                    for child in children:
                        inspect(child, depth + 1)
            for key in ("items", "contains", "additionalProperties", "propertyNames", "unevaluatedItems",
                        "unevaluatedProperties", "not", "if", "then", "else"):
                if key in value:
                    inspect(value[key], depth + 1)

        if value is not None:
            inspect(value)
            try:
                Draft202012Validator.check_schema(value)
            except SchemaError as error:
                raise ValueError("Invalid JSON Schema") from error
        return value


class ExecuteInput(Input):
    agent_id: str = Field(max_length=36)
    case: CaseInput
    previous_id: str | None = Field(None, max_length=36)


class BenchmarkInput(Input):
    agent_id: str = Field(max_length=36)
    dataset_id: str | None = Field(None, max_length=36)
    evaluation: EvaluationConfig | None = None
    models: list[ModelChoice] = Field(default_factory=list, max_length=8)


class DatasetInput(Input):
    name: Name
    description: str = Field("", max_length=2000)


class ProviderInput(Input):
    api_key: str | None = Field(None, max_length=4096)
    models: list[Name] = Field(default_factory=list, max_length=60)


class AlertRuleInput(Input):
    name: Name
    metric: Literal["latency", "failure_rate", "score_drop", "token_spike", "budget", "provider_outage"]
    threshold: float = Field(ge=0)
    window_minutes: int = Field(60, ge=1, le=43200)
    severity: Literal["info", "warning", "critical"] = "warning"
    enabled: bool = True


class AlertUpdate(Input):
    status: Literal["ACKNOWLEDGED", "RESOLVED"]
