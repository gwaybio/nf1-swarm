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

TOOL_NAMES = Literal[
    "search_claims",
    "search_claims_rrf",
    "resolve_entity",
    "list_assertions",
    "get_assertion",
    "get_assertions_for_entity",
    "get_dependent_assertions",
]
ASSERTION_TOOLS = frozenset(
    {
        "list_assertions",
        "get_assertion",
        "get_assertions_for_entity",
        "get_dependent_assertions",
    }
)
VERDICT_NAMES = Literal[
    "established",
    "supported",
    "conflicting",
    "refuted",
    "insufficient",
]
ASSERTION_STATUS_NAMES = Literal["accepted", "superseded"]
ARGUMENT_ROLE_NAMES = Literal["supports", "challenges", "qualifies", "context"]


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
    query: str | None = None
    label: Literal["Disease", "Phenotype"] | None = None
    tool: TOOL_NAMES
    curie: str | None = None
    entities: list[str] | None = None
    claim_id: str | None = Field(default=None, pattern=r"^C[0-9]+$")
    pmid: str | None = Field(default=None, pattern=r"^PMID:[0-9]+$")
    quote: str | None = None
    answer_token: str | None = None
    as_of_year: int | None = Field(default=None, ge=1800, le=2100)
    year: int | None = None
    assay: str | None = None
    evidence_type: str | None = None
    evidence_strength: int | None = Field(default=None, ge=1, le=5)
    assertion_id: str | None = Field(default=None, pattern=r"^A[0-9]+$")
    verdict: VERDICT_NAMES | None = None
    status: ASSERTION_STATUS_NAMES | None = None
    role: ARGUMENT_ROLE_NAMES | None = None

    @model_validator(mode="after")
    def check_target(self):
        if self.entities is not None and (
            not self.entities or any(not e.strip() for e in self.entities)
        ):
            raise ValueError("entities must be a non-empty list of CURIEs")

        if self.answer_token:
            if self.tool in ("search_claims", "search_claims_rrf"):
                if not self.claim_id or (
                    self.query and self.answer_token.casefold() in self.query.casefold()
                ):
                    raise ValueError(
                        "A held-out answer requires a claim and cannot appear in the query"
                    )
            elif self.tool == "get_assertion":
                if not self.assertion_id:
                    raise ValueError("A held-out assertion answer requires assertion_id")
            else:
                raise ValueError(f"answer_token is not supported for {self.tool}")

        if self.tool == "search_claims":
            if (
                not self.query
                or not self.pmid
                or any(
                    (
                        self.curie,
                        self.label,
                        self.entities,
                        self.assertion_id,
                        self.verdict,
                        self.status,
                        self.role,
                    )
                )
                or bool(self.claim_id) != bool(self.quote)
            ):
                raise ValueError("Expected query, PMID, and paired claim/quote")
        elif self.tool == "search_claims_rrf":
            if (
                not self.query
                or not self.claim_id
                or any(
                    (
                        self.curie,
                        self.label,
                        self.quote,
                        self.as_of_year,
                        self.year,
                        self.assay,
                        self.evidence_type,
                        self.evidence_strength,
                        self.assertion_id,
                        self.verdict,
                        self.status,
                        self.role,
                    )
                )
            ):
                raise ValueError(
                    "search_claims_rrf requires query and claim_id with optional entities, pmid, and answer_token"
                )
        elif self.tool == "resolve_entity":
            if (
                not self.query
                or not self.curie
                or any(
                    (
                        self.entities,
                        self.claim_id,
                        self.pmid,
                        self.quote,
                        self.as_of_year,
                        self.year,
                        self.assay,
                        self.evidence_type,
                        self.evidence_strength,
                        self.assertion_id,
                        self.verdict,
                        self.status,
                        self.role,
                    )
                )
            ):
                raise ValueError("Expected a query, CURIE, and optional label only")
        elif self.tool == "list_assertions":
            if not self.assertion_id or any(
                (
                    self.query,
                    self.curie,
                    self.label,
                    self.entities,
                    self.claim_id,
                    self.pmid,
                    self.quote,
                    self.as_of_year,
                    self.year,
                    self.assay,
                    self.evidence_type,
                    self.evidence_strength,
                    self.role,
                )
            ):
                raise ValueError(
                    "list_assertions requires assertion_id with optional verdict and status only"
                )
        elif self.tool == "get_assertion":
            if (
                not self.assertion_id
                or (not self.claim_id and (self.role or self.pmid))
                or any(
                    (
                        self.query,
                        self.curie,
                        self.label,
                        self.entities,
                        self.quote,
                        self.as_of_year,
                        self.year,
                        self.assay,
                        self.evidence_type,
                        self.evidence_strength,
                    )
                )
            ):
                raise ValueError(
                    "get_assertion requires assertion_id with optional verdict, status, claim_id, role, pmid, and answer_token"
                )
        elif self.tool == "get_assertions_for_entity":
            if (
                not self.curie
                or not self.assertion_id
                or any(
                    (
                        self.query,
                        self.label,
                        self.entities,
                        self.pmid,
                        self.quote,
                        self.as_of_year,
                        self.year,
                        self.assay,
                        self.evidence_type,
                        self.evidence_strength,
                    )
                )
            ):
                raise ValueError(
                    "get_assertions_for_entity requires curie and assertion_id with optional verdict, status, claim_id, and role"
                )
        elif self.tool == "get_dependent_assertions":
            if (
                not self.claim_id
                or not self.assertion_id
                or any(
                    (
                        self.query,
                        self.curie,
                        self.label,
                        self.entities,
                        self.pmid,
                        self.quote,
                        self.as_of_year,
                        self.year,
                        self.assay,
                        self.evidence_type,
                        self.evidence_strength,
                    )
                )
            ):
                raise ValueError(
                    "get_dependent_assertions requires claim_id and assertion_id with optional verdict, status, and role"
                )
        return self


