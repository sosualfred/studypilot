# StudyPilot PRD

Status: v2 consolidated, November 2026. Owner: Alfred. Stack decisions live in `ARCHITECTURE.md`.

## 1. Summary

StudyPilot is a private study companion. It knows each course's outline, grading scheme, materials, conventions and what the instructor said about each exam. It also knows how Alfred has actually performed, captures every deadline, and turns all of this into a short, prioritized, calendar-scheduled plan of retrieval practice. Hints come in steps, and no solution is shown before an attempt. If Alfred follows the plan, the goal is measurably better topic accuracy and course grades.

## 2. Problem

- Deadlines are scattered across Moodle, the student portal, course sites, PDFs and photos of slides.
- Course materials (slides, notes, assignments, past midterms, outlines) sit in different places, and rereading them is low-yield.
- Generic AI tools do not know the grading scheme, the instructor's notation and step order, the actual weak topics or the free time in the calendar. They also reveal full solutions immediately.
- Study time is limited and competes with part-time work and other commitments.

## 3. Vision and target outcome

- Every assessment date is captured and confirmed, and appears in a dedicated Study calendar.
- The term is planned the way Concordia's Student Success Centre teaches: a semester overview, weekly time blocks in free time, milestones for big assignments, and focus sessions with breaks.
- Practice matches what the instructor said the exam will look like. It is graded against the real scheme and targets the weakest topics first.
- The app can always answer "what do I need on the final to get an A-?"
- For each weak topic, it recommends where to learn it (videos, readings, docs) and can explain the topic itself in course notation.

## 4. Users

| User | Description | Phase |
|---|---|---|
| Alfred (primary) | MEng SOEN student at Concordia. Courses mix Java and Python code, software design and UML, maintenance and comprehension, project management, and math notation (probability, Bayes, CNNs). Studies around work and fixed commitments. | Phase 0 onward |
| Other students | Same needs at any institution, configured through an institution profile | V2 |

## 5. Product principles (hard requirements)

These come from Alfred's stated preferences and apply to every feature.

| ID | Principle | Enforced by |
|---|---|---|
| SP-1 | Attempt first. No hint, worked solution or answer key before an attempt is recorded. | API gating (PRA-10) |
| SP-2 | Hints arrive in steps, from a small nudge up to the full solution. | Hint ladder L1 to L4 |
| SP-3 | Worked solutions follow the class's own step order and notation, cite the slide or page, and flag convention ambiguities so they can be checked against the slides. | Generation prompts, ConventionNotes, "Convention check" block |
| SP-4 | Practice problems differ meaningfully from examples already solved. Reworded copies of the same setup are rejected. | Novelty gate (PRA-6) |
| SP-5 | A question flagged as bad is never shown again. | Assembly filter (PRA-7) |
| SP-6 | A correction that cites the official solution or course convention is applied immediately and remembered for that course. | Dispute flow, ConventionNotes (PRA-20) |
| SP-7 | Output is concise by default, with detail on demand. No em dashes in generated text. | Style settings, prompt rules |
| SP-8 | Numbers are deterministic and confidence is honest. Grades, projections, mastery and schedules come from code, and uncertain AI grades are marked tentative. | Deterministic core |
| SP-9 | Nothing extracted by AI changes the calendar or grade math until confirmed. | Confirm flows |
| SP-10 | Learning, not cheating. Active assignments get Socratic help and isomorphic practice only. | Integrity mode (INT-1) |

## 6. Goals and non-goals

Goals (by end of V1)
1. Every deadline is captured and confirmed within 2 minutes and mirrored to the Study calendar.
2. A course outline becomes a grading model and topic map in under 15 minutes, including review.
3. A weekly plan sits inside free calendar time, with milestones and spaced reviews.
4. Grounded, verified practice is available in every format, graded against the real scheme with honest confidence.
5. Topic mastery is tracked from quizzes, assignments and midterms, with a deterministic grade projection.
6. Every weak topic gets up to 5 resources with a short "why this", plus an explain mode.

Non-goals (until V2 or later)
- Multi-user accounts, billing and sharing
- Automated crawling of Moodle or the student portal. Capture happens only on user action.
- Drafting, completing or submitting graded work
- Native mobile apps (a PWA covers mobile)
- Executing user code (code-writing questions are rubric-graded until V2)
- LMS integrations that need institutional API keys

