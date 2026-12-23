"""Replay reviewed retrieval cases through the actual stdio MCP interface."""
import argparse
import asyncio
import json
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
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)


class Review(Record):
    reviewer: str
    reviewed_at: date
    source: str


class Case(Record):
    id: str = Field(pattern=r"^NF1-\d{3}$")
    category: str
    question: str
    query: str
    tool: Literal["search_claims", "resolve_entity"]
    curie: str | None = None
    claim_id: str | None = Field(default=None, pattern=r"^C[0-9]+$")
    pmid: str | None = Field(default=None, pattern=r"^PMID:[0-9]+$")
    quote: str | None = None
    as_of_year: int | None = Field(default=None, ge=1800, le=2100)
    review: Review | None = None

    @model_validator(mode="after")
    def check_target(self):
        if self.tool == "search_claims":
            if not (self.claim_id and self.pmid and self.quote) or self.curie:
                raise ValueError("Expected one claim, PMID and exact source quote")
        elif not self.curie or any((self.claim_id, self.pmid, self.quote, self.as_of_year)):
            raise ValueError("Expected only a CURIE")
        return self


def load_cases(directory, group):
    cases = []
    for path in sorted((directory / group).glob("*.json")):
        case = Case.model_validate_json(path.read_text())
        if path.stem != case.id or bool(case.review) != (group == "approved"):
            raise ValueError(f"Check ID and review metadata: {path}")
        if (directory / ("pending" if group == "approved" else "approved") / path.name).exists():
            raise ValueError(f"Duplicate case: {case.id}")
        cases.append(case)
    return cases


def score(case, payload):
    if payload.get("error"):
        raise ValueError(payload["error"])
    errors = []
    if case.tool == "resolve_entity":
        ids = [m["curie"] for m in payload["matches"]]
        rank = 1 if ids[:1] == [case.curie] else None
        if not rank:
            errors.append("wrong entity")
    else:
        rows = payload["claims"]
        ids = [r["claim_id"] for r in rows[:10]]
        rank = ids.index(case.claim_id) + 1 if case.claim_id in ids else None
        if not rank:
            errors.append("missing")
        else:
            hit = rows[rank - 1]
            if hit.get("source_pmid") != case.pmid:
                errors.append("citation")
            if hit.get("source_quote") != case.quote:
                errors.append("quote")
        if case.as_of_year:
            for row in rows:
                year = str(row.get("source_date") or "")[:4]
                if len(year) != 4 or not year.isdecimal() or int(year) > case.as_of_year:
                    errors.append("date")
                    break
    return dict(id=case.id, tool=case.tool, expected=case.claim_id or case.curie,
                observed=ids, rank=rank, errors=errors)


def summary(rows):
    if not rows:
        return {"status": "NOT SCORED", "count": 0}
    claims = [r for r in rows if r["tool"] == "search_claims"]
    entities = [r for r in rows if r["tool"] == "resolve_entity"]
    hits = [r for r in claims if r["rank"]]
    failed = sum(bool(r["errors"]) for r in rows)
    stats = {"status": "FAIL" if failed else "PASS", "count": len(rows),
             "failed": failed, "median_ms": median(r["ms"] for r in rows)}
    if claims:
        stats["recall@10"] = len(hits) / len(claims)
        stats["mrr@10"] = sum(1 / r["rank"] for r in hits) / len(claims)
    if entities:
        stats["entity_accuracy"] = mean(bool(r["rank"]) for r in entities)
    if hits:
        for key in ("citation", "quote"):
            stats[key + "_fidelity"] = mean(key not in r["errors"] for r in hits)
    return stats


async def replay(cases):
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "scripts/mcp_oracle.py")])
    rows = []
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        for case in cases:
            args = {"query": case.query, "limit": 10}
            if case.tool == "resolve_entity":
                args["allow_online_lookup"] = False
            if case.as_of_year:
                args["as_of_year"] = case.as_of_year
            start = perf_counter()
            async with asyncio.timeout(60):
                response = await session.call_tool(case.tool, args)
            if response.isError or not isinstance(response.structuredContent, dict):
                raise RuntimeError(f"{case.id}: invalid MCP response: {response.content!r}")
            result = score(case, response.structuredContent)
            result.update(ms=round(1000 * (perf_counter() - start), 2), arguments=args)
            rows.append(result)
    return rows


def main(argv=None, directory=HERE / "questions", output=Path("benchmark-results")):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="pending cases only; not official")
    parser.add_argument("--output", type=Path, default=output)
    options = parser.parse_args(argv)
    group = "pending" if options.preview else "approved"
    cases = load_cases(directory, group)
    rows = asyncio.run(replay(cases)) if cases else []
    stats = summary(rows)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report = dict(commit=commit, group=group, metrics=stats, results=rows)
    folder = options.output
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    title = "UNREVIEWED PREVIEW" if options.preview else "Human-approved cases"
    lines = [f"## MCP retrieval — {title}: {stats['status']}", "", f"Commit: `{commit}`", ""]
    if not cases:
        lines.append(f"No {group} questions; no scientific checks ran.")
    for name, value in stats.items():
        lines.append(f"- {name}: {value}")
    lines += ["", "| Case | Expected | Rank | Checks |", "|---|---|---:|---|"]
    for row in rows:
        lines.append(f"| {row['id']} | {row['expected']} | {row['rank'] or '—'} | "
                     f"{', '.join(row['errors']) or 'OK'} |")
    text = "\n".join(lines) + "\n"
    print(text)
    (folder / "summary.md").write_text(text)
    return int(not options.preview and stats["status"] == "FAIL")


if __name__ == "__main__":
    sys.exit(main())
