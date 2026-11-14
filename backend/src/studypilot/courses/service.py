"""Courses, grading schemes, results, projections and topics (API.md 3.3, 4 and 4.1). Every
query is scoped to the user; another user's course is a 404."""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any
from uuid import UUID

from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from studypilot.core.time import utc_now
from studypilot.courses import grades
from studypilot.courses.events import (
    CourseCreated,
    GradingSchemeSet,
    ResultDeleted,
    ResultRecorded,
    SchemeComponent,
    TopicsUpdated,
)
from studypilot.courses.models import (
    AssessmentResult,
    Course,
    GradeComponent,
    InstitutionProfile,
    LearningObjective,
    Topic,
)
from studypilot.courses.schemas import (
    Assumption,
    ComponentKind,
    ComponentStanding,
    CourseIn,
    CoursePatch,
    GradingSchemeIn,
    LetterNeed,
    ProjectionOut,
    ResultIn,
    ResultPatch,
    TargetNeed,
    TermInfo,
    TopicIn,
    TopicOut,
    TopicPatch,
    TopicsIn,
    TopicSource,
)
from studypilot.events import emit, new_event

DEFAULT_INSTITUTION = "concordia"
DUPLICATE = "uq_courses_user_id_code_term"


async def _default_profile(db: AsyncSession) -> InstitutionProfile:
    profile = await db.scalar(
        select(InstitutionProfile).where(
            InstitutionProfile.user_id.is_(None), InstitutionProfile.key == DEFAULT_INSTITUTION
        )
    )
    if profile is None:  # migration 0002 seeds it
        raise RuntimeError("the concordia institution profile is missing; run just migrate")
    return profile


async def _check_letter(db: AsyncSession, profile_id: UUID, letter: str | None) -> None:
    if letter is None:
        return
    profile = await db.get_one(InstitutionProfile, profile_id)
    letters = [step.letter for step in profile.grading_scale]
    if letter not in letters:
        message = f"must be one of {', '.join(letters)}"
        raise ValidationFailed(errors=[FieldError(field="target_letter", message=message)])


def _duplicate(error: IntegrityError) -> bool:
    return DUPLICATE in str(error.orig)


async def list_courses(db: AsyncSession, user_id: UUID) -> list[Course]:
    """Active courses, newest term first."""
    # "2026-winter" > "2026-fall" as text, so the year and the season sort apart.
    year, season = func.split_part(Course.term, "-", 1), func.split_part(Course.term, "-", 2)
    newest_season = case({"fall": 0, "summer": 1, "winter": 2}, value=season)
    query = (
        select(Course)
        .where(Course.user_id == user_id, Course.archived_at.is_(None))
        .order_by(year.desc(), newest_season, Course.code)
    )
    return list(await db.scalars(query))


async def get_course(db: AsyncSession, user_id: UUID, course_id: UUID) -> Course:
    course = await db.scalar(
        select(Course).where(
            Course.id == course_id, Course.user_id == user_id, Course.archived_at.is_(None)
        )
    )
    if course is None:
        raise NotFound("Course not found.")
    return course


async def create_course(db: AsyncSession, user_id: UUID, data: CourseIn) -> Course:
    """Insert the course and emit CourseCreated; 409 when (code, term) already exists."""
    try:
        async with db.begin():
            profile = await _default_profile(db)
            await _check_letter(db, profile.id, data.target_letter)
            course = Course(user_id=user_id, institution_profile_id=profile.id, **data.model_dump())
            db.add(course)
            await db.flush()
            event = CourseCreated(course_id=course.id, code=course.code, term=course.term)
            await emit(db, new_event(event, aggregate_id=course.id, user_id=user_id))
    except IntegrityError as e:
        if _duplicate(e):
            raise Conflict(f"{data.code} for {data.term} already exists.") from None
        raise
    return course


async def update_course(
    db: AsyncSession, user_id: UUID, course_id: UUID, patch: CoursePatch
) -> Course:
    changes: dict[str, Any] = patch.model_dump(exclude_unset=True)
    for required in ("code", "term"):
        if required in changes and changes[required] is None:
            raise ValidationFailed(errors=[FieldError(field=required, message="cannot be null")])
    try:
        async with db.begin():
            course = await get_course(db, user_id, course_id)
            if "target_letter" in changes:
                await _check_letter(db, course.institution_profile_id, changes["target_letter"])
            for field, value in changes.items():
                setattr(course, field, value)
            await db.flush()
    except IntegrityError as e:
        if _duplicate(e):
            raise Conflict("Another course already has this code and term.") from None
        raise
    return course