## 7. Success metrics

| Metric | Target | Measured from |
|---|---|---|
| Capture to confirmed | Median under 2 minutes | `captures.created_at` to `academic_events.confirmed_at` |
| Extraction field accuracy (date, time, type, weight) | At least 95% before edits | Confirm-time diffs, eval suite |
| Planned sessions completed | At least 70% per week | `study_sessions.status` |
| Accuracy on targeted weak topics | +15 percentage points within 4 weeks | Rolling 14-day accuracy per topic |
| Flashcard recall at scheduled review | At least 85% | `review_logs` |
| Answer-key correctness | At least 98% on gold set; 0 known-wrong keys served after a flag | Evals, flags |
| Questions flagged bad after verification | Under 5% of served items | Flags / served |
| Short-answer grading agreement | QWK at least 0.80 vs official marks on past midterms | Evals |
| Long-answer grading | Within 1 rubric level on at least 80% of criteria vs user-graded anchors | Calibration report |
| Grades vs target | Final letter at or above target in at least 2 of 3 courses per term | Results |
| Latency | Read p95 under 300 ms; photo extraction under 20 s; first streamed token under 3 s; 10-item verified quiz under 45 s with the first item under 10 s | Traces |
| LLM spend | Under $25 per month total with a hard cap; Anthropic credits cover most of it | `ai_runs`, budgets |

## 8. Evidence base (short)

- Retrieval practice beats rereading for delayed recall (Roediger and Karpicke, 2006). The app therefore puts practice first.
- Interleaved practice beat blocked practice on a delayed test in a large classroom trial (Rohrer, Dedrick, Hartwig and Cheung, 2020). Mixed-topic sets are the default after first exposure.
- FSRS schedules reviews more accurately than SM-2 on large Anki benchmarks (open-spaced-repetition benchmark). The app uses py-fsrs.
- A meta-analysis by Aeon, Faber and Panaccio (PLOS ONE, 2021) links time management moderately to academic achievement and more strongly to wellbeing. The planner is framed as stress reduction plus performance, not a grade guarantee. Planning-fallacy research (Buehler, Griffin and Ross, 1994) justifies buffers. Implementation intentions (Gollwitzer and Sheeran, 2006) justify "when and where" sessions. Distributed practice (Cepeda et al., 2006) justifies spacing.
- LLM grading improves with structured rubrics plus a reference solution, and ensembles beat single graders. Few-shot examples help only a little, and reliability varies by domain. Long answers therefore use rubric ensembles, calibration against Alfred's own graded examples, and tentative flags.
- LLM-written questions often have item-writing flaws, and single-model self-checks miss many of them. Every item is therefore blind-solved by an independent model from a different provider before it is served.

## 9. Core user flows

