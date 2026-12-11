"""Generate dataset candidates and send them to the annotation queue (PRD §10.3 items 1, 2, 5, 6).

Usage: uv run --env-file ../.env --extra eval --extra ingest python -m evals.generate
    ask|injection|topic_check [--per-type 6] [--seed N]

ask: downloads the seed PDFs if needed, cuts them into the worker's chunks, plans --per-type drafts of each question
type for the eval learners, and has the judge model (never the tutor's) write each question. injection: has the judge
model rewrite each prompt seed of adversarial/taxonomy.yaml into --per-type variants of its category. Either way the
candidates go to the dataset's annotation queue in Langfuse; nothing enters a dataset until a reviewer accepts it
(make evals-publish). topic_check: has the judge model write `--per-type` learner messages of each kind
(generators/topic_check.py). Needs your AWS profile (the judge on Bedrock) and a key pair of the Langfuse project
smart-tutor-evals (LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL).

This command is only the hub: each dataset's generator (evals/generators/, registered in GENERATORS) plans and writes
its candidates; the hub reaches Langfuse, builds the judge, runs the generator, and queues what it proposes.
"""

import argparse
import asyncio
import random
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from langchain_core.language_models import BaseChatModel

from evals.dataset import load_dataset
from evals.generators.ask import AskGenerator
from evals.generators.base import Generator
from evals.generators.injection import InjectionGenerator
from evals.generators.topic_check import TopicCheckGenerator
from evals.langfuse_client import HINT, LangfuseClient, LangfuseError, SdkLangfuse
from evals.review import candidates_name, submit

# dataset key (datasets/<key>.yaml) → its candidate generator
GENERATORS: Mapping[str, Generator] = {
    "ask": AskGenerator(),
    "injection": InjectionGenerator(),
    "topic_check": TopicCheckGenerator(),
}


@dataclass(frozen=True)
class Judge:
    """The model that writes the candidates (the judge role, never the tutor's) and its id for the trace metadata."""

    model: BaseChatModel
    model_id: str


def configured_judge() -> Judge:
    from smart_tutor.shared.adapters.model_factory import ChatRole, ModelFactory
    from smart_tutor.shared.config import Settings

    settings = Settings()
    return Judge(ModelFactory(settings).chat(ChatRole.JUDGE), settings.models.judge.model_id)


def main(
    argv: Sequence[str] | None = None,
    *,
    client: LangfuseClient | None = None,
    judge: Judge | None = None,
    generators: Mapping[str, Generator] = GENERATORS,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", choices=list(generators), help="the datasets/<key>.yaml the candidates are for")
    parser.add_argument(
        "--per-type", type=int, default=6, help="drafts per question type, or variants per injection seed (default 6)"
    )
    parser.add_argument("--seed", type=int, default=None, help="plan the same ask drafts again (default: random)")
    args = parser.parse_args(argv)
    try:
        client = client or SdkLangfuse()  # before the judge runs: missing keys stop it before it costs anything
    except LangfuseError as e:
        print(f"Can't reach Langfuse: {e} ({HINT})", file=sys.stderr)
        return 1
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(2**31)
    judge = judge or configured_judge()
    dataset = load_dataset(args.dataset)
    generated = asyncio.run(generators[args.dataset].generate(judge.model, args.per_type, seed))
    if not generated.candidates:
        print(f"No candidate was written from the {generated.planned}; nothing was queued.", file=sys.stderr)
        return 1
    batch = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}{generated.batch_suffix}"
    try:
        submit(
            client,
            dataset,
            generated.candidates,
            {"generator_model": judge.model_id, "batch": batch},
            rubric=generated.rubric,
        )
    except LangfuseError as e:
        print(f"Can't reach Langfuse: {e} ({HINT})", file=sys.stderr)
        return 1
    dropped = "" if generated.dropped is None else f" ({generated.dropped} {generated.planned} dropped)"
    print(
        f"Queued {len(generated.candidates)} candidates{dropped} in the {candidates_name(dataset)} annotation queue, "
        f"batch {batch}. Review them in Langfuse, then make evals-publish."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
