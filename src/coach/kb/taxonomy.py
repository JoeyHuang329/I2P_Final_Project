"""knowledge/goal_taxonomy.yaml (v4 L1): what people ask for -> clarifying question -> muscles.

Structure is checked here; agreement with muscles.yaml and the catalog is checked by
tests/test_goal_taxonomy.py. Which cards train a muscle always comes from the catalog.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from coach.core.paths import REPO_ROOT
from coach.kb.schema import Bilingual, Strict

TAXONOMY_PATH = REPO_ROOT / "knowledge" / "goal_taxonomy.yaml"


class Keywords(Strict):
    zh_TW: list[str] = Field(min_length=1)
    en: list[str] = Field(min_length=1)


class Unsupported(Strict):
    message: Bilingual
    closest: list[str] = []                     # cards that train it as a secondary muscle


class Option(Bilingual):
    id: str
    muscles: list[str] = Field(min_length=1)
    keywords: Keywords | None = None            # said directly: no question needed
    unsupported: Unsupported | None = None


class Clarify(Strict):
    question: Bilingual
    options: list[Option] = Field(min_length=2)


class Region(Strict):
    names: Bilingual
    keywords: Keywords
    muscles: list[str] = []
    clarify: Clarify | None = None
    unsupported: Unsupported | None = None

    @model_validator(mode="after")
    def _one_way(self) -> Region:
        if bool(self.muscles) == bool(self.clarify):
            raise ValueError("a region needs either muscles or clarify, not both")
        if self.unsupported and self.clarify:
            raise ValueError("mark the option as unsupported, not the region")
        return self


class Avoid(Strict):
    names: Bilingual
    keywords: Keywords
    exclude_exercises: list[str] = []
    exclude_cards: list[str] = []

    @model_validator(mode="after")
    def _not_empty(self) -> Avoid:
        if not (self.exclude_exercises or self.exclude_cards):
            raise ValueError("an avoid rule must exclude something")
        return self


class Taxonomy(Strict):
    schema_ver: Literal[1]
    regions: dict[str, Region]
    avoid: dict[str, Avoid]
    phrases: dict[str, Keywords] = {}           # words the chat understands besides the regions


def load_taxonomy(path: Path = TAXONOMY_PATH) -> Taxonomy:
    return Taxonomy(**yaml.safe_load(Path(path).read_text(encoding="utf-8")))
