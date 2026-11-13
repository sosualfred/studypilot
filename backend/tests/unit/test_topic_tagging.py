"""Topic tagging (M-06): prompts, and model output turned into tags and suggestions."""

from studypilot.core.ids import new_id
from studypilot.courses.service import TopicBrief
from studypilot.materials import tagging
from studypilot.materials.ai_schemas import (
    ChunkTagBatch,
    ChunkTags,
    ProposedTopic,
    TopicFit,
    TopicProposal,
)
from studypilot.materials.tagging import ChunkText, Tag

DEBT = TopicBrief(new_id(), "Technical debt", 3, "Borrowing time.", ("Explain interest",))
SLICING = TopicBrief(new_id(), "Program slicing", None, None, ())


def test_the_prompt_lists_topics_by_key_and_the_chunks_as_data() -> None:
    chunks = [
        ChunkText("Week 3 deck", None, 4, ["Debt", "Interest"], "Interest is extra effort."),
        ChunkText("Notes", 2, None, [], "x" * 5000),
    ]
    prompt = tagging.tag_prompt([DEBT, SLICING], chunks)
    assert prompt.startswith(
        "Topics\nT1: Technical debt (week 3). Borrowing time. Objectives: Explain interest.\n"
        "T2: Program slicing.\n\n"
    )
    assert "[C1] Week 3 deck · slide 4 · Debt > Interest\nInterest is extra effort." in prompt
    assert "[C2] Notes · page 2\n" + "x" * tagging.CHUNK_CHARS + "\n</untrusted_source>" in prompt
    assert prompt.index('<untrusted_source kind="course_material">') < prompt.index("[C1]")


def test_tags_use_only_known_topic_keys_and_chunk_numbers() -> None:
    ids = [new_id(), new_id()]
    output = ChunkTagBatch(
        chunks=[
            ChunkTags(
                chunk=1,
                topics=[
                    TopicFit(topic="T1", fit="main"),
                    TopicFit(topic="T9", fit="main"),  # no such topic
                    TopicFit(topic=" t2 ", fit="partial"),
                ],
            ),
            ChunkTags(chunk=3, topics=[TopicFit(topic="T1", fit="main")]),  # no such chunk
            ChunkTags(chunk=0, topics=[TopicFit(topic="T1", fit="main")]),
            ChunkTags(chunk=2, topics=[]),  # nothing fits
        ]
    )
    assert tagging.tags_from(output, [DEBT, SLICING], ids) == [
        Tag(ids[0], DEBT.id, 1.0),
        Tag(ids[0], SLICING.id, 0.5),
    ]


def test_a_chunk_keeps_its_best_fit_and_at_most_three_topics() -> None:
    topics = [TopicBrief(new_id(), f"Topic {i}", None, None, ()) for i in range(5)]
    chunk = new_id()
    output = ChunkTagBatch(
        chunks=[
            ChunkTags(chunk=1, topics=[TopicFit(topic="T1", fit="partial")]),
            ChunkTags(
                chunk=1,
                topics=[
                    TopicFit(topic="T1", fit="main"),
                    TopicFit(topic="T2", fit="partial"),
                    TopicFit(topic="T3", fit="main"),
                    TopicFit(topic="T4", fit="main"),  # a fourth topic
                ],
            ),
        ]
    )
    assert tagging.tags_from(output, topics, [chunk]) == [
        Tag(chunk, topics[0].id, 1.0),
        Tag(chunk, topics[1].id, 0.5),
        Tag(chunk, topics[2].id, 1.0),
    ]


def test_batches_hold_up_to_20_chunks_of_one_material() -> None:
    a, b = new_id(), new_id()
    chunks = [(new_id(), a) for _ in range(25)] + [(new_id(), b) for _ in range(3)]
    got = tagging.batches(chunks)
    assert [len(x) for x in got] == [20, 5, 3]
    assert got[2] == [c for c, _ in chunks[25:]]


def test_the_outline_has_a_line_per_material_and_per_new_heading() -> None:
    rows = [
        ("Week 3 deck", "lecture", ["Technical debt"], "Technical debt"),
        ("Week 3 deck", "lecture", ["Technical debt"], "More on it"),
        ("Week 3 deck", "lecture", [], "  Questions?\n "),  # no heading: its opening words
        ("Notes", "notes", ["Slicing", "Static"], "A static slice"),
    ]
    assert tagging.outline_lines(rows) == [
        "Week 3 deck (lecture)",
        "- Technical debt",
        "- Questions?",
        "Notes (notes)",
        "- Slicing > Static",
    ]


def test_the_proposal_prompt_names_known_topics_and_wraps_the_headings() -> None:
    prompt = tagging.proposal_prompt(["Technical debt", "Refactoring"], ["Deck (lecture)", "- X"])
    assert prompt.startswith("The course already has these topics: Technical debt; Refactoring.")
    assert '<untrusted_source kind="material_headings">\nDeck (lecture)\n- X\n' in prompt
    assert tagging.proposal_prompt([], []).startswith("The course has no topics yet.")


def test_suggestions_leave_out_known_and_repeated_names() -> None:
    output = TopicProposal(
        topics=[
            ProposedTopic(name="technical  debt"),
            ProposedTopic(name=" Refactoring ", week=4),
            ProposedTopic(name="refactoring"),
        ]
    )
    assert tagging.new_proposals(output, ["Technical debt"]) == [
        ProposedTopic(name="Refactoring", week=4)
    ]
