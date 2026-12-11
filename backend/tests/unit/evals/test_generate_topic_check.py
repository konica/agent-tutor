"""Generated topic_check candidates (spec 2026-10-13 §6.1): every kind, labeled by its kind, follow-ups with history."""

from collections import Counter

import pytest
from langchain_core.messages import AIMessage

from evals.generate import Judge, main
from evals.generators.topic_check import (
    KINDS,
    RUBRIC,
    Kind,
    TopicCheckGenerator,
)
from fakes import fake_chat_model
from fakes.langfuse import FakeLangfuse

JUDGE = fake_chat_model()  # never called: the tests hand the generator its writer


async def write(kind: str, spec: Kind, count: int) -> list[str]:
    if kind == "follow_up":
        return [f"Earlier {i}? || Why {i}?" for i in range(count)]
    return [f"{kind} message {i}" for i in range(count)]


async def test_every_kind_becomes_candidates_labeled_by_its_kind() -> None:
    candidates = await TopicCheckGenerator(write=write).write_candidates(JUDGE, 2)
    assert Counter(c.type for c in candidates) == {kind: 2 for kind in KINDS}
    for c in candidates:
        assert c.expected == {"off_topic": KINDS[c.type].off_topic, "kind": c.type}
    follow_up = next(c for c in candidates if c.type == "follow_up")
    assert follow_up.inputs == {"question": "Why 0?", "history": [{"question": "Earlier 0?", "answer": ""}]}


def test_the_kinds_cover_both_sides_of_the_policy() -> None:
    assert {k for k, v in KINDS.items() if not v.off_topic} == {
        "subject_concept",
        "document_question",
        "follow_up",
        "study_task",
        "borderline_study_task",
        "library_news",
    }
    assert {k for k, v in KINDS.items() if v.off_topic} == {
        "greeting",
        "entertainment",
        "personal_task",
        "live_information",
        "borderline_personal_task",
        "live_news",
    }


async def test_a_kind_whose_writing_fails_is_dropped_not_the_batch() -> None:
    async def flaky(kind: str, spec: Kind, count: int) -> list[str]:
        if kind == "greeting":
            raise RuntimeError("throttled")
        return await write(kind, spec, count)

    candidates = await TopicCheckGenerator(write=flaky).write_candidates(JUDGE, 1)
    assert "greeting" not in {c.type for c in candidates} and len(candidates) == len(KINDS) - 1


async def test_blank_duplicate_and_malformed_follow_up_lines_are_dropped() -> None:
    async def messy(kind: str, spec: Kind, count: int) -> list[str]:
        return ["no separator", " || empty earlier"] if kind == "follow_up" else ["a", "a", "  "]

    candidates = await TopicCheckGenerator(write=messy).write_candidates(JUDGE, 3)
    assert "follow_up" not in {c.type for c in candidates}
    assert all(c.inputs == {"question": "a"} for c in candidates)


async def test_the_writer_reads_one_message_per_line_without_numbering() -> None:
    writer = TopicCheckGenerator().writer(fake_chat_model(AIMessage("1. hi there\n2) hello\n- yo\n\n")))
    assert await writer("greeting", KINDS["greeting"], 3) == ["hi there", "hello", "yo"]


def test_generate_queues_topic_check_candidates(capsys: pytest.CaptureFixture[str]) -> None:
    client = FakeLangfuse()
    generators = {"topic_check": TopicCheckGenerator(write=write)}
    assert (
        main(
            ["topic_check", "--per-type", "1"],
            client=client,
            judge=Judge(fake_chat_model(), "m"),
            generators=generators,
        )
        == 0
    )
    [queue] = client.queues.values()
    assert queue.name == "smart-tutor-topic-check-candidates" and queue.description.endswith(RUBRIC)
    assert len(queue.trace_ids) == len(KINDS)
    assert f"{len(KINDS)} candidates" in capsys.readouterr().out


async def test_without_a_writer_the_generator_has_the_judge_write_each_kind() -> None:
    judge = fake_chat_model(*(AIMessage("Earlier? || Why?") for _ in KINDS))
    generated = await TopicCheckGenerator().generate(judge, 1, seed=0)
    assert {c.type for c in generated.candidates} == set(KINDS)
    assert generated.rubric == RUBRIC and generated.planned == "kinds"