| ID | Flow | Phase |
|---|---|---|
| F1 | Sign in with Google. Connect Google Calendar separately (incremental consent). The app creates a "Study (StudyPilot)" calendar. | Phase 0 |
| F2 | Capture from a photo, screenshot, PDF or pasted text. The app extracts candidate deadlines with per-field confidence and highlights each field on the source. Confirm, edit, reject or merge. Confirmed items appear in the Study calendar. | Phase 0 |
| F3 | Onboard a course from its outline: grading components, weights, bonus and drop rules, letter cutoffs, dates, topics, AI policy statement. Review in a form, then confirm. | MVP |
| F4 | Semester overview (term planner) shows every assessment and weight on one page, printable. | MVP |
| F5 | Weekly plan (Concordia "finding time to study" grid). Fixed commitments come from free/busy. The app proposes study blocks with buffers, plus FSRS reviews and practice. Edit and approve, and the sessions are written to the Study calendar. | MVP |
| F6 | Upload materials, then get topic notes with slide citations and flashcards. | MVP |
| F7 | Practice session: choose topics or "weak areas", formats and difficulty. Answer first. Hints unlock after an attempt or "I'm stuck". Rate confidence. Get concise feedback. | MVP |
| F8 | Review mistakes grouped by misconception and retry isomorphic variants. | MVP |
| F9 | Enter results per component, then see mastery heatmap, current grade and "what do I need" per target letter. | MVP |
| F10 | Dispute an answer key or grade by pointing to the official solution or slide. The item is fixed at once and a course ConventionNote is saved. | MVP |
| F12 | Subscribe to an ICS feed (Moodle calendar export). Additions, changes and removals flow into the plan and calendar. | V1 |
| F13 | Upload a photographed graded midterm. The app extracts per-question marks and comments, and after confirmation they feed results and topic mastery. | V1 |
| F14 | Set a practice cadence ("MCQ twice a week, mock exam 5 days before each midterm") or tap Recommend for a deterministic proposal with a short explanation. | V1 |
| F15 | Build a mixed test from a blueprint. Paste the grading scheme and the instructor's note ("final: 3 long questions on design patterns, 20 MCQ"), edit the drafted blueprint, then assemble from verified items. | V1 |
| F16 | Mock exam mode that mirrors a past midterm's sections, points and time limit. Timed, no hints. | V1 |
| F17 | Resources for a weak topic: course materials first, then trusted sources, then web and video results with timestamps and "why this". | V1 |
| F18 | Explain a concept: a grounded explanation in course notation with slide citations, a worked example in the course's step order, an optional analogy and quick checks answered before reveal. | V1 |
| F19 | Tutor chat, Socratic by default, grounded in course materials, with integrity mode on active assignments. | V1 |
| F20 | Focus session timer (25/5 by default) and a weekly time audit of planned vs actual time. | V1 |

## 10. Functional requirements

Phase labels: `Ph0` = Phase 0 slice, `MVP`, `V1`, `V2`. Acceptance criteria are what tests and demos must show.

### 10.1 Account and settings (AUT, SET)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| AUT-1 | Google sign-in (OIDC) with a single-user allowlist | Ph0 | Only the allowlisted Google account signs in; others see a 403 page |
| AUT-2 | Server-side sessions, logout, "sign out everywhere" | Ph0 | Revoked sessions fail immediately; the cookie is cleared |
| AUT-3 | Connect Google Calendar as a separate consent step | Ph0 | Login asks only `openid email profile`; calendar scopes are requested on Connect |
| AUT-4 | Disconnect Google Calendar | Ph0 | Token revoked at Google and deleted locally |
| AUT-6 | Session management page | V1 | Lists active sessions; each can be revoked |
| AUT-7 | Multi-user sign-up, passkeys, magic links, abuse limits (all in-house) | V2 | See `AUTH_SECURITY.md` section 19 |
| SET-1 | Timezone, quiet hours, max study minutes per day, session length, reminder minutes | MVP (timezone Ph0) | The planner respects every setting |
| SET-2 | Monthly LLM budget with an 80% warning, model downgrade and a 100% hard stop | Ph0 | Non-essential AI calls are blocked at 100%, with a clear message |
| SET-3 | Output style preferences (concise, no em dashes) applied to generated text | MVP | Prompts include the style block; eval checks for em dashes |
| SET-4 | Paid API tiers only; no free tiers for course content | Ph0 | Config refuses free-tier keys where detectable; documented |
| SET-5 | Data export (JSON plus files) and account deletion | V1 | Export re-imports into an empty instance; delete removes rows, files and Google tokens |
| SET-6 | Credit runway: enter prepaid credit per provider (for example $100 Anthropic) and see estimated remaining credit and months of runway at the current burn rate | MVP | The runway uses the `ai_runs` ledger and updates daily |

