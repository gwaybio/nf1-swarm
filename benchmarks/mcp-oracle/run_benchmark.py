"""Replay reviewed retrieval cases through the actual stdio MCP interface."""

import argparse
import asyncio
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from typing import Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel, ConfigDict, Field, model_validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_min_length=1
    )


class Review(Record):
    reviewer: str
    reviewed_at: date
    source: str


class Question(Record):
    tier: Literal[1, 2, 3] = 1
    review: Review | None = None
    id: str = Field(pattern=r"^NF1-\d{3}$")
    category: str
    question: str


class Target(Record):
    query: str
    label: Literal["Disease", "Phenotype"] | None = None
    tool: Literal["search_claims", "resolve_entity"]
    curie: str | None = None
    claim_id: str | None = Field(default=None, pattern=r"^C[0-9]+$")
    pmid: str | None = Field(default=None, pattern=r"^PMID:[0-9]+$")
    quote: str | None = None
    answer_token: str | None = None
    as_of_year: int | None = Field(default=None, ge=1800, le=2100)
    year: int | None = None
    assay: str | None = None
    evidence_type: str | None = None
    evidence_strength: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def check_target(self):
        if self.answer_token and (
            not self.claim_id or self.answer_token.casefold() in self.query.casefold()
        ):
            raise ValueError(
                "A held-out answer requires a claim and cannot appear in the query"
            )
        if self.tool == "search_claims":
            if (
                not self.pmid
                or self.curie
                or self.label
                or bool(self.claim_id) != bool(self.quote)
            ):
                raise ValueError("Expected PMID and paired claim/quote")
        elif not self.curie or any(
            (
                self.claim_id,
                self.pmid,
                self.quote,
                self.as_of_year,
                self.year,
                self.assay,
                self.evidence_type,
                self.evidence_strength,
            )
        ):
            raise ValueError("Expected a CURIE and optional label only")
        return self


class Case(Question, Target):
    @model_validator(mode="after")
    def require_target(self):
        if self.tier == 3 or (not self.curie and not self.claim_id):
            raise ValueError("Single cases need a specific target")
        return self


class Step(Target):
    name: str
    interpretation: str


class Chain(Question):
    steps: list[Step] = Field(min_length=2)

    @model_validator(mode="after")
    def check_steps(self):
        if len({step.name for step in self.steps}) != len(self.steps):
            raise ValueError("Duplicate milestone name")
        if self.tier != 3 and any(
            not (step.curie or step.claim_id) for step in self.steps
        ):
            raise ValueError("Every paired lookup needs an explicit target")
        if self.tier == 3:
            years = [s.year for s in self.steps if s.year is not None]
            if len(years) != len(self.steps) or years != sorted(years):
                raise ValueError("Expected chronological milestones")
            for step in self.steps:
                if step.claim_id and not (
                    step.evidence_type and step.evidence_strength
                ):
                    raise ValueError("Each claim needs an evidence type and strength")
                if self.review and not step.claim_id:
                    raise ValueError("Resolve publication gaps before approval")
        return self


def load_cases(directory, group):
    cases = []
    for path in sorted((directory / group).glob("*.json")):
        raw = json.loads(path.read_text())
        case = (Chain if "steps" in raw else Case).model_validate(raw)
        if path.stem != case.id or bool(case.review) != (group == "approved"):
            raise ValueError(f"Check ID and review metadata: {path}")
        if (
            directory / ("pending" if group == "approved" else "approved") / path.name
        ).exists():
            raise ValueError(f"Duplicate case: {case.id}")
        cases.append(case)
    return cases


def score(case, payload, publications=None):
    if payload.get("error"):
        raise ValueError(payload["error"])
    errors = []
    if case.tool == "resolve_entity":
        ids = [m["curie"] for m in payload["matches"]]
        rank = 1 if ids[:1] == [case.curie] else None
        if rank and case.label and payload["matches"][0].get("label") != case.label:
            rank = None
        if not rank:
            errors.append("wrong entity")
    else:
        rows = payload["claims"]
        ids = [r["claim_id"] for r in rows[:10]]
        rank = ids.index(case.claim_id) + 1 if case.claim_id in ids else None
        if not case.claim_id:
            errors.append(
                "needs claim review"
                if case.pmid in (publications or set())
                else "knowledge gap"
            )
        elif not rank:
            errors.append("missing")
        else:
            hit = rows[rank - 1]
            if case.answer_token and not re.search(
                rf"(?<!\w){re.escape(case.answer_token)}(?!\w)",
                hit.get("claim_text") or "",
                re.IGNORECASE,
            ):
                errors.append("answer missing")
            for field in ("assay", "evidence_type", "evidence_strength"):
                expected = getattr(case, field)
                if expected is not None and hit.get(field) != expected:
                    errors.append(field)
            if case.year and str(hit.get("source_year")) != str(case.year):
                errors.append("year")
            if hit.get("source_pmid") != case.pmid:
                errors.append("citation")
            if hit.get("source_quote") != case.quote:
                errors.append("quote")
        if case.as_of_year:
            for row in rows:
                year = str(row.get("source_date") or "")[:4]
                if (
                    len(year) != 4
                    or not year.isdecimal()
                    or int(year) > case.as_of_year
                ):
                    errors.append("date")
                    break
    return {
        "tool": case.tool,
        "expected": case.claim_id or case.curie or case.pmid,
        "observed": ids,
        "rank": rank,
        "errors": errors,
    }


