# Deterministic algorithms

Everything here is plain Python with unit tests. Each golden case below is a required test. Tunable constants live in `backend/config/algorithms.yaml` and are loaded into a frozen settings object, so tests can override them. The values below are v1 defaults.

## 1. Time handling

- The LLM returns local wall times (`start_local`, `end_local`, `due_local`) without offsets. Code converts them to UTC.
- Timezone resolution, in order: an explicit IANA zone in the source; a known abbreviation (`EST`, `EDT`, `ET`, `Eastern` map to `America/Toronto`); the course's institution profile zone; the user's timezone.
- A due date with no time becomes `all_day = true` with `due_at` at 23:59 local. "Midnight" deadlines mean 23:59 of the stated day, and `due_at` confidence drops by 0.2.
- An exam start with no end gets a default duration (final 3 h, midterm 2 h, quiz 1 h). The end confidence is set to 0.3.
- DST: use `zoneinfo`. Ambiguous times use `fold=0`. Nonexistent times (spring-forward gap) shift forward one hour and get a flag.
- Relative dates ("Week 7 Friday") resolve only when the term start is known (institution profile `terms` or the course). Otherwise the field stays null and the confirm UI asks for it.

Golden cases (America/Toronto):

| Local input | Expected UTC | Note |
|---|---|---|
| 2027-03-08 19:00 | 2027-03-09T00:00:00Z | EST, before the March 14 change |
| 2027-04-20 09:00 | 2027-04-20T13:00:00Z | EDT |
| 2026-11-02 10:00 | 2026-11-02T15:00:00Z | EST, after the November 1 change |
| 2027-03-14 02:30 | 2027-03-14T07:30:00Z | Nonexistent time, shifted to 03:30 EDT and flagged |
| Due 2027-02-14, no time | due_at 2027-02-15T04:59:00Z, all_day true | 23:59 EST |

## 2. Grade calculation and projection

Inputs: components `i` with weight `w_i` (percent of the course; non-bonus weights sum to 100), item count `n_i`, drop count `k_i`, bonus flag `b_i`; results `r_ij` in [0, 1] (score / max).

Per component:
- `m_i` = number of graded items, and `c_i = min(m_i, n_i - k_i)` items count.
- `a_i` = mean of the best `c_i` graded results (0 when `m_i = 0`).
- `g_i = c_i / (n_i - k_i)` is the graded fraction of the component.

Course level (non-bonus components):
- Locked-in points `L = sum(w_i * g_i * a_i)`
- Graded weight `Wg = sum(w_i * g_i)`
- Current average `A = L / Wg` (undefined when `Wg = 0`)
- Remaining weight `Wr = sum(w_i * (1 - g_i))`
- Bonus points `B = sum over bonus components (w_b * g_b * a_b)`, added to `L`. The total is capped at 100 unless the course allows more.

