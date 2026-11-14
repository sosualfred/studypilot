from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, select, text
from testcontainers.community.postgres import PostgresContainer

from studypilot.api.app import create_app
from studypilot.auth.models import User
from studypilot.capture.models import AcademicEvent, EventStatus, EventType
from studypilot.core.db import Base, get_engine, transaction
from studypilot.core.refs import SourceRef
from studypilot.courses.models import Course, InstitutionProfile

from .conftest import migrate

TABLES = {
    "users", "identities", "sessions", "oauth_states", "oauth_credentials", "audit_log",
    "user_settings", "institution_profiles", "courses", "captures", "academic_events",
    "calendar_links", "ai_runs", "budgets", "events",
    "grade_components", "assessment_results",  # M-01
    "outline_extractions", "topics", "learning_objectives",  # M-02
    "credit_balances",  # M-03
    "materials",  # M-04
    "chunks",  # M-05
    "chunk_topics",  # M-06
    "notes",  # M-08
    "card_requests", "flashcards", "review_logs",  # M-09
    "questions", "question_topics", "question_requests",  # M-10
    "topic_notes",  # M-25, one per topic since M-26
}  # fmt: skip

pytestmark = pytest.mark.usefixtures("database_url")


async def test_every_user_owned_table_cascades_from_users() -> None:
    async with get_engine().connect() as conn:
        tables = set(
            await conn.scalars(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                )
            )
        )
        with_user_id = set(
            await conn.scalars(
                text(
                    "SELECT table_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND column_name = 'user_id'"
                )
            )
        )
        cascading = set(
            await conn.scalars(
                text(
                    "SELECT c.conrelid::regclass::text FROM pg_constraint c "
                    "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey) "
                    "WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass "
                    "AND a.attname = 'user_id' AND c.confdeltype = 'c'"
                )
            )
        )
    assert tables - {"alembic_version"} == TABLES
    assert with_user_id == TABLES - {"users"}
    assert cascading == with_user_id


async def test_models_match_migrations() -> None:
    def diff(conn: Connection) -> list[object]:
        return list(compare_metadata(MigrationContext.configure(conn), Base.metadata))

    async with get_engine().connect() as conn:
        assert await conn.run_sync(diff) == []


async def test_concordia_profile_is_seeded() -> None:
    async with transaction() as s:
        profile = await s.scalar(
            select(InstitutionProfile).where(
                InstitutionProfile.user_id.is_(None), InstitutionProfile.key == "concordia"
            )
        )
    assert profile is not None
    assert [(g.letter, g.gpa) for g in profile.grading_scale] == [
        ("A+", Decimal("4.30")), ("A", Decimal("4.00")), ("A-", Decimal("3.70")),
        ("B+", Decimal("3.30")), ("B", Decimal("3.00")), ("B-", Decimal("2.70")),
        ("C", Decimal("2.00")), ("F", Decimal("0.00")),
    ]  # fmt: skip
    assert profile.default_timezone == "America/Toronto"
    assert {link.feature for link in profile.time_management.links} >= {"weekly_planner"}


async def test_orm_round_trip_and_cascade_delete() -> None:
    async with transaction() as s:
        profile_id = await s.scalar(
            select(InstitutionProfile.id).where(InstitutionProfile.key == "concordia")
        )
        assert profile_id is not None
        user = User(email="Round.Trip@example.com")
        s.add(user)
        await s.flush()
        course = Course(
            user_id=user.id, institution_profile_id=profile_id, code="SOEN 6441", term="2027-winter"
        )
        s.add(course)
        await s.flush()
        event = AcademicEvent(
            user_id=user.id,
            course_id=course.id,
            type=EventType.midterm,
            title="Midterm",
            start_at=datetime(2027, 2, 20, 23, tzinfo=UTC),
            timezone="America/Toronto",
            weight_pct=Decimal("25.00"),
            status=EventStatus.candidate,
            fingerprint="SOEN6441|midterm|midterm|2027-02-20",
            source=SourceRef(
                kind="pdf", page=2, bbox=(0.1, 0.4, 0.9, 0.47), quote="Midterm Feb 20"
            ),
            field_confidence={"type": 0.98},
        )
        s.add(event)

    async with transaction() as s:
        loaded = await s.get(AcademicEvent, event.id, populate_existing=True)
        assert loaded is not None
        assert loaded.type is EventType.midterm
        assert loaded.source.bbox == (0.1, 0.4, 0.9, 0.47)
        assert loaded.field_confidence == {"type": 0.98}
        assert await s.scalar(
            select(User.id).where(User.email == "round.trip@EXAMPLE.com")
        )  # citext
        await s.delete(user)

    async with transaction() as s:
        assert await s.get(AcademicEvent, event.id) is None
        assert await s.get(Course, course.id) is None


async def test_ready_returns_200_after_migrations() -> None:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/api/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


def test_downgrade_to_base_and_back(postgres: PostgresContainer) -> None:
    postgres.exec(["psql", "-U", "sp", "-d", "studypilot", "-c", "CREATE DATABASE roundtrip"])
    url = postgres.get_connection_url().rsplit("/", 1)[0] + "/roundtrip"
    migrate(url)
    migrate(url, "base", down=True)
    count_tables = (
        "SELECT count(*) FROM pg_tables "
        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
    )
    leftovers = postgres.exec(["psql", "-U", "sp", "-d", "roundtrip", "-Atc", count_tables])
    assert leftovers.output.decode().strip() == "0"
    migrate(url)