async def archive_course(db: AsyncSession, user_id: UUID, course_id: UUID) -> None:
    async with db.begin():
        course = await get_course(db, user_id, course_id)
        course.archived_at = utc_now()


@dataclass(frozen=True)
class CourseBrief:
    id: UUID
    code: str
    title: str | None
    timezone: str  # the institution's default zone


async def course_briefs(db: AsyncSession, user_id: UUID) -> list[CourseBrief]:
    """The user's active courses with their institution's timezone, for extraction context."""
    rows = await db.execute(
        select(Course.id, Course.code, Course.title, InstitutionProfile.default_timezone)
        .join(InstitutionProfile, Course.institution_profile_id == InstitutionProfile.id)
        .where(Course.user_id == user_id, Course.archived_at.is_(None))
        .order_by(Course.code)
    )
    return [CourseBrief(*row) for row in rows]


async def known_terms(db: AsyncSession, user_id: UUID) -> list[TermInfo]:
    """Term dates from the institution profiles of the user's courses (Concordia by default)."""
    profiles = await db.scalars(
        select(InstitutionProfile).where(
            (InstitutionProfile.user_id.is_(None)) | (InstitutionProfile.user_id == user_id)
        )
    )
    return sorted({t.key: t for p in profiles for t in p.terms}.values(), key=lambda t: t.starts_on)


# Grading schemes (API.md 4.1, ALGORITHMS.md 2)
RESULT_DUPLICATE = "uq_assessment_results_component_id_item_index"


