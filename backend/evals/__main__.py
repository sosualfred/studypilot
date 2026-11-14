"""`just evals [suite]` (AI.md 13): run suites on the real models, save each report as
evals/reports/<suite>/<UTC time>.json and print it against the previous one."""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic_evals.reporting import EvaluationReport, EvaluationReportAdapter

from evals import (
    deadline_extraction,
    flashcards,
    outline_extraction,
    question_pipeline,
    retrieval,
    style,
)

REPORTS = Path(__file__).parent / "reports"  # git-ignored: outputs quote private material
SUITES: dict[str, Callable[[], Awaitable[EvaluationReport[Any, Any, Any]]]] = {
    "deadline_extraction": deadline_extraction.run,
    "flashcards": flashcards.run,
    "outline_extraction": outline_extraction.run,
    "question_pipeline": question_pipeline.run,
    "retrieval": retrieval.run,
    "style": style.run,
}


async def main(names: list[str]) -> int:
    unknown = [n for n in names if n not in SUITES]
    if unknown:
        print(f"Unknown suite {', '.join(unknown)}. Suites: {', '.join(SUITES)}.")
        return 2
    for name in names or list(SUITES):
        folder = REPORTS / name
        previous = sorted(folder.glob("*.json"))
        baseline = (
            EvaluationReportAdapter.validate_json(previous[-1].read_bytes()) if previous else None
        )
        report = await SUITES[name]()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
        path.write_bytes(EvaluationReportAdapter.dump_json(report, indent=2))
        report.print(baseline=baseline)
        print(f"Report: {path}" + (f" (compared with {previous[-1].name})" if previous else ""))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
