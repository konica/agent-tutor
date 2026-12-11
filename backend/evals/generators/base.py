"""What evals.generate (the hub) needs from a dataset's candidate generator.

A generator owns everything about its dataset: what it plans from, its writer (built from the judge model unless a
test hands it one), and its review rubric. The hub only parses the command, reaches Langfuse, builds the judge, runs
the generator, and queues what it proposes.
"""

from dataclasses import dataclass
from typing import Protocol

from langchain_core.language_models import BaseChatModel

from evals.review import Candidate


@dataclass(frozen=True)
class Generated:
    """The candidates of one generator run, and how the hub labels and reports them."""

    candidates: list[Candidate]
    rubric: str  # what a reviewer accepts, shown on the dataset's annotation queue
    planned: str  # what the candidates were written from, plural ("drafts"): named when none was written
    batch_suffix: str = ""  # added to the batch's timestamp, e.g. the seed that plans the same drafts again
    dropped: int | None = None  # planned items that gave no candidate, when the generator counts them


class Generator(Protocol):
    async def generate(self, judge: BaseChatModel, per_type: int, seed: int) -> Generated:
        """Propose candidates: `per_type` of each type the dataset plans, with `judge` (never the tutor's model)
        writing them; `seed` makes a seeded plan repeatable."""
        ...