def summary(rows):
    if not rows:
        return {"status": "NOT SCORED", "count": 0}
    gaps = {"knowledge gap", "needs claim review"}
    claims = [
        r
        for r in rows
        if r["tool"] == "search_claims" and not gaps.intersection(r["errors"])
    ]
    entities = [r for r in rows if r["tool"] == "resolve_entity"]
    hits = [r for r in claims if r["rank"]]
    failed = sum(bool(r["errors"]) for r in rows)
    stats = {
        "status": "FAIL" if failed else "PASS",
        "count": len(rows),
        "failed": failed,
        "median_ms": median(r["ms"] for r in rows),
    }
    stats["questions"] = len({r.get("id") for r in rows})
    stats["questions_failed"] = len({r.get("id") for r in rows if r["errors"]})
    stats["knowledge_gaps"] = sum("knowledge gap" in r["errors"] for r in rows)
    stats["chains"] = {}
    for key in sorted({r["id"] for r in rows if r.get("tier") == 3}):
        steps = [r for r in rows if r["id"] == key]
        stats["chains"][key] = f"{sum(not r['errors'] for r in steps)}/{len(steps)}"
        graded = [r for r in steps if "filtered_ranks" in r]
        if graded:
            for threshold in ("3", "4"):
                retained = sum(bool(r["filtered_ranks"][threshold]) for r in graded)
                stats[f"{key} hits at strength >= {threshold}"] = (
                    f"{retained}/{len(graded)}"
                )
    if claims:
        stats["recall@10"] = len(hits) / len(claims)
        stats["mrr@10"] = sum(1 / r["rank"] for r in hits) / len(claims)
    if entities:
        stats["entity_accuracy"] = mean(bool(r["rank"]) for r in entities)
    if hits:
        for key in ("citation", "quote"):
            stats[key + "_fidelity"] = mean(key not in r["errors"] for r in hits)
    return stats


def filtered_rank(rows, claim_id, minimum):
    if any((r.get("evidence_strength") or 0) < minimum for r in rows):
        raise ValueError(f"min_strength={minimum} violated while checking {claim_id}")
    return next(
        (i for i, r in enumerate(rows[:10], 1) if r["claim_id"] == claim_id), None
    )


async def request(session, tool, args):
    async with asyncio.timeout(60):
        response = await session.call_tool(tool, args)
    if (
        response.isError
        or not isinstance(response.structuredContent, dict)
        or response.structuredContent.get("error")
    ):
        raise RuntimeError(f"{tool} {args}: invalid MCP response: {response.content!r}")
    return response.structuredContent


async def replay(cases):
    params = StdioServerParameters(
        command=sys.executable, args=[str(ROOT / "scripts/mcp_oracle.py")]
    )
    rows = []
    plans = [
        (question, step)
        for question in cases
        for step in getattr(question, "steps", [question])
    ]
    publications = set()
    if any(not step.claim_id and step.pmid for _, step in plans):
        publications = {
            json.loads(p.read_text()).get("source_pmid")
            for p in (ROOT / "claims/accepted").glob("C*.json")
        }
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        for question, case in plans:
            args = {"query": case.query, "limit": 10}
            if case.tool == "resolve_entity":
                args["allow_online_lookup"] = False
            if case.label:
                args["label"] = case.label
            if case.as_of_year:
                args["as_of_year"] = case.as_of_year
            start = perf_counter()
            payload = await request(session, case.tool, args)
            result = score(case, payload, publications)
            result.update(
                id=question.id, tier=question.tier, milestone=getattr(case, "name", "")
            )
            if case.claim_id and result["rank"]:
                hit = payload["claims"][result["rank"] - 1]
                result["evidence"] = {
                    k: hit.get(k)
                    for k in (
                        "source_pmid",
                        "source_year",
                        "assay",
                        "evidence_type",
                        "evidence_strength",
                    )
                }
            result.update(ms=round(1000 * (perf_counter() - start), 2), arguments=args)
            if question.tier == 3 and case.claim_id:
                result["filtered_ranks"] = {}
                for minimum in (3, 4):
                    filtered = await request(
                        session, case.tool, dict(args, min_strength=minimum)
                    )
                    result["filtered_ranks"][str(minimum)] = filtered_rank(
                        filtered["claims"], case.claim_id, minimum
                    )
            rows.append(result)
    return rows


def main(argv=None, directory=HERE / "questions", output=Path("benchmark-results")):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preview", action="store_true", help="pending cases only; not official"
    )
    parser.add_argument("--output", type=Path, default=output)
    options = parser.parse_args(argv)
    group = "pending" if options.preview else "approved"
    cases = load_cases(directory, group)
    rows = asyncio.run(replay(cases)) if cases else []
    stats = summary(rows)
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    report = {"commit": commit, "group": group, "metrics": stats, "results": rows}
    folder = options.output
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    title = "UNREVIEWED PREVIEW" if options.preview else "Human-approved cases"
    lines = [
        f"## MCP retrieval — {title}: {stats['status']}",
        "",
        f"Commit: `{commit}`",
        "",
    ]
    if not cases:
        lines.append(f"No {group} questions; no scientific checks ran.")
    for name, value in stats.items():
        lines.append(f"- {name}: {value}")
    lines += ["", "| Case | Expected | Rank | Checks |", "|---|---|---:|---|"]
    for row in rows:
        lines.append(
            f"| {row['id']} {row['milestone']} | {row['expected']} | {row['rank'] or '—'} | "
            f"{', '.join(row['errors']) or 'OK'} |"
        )
    text = "\n".join(lines) + "\n"
    print(text)
    (folder / "summary.md").write_text(text)
    return int(not options.preview and stats["status"] == "FAIL")


if __name__ == "__main__":
    sys.exit(main())
