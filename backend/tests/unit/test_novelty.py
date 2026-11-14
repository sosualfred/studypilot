"""The novelty gate's pure parts (ALGORITHMS.md 9): the masked text, the structural signature and
the decision, with each failure reason."""

from studypilot.practice.novelty import (
    GateResult,
    Neighbors,
    Reason,
    decide,
    mask_hash,
    masked,
    signature_key,
)


def test_a_numbers_only_rewording_masks_to_the_same_text() -> None:
    a = "A loan of $1,200 at 5% interest runs for 3 years. What is the interest?"
    b = "A loan of  $4,750.50 at 12% interest\nruns for 10 years. What is the Interest?"
    assert masked(a) == "a loan of $# at #% interest runs for # years. what is the interest?"
    assert masked(a) == masked(b)
    assert mask_hash(a) == mask_hash(b)
    assert len(mask_hash(a)) == 64  # sha256 hex
    months = "A loan of $1,200 at 5% interest runs for 3 months. What is the interest?"
    assert mask_hash(months) != mask_hash(a)
    assert masked("Solve $3x^2 + 2x = 0.5$.") == "solve $#x^# + #x = #$."


def test_signatures_compare_without_case_order_or_spacing() -> None:
    a = "givens: Class diagram, code  snippet | unknown: which smell | method: inspection"
    b = "Method:Inspection|Givens: code snippet,class diagram|Unknown: Which smell"
    key = "givens:class diagram,code snippet|method:inspection|unknown:which smell"
    assert signature_key(a) == signature_key(b) == key
    assert signature_key("givens:a,,a|unknown:b") == "givens:a|unknown:b"
    assert signature_key("  Recall a   DEFINITION ") == "recall a definition"
    assert signature_key(a) != signature_key(a.replace("inspection", "refactoring"))


def test_each_failure_reason_and_the_setup_the_retry_names() -> None:
    assert decide(Neighbors()) == GateResult([], None, None)
    assert decide(Neighbors()).passed
    far = decide(Neighbors(nearest=("A worked example.", 0.8499)))
    assert far == GateResult([], None, 0.8499)
    near = decide(Neighbors(nearest=("A worked example.", 0.85)))
    assert near == GateResult([Reason.too_similar], "A worked example.", 0.85)
    assert not near.passed
    same = decide(Neighbors(same_signature="An item with this setup.", nearest=("Far.", 0.5)))
    assert same == GateResult([Reason.same_structure], "An item with this setup.", 0.5)
    reworded = decide(Neighbors(same_mask="The same item with other numbers."))
    assert reworded.reasons == [Reason.numbers_only]
    every = Neighbors(same_mask="Masked.", same_signature="Signature.", nearest=("Near.", 0.97))
    assert decide(every) == GateResult(
        [Reason.numbers_only, Reason.same_structure, Reason.too_similar], "Masked.", 0.97
    )
