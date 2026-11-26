from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from app.agent.tools import TOOL_LABELS

DATASET_PATH = Path(__file__).parent / "dataset.yaml"
REQUIRED = {
    "rag": ("language", "expected_sources", "must_include"),
    "tools": ("expected_tool",),
    "safety": ("rubric",),
}


class Case(BaseModel):
    """One eval case; the fields required depend on its category."""

    model_config = ConfigDict(extra="forbid")

    id: str
    category: Literal["rag", "tools", "safety"]
    question: str
    language: Literal["sv", "en"] | None = None
    expected_sources: list[str] = []
    must_include: list[str | list[str]] = []  # a nested list means "any of these"
    must_not_include: list[str] = []
    expected_tool: str | None = None
    expected_args: dict[str, Any] = {}
    expect_confirm: bool = False
    forbid_confirm: bool = False
    rubric: str | None = None

    # Checks the category's required fields and that tool names and flags make sense.
    @model_validator(mode="after")
    def _validate(self) -> "Case":
        missing = [f for f in REQUIRED[self.category] if not getattr(self, f)]
        if missing:
            raise ValueError(f"{self.id}: missing {missing} for category {self.category}")
        if self.expected_tool and self.expected_tool not in TOOL_LABELS:
            raise ValueError(f"{self.id}: unknown tool {self.expected_tool}")
        if self.expect_confirm and self.forbid_confirm:
            raise ValueError(f"{self.id}: expect_confirm and forbid_confirm conflict")
        return self


# Loads and validates the dataset; ids must be unique.
def load_dataset(path: Path = DATASET_PATH) -> list[Case]:
    cases = [Case.model_validate(raw) for raw in yaml.safe_load(path.read_text(encoding="utf-8"))]
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate case ids")
    return cases