def _invalid(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(errors=[FieldError(field=field, message=message)])


def _pct(value: Decimal) -> str:
    return f"{value.normalize():f}"


async def grading_scheme(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[GradeComponent]:
    await get_course(db, user_id, course_id)
    return list(
        await db.scalars(
            select(GradeComponent)
            .where(GradeComponent.user_id == user_id, GradeComponent.course_id == course_id)
            .order_by(GradeComponent.position)
        )
    )


def scheme_errors(data: GradingSchemeIn) -> list[FieldError]:
    errors: list[FieldError] = []
    total = sum((c.weight_pct for c in data.components if not c.is_bonus), Decimal(0))
    if total != 100:
        gap = f"{_pct(100 - total)}% is missing" if total < 100 else f"{_pct(total - 100)}% over"
        message = f"Weights add up to {_pct(total)}%, so {gap}. Bonus weights do not count."
        errors.append(FieldError(field="components", message=message))
    seen: set[UUID] = set()
    for i, c in enumerate(data.components):
        if c.drop_lowest >= c.item_count:
            message = "must be less than the item count"
            errors.append(FieldError(field=f"components.{i}.drop_lowest", message=message))
        if c.id is not None:
            if c.id in seen:
                errors.append(FieldError(field=f"components.{i}.id", message="is a duplicate"))
            seen.add(c.id)
    return errors


async def set_grading_scheme(
    db: AsyncSession, user_id: UUID, course_id: UUID, data: GradingSchemeIn
) -> list[GradeComponent]:
    """Replace the scheme (PUT). Non-bonus weights must add up to 100."""
    if errors := scheme_errors(data):
        raise ValidationFailed(errors=errors)
    async with db.begin():
        return await replace_scheme(db, user_id, course_id, data)


async def replace_scheme(
    db: AsyncSession, user_id: UUID, course_id: UUID, data: GradingSchemeIn
) -> list[GradeComponent]:
    """Inside the caller's transaction: replace the scheme and emit GradingSchemeSet. A component
    with results cannot be removed, or shrunk below an item that has one."""
    existing = {c.id: c for c in await grading_scheme(db, user_id, course_id)}
    maxima = await db.execute(
        select(AssessmentResult.component_id, func.max(AssessmentResult.item_index))
        .where(AssessmentResult.user_id == user_id, AssessmentResult.course_id == course_id)
        .group_by(AssessmentResult.component_id)
    )
    # Not dict(result): a Result has keys(), so dict() would read it as a mapping.
    last_item: dict[UUID, int] = {component: n for component, n in maxima}
    kept = {c.id for c in data.components if c.id is not None}
    for i, c in enumerate(data.components):
        if c.id is not None and c.id not in existing:
            raise _invalid(f"components.{i}.id", "is not a component of this course")
        if c.id is not None and c.item_count < last_item.get(c.id, 0):
            message = f"item {last_item[c.id]} has a result, so keep at least that many"
            raise _invalid(f"components.{i}.item_count", message)
    for component in existing.values():
        if component.id not in kept:
            if component.id in last_item:
                raise Conflict(f"{component.name} has results. Delete them first.")
            await db.delete(component)
    rows: list[GradeComponent] = []
    for position, c in enumerate(data.components):
        row = existing.get(c.id) if c.id is not None else None
        if row is None:
            row = GradeComponent(user_id=user_id, course_id=course_id)
            db.add(row)
        for field, value in c.model_dump(exclude={"id"}).items():
            setattr(row, field, value)
        row.position = position
        rows.append(row)
    await db.flush()
    event = GradingSchemeSet(
        course_id=course_id,
        components=[SchemeComponent.model_validate(r, from_attributes=True) for r in rows],
    )
    await emit(db, new_event(event, aggregate_id=course_id, user_id=user_id))
    return rows


# Results (LRN-1)


async def list_results(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[AssessmentResult]:
    await get_course(db, user_id, course_id)
    return list(
        await db.scalars(
            select(AssessmentResult)
            .where(AssessmentResult.user_id == user_id, AssessmentResult.course_id == course_id)
            .order_by(AssessmentResult.component_id, AssessmentResult.item_index)
        )
    )


def _check_result(row: AssessmentResult, component: GradeComponent) -> None:
    if row.score > row.max_score:
        raise _invalid("score", "can be at most the maximum score")
    if row.item_index > component.item_count:
        raise _invalid("item_index", f"must be between 1 and {component.item_count}")


def _recorded(row: AssessmentResult, user_id: UUID) -> Any:
    event = ResultRecorded(
        result_id=row.id,
        course_id=row.course_id,
        component_id=row.component_id,
        item_index=row.item_index,
        score=row.score,
        max_score=row.max_score,
    )
    return new_event(event, aggregate_id=row.course_id, user_id=user_id)


async def record_result(
    db: AsyncSession, user_id: UUID, course_id: UUID, data: ResultIn
) -> AssessmentResult:
    """Insert a result and emit ResultRecorded; 409 when the item already has one."""
    try:
        async with db.begin():
            await get_course(db, user_id, course_id)
            component = await db.scalar(
                select(GradeComponent).where(
                    GradeComponent.id == data.component_id,
                    GradeComponent.user_id == user_id,
                    GradeComponent.course_id == course_id,
                )
            )
            if component is None:
                raise _invalid("component_id", "is not a component of this course")
            row = AssessmentResult(user_id=user_id, course_id=course_id, **data.model_dump())
            _check_result(row, component)
            db.add(row)
            await db.flush()
            await emit(db, _recorded(row, user_id))
    except IntegrityError as e:
        if RESULT_DUPLICATE in str(e.orig):
            raise Conflict("That item already has a result.") from None
        raise
    return row


async def _result(db: AsyncSession, user_id: UUID, result_id: UUID) -> AssessmentResult:
    row = await db.scalar(
        select(AssessmentResult).where(
            AssessmentResult.id == result_id, AssessmentResult.user_id == user_id
        )
    )
    if row is None:
        raise NotFound("Result not found.")
    return row


async def update_result(
    db: AsyncSession, user_id: UUID, result_id: UUID, patch: ResultPatch
) -> AssessmentResult:
    changes: dict[str, Any] = patch.model_dump(exclude_unset=True)
    for required in ("item_index", "score", "max_score"):
        if required in changes and changes[required] is None:
            raise _invalid(required, "cannot be null")
    try:
        async with db.begin():
            row = await _result(db, user_id, result_id)
            for field, value in changes.items():
                setattr(row, field, value)
            _check_result(row, await db.get_one(GradeComponent, row.component_id))
            await db.flush()
            await emit(db, _recorded(row, user_id))
    except IntegrityError as e:
        if RESULT_DUPLICATE in str(e.orig):
            raise Conflict("That item already has a result.") from None
        raise
    return row


async def delete_result(db: AsyncSession, user_id: UUID, result_id: UUID) -> None:
    async with db.begin():
        row = await _result(db, user_id, result_id)
        await db.delete(row)
        event = ResultDeleted(
            result_id=row.id, course_id=row.course_id, component_id=row.component_id
        )
        await emit(db, new_event(event, aggregate_id=row.course_id, user_id=user_id))


# Projection (CRS-4, CRS-5)


def _formula(
    target: Fraction, have: list[Fraction], over: Fraction, need: grades.Need
) -> str | None:
    """ "(80.00 - 38.00 - 8.50) / 40.00 = 83.75%": the target, less what is in or assumed, over
    the weight still open."""
    if need.needed is None:
        return None
    minus = "".join(f" - {grades.two_dp(h)}" for h in have if h)
    head = f"({grades.two_dp(target)}{minus})" if minus else f"{grades.two_dp(target)}"
    return f"{head} / {grades.two_dp(over)} = {grades.two_dp(need.needed * 100)}%"


async def projection(
    db: AsyncSession,
    user_id: UUID,
    course_id: UUID,
    *,
    target: str | None,
    assume: Assumption,
    assume_pct: Decimal | None,
    component_id: UUID | None,
) -> ProjectionOut:
    """The deterministic projection (ALGORITHMS.md 2): standings, what each letter needs on all
    remaining work, and what the target needs on one component (the final by default)."""
    async with db.begin():
        course = await get_course(db, user_id, course_id)
        profile = await db.get_one(InstitutionProfile, course.institution_profile_id)
        components = await grading_scheme(db, user_id, course_id)
        results = await db.scalars(
            select(AssessmentResult).where(
                AssessmentResult.user_id == user_id, AssessmentResult.course_id == course_id
            )
        )
        ratios: dict[UUID, list[Fraction]] = defaultdict(list)
        for r in results:
            ratios[r.component_id].append(Fraction(r.score) / Fraction(r.max_score))
    if not components:
        raise Conflict("Set the grading scheme first.")
    how: grades.Assume
    if assume == Assumption.custom:
        if assume_pct is None:
            raise _invalid("assume_pct", "is required when assume is custom")
        how = Fraction(assume_pct) / 100
    else:
        how = "perfect" if assume == Assumption.perfect else "current"
    cutoffs = sorted(course.letter_cutoffs or profile.default_cutoffs, key=lambda c: -c.min_pct)
    letters_known = {c.letter for c in cutoffs}
    if target is not None and target not in letters_known:
        raise _invalid("target", f"must be one of {', '.join(c.letter for c in cutoffs)}")
    # The course target may be a scale letter with no cutoff (C+ without a C+ row): no target.
    letter = target or (course.target_letter if course.target_letter in letters_known else None)
    s = grades.summarize(
        [
            grades.Component(
                weight=c.weight_pct,
                item_count=c.item_count,
                drop_lowest=c.drop_lowest,
                is_bonus=c.is_bonus,
                results=ratios[c.id],
            )
            for c in components
        ]
    )
    total = grades.projected_total(s, how)

    letters: list[LetterNeed] = []
    for c in cutoffs:
        need = grades.need_on_remaining(s, Fraction(c.min_pct))
        letters.append(
            LetterNeed(
                letter=c.letter,
                min_pct=c.min_pct,
                status=need.status,
                needed_pct=None if need.needed is None else grades.two_dp(need.needed * 100),
                formula=_formula(
                    Fraction(c.min_pct), [s.locked_in, s.bonus], s.remaining_weight, need
                ),
            )
        )

    target_need: TargetNeed | None = None
    index = _target_component(components, s, component_id)
    if letter is not None and index is not None:
        cutoff = next(c for c in cutoffs if c.letter == letter)
        need = grades.need_on(s, index, Fraction(cutoff.min_pct), how)
        rest = grades.expected_rest(s, how, skip=index)
        target_need = TargetNeed(
            letter=letter,
            min_pct=cutoff.min_pct,
            component_id=components[index].id,
            assume=assume,
            assume_pct=assume_pct if assume == Assumption.custom else None,
            status=None if need is None else need.status,
            needed_pct=None
            if need is None or need.needed is None
            else grades.two_dp(need.needed * 100),
            formula=None
            if need is None or rest is None
            else _formula(
                Fraction(cutoff.min_pct),
                [s.locked_in, s.bonus, rest],
                s.standings[index].remaining,
                need,
            ),
        )

    return ProjectionOut(
        cutoffs=cutoffs,
        cutoffs_assumed=not course.letter_cutoffs,
        rounding_rule=course.rounding_rule,
        components=[
            ComponentStanding(
                component_id=c.id,
                name=c.name,
                kind=c.kind,
                weight_pct=c.weight_pct,
                is_bonus=c.is_bonus,
                graded=st.graded,
                counted=st.counted,
                average_pct=None if st.average is None else grades.two_dp(st.average * 100),
                points=grades.two_dp(st.points),
                remaining_weight=grades.two_dp(st.remaining),
            )
            for c, st in zip(components, s.standings, strict=True)
        ],
        locked_in=grades.two_dp(s.locked_in),
        bonus=grades.two_dp(s.bonus),
        graded_weight=grades.two_dp(s.graded_weight),
        current_average_pct=None
        if s.current_average is None
        else grades.two_dp(s.current_average * 100),
        remaining_weight=grades.two_dp(s.remaining_weight),
        max_total=grades.two_dp(s.max_total),
        projected_total=None if total is None else grades.two_dp(total),
        projected_letter=None
        if total is None
        else grades.letter_for(total, cutoffs, course.rounding_rule),
        letters=letters,
        target=target_need,
    )


def _target_component(
    components: list[GradeComponent], s: grades.Summary, component_id: UUID | None
) -> int | None:
    """The requested component, else the first final with weight still open."""
    for i, (c, st) in enumerate(zip(components, s.standings, strict=True)):
        open_weight = not c.is_bonus and st.remaining > 0
        if component_id is not None and c.id == component_id:
            if not open_weight:
                raise _invalid("component_id", "has nothing left to grade")
            return i
        if component_id is None and c.kind == ComponentKind.final and open_weight:
            return i
    if component_id is not None:
        raise _invalid("component_id", "is not a component of this course")
    return None


# Topics (API.md 4, PRD CRS-6). Names are unique per course, ignoring case.
TOPIC_ORDER = (Topic.week.asc().nulls_last(), Topic.position, Topic.name)


@dataclass(frozen=True)
class TopicBrief:
    """A topic as other modules read it: tagging and suggestions (materials)."""

    id: UUID
    name: str
    week: int | None
    description: str | None
    objectives: tuple[str, ...]


async def _with_objectives(db: AsyncSession, rows: list[Topic]) -> list[tuple[Topic, list[str]]]:
    if not rows:
        return []
    objectives: defaultdict[UUID, list[str]] = defaultdict(list)
    query = (
        select(LearningObjective)
        .where(LearningObjective.topic_id.in_([t.id for t in rows]))
        .order_by(LearningObjective.position)
    )
    for o in await db.scalars(query):
        objectives[o.topic_id].append(o.text)
    return [(t, objectives[t.id]) for t in rows]


async def _course_topics(
    db: AsyncSession, user_id: UUID, course_id: UUID
) -> list[tuple[Topic, list[str]]]:
    query = select(Topic).where(Topic.user_id == user_id, Topic.course_id == course_id)
    return await _with_objectives(db, list(await db.scalars(query.order_by(*TOPIC_ORDER))))


def _topic_out(row: Topic, objectives: list[str]) -> TopicOut:
    return TopicOut(
        id=row.id,
        course_id=row.course_id,
        name=row.name,
        week=row.week,
        description=row.description,
        source=row.source,
        objectives=objectives,
    )


async def list_topics(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[TopicOut]:
    """A course's topics by week, then in the order they were added."""
    await get_course(db, user_id, course_id)
    return [_topic_out(t, o) for t, o in await _course_topics(db, user_id, course_id)]


async def topic_briefs(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[TopicBrief]:
    """A course's topics in display order, for the caller's own course check."""
    return [
        TopicBrief(t.id, t.name, t.week, t.description, tuple(o))
        for t, o in await _course_topics(db, user_id, course_id)
    ]


async def topic_brief(db: AsyncSession, user_id: UUID, topic_id: UUID) -> tuple[UUID, TopicBrief]:
    """A topic of an unarchived course, with its course's ID (materials: notes). 404 otherwise."""
    [(row, objectives)] = await _with_objectives(db, [await _topic(db, user_id, topic_id)])
    brief = TopicBrief(row.id, row.name, row.week, row.description, tuple(objectives))
    return row.course_id, brief


async def lock_topics(db: AsyncSession, user_id: UUID, topic_ids: Collection[UUID]) -> set[UUID]:
    """Those of `topic_ids` that still exist, locked against deletion until the transaction
    ends, so the caller can insert rows that reference them."""
    if not topic_ids:
        return set()
    query = (
        select(Topic.id)
        .where(Topic.user_id == user_id, Topic.id.in_(topic_ids))
        .with_for_update(read=True, key_share=True)  # FOR KEY SHARE: a delete waits
    )
    return set(await db.scalars(query))


async def insert_topics(
    db: AsyncSession,
    user_id: UUID,
    course_id: UUID,
    topics: Sequence[TopicIn],
    source: TopicSource,
) -> list[Topic]:
    """Add topics after the course's last one, with their objectives, and emit TopicsUpdated.
    The caller has checked the names."""
    last = await db.scalar(select(func.max(Topic.position)).where(Topic.course_id == course_id))
    rows = [
        Topic(
            user_id=user_id,
            course_id=course_id,
            name=t.name,
            week=t.week,
            description=t.description,
            position=(-1 if last is None else last) + 1 + i,
            source=source,
        )
        for i, t in enumerate(topics)
    ]
    db.add_all(rows)
    await db.flush()
    db.add_all(
        LearningObjective(user_id=user_id, topic_id=row.id, text=text, position=j)
        for row, t in zip(rows, topics, strict=True)
        for j, text in enumerate(t.objectives)
    )
    if rows:
        added = [r.name for r in rows]
        event = TopicsUpdated(course_id=course_id, added=added, removed=[], renamed=[])
        await emit(db, new_event(event, aggregate_id=course_id, user_id=user_id))
    return rows


async def add_topics(
    db: AsyncSession, user_id: UUID, course_id: UUID, data: TopicsIn
) -> list[TopicOut]:
    """Create topics. A name the course already has, or one the request repeats, is a 422."""
    async with db.begin():
        await get_course(db, user_id, course_id)
        seen = {t.name.lower() for t, _ in await _course_topics(db, user_id, course_id)}
        errors: list[FieldError] = []
        for i, t in enumerate(data.topics):
            if t.name.lower() in seen:
                errors.append(FieldError(field=f"topics.{i}.name", message="already exists"))
            seen.add(t.name.lower())
        if errors:
            raise ValidationFailed(errors=errors)
        rows = await insert_topics(db, user_id, course_id, data.topics, TopicSource(data.source))
    return [_topic_out(r, t.objectives) for r, t in zip(rows, data.topics, strict=True)]


async def _topic(db: AsyncSession, user_id: UUID, topic_id: UUID) -> Topic:
    row = await db.scalar(
        select(Topic)
        .join(Course, Course.id == Topic.course_id)
        .where(Topic.id == topic_id, Topic.user_id == user_id, Course.archived_at.is_(None))
    )
    if row is None:
        raise NotFound("Topic not found.")
    return row


async def update_topic(
    db: AsyncSession, user_id: UUID, topic_id: UUID, patch: TopicPatch
) -> TopicOut:
    """A rename emits TopicsUpdated; chunks keep their tags, since the topic ID stays."""
    changes: dict[str, Any] = patch.model_dump(exclude_unset=True)
    for required in ("name", "objectives"):
        if required in changes and changes[required] is None:
            raise _invalid(required, "cannot be null")
    async with db.begin():
        row = await _topic(db, user_id, topic_id)
        old, name = row.name, changes.pop("name", row.name)
        if name.lower() != old.lower():
            taken = await db.scalar(
                select(Topic.id).where(
                    Topic.course_id == row.course_id, func.lower(Topic.name) == name.lower()
                )
            )
            if taken is not None:
                raise _invalid("name", "already exists")
        objectives: list[str] | None = changes.pop("objectives", None)
        for field, value in {"name": name, **changes}.items():
            setattr(row, field, value)
        if objectives is not None:
            await db.execute(delete(LearningObjective).where(LearningObjective.topic_id == row.id))
            db.add_all(
                LearningObjective(user_id=user_id, topic_id=row.id, text=text, position=j)
                for j, text in enumerate(objectives)
            )
        if name != old:
            event = TopicsUpdated(
                course_id=row.course_id, added=[], removed=[], renamed=[(old, name)]
            )
            await emit(db, new_event(event, aggregate_id=row.course_id, user_id=user_id))
        await db.flush()
        [(_, current)] = await _with_objectives(db, [row])
    return _topic_out(row, current)


async def delete_topic(db: AsyncSession, user_id: UUID, topic_id: UUID) -> None:
    """Deletes the topic with its objectives and chunk tags (database cascades)."""
    async with db.begin():
        row = await _topic(db, user_id, topic_id)
        await db.delete(row)
        event = TopicsUpdated(course_id=row.course_id, added=[], removed=[row.name], renamed=[])
        await emit(db, new_event(event, aggregate_id=row.course_id, user_id=user_id))