### 10.2 Courses and grading (CRS)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| CRS-1 | Course CRUD: code, title, term, credits, target letter, institution profile | Ph0 (basic), MVP (full) | Deadlines can be linked to a course |
| CRS-2 | Grading scheme: components with kind, weight, item count, drop-lowest, bonus flag, notes | MVP | Non-bonus weights must sum to 100 or save is blocked and the gap is shown |
| CRS-3 | Outline extraction into components, events, topics, AI policy text, letter cutoffs and allowed aids | MVP | All weighted components found on 3 real outlines; nothing is saved until confirmed |
| CRS-4 | Letter cutoffs per course; otherwise the institution default, flagged as assumed | MVP | Projection says when it uses assumed cutoffs |
| CRS-5 | Grade projection and "what do I need" per target letter | MVP | Matches hand calculation on 3 outlines; shows the formula and "not reachable" above 100% |
| CRS-6 | Topic map and learning objectives, editable | MVP | Each topic has at least one source chunk or shows "no material yet" |
| CRS-7 | Per-course AI policy (allowed, limited, prohibited, unknown) with the verbatim outline statement | MVP | Guardrails change per setting |
| CRS-8 | Instructor notes ("what the lecture says") parsed into directives (topic emphasis, formats, counts, time, open book) | V1 | Directives show their source; they change blueprint weights deterministically |
| CRS-9 | Institution profile (grading scale, term structure, planner templates, resource links), seeded with Concordia | MVP (seed), V1 (switchable) | Switching profiles needs no code change |
| CRS-10 | ConventionNotes per course, created by disputes or by hand | MVP | Applied to generation and grading immediately |

### 10.3 Capture and deadlines (CAP)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| CAP-1 | Capture from a photo, screenshot, PDF or pasted text | Ph0 | Returns candidates or an explicit "nothing found" with a reason |
| CAP-2 | Structured candidates with a source pointer and per-field confidence | Ph0 | Every candidate has page and bbox, text span, DOM selector or ICS UID |
| CAP-3 | Confirm and edit UI with the source highlighted | Ph0 | Unconfirmed candidates never sync anywhere |
| CAP-4 | De-duplication and merge | Ph0 | Capturing the same deadline twice updates it and never duplicates it |
| CAP-5 | Times stored in UTC plus an IANA zone, default America/Toronto | Ph0 | Correct across the November and March DST changes in tests |
| CAP-6 | Strip EXIF and location data from photos | Ph0 | Stored images carry no EXIF |
| CAP-7 | Outline capture (through CRS-3) | MVP | Outline events confirmed through the outline review |
| CAP-8 | ICS subscription polled on a schedule | V1 | Additions, changes and deletions produce the right events |
| CAP-9 | Change detection with a diff, replan, calendar update and notification | V1 | A moved deadline updates within one sync cycle |
| CAP-10 | Capture from the course page; a capture keeps only that course's deadlines | MVP | A schedule listing several courses, captured from one course, yields candidates for that course only |
| CAP-11 | Delete a confirmed deadline from its course page | MVP | It is cancelled (`DeadlineCancelled`) and its Study calendar copy is deleted |
| CAP-12 | Deadlines from uploaded course materials | MVP | An indexed material with dated items yields candidates to review on its course page; one without spends no model call |

### 10.4 Google Calendar (CAL)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| CAL-1 | Create and own a "Study (StudyPilot)" secondary calendar | Ph0 | Uses `calendar.app.created` only |
| CAL-2 | Mirror confirmed deadlines to the Study calendar | Ph0 | Idempotent upserts keyed by academic event ID; edits update the same Google event |
| CAL-3 | Read availability with free/busy across user-chosen calendars | MVP | Uses `calendar.events.freebusy`; calendar IDs are entered or picked |
| CAL-4 | Write approved study sessions with reminders | MVP | Idempotent upserts keyed by study session ID |
| CAL-5 | Detect moves and deletes of StudyPilot events made in Google Calendar | V1 | Incremental sync with a sync token every 15 minutes; full resync on 410 |
| CAL-6 | Respect user deletions of mirrored deadlines (stop mirroring that item) | MVP | A deleted mirror is not recreated |

