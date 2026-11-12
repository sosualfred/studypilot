"""Grading schemes, results and the projection through the API (M-01 acceptance)."""

from typing import Any

import httpx
import pytest

from .events_harness import assert_emitted
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other

GOLDEN_A = [
    {"name": "Assignments", "kind": "assignment", "weight_pct": "30", "item_count": 3},
    {"name": "Midterm", "kind": "midterm", "weight_pct": "30"},
    {"name": "Final", "kind": "final", "weight_pct": "40"},
]


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


async def new_course(client: httpx.AsyncClient, csrf: dict[str, str]) -> str:
    r = await client.post(
        "/api/courses", json={"code": "SOEN 6441", "term": "2027-winter"}, headers=csrf
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def put_scheme(
    client: httpx.AsyncClient, csrf: dict[str, str], course: str, components: list[Any]
) -> httpx.Response:
    return await client.put(
        f"/api/courses/{course}/grading-scheme", json={"components": components}, headers=csrf
    )


async def record(
    client: httpx.AsyncClient, csrf: dict[str, str], course: str, component: str, **body: Any
) -> httpx.Response:
    return await client.post(
        f"/api/courses/{course}/results", json={"component_id": component, **body}, headers=csrf
    )


async def test_golden_case_a_end_to_end(client: httpx.AsyncClient, csrf: dict[str, str]) -> None:
    course = await new_course(client, csrf)
    r = await put_scheme(client, csrf, course, [*GOLDEN_A[:2], {**GOLDEN_A[2], "weight_pct": 30}])
    assert r.status_code == 422
    assert r.json()["errors"] == [
        {
            "field": "components",
            "message": "Weights add up to 90%, so 10% is missing. Bonus weights do not count.",
        }
    ]

    r = await put_scheme(client, csrf, course, GOLDEN_A)
    assert r.status_code == 200, r.text
    assignments, midterm, _final = (c["id"] for c in r.json()["components"])
    await assert_emitted("GradingSchemeSet", course_id=course)
    for body in [
        {"component": assignments, "item_index": 1, "score": 80, "max_score": 100},
        {"component": assignments, "item_index": 2, "score": 18, "max_score": 20},
        {"component": midterm, "score": 70, "max_score": 100},
    ]:
        assert (await record(client, csrf, course, **body)).status_code == 201
    await assert_emitted("ResultRecorded", course_id=course, component_id=midterm)

    p = (await client.get(f"/api/courses/{course}/projection", params={"target": "A-"})).json()
    assert (p["locked_in"], p["current_average_pct"], p["remaining_weight"], p["max_total"]) == (
        "38.00",
        "76.00",
        "50.00",
        "88.00",
    )
    assert p["cutoffs_assumed"] is True  # the course has no cutoffs of its own
    letters = {n["letter"]: n for n in p["letters"]}
    assert letters["A-"] == {
        "letter": "A-",
        "min_pct": "80",
        "status": "reachable",
        "needed_pct": "84.00",
        "formula": "(80.00 - 38.00) / 50.00 = 84.00%",
    }
    assert (letters["A+"]["status"], letters["A+"]["needed_pct"]) == ("not_reachable", "104.00")
    target = p["target"]
    assert (target["needed_pct"], target["formula"]) == (
        "83.75",
        "(80.00 - 38.00 - 8.50) / 40.00 = 83.75%",
    )
    assert (p["projected_total"], p["projected_letter"]) == ("76.90", "B")
    standings = {c["name"]: c for c in p["components"]}
    assert (standings["Assignments"]["counted"], standings["Assignments"]["points"]) == (2, "17.00")


async def test_golden_case_b_drops_the_lowest(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf)
    scheme = [
        {"name": "Quizzes", "kind": "quiz", "weight_pct": 20, "item_count": 5, "drop_lowest": 1},
        {"name": "Final", "kind": "final", "weight_pct": 80},
    ]
    quizzes = (await put_scheme(client, csrf, course, scheme)).json()["components"][0]["id"]

    async def quiz_points() -> str:
        p = (await client.get(f"/api/courses/{course}/projection")).json()
        return p["components"][0]["points"]

    for i, score in enumerate([60, 100, 80], start=1):
        await record(client, csrf, course, quizzes, item_index=i, score=score, max_score=100)
    assert await quiz_points() == "12.00"
    for i, score in [(4, 90), (5, 70)]:
        await record(client, csrf, course, quizzes, item_index=i, score=score, max_score=100)
    assert await quiz_points() == "17.00"


async def test_results_are_validated_and_the_scheme_protects_them(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf)
    assert (await client.get(f"/api/courses/{course}/projection")).status_code == 409
    bad = [{**GOLDEN_A[0], "drop_lowest": 3}, *GOLDEN_A[1:]]
    r = await put_scheme(client, csrf, course, bad)
    assert r.json()["errors"][0]["field"] == "components.0.drop_lowest"
    components = (await put_scheme(client, csrf, course, GOLDEN_A)).json()["components"]
    assignments = components[0]["id"]

    r = await record(client, csrf, course, assignments, item_index=4, score=1, max_score=1)
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "item_index")
    r = await record(client, csrf, course, assignments, item_index=3, score=11, max_score=10)
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "score")
    result = await record(client, csrf, course, assignments, item_index=3, score=9, max_score=10)
    result_id = result.json()["id"]
    r = await record(client, csrf, course, assignments, item_index=3, score=8, max_score=10)
    assert r.status_code == 409

    shrunk = [{**components[0], "item_count": 2}, *components[1:]]
    r = await put_scheme(client, csrf, course, shrunk)
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "components.0.item_count")
    removed = [*components[1:], {**components[0], "id": None, "name": "Labs", "kind": "lab"}]
    assert (await put_scheme(client, csrf, course, removed)).status_code == 409

    r = await client.patch(f"/api/results/{result_id}", json={"score": 10}, headers=csrf)
    assert r.json()["score"] == "10.000"
    await assert_emitted("ResultRecorded", result_id=result_id, score="10.000")
    assert (await client.delete(f"/api/results/{result_id}", headers=csrf)).status_code == 204
    await assert_emitted("ResultDeleted", result_id=result_id)
    assert (await put_scheme(client, csrf, course, removed)).status_code == 200

    params = {"target": "Z"}
    r = await client.get(f"/api/courses/{course}/projection", params=params)
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "target")
    r = await client.get(f"/api/courses/{course}/projection", params={"assume": "custom"})
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "assume_pct")