class Case(Question, Target):
    @model_validator(mode="after")
    def require_target(self):
        if self.tier == 3 or not (self.curie or self.claim_id or self.assertion_id):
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
            not (step.curie or step.claim_id or step.assertion_id)
            for step in self.steps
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


def _has_answer_token(text, token):
    return bool(
        re.search(
            rf"(?<!\w){re.escape(token)}(?!\w)",
            text or "",
            re.IGNORECASE,
        )
    )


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
        expected = case.curie
    elif case.tool == "search_claims":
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
            if case.answer_token and not _has_answer_token(
                hit.get("claim_text"), case.answer_token
            ):
                errors.append("answer missing")
            for field in ("assay", "evidence_type", "evidence_strength"):
                expected_val = getattr(case, field)
                if expected_val is not None and hit.get(field) != expected_val:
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
        expected = case.claim_id or case.pmid
    elif case.tool == "search_claims_rrf":
        rows = payload["claims"]
        ids = [r["claim_id"] for r in rows[:10]]
        rank = ids.index(case.claim_id) + 1 if case.claim_id in ids else None
        if not rank:
            errors.append("missing")
        else:
            hit = rows[rank - 1]
            if case.answer_token and not _has_answer_token(
                hit.get("claim_text"), case.answer_token
            ):
                errors.append("answer missing")
            if case.pmid and hit.get("paper") != case.pmid:
                errors.append("citation")
        expected = case.claim_id
    elif case.tool == "list_assertions":
        rows = payload.get("assertions") or []
        ids = [r["assertion_id"] for r in rows]
        rank = ids.index(case.assertion_id) + 1 if case.assertion_id in ids else None
        if not rank:
            errors.append("missing")
        if case.verdict and any(r.get("verdict") != case.verdict for r in rows):
            errors.append("verdict")
        expected_status = case.status or "accepted"
        if any(r.get("status") != expected_status for r in rows):
            errors.append("status")
        expected = case.assertion_id
    elif case.tool == "get_assertion":
        assertion = payload.get("assertion")
        found = (
            bool(payload.get("found"))
            and isinstance(assertion, dict)
            and assertion.get("assertion_id") == case.assertion_id
        )
        ids = [assertion["assertion_id"]] if found else []
        rank = 1 if found else None
        if not found:
            errors.append("missing")
        else:
            if case.verdict and assertion.get("verdict") != case.verdict:
                errors.append("verdict")
            if case.status and assertion.get("status") != case.status:
                errors.append("status")
            if case.answer_token and not _has_answer_token(
                assertion.get("statement"), case.answer_token
            ):
                errors.append("answer missing")
            if case.claim_id:
                evidence = payload.get("evidence") or []
                match = next(
                    (e for e in evidence if e.get("claim_id") == case.claim_id), None
                )
                if match is None:
                    errors.append("evidence_claim")
                else:
                    if case.role and match.get("role") != case.role:
                        errors.append("role")
                    if case.pmid and match.get("pmid") != case.pmid:
                        errors.append("citation")
        expected = case.assertion_id
    elif case.tool == "get_assertions_for_entity":
        rows = payload.get("assertions") or []
        ids = payload.get("assertion_ids") or sorted(
            {r["assertion_id"] for r in rows}
        )
        rank = ids.index(case.assertion_id) + 1 if case.assertion_id in ids else None
        if not rank:
            errors.append("missing")
        else:
            matching = [r for r in rows if r.get("assertion_id") == case.assertion_id]
            if case.verdict and not any(
                r.get("verdict") == case.verdict for r in matching
            ):
                errors.append("verdict")
            if case.status and not any(
                r.get("status") == case.status for r in matching
            ):
                errors.append("status")
            if case.claim_id:
                claim_rows = [
                    r for r in matching if r.get("claim_id") == case.claim_id
                ]
                if not claim_rows:
                    errors.append("evidence_claim")
                elif case.role and not any(
                    r.get("role") == case.role for r in claim_rows
                ):
                    errors.append("role")
            elif case.role and not any(r.get("role") == case.role for r in matching):
                errors.append("role")
        expected = case.assertion_id
    elif case.tool == "get_dependent_assertions":
        rows = payload.get("assertions") or []
        ids = [r["assertion_id"] for r in rows]
        rank = ids.index(case.assertion_id) + 1 if case.assertion_id in ids else None
        if not rank:
            errors.append("missing")
        else:
            hit = rows[rank - 1]
            if case.verdict and hit.get("verdict") != case.verdict:
                errors.append("verdict")
            if case.status and hit.get("status") != case.status:
                errors.append("status")
            if case.role and hit.get("role") != case.role:
                errors.append("role")
        expected = case.assertion_id
    else:
        raise ValueError(f"Unsupported tool: {case.tool}")
    return {
        "tool": case.tool,
        "expected": expected,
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
    rrf = [r for r in rows if r["tool"] == "search_claims_rrf"]
    entities = [r for r in rows if r["tool"] == "resolve_entity"]
    assertions = [r for r in rows if r["tool"] in ASSERTION_TOOLS]
    hits = [r for r in claims if r["rank"]]
    rrf_hits = [r for r in rrf if r["rank"]]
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
    if rrf:
        stats["rrf_recall@10"] = len(rrf_hits) / len(rrf)
        stats["rrf_mrr@10"] = sum(1 / r["rank"] for r in rrf_hits) / len(rrf)
    if entities:
        stats["entity_accuracy"] = mean(bool(r["rank"]) for r in entities)
    if assertions:
        stats["assertion_accuracy"] = mean(not r["errors"] for r in assertions)
    if hits:
        for key in ("citation", "quote"):
            stats[key + "_fidelity"] = mean(key not in r["errors"] for r in hits)
    return stats


def build_tool_args(case):
    if case.tool == "search_claims":
        args = {"query": case.query, "limit": 10}
        if case.as_of_year:
            args["as_of_year"] = case.as_of_year
        return args
    if case.tool == "search_claims_rrf":
        args = {"query": case.query, "limit": 10}
        if case.entities:
            args["entities"] = list(case.entities)
        return args
    if case.tool == "resolve_entity":
        args = {"query": case.query, "limit": 10, "allow_online_lookup": False}
        if case.label:
            args["label"] = case.label
        return args
    if case.tool == "list_assertions":
        args = {"status": case.status or "accepted", "limit": 100}
        if case.verdict:
            args["verdict"] = case.verdict
        return args
    if case.tool == "get_assertion":
        return {"assertion_id": case.assertion_id}
    if case.tool == "get_assertions_for_entity":
        return {"entity_id": case.curie}
    if case.tool == "get_dependent_assertions":
        return {"claim_id": case.claim_id}
    raise ValueError(f"Unsupported tool: {case.tool}")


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


async def replay(cases, db=None):
    server_args = [str(ROOT / "scripts/mcp_oracle.py")]
    if db is not None:
        server_args.extend(["--db", str(db)])
    params = StdioServerParameters(command=sys.executable, args=server_args)
    rows = []
    plans = [
        (question, step)
        for question in cases
        for step in getattr(question, "steps", [question])
    ]
    publications = set()
    if any(
        step.tool == "search_claims" and not step.claim_id and step.pmid
        for _, step in plans
    ):
        publications = {
            json.loads(p.read_text()).get("source_pmid")
            for p in (ROOT / "claims/accepted").glob("C*.json")
        }
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        for question, case in plans:
            args = build_tool_args(case)
            start = perf_counter()
            payload = await request(session, case.tool, args)
            result = score(case, payload, publications)
            result.update(
                id=question.id, tier=question.tier, milestone=getattr(case, "name", "")
            )
            if case.tool == "search_claims" and case.claim_id and result["rank"]:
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
            if question.tier == 3 and case.tool == "search_claims" and case.claim_id:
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
    parser.add_argument(
        "--db", type=Path, default=None, help="optional path to .lbug database"
    )
    options = parser.parse_args(argv)
    group = "pending" if options.preview else "approved"
    cases = load_cases(directory, group)
    rows = asyncio.run(replay(cases, db=options.db)) if cases else []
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