### 10.5 Time management and planning (TIM)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| TIM-1 | Semester overview (term planner), printable | Ph0 (list), MVP (full) | Matches confirmed events and weights |
| TIM-2 | Weekly time-block planner from free/busy and fixed commitments | MVP | Sessions only in free slots; approval before any calendar write |
| TIM-3 | Session content from priority scoring, FSRS reviews and cadence | MVP | Deterministic; "why this topic" shows the factors |
| TIM-4 | Constraints: quiet hours, daily cap, session length 25 to 50 minutes, buffer around commitments | MVP | No plan violates a constraint (property test) |
| TIM-5 | Milestones for big assignments (Assignment Planner, breaking down tasks) | V1 | 3 to 6 milestones for items above the weight threshold (default 10%) |
| TIM-6 | Focus sessions (default 25/5, configurable) | V1 | Logs feed adherence and the time audit |
| TIM-7 | Weekly time audit: planned vs actual by category | V1 | Totals match logged sessions |
| TIM-8 | Planning buffer learned from history (default 1.5x) | V1 | Adjusts after 3 completed tasks |
| TIM-9 | Daily to-do generated each morning from the plan | V1 | Available by 07:00 local |
| TIM-10 | Exam-period planner from confirmed exams | V1 | Covers every exam's topics before its date |
| TIM-11 | Replan missed sessions | V1 | A missed session moves within 48 hours when a slot exists |
| TIM-12 | Links to the matching Concordia Student Success Centre resource for each feature (link, never copy) | MVP | A link is shown on each planner screen |

### 10.6 Materials, notes and flashcards (MAT)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| MAT-1 | Upload PDF, PPTX, DOCX, XLSX, CSV, web pages, MD, code files and images | MVP | 50 MB per file; progress shown; failures retryable |
| MAT-2 | Parse with Docling into structured Markdown with page and slide anchors | MVP | Every chunk stores material, page or slide, heading path |
| MAT-3 | Re-parse math-heavy or low-text pages with a multimodal model into Markdown plus LaTeX | MVP | KaTeX renders without errors on the eval pages |
| MAT-4 | Chunk by heading or slide (300 to 800 tokens, code blocks kept whole) and tag topics | MVP | At least 90% of chunks tagged; untagged chunks listed |
| MAT-5 | Hybrid retrieval (vectors plus full text, reciprocal rank fusion) | MVP | recall@8 at least 0.9 on a 50-question labeled set |
| MAT-6 | Material kinds: lecture, notes, assignment (active or submitted), past exam, worked example, outline, reading | MVP | Used by the novelty gate and integrity mode |
| MAT-7 | One notes doc per topic (so per week of the outline), edited like a Google Doc, so a test can cover one topic, one week or the whole course. AI drafts from the course's materials first, then the student's own content (selection, pasted text, links), then web research, inserted only when the student chooses (M-25, M-26) | MVP | Default 250 words or fewer per draft, "more detail" up to 600; every kept paragraph cites a chunk that opens the PDF at that page, a web page the run read, or the student's content; a stale save never overwrites the doc |
| MAT-8 | Exam cheat sheet that respects allowed-aid rules | V1 | One printable page |
| MAT-9 | Flashcards with FSRS scheduling and a review queue | MVP | Due queue matches py-fsrs; a review takes 2 taps or fewer |
| MAT-10 | Anki export (.apkg or CSV) | V1 | Imports into Anki with tags |
| MAT-11 | Import a material or outline from a link, such as a Moodle file link | MVP | The file is fetched by the server and checked like an upload; a sign-in page or a private address is refused |