async def test_grading_is_scoped_to_its_user(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    course = await new_course(client, csrf)
    component = (await put_scheme(client, csrf, course, GOLDEN_A)).json()["components"][1]["id"]
    result = (await record(client, csrf, course, component, score=7, max_score=10)).json()
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        for path in ("grading-scheme", "results", "projection"):
            assert (await other.get(f"/api/courses/{course}/{path}")).status_code == 404
        r = await other.patch(f"/api/results/{result['id']}", json={"score": 1}, headers=other_csrf)
        assert r.status_code == 404
        r = await other.delete(f"/api/results/{result['id']}", headers=other_csrf)
        assert r.status_code == 404
        mine = await new_course(other, other_csrf)
        r = await record(other, other_csrf, mine, component, score=1, max_score=1)
        assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "component_id")


async def test_unsafe_grading_calls_need_the_csrf_token(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf)
    component = (await put_scheme(client, csrf, course, GOLDEN_A)).json()["components"][1]["id"]
    result = (await record(client, csrf, course, component, score=7, max_score=10)).json()["id"]
    for method, path, body in [
        ("PUT", f"/api/courses/{course}/grading-scheme", {"components": GOLDEN_A}),
        (
            "POST",
            f"/api/courses/{course}/results",
            {"component_id": component, "score": 1, "max_score": 1},
        ),
        ("PATCH", f"/api/results/{result}", {"score": 1}),
        ("DELETE", f"/api/results/{result}", None),
    ]:
        r = await client.request(method, path, json=body)
        assert (r.status_code, r.json()["code"]) == (403, "csrf_failed"), (method, path)