Questions answered:
- Needed average on all remaining work for target `T` (percent): `x = (T - L - B) / Wr`. If `x > 1`, the target is not reachable, so show the maximum `L + B + Wr`. If `x <= 0`, the target is already secured. If `Wr = 0`, the target is reachable only when `L + B >= T`.
- Needed on one component `F` (usually the final), with every other remaining component assumed at `assume_j`: `x_F = (T - L - B - sum over j != F of w_j * (1 - g_j) * assume_j) / (w_F * (1 - g_F))`. `assume_j` is one of `current` (that component's `a_j`, or `A` if ungraded; the default), `perfect` (1.0) or `custom`.
- Letter: the highest cutoff where `total >= min_pct`. The total is rounded first if the course `rounding_rule` says so. Without course cutoffs, the institution's `default_cutoffs` apply and the UI labels them "assumed".
- Use exact arithmetic: `Fraction` built from the stored `Decimal` values. `Decimal` cannot hold a third of a component, so a target of exactly the maximum would read as just out of reach. Compare unrounded values, and display `Decimal` with 2 decimals, rounded half up (`courses/grades.py`).

Golden case A (Assignments 30% n=3 k=0, Midterm 30%, Final 40%; A1 = 80%, A2 = 90%, Midterm = 70%):

| Quantity | Value |
|---|---|
| L | 30 * (2/3) * 0.85 + 30 * 1 * 0.70 = 38.00 |
| Current average | 38 / 50 = 76.00% |
| Remaining weight | 10 + 40 = 50 |
| Needed on all remaining for 80 | (80 - 38) / 50 = 84.00% |
| Needed on final for 80, A3 assumed at 85% | (80 - 38 - 8.5) / 40 = 83.75% |
| Maximum achievable | 88.00, so a 90 cutoff is not reachable |

Golden case B (Quizzes 20%, n=5, k=1):
- After 60, 100, 80: `c = 3`, `a = 80%`, `g = 3/4`, contribution 12.00.
- After 60, 100, 80, 90, 70: drop 60, `a = 85%`, `g = 1`, contribution 17.00.

## 3. Topic mastery (Elo style)

- Topic rating `R` starts at 1200. Item difficulty `D` starts by level: recall 1100, apply 1250, analyze 1400. Exam questions without a level start at 1300.
- Expected score `E = 1 / (1 + 10 ** ((D - R) / 400))`.
- Outcome `S` is the score fraction. The hint discount gives `S' = S * h`, where `h` is L0 1.0, L1 0.9, L2 0.75, L3 0.5, and 0 if the full solution (L4) was seen before submitting.
- Base K by evidence: practice 24, mock exam 32, assignment or exam result 72 (three times quiz weight). Exam questions scale K by `clamp(q_max / median_q_max, 0.5, 2.0)`.
- Effective `K = base_K * max(0.4, 1 / sqrt(1 + n / 30))`, where `n` is the evidence count for the topic.
- Multi-topic items split the update by topic weight: `R_t += w_t * K_t * (S' - E_t)`.
- Item difficulty (generated items only): `D += 16 * (E - S')`, clamped to [800, 1800].
- Display mastery `p = 1 / (1 + 10 ** ((1250 - R) / 400))` as a percentage. Mark it "low confidence" while `n < 5`.
- Tentative grades are not applied until `GradeConfirmed`. A confirmed override applies the difference against the original application.

Golden cases (`n = 0`):

| R | D | S | Hint | Base K | E (4 dp) | New R (2 dp, computed unrounded) |
|---|---|---|---|---|---|---|
| 1200 | 1250 | 1.0 | none | 24 | 0.4285 | 1213.72 |
| 1200 | 1250 | 1.0 | L2 | 24 | 0.4285 | 1207.72 |
| 1200 | 1300 | 0.5 | none | 72 | 0.3599 | 1210.08 |

## 4. Topic priority

For topic `t` in course `c`, use the next upcoming assessment `a` whose scope includes `t`. Without scope information, every course topic is in scope of the next exam.

`P_t = G_a * X_t * (1 - p_t) * U_t * M_t`

- `G_a` = weight of the assessment / 100
- `X_t` = topic share of that assessment: blueprint or instructor-note topic weights, otherwise uniform over scope
- `p_t` = mastery probability (section 3)
- `U_t = 1 / (1 + d / 7)`, where `d` is the number of days until the assessment (0 or more)
- `M_t` = instructor emphasis: emphasized 1.5, normal 1.0, excluded 0

Per-course time share is proportional to `sum(P_t)`, with a floor of 10% for any course that has an assessment within 21 days. The UI shows the five factors as "why this topic".

Golden case: `G = 0.30, X = 0.25, p = 0.40, d = 7, M = 1.5` gives `P = 0.30 * 0.25 * 0.60 * 0.5 * 1.5 = 0.03375`.

## 5. Weekly planner

Inputs (`PlannerInputs`, hashed into `plans.inputs_hash`):
- The week as Monday 00:00 to Sunday 24:00 in the user's timezone
- Busy intervals from free/busy over `calendar_links.busy_calendar_ids`, excluding StudyPilot's own sessions for the week being replanned
- Settings: quiet hours, `max_daily_minutes`, `session_minutes`, plus constants `buffer_around_busy_min = 10`, `between_sessions_min = 10`, `min_session_min = 25`, `review_session_min` from 15 to 30
- Demands:
  1. FSRS reviews: due cards per day times 12 seconds per card, giving one review session per day (15 to 30 minutes) on days with due cards
  2. Cadence sessions (V1): from active `practice_cadences`
  3. Milestone work (V1): remaining estimate times the planning buffer, due before each milestone
  4. Topic blocks: remaining weekly capacity split across topics in proportion to `P_t`, rounded to whole sessions. Every topic with `P_t` in the top 3 gets at least one session if capacity allows.

Algorithm (greedy, deterministic):
1. Free slots = week minus busy intervals minus quiet hours, trimmed by `buffer_around_busy_min` on both sides. Keep slots of at least `min_session_min`.
2. Sort demands by (hard deadline ascending, priority descending, id ascending).
3. Split each demand into sessions of `session_minutes`. Reviews use their own length, and the last piece may be shorter but not below `min_session_min`.
4. Place each session in the earliest slot where it fits, the day's total stays within `max_daily_minutes`, it starts at least `between_sessions_min` after the previous session, and it ends at least 12 hours before the demand's deadline. Sessions for the same topic must start at least 20 hours apart unless the deadline is under 3 days away.
5. Within a day, never place two consecutive sessions for the same topic.
6. Whatever cannot be placed goes into `unplaced` with minutes and reason (`no_capacity`, `deadline_too_close`).
7. The output is `PlanProposal` (sessions with start, end, course, topics, activity and reason codes, plus `unplaced`). The LLM only writes the short explanation from this output.

Required properties (hypothesis tests): no session overlaps a busy interval or quiet hours; daily caps hold; same inputs give the same output; every session ends before its deadline.

Golden case: free time Monday 18:00 to 21:00 and Tuesday 18:00 to 20:00 (busy otherwise), `max_daily_minutes = 120`, `session_minutes = 45`. Demands: a 15-minute FSRS review due Monday, and Topic A needing 90 minutes for an exam on Friday.
- Monday 18:10 to 18:25: review
- Monday 18:35 to 19:20: Topic A
- Tuesday 18:10 to 18:55: Topic A (the 20-hour spacing pushes it to Tuesday)
- Nothing unplaced

## 6. Practice cadence recommender (V1)

Inputs per course: `d` = days to the next assessment, the format mix (blueprint section points, else instructor notes, else component kind), mean mastery `m` over in-scope topics, two-week adherence `h`, and weekly free minutes `F`.

Rules:
1. Base sessions per week: more than 28 days out, 2; 15 to 28, 3; 8 to 14, 4; 7 or fewer, 5 short sessions.
2. `m < 0.5` adds 1 session; `m > 0.8` removes 1 (minimum 1).
3. Adherence under 0.5 for two weeks in a row: propose one session fewer and 30-minute sessions (CAD-3). Never apply this silently.
4. Mock exams: one full mock 5 days before each midterm or final. Add one more at 10 days when `d > 10` and the assessment weighs at least 25%.
5. Format mix: split sessions by format share of exam points with the largest remainder method. Each format worth at least 20% of the points gets at least one session per week.
6. Session length: 40 minutes, or 30 minutes within 7 days of the assessment.
7. Cap total cadence minutes at 50% of `F`.

Golden case: `d = 20`, `m = 0.45`, format mix 60% MCQ and 40% long answer, `F = 600`. The result is 4 sessions of 40 minutes per week (2 MCQ, 2 long answer), which is 160 practice minutes, under the 300-minute cap. Separately, mock exams are scheduled 10 and 5 days before (assessment weight 30%).

## 7. FSRS

- Use py-fsrs `Scheduler` with `desired_retention` from user settings (default 0.90) and a maximum interval of 365 days.
- Persist with `Card.to_dict()` and `Card.from_dict()`. Check the method names against the installed version.
- Rating buttons map to Again 1, Hard 2, Good 3, Easy 4.
- `CardReviewed` is the source event. The FSRS projection replays review logs in order to rebuild `fsrs_state` and `due_at`.
- Implementation (M-09, `learning/fsrs.py`, py-fsrs 6.3.2):
  - Fuzz is off: py-fsrs fuzzes with an unseeded `random()`, and a replay must rebuild the same due dates. Cards made together and rated alike fall due together.
  - Learning steps stay at py-fsrs's defaults (1 and 10 minutes; relearning 10 minutes).
  - A new card is due when it is made: `Card(card_id=<the card's UUID as an int>, due=created_at)`. Replay rebuilds that first state from the row.
  - The review time is the server's clock when the rating arrives. `CardReviewed` carries the `desired_retention` it was scheduled with.
  - The projection runs inline: the review endpoint applies the review in the transaction that writes `CardReviewed` (`EVENTS.md` section 6).
- Golden case (`tests/unit/test_fsrs.py`): a new card made 2026-11-02 15:00 UTC, rated Good, Good, Good, Again, Good, Easy, each when due, falls due at 15:10, Nov 4 15:10, Nov 15 15:10, Nov 15 15:20, Nov 17 15:20 and Nov 25 15:20. Two Easy ratings give 14 days at retention 0.95, 66 at 0.90 and the 365-day cap at 0.80.
- Parameter optimization (V2) runs once there are at least 400 reviews.

## 8. AcademicEvent fingerprint, dedupe and change detection

Fingerprint input string: `"{course_key}|{type}|{title_key}|{date_key}"`, hashed with sha256.
- `course_key`: the course code uppercased without spaces (`SOEN6441`), or `_` when there is no course.
- `title_key`: lowercase; strip punctuation; drop the stopwords `the, a, an, due, deadline, submission, submit`; drop course-code tokens; collapse spaces.
- `date_key`: local date (YYYY-MM-DD) of `due_at`, or of `start_at` when there is no due date.

Matching a new candidate against the user's non-cancelled events:
1. Same ICS UID from the same feed: same event.
2. Same fingerprint: same event.
3. Otherwise a possible duplicate when the type matches, the course matches (or either side is `_`), the dates are within 3 days, and the title trigram similarity is at least 0.6 (0.75 when a course is `_`). The confirm UI offers a merge, preselected when similarity is at least 0.85 and the dates are within 1 day.

Change detection on confirmed events compares title, type, start, end, due, location and weight. After a fingerprint match the course, type, normalized title and day are already equal, so a capture compares start, end, due, location and weight. A field the capture does not state is not a change.
- From a capture (LLM source): create a candidate with `supersedes_id`. The user confirms, then `version += 1` and `DeadlineChanged` carries the diff.
- From ICS (trusted source, when `ics_auto_confirm` is on): apply directly, `version += 1`, emit `DeadlineChanged` and notify.

Golden case: "Assignment 2 due!" for SOEN 6441, type assignment, due 2027-02-14 23:59 local, gives the input string `SOEN6441|assignment|assignment 2|2027-02-14`.

## 9. Novelty gate and structural signature

A generated item passes only if all of these hold:
1. Its embedding (stem plus key givens) has cosine similarity under 0.85 with every worked-example and past-exam chunk for its topics, and with every item served to the user for those topics in the last 90 days.
2. Its normalized `structural_signature` (`givens:<types>|unknown:<what>|method:<technique>`, lowercased, sorted lists) differs from the signatures of those items and worked examples.
3. Its masked stem (numbers replaced by `#`, whitespace collapsed) hash differs from every existing item's. This catches numbers-only rewording.

Failures are logged with the reason (`too_similar`, `same_structure`, `numbers_only`). The generator then gets one retry with the offending example listed as "do not reuse this setup".

Implementation (M-10, `practice/novelty.py`):
- The text that is embedded, masked and hashed is the stem plus the options, so two multiple-choice questions with one stem and different options are not a rewording. Masking also lowercases. The embedding is a passage embedding, as for chunks.
- Rule 1 compares with every worked-example and past-exam chunk of the course, tagged with the question's topics or not, and archived or not, since the student has seen them either way. Worked examples have no signature, so rule 2 compares with questions only.
- Until M-11 serves questions, "served for those topics in the last 90 days" reads as the course's questions on those topics made in the last 90 days, in any status. M-11 adds the ones served recently but made earlier.
- A signature is normalized by lowercasing, collapsing spaces, then sorting each part's list and the parts themselves. A signature without parts compares as its normalized text.
- Rule 3 compares with every question of the user's, in any course, status or age.
- Similarity of 0.85 or more fails. Every failing reason is logged; the retry names the first one's example, in the order `numbers_only`, `same_structure`, `too_similar`.

## 10. Attempt-first gating and hints

- Attempt states: `open`, `submitted`, `graded`.
- L1 requires `first_answer` to be non-empty or `stuck_declared_at` to be set.
- L(n+1) requires L(n). L4 (full worked solution) is allowed after L3, or at any time after submission.
- The answer key is never returned before submission.
- Grading uses `max_hint_level` as of submission for the discount in section 3.

## 11. Objective grading

- MCQ and true/false: 1 or 0.
- Multi-select: `max(0, (correct_selected - wrong_selected) / correct_total)`. The rule can be set to `all_or_nothing` per question.
- Numeric answers: correct when `abs(x - key) <= max(abs_tol, rel_tol * abs(key))`. Defaults: `abs_tol = 0`, `rel_tol = 0.01`, unless the key sets them.
- Points equal the item's points times the fraction.

Golden cases: 3 correct options; choosing 2 correct and 1 wrong scores 0.333; choosing all 3 correct scores 1.0; choosing 1 correct and 2 wrong scores 0.

## 12. Rubric aggregation (long answers)

- Each criterion has levels 0 to 4 and `max_points`. By default `points = level / 4 * max_points`; a per-criterion `levels_to_points` map overrides that.
- Two graders (A and B). If `abs(L_A - L_B) <= 1`, the level is their mean (half levels allowed) and the criterion confidence is 1.0 when equal, 0.8 when 1 apart.
- If they differ by more than 1, grader C runs and the level is the median of the three, with confidence 0.5.
- Overall confidence is the mean of criterion confidences weighted by `max_points`. Under 0.7, the grade is `tentative`.
- Each evidence quote must appear in the answer (normalized fuzzy match of at least 0.9). Otherwise that grader's criterion result is rejected and retried once.
- Calibration report per rubric: exact agreement, within-1 agreement and quadratic weighted kappa against anchors (shown once there are 10 or more anchors).

Golden cases (criterion worth 4 points): A = 3, B = 4 gives level 3.5, 3.5 points, confidence 0.8. A = 1, B = 4, C = 2 gives level 2, 2 points, confidence 0.5.

## 13. Blueprint assembly

For each section (format, `n_items`, `points_each`, topic weights, difficulty mix):
1. Split `n_items` across topics with the largest remainder method. Break ties by lower mastery, then topic ID.
2. Within each topic, split by difficulty mix the same way.
3. For each (topic, difficulty) bucket, pick active verified items. Exclude flagged and quarantined items, items served in the last 14 days and items from the same test family. Prefer `D` closest to `R + 100` (desirable difficulty). Break ties with a seeded RNG (seed is the test ID).
4. If a bucket is short, request generation inside the assembly workflow and wait up to 60 seconds. Otherwise record a `shortfall` and continue.
5. Total points must land within 5% of the blueprint. Otherwise rebalance with the next-best buckets.

Golden case: `n_items = 5`, weights A 0.5, B 0.3, C 0.2. Quotas are 2.5, 1.5, 1.0, floors are 2, 1, 1. The one remaining item goes to A or B (tie at 0.5). With A at lower mastery, the result is A 3, B 1, C 1.

## 14. Milestones (V1)

- Applies to assignments and projects with weight of at least 10% (configurable) and at least 7 days of lead time.
- Effort estimate: `weight_pct * 0.6` hours times the planning buffer. A 10% assignment is 6 hours before the buffer.
- Template shares: understand and plan 10%, gather and notes 20%, solve or draft 40%, review and test 20%, polish and submit 10%.
- Due dates sit at cumulative share points between now and the deadline minus 24 hours. The last milestone is due 24 hours before the deadline.

## 15. Planning buffer (V1)

- For completed tasks with estimates, `ratio = actual_minutes / estimated_minutes`.
- `buffer = clamp(median(last 5 ratios), 1.0, 2.5)`. It is 1.5 until there are 3 completed tasks.

## 16. Resource ranking (V1)

`score = 0.35 * relevance + 0.20 * notation_match + 0.15 * reputation + 0.10 * recency + 0.10 * length_fit + 0.10 * format_pref`

- `relevance` and `notation_match` (0 to 1) come from the `resource_scorer` agent's structured output.
- `reputation`: trusted domain weight (default 1.0), known educational domains 0.6, others 0.3. Each thumbs-up on that domain for the topic adds 0.1 and each thumbs-down subtracts 0.3, clamped to [0, 1].
- `recency`: 1.0 up to 2 years old, falling linearly to 0.3 at 10 years. Evergreen topics have a floor of 0.6.
- `length_fit`: 1.0 for videos of 5 to 20 minutes or readings of 5 to 15 minutes, falling by 0.1 per 5 minutes outside that range, with a floor of 0.2.
- `format_pref`: from user settings (video, text or no preference).
- Diversity: keep the top 5 with at most 2 per domain and at least one video and one text result when available.
- "Why this" is a template over the two largest weighted factors plus the scorer's one-line summary.

## 17. Budget meter and credit runway

Cost of one run, using prices from `config/models.yaml`:

```
cost = (input * p_in + cache_write_5m * p_cw5 + cache_write_1h * p_cw1h
        + cache_read * p_cr + output * p_out) / 1_000_000
cost *= 0.5 if batch
cost += web_search_requests * 0.01
```

Claude Haiku 5.5 uses its higher price tier when total prompt tokens (including cache reads and writes) exceed 100,000. The tier is per request; a run with several requests is priced on its average prompt size.

Token counts: Pydantic AI's `input_tokens` already includes cache reads and writes, so `input` above is `input_tokens - cache_read_tokens - cache_write_tokens`, and `cache_write_1h` is `cache_write_1h_tokens`. Web searches come from `usage.details['web_search_requests']`. The pre-check estimate counts each image or document part as about 1,600 tokens.

- Before a call: estimate cost (prompt characters divided by 4, plus the agent's `max_output_tokens`) and check the feature budget and the total budget.
- After a call: record the actual cost in `ai_runs` and add it to `budgets.spent_usd`.
- At 80% of a feature or total budget: emit `BudgetThresholdReached` once per month and apply the downgrade map (`strong` to `fast` for agents not marked `no_downgrade`). Tutor chat pauses.
- At 100%: emit `BudgetExhausted` and block non-essential agents. Essential agents (capture extraction, grading of submitted attempts) may use up to a 10% overflow.
- Credit runway per provider: `remaining = starting_usd - spend since as_of`, `burn = spend in the last 30 days`, `runway_months = remaining / burn` (shown as "more than 12" when burn is near 0).
  - The provider's latest balance by `as_of` is used. Spend is `ai_runs.cost_usd` for that provider.
  - `runway_months` is rounded down to a tenth. It is null ("more than 12") when nothing was spent in 30 days or the result is over 12, and 0 when nothing remains.
  - An expired credit (`expires_on` before today, UTC) has nothing remaining.

Golden case (Claude Sonnet 5.5: input $2, cache read $0.10, output $10 per million): 10,000 input, 2,000 cache-read and 1,000 output tokens cost 0.030200 USD.

## 18. Hybrid retrieval

- Vector: top 20 by cosine distance (`embedding <=> query_embedding`).
- Full text: top 20 by `ts_rank_cd(tsv, tq)`, where `tq` matches any of the query's words: `plainto_tsquery('english', q)` with `&` replaced by `|`. `websearch_to_tsquery` needs every word in one chunk, which a student's question rarely has: on the M-07 eval it found a gold page alone for 4 of 50 questions, and any-word matching took the hybrid's recall@8 from 0.86 to 0.90.
- Reciprocal rank fusion: `score(d) = sum over lists of 1 / (60 + rank(d))`, ranks from 1. Ties keep the order of first appearance, vector list first. Return the top 8, with at most 2 chunks from the same material page (or slide). Chunks without a page or slide (Markdown, Word, a web page) are not capped.
- Filters: `user_id`, `course_id`, indexed and unarchived materials, allowed chunk kinds, optional topic IDs (a chunk tagged with any of them). Generation excludes chunks from `assignment` materials that are `active`; course search keeps them.
- The HNSW index filters after it searches, so the vector list sets `hnsw.iterative_scan = strict_order` and the scan goes on until 20 chunks pass the filters. At one student's size the planner skips the index and sorts exactly (2 ms on 141 chunks).

Golden case: a chunk ranked 1st by vector and 3rd by full text scores 1/61 + 1/63 = 0.032266.