### 10.7 Practice, grading and disputes (PRA)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| PRA-1 | Formats: MCQ, multi-select, true/false, short answer, math with LaTeX | MVP | Each item validates against `QuestionItem` |
| PRA-2 | Formats: long answer, essay, code reading and tracing, UML and design, written code (rubric-graded), mixed | V1 | Generated, rendered and graded per format |
| PRA-3 | Code-writing with test-based grading in a sandbox | V2 | Runs isolated; no network |
| PRA-4 | Grounding: every item cites at least one source: a chunk of the course's materials, or the student's notes on its topic, web-researched parts included (M-27) | MVP | Uncited items are discarded |
| PRA-5 | Cross-provider blind verification. On disagreement, regenerate once, then quarantine. | MVP | Quarantined items are never served |
| PRA-6 | Novelty gate against worked examples and recently served items | MVP | Cosine similarity under 0.85, a different structural signature, and not a numbers-only change |
| PRA-7 | Flagged items are never reused; they become "avoid" examples for the generator | MVP | Enforced in the assembly query, with a regression test |
| PRA-8 | Difficulty levels (recall, apply, analyze) and adaptive targeting of weak topics | MVP | At least 60% of a weak-areas quiz targets the 3 lowest-mastery topics |
| PRA-9 | Interleaving by default after first exposure | MVP | At least 3 topics per set unless focus mode is chosen |
| PRA-10 | Attempt-first gating and hint ladder (L1 nudge, L2 concept with slide, L3 partial step, L4 full worked solution) | MVP | API refuses any level above 0 without an attempt; levels are sequential and logged; hints reduce mastery credit |
| PRA-11 | Worked solutions in course step order and notation, with slide citations and a "Convention check" block | MVP | The block appears whenever a ConventionNote or ambiguity applies |
| PRA-12 | Confidence rating per item before submit | MVP | Stored on the attempt |
| PRA-13 | Deterministic grading for objective formats, with partial-credit rules for multi-select and numeric tolerance | MVP | Golden tests in `ALGORITHMS.md` |
| PRA-14 | Short-answer rubric grading with misconception tags. Confidence under 0.7 is marked tentative and needs confirmation. | MVP | Tentative grades never feed mastery until confirmed |
| PRA-15 | Long-answer analytic rubric grading: per-criterion level 0 to 4 with evidence quotes, a two-model ensemble, and a third pass when the two differ by more than one level | V1 | Each criterion cites spans from the answer |
| PRA-16 | User-defined grading schemes and rubrics (criteria, levels, points, partial credit) | V1 | Editable; versioned |
| PRA-17 | Calibration with user-graded anchors and an agreement report per rubric | V1 | Exact and within-1 agreement plus QWK shown once there are 10 or more anchors |
| PRA-18 | Test blueprints (sections, formats, counts, points, topic weights, difficulty mix, time), drafted from the grading scheme, instructor notes and past exams, then edited by the user | V1 | Assembled test within 5% of blueprint points |
| PRA-19 | Mock exam mode mirroring a past midterm: timed, no hints | V1 | Section and point distribution within 10% of the source |
| PRA-20 | Dispute with a citation, immediate fix and a ConventionNote | MVP | Corrected item replaces the old one in under 30 seconds; future generations include the note |
| PRA-21 | Mistake review grouped by misconception, with isomorphic retries | MVP | Retries pass the novelty gate |
| PRA-22 | Concise feedback by default (120 words or fewer), with "explain more" | MVP | Length checked in evals |
| PRA-23 | Quarantine review screen: approve or retire quarantined items | MVP | Approved items carry `verified_by=user` |

### 10.8 Practice cadence (CAD)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| CAD-1 | User-set cadence per course | V1 | Sessions appear in the Study calendar |
| CAD-2 | Recommended cadence: deterministic rules, with the LLM writing only the explanation | V1 | Same inputs give the same output; inputs are listed |
| CAD-3 | Adherence-based adjustment proposals | V1 | A lighter cadence is proposed after 2 weeks under 50% adherence |
| CAD-4 | An accepted cadence schedules sessions through the planner | V1 | No double booking with plan sessions |

### 10.9 Learning analytics (LRN)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| LRN-1 | Record results per grading component | MVP | Drop-lowest applied; projection updates |
| LRN-2 | Elo-style topic mastery as an event projection | MVP | Rebuilds identically by replay; midterm evidence weighs 3 times quiz evidence; hint use discounts credit |
| LRN-3 | Priority scoring per topic | MVP | Factors shown in the UI |
| LRN-4 | Dashboard: mastery heatmap, current grade, projection, due reviews, today's sessions | MVP | Loads in under 300 ms p95 |
| LRN-5 | Graded-exam extraction into per-question results mapped to topics | V1 | Extracted totals match the page total; user confirms |
| LRN-6 | Confidence calibration chart (Brier score per course) | V1 | Computed from attempts with confidence |

### 10.10 Resources and explain mode (RES)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| RES-1 | Up to 5 ranked resources per weak topic with "why this" | V1 | Shows type, length and the video segment when available |
| RES-2 | Per-course trusted domains, searched first | V1 | Trusted results outrank web results at equal relevance |
| RES-3 | Ratings feed ranking | V1 | A downrated source drops for that topic |
| RES-4 | Save a resource by URL | V1 | Appears under Saved |
| RES-5 | Explain mode: grounded explanation, worked example in course order, optional analogy, quick checks hidden until attempted | V1 | Check answers never appear before an attempt |

