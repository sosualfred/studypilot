"""Courses CRUD, user scoping and duplicates (P0-09)."""

import httpx
import pytest

from .events_harness import assert_emitted
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other


async def test_course_crud(client: httpx.AsyncClient, fake_google: FakeGoogle) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    body = {
        "code": " soen  6441 ",
        "term": "2027-winter",
        "title": "Advanced Programming Practices",
        "credits": "4",
        "target_letter": "A",
    }
    r = await client.post("/api/courses", json=body, headers=csrf)
    assert r.status_code == 201, r.text
    course = r.json()
    assert (course["code"], course["term"], course["credits"], course["ai_policy"]) == (
        "SOEN 6441",
        "2027-winter",
        "4.0",
        "unknown",
    )
    event = await assert_emitted("CourseCreated", course_id=course["id"], code="SOEN 6441")
    assert str(event.user_id) == (await client.get("/api/me")).json()["user"]["id"]

    r = await client.patch(
        f"/api/courses/{course['id']}", json={"title": "APP", "credits": None}, headers=csrf
    )
    assert (r.status_code, r.json()["title"], r.json()["credits"]) == (200, "APP", None)
    assert [c["id"] for c in (await client.get("/api/courses")).json()] == [course["id"]]

    assert (await client.delete(f"/api/courses/{course['id']}", headers=csrf)).status_code == 204
    assert (await client.get("/api/courses")).json() == []
    r = await client.patch(f"/api/courses/{course['id']}", json={"title": "x"}, headers=csrf)
    assert r.status_code == 404


async def test_courses_list_newest_term_first(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    """Within a year, fall is newest and winter oldest; the term text alone sorts them backwards."""
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    for code, term in [
        ("SOEN 6441", "2026-winter"),
        ("SOEN 6011", "2026-fall"),
        ("COMP 6231", "2026-fall"),
        ("SOEN 6461", "2026-summer"),
        ("SOEN 7481", "2027-winter"),
    ]:
        r = await client.post("/api/courses", json={"code": code, "term": term}, headers=csrf)
        assert r.status_code == 201, r.text
    listed = [(c["term"], c["code"]) for c in (await client.get("/api/courses")).json()]
    assert listed == [
        ("2027-winter", "SOEN 7481"),
        ("2026-fall", "COMP 6231"),
        ("2026-fall", "SOEN 6011"),
        ("2026-summer", "SOEN 6461"),
        ("2026-winter", "SOEN 6441"),
    ]


async def test_duplicate_code_and_term_is_409(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    first = {"code": "COMP 6231", "term": "2027-winter"}
    assert (await client.post("/api/courses", json=first, headers=csrf)).status_code == 201
    r = await client.post("/api/courses", json={**first, "code": "comp 6231"}, headers=csrf)
    assert (r.status_code, r.json()["code"]) == (409, "conflict")
    other_term = {**first, "term": "2027-summer"}
    r = await client.post("/api/courses", json=other_term, headers=csrf)
    assert r.status_code == 201
    r = await client.patch(
        f"/api/courses/{r.json()['id']}", json={"term": "2027-winter"}, headers=csrf
    )
    assert r.status_code == 409


async def test_courses_are_scoped_to_their_user(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    course = (
        await client.post(
            "/api/courses", json={"code": "SOEN 6011", "term": "2027-fall"}, headers=csrf
        )
    ).json()
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.get("/api/courses")).json() == []
        url = f"/api/courses/{course['id']}"
        assert (
            await other.patch(url, json={"title": "mine"}, headers=other_csrf)
        ).status_code == 404
        assert (await other.delete(url, headers=other_csrf)).status_code == 404
        # The same code and term is fine for another user.
        r = await other.post(
            "/api/courses", json={"code": "SOEN 6011", "term": "2027-fall"}, headers=other_csrf
        )
        assert r.status_code == 201
    assert (await client.get("/api/courses")).json()[0]["title"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"code": "SOEN 6441", "term": "winter-2027"},
        {"code": "S", "term": "2027-winter"},
        {"code": "SOEN 6441", "term": "2027-winter", "target_letter": "A++"},
        {"code": "SOEN 6441", "term": "2027-winter", "credits": "0"},
        {"code": "SOEN 6441", "term": "2027-winter", "color": "red"},
    ],
    ids=["term", "code", "letter", "credits", "unknown_field"],
)
async def test_invalid_courses_are_422(
    client: httpx.AsyncClient, fake_google: FakeGoogle, body: dict[str, str]
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    r = await client.post("/api/courses", json=body, headers=csrf)
    assert (r.status_code, r.json()["code"]) == (422, "validation_error"), r.text
