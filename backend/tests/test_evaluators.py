import asyncio
import json

import pytest

from app.evaluators import evaluate_metric, grounding
from app.providers import Completion
from app.schemas import ModelChoice


def test_hallucination_abstains_without_verified_support():
    supported = grounding("hallucination", "The sky is blue.", ["The sky is blue."])
    unknown = grounding("hallucination", "The sky is green.", ["The sky is blue."])
    assert supported.score == 1
    assert supported.evidence
    assert unknown.score is None
    assert grounding("hallucination", "The balance is 5.", ["The balance is -5."]).score is None


def test_validates_json_and_missing_references():
    def run(metric, case, answer):
        return asyncio.run(evaluate_metric(metric, case, answer, [], None, None, None, None))
    case = {"prompt": "Produce JSON", "output_format": "json",
            "schema_definition": {"type": "object", "required": ["answer"]}}
    assert run("format", case, '{"answer": 42}').score == 1
    assert run("format", case, "{}").score == 0
    assert run("format", case, '{"answer": NaN}').score == 0
    assert run("correctness", case, "42").score is None


def test_semantic_evaluation_uses_vectors_and_verifies_judge_quotations():
    class Model:
        quote = "The sky is blue."

        async def complete(self, *args):
            return Completion(json.dumps({"claims": [{"text": "The sky is green.", "verdict": "contradicted",
                                                       "quote": self.quote}]}))

        async def embed(self, model, texts):
            assert texts == ["The sky is green.", "The sky is blue."]
            return [[1, 1], [1, 0]]

    choice = ModelChoice(provider="openai", model="test-fixture")
    model = Model()
    case = {"prompt": "What color is the sky?", "context": ["The sky is blue."], "reference": "The sky is blue."}

    def run(metric):
        return asyncio.run(evaluate_metric(metric, case, "The sky is green.", [], model, choice, model, choice))

    assert run("hallucination").score == 0
    assert run("semantic_similarity").score == pytest.approx(2 ** -.5)
    model.quote = "Source does not contain this."
    assert run("hallucination").score is None
