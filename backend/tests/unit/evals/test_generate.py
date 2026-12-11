"""make evals-generate: the hub runs the dataset's generator and queues its candidates; for ask, seed chunks →
drafts → judge-written questions → the annotation queue."""

from collections.abc import Collection, Iterable, Sequence
from pathlib import Path

import pytest
from langchain_core.language_models import BaseChatModel

from evals.chunks import SeedChunk
from evals.corpus import SeedDocument
from evals.generate import GENERATORS, Judge, main
from evals.generators.ask import AskGenerator, Write
from evals.generators.base import Generated
from evals.langfuse_client import KEYS, LangfuseError
from evals.learners import Learner
from evals.review import Candidate
from fakes import fake_chat_model
from fakes.langfuse import FakeLangfuse

TEXT = "Agents interleave reasoning traces with actions so that plans can be revised. " * 8
HOLDINGS = {"learner@example.com": ["react-2022", "cot-2022"], "learner2@example.com": ["self-rag-2023"]}
SEEDS = ["react-2022", "cot-2022", "self-rag-2023"]
CHUNKS = {s: [SeedChunk(f"{s}:{i}", s, i, 1, TEXT) for i in range(4)] for s in SEEDS}


JUDGE = Judge(fake_chat_model(), "m")


async def asks(kind: str, passages: Sequence[SeedChunk]) -> str | None:
    return f"{kind} about {passages[0].id}?"


def ask(write: Write) -> dict[str, AskGenerator]:
    return {"ask": AskGenerator(write=write, chunks=CHUNKS, holdings=HOLDINGS)}


class Stub:
    """A generator that records how the hub called it and proposes one candidate."""

    def __init__(self) -> None:
        self.calls: list[tuple[BaseChatModel, int, int]] = []

    async def generate(self, judge: BaseChatModel, per_type: int, seed: int) -> Generated:
        self.calls.append((judge, per_type, seed))
        candidate = Candidate({"question": "Q?"}, {"covered": True}, "factual", ())
        return Generated([candidate], rubric="Accept stubs.", planned="stubs", batch_suffix="-stub", dropped=2)


def test_the_hub_runs_the_datasets_generator_and_queues_what_it_proposes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client, stub = FakeLangfuse(), Stub()
    code = main(["ask", "--per-type", "3", "--seed", "5"], client=client, judge=JUDGE, generators={"ask": stub})
    assert code == 0 and stub.calls == [(JUDGE.model, 3, 5)]
    [queue] = client.queues.values()
    assert queue.description.endswith("Accept stubs.")
    [trace] = [client.traces_by_id[i] for i in queue.trace_ids]
    assert trace.metadata["generator_model"] == "m" and trace.metadata["batch"].endswith("-stub")
    assert "Queued 1 candidates (2 stubs dropped)" in capsys.readouterr().out


def test_the_datasets_are_the_registered_generators(capsys: pytest.CaptureFixture[str]) -> None:
    assert set(GENERATORS) == {"ask", "injection", "topic_check"}
    with pytest.raises(SystemExit):
        main(["injection"], client=FakeLangfuse(), judge=JUDGE, generators={"ask": Stub()})
    assert "invalid choice: 'injection'" in capsys.readouterr().err


def test_candidates_of_every_type_reach_the_queue(capsys: pytest.CaptureFixture[str]) -> None:
    client = FakeLangfuse()
    code = main(
        ["ask", "--per-type", "2", "--seed", "3"],
        client=client,
        judge=Judge(fake_chat_model(), "qwen.qwen3-32b-v1:0"),
        generators=ask(asks),
    )
    assert code == 0
    [queue] = client.queues.values()
    assert queue.name == "smart-tutor-ask-candidates" and len(queue.trace_ids) == 16
    traces = [client.traces_by_id[i] for i in queue.trace_ids]
    assert all(t.metadata["generator_model"] == "qwen.qwen3-32b-v1:0" for t in traces)
    assert len({t.metadata["batch"] for t in traces}) == 1
    out = capsys.readouterr().out
    assert "16 candidates" in out and "smart-tutor-ask-candidates" in out and "Review them in Langfuse" in out


def test_no_candidate_written_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    async def nothing(kind: str, passages: Sequence[SeedChunk]) -> str | None:
        return None

    client = FakeLangfuse()
    code = main(["ask"], client=client, judge=JUDGE, generators=ask(nothing))
    assert code == 1 and client.queues == {}
    assert "no candidate" in capsys.readouterr().err.lower()


def test_a_langfuse_error_exits_1_with_a_hint(capsys: pytest.CaptureFixture[str]) -> None:
    class NoKey(FakeLangfuse):
        def queue_id(self, name: str) -> str | None:
            raise LangfuseError("401: Invalid credentials")

    code = main(["ask"], client=NoKey(), judge=JUDGE, generators=ask(asks))
    err = capsys.readouterr().err
    assert code == 1 and "Can't reach Langfuse: 401" in err and all(key in err for key in KEYS)


def test_missing_langfuse_keys_stop_before_the_judge_writes_anything(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    written: list[str] = []

    async def counted(kind: str, passages: Sequence[SeedChunk]) -> str | None:
        written.append(kind)
        return None

    code = main(["ask"], judge=JUDGE, generators=ask(counted))
    assert code == 1 and written == [] and "LANGFUSE_PUBLIC_KEY" in capsys.readouterr().err


def test_injection_eval_documents_are_not_downloaded_or_chunked_for_ask_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeds = {
        "react-2022": SeedDocument("react-2022", "u", "a", ("X",), "r.pdf"),
        "adv-react": SeedDocument("adv-react", None, "b", ("X",), "a.pdf", adversarial=True, injection_eval=True),
    }
    downloaded: list[list[str]] = []

    def fake_download(documents: Iterable[SeedDocument]) -> dict[str, Path]:
        downloaded.append([d.id for d in documents])
        return {}

    known: list[Collection[str]] = []

    def fake_load_learners(path: Path, known_ids: Collection[str]) -> list[Learner]:
        known.append(set(known_ids))
        return [Learner("learner@example.com", "pw", ("react-2022",))]

    monkeypatch.setattr("evals.generators.ask.load_manifest", lambda: seeds)
    monkeypatch.setattr("evals.generators.ask.download", fake_download)
    monkeypatch.setattr("evals.generators.ask.seed_chunks", lambda paths: CHUNKS)
    monkeypatch.setattr("evals.generators.ask.load_learners", fake_load_learners)
    main(["ask", "--per-type", "1"], client=FakeLangfuse(), judge=JUDGE, generators={"ask": AskGenerator(write=asks)})
    assert downloaded == [["react-2022"]]
    assert known == [{"react-2022", "adv-react"}]