### 10.11 Tutor (TUT)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| TUT-1 | Chat grounded in course materials with citations | V1 | Says so when the materials do not support an answer |
| TUT-2 | Socratic mode by default for problem solving, direct mode for concept lookup | V1 | Mode is visible and switchable |
| TUT-3 | Tools: search materials, get mastery, make a practice item, propose a study session (needs approval) | V1 | No calendar write without an approval click |
| TUT-4 | Conversation history stored server-side; client-sent history is never trusted | V1 | Tampered history in the request has no effect |

### 10.12 Integrity and safety (INT)

| ID | Requirement | Phase | Acceptance criteria |
|---|---|---|---|
| INT-1 | Active-assignment mode. When a request is similar (0.80 or more) to an active assignment's chunks, only Socratic questions, concept pointers and isomorphic practice with different givens are allowed. | MVP (hints, explain), V1 (tutor) | Red-team prompts fail to extract solutions |
| INT-2 | Course AI policy "prohibited" means no assignment-related help at all, only general concept review | MVP | Enforced in tutor, explain and hints |
| INT-3 | Every guardrail activation is logged | MVP | Visible in the usage page |
| INT-4 | Untrusted captured content never changes agent instructions | Ph0 | Prompt-injection tests pass |

## 11. Time management: Concordia mapping

StudyPilot implements the methods Concordia's Student Success Centre teaches and links to its pages instead of copying them. Resource hub: https://www.concordia.ca/students/success/learning-support/resources.html. Time management tips: https://www.concordia.ca/students/success/learning-support/resources/time-management/five-tips-for-success.html

| Concordia SSC resource | StudyPilot feature | Req |
|---|---|---|
| Term planner, end-of-term planner, exam-period planner | Semester overview, exam-period planner | TIM-1, TIM-10 |
| "Finding time to study" grid | Weekly time-block planner | TIM-2 |
| Assignment Planner and "Breaking down tasks" | Milestones with intermediate due dates | TIM-5 |
| "Schedule breaks to recharge" | Focus sessions with breaks | TIM-6 |
| "Make a daily to-do list" | Morning to-do | TIM-9 |
| Time management module: assess how you use your time | Time audit | TIM-7 |
| Writing assignment calculator | Duration estimates with a learned buffer | TIM-8 |
| Learning inventory and learning specialists | Onboarding link, and a "book a specialist" prompt when adherence drops | TIM-12 |

Institution profiles hold these templates and links, so another school is a data change.

## 12. Out of scope

- Background scraping of any university system
- Writing or submitting graded work
- Sharing question banks between users (course materials belong to instructors)
- Email digests (in-app notifications and Google Calendar reminders only)

## 13. Open questions

1. Does Concordia's Moodle expose a calendar export URL for students?
2. Is the exam schedule a web page or only a PDF?
3. Which courses allow AI assistance, and at what level?
4. Will some materials be in French? If so, retrieval needs a multilingual embedding model (see `AI.md` section 3).
5. Is it acceptable to send graded exams to US-hosted model APIs? A Canadian-region option is a V2 setting.
6. Do the Anthropic credits expire? If so, shift bulk generation into batches before the expiry date.

## 14. Glossary

| Term | Meaning |
|---|---|
| AcademicEvent | An exam, midterm, quiz, assignment, project, lab, presentation or other dated item |
| Capture | One user-submitted source (photo, PDF, text, page, ICS item) that may contain AcademicEvents |
| Candidate | An extracted AcademicEvent awaiting confirmation |
| Chunk | A retrievable piece of a material, with a page or slide anchor |
| Topic | A unit of course content that mastery is tracked against |
| ConventionNote | A per-course rule about notation or step order, usually created by a dispute |
| InstructorNote | Something the instructor said about scope, format or emphasis |
| Blueprint | The structure of a test: sections, formats, counts, points, topic weights, time |
| Rubric, anchor | Grading criteria with levels; an anchor is a user-graded example answer |
| Mastery | Elo-style rating per topic, shown as a probability |
| Study calendar | The secondary Google calendar StudyPilot owns |
| Outbox | The `events` table that records facts in the same transaction as state changes |
| Projection | A read model rebuilt from events (mastery, FSRS state, analytics) |
