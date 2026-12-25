"""Emit selected accepted claims and same-publication context at a Git revision.

Read-only. No inference, ranking, synthesis or automatic study grouping.
Usage: python scripts/evidence_packet.py --rev HEAD C18607 C19683 C9834
"""
import argparse
import json
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def publication_keys(record):
    return {value.strip().casefold() for field in ("source_pmid", "source_doi")
            if (value := record.get(field)) and value.strip()}


def packet(rev, ids):
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"],
        cwd=ROOT, text=True,
    ).strip()
    records = {}
    with subprocess.Popen(
        ["git", "archive", commit, "claims/accepted"], cwd=ROOT, stdout=subprocess.PIPE,
    ) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
            for item in archive:
                if not item.name.endswith(".json"):
                    continue
                if not item.isfile():
                    raise ValueError(f"not a regular claim: {item.name}")
                stream = archive.extractfile(item)
                if stream is None:
                    raise ValueError(item.name)
                record = json.load(stream)
                key = record["claim_id"]
                if key in records or item.name != f"claims/accepted/{key}.json" or record["status"] != "accepted":
                    raise ValueError(f"invalid accepted claim: {item.name}")
                records[key] = record
        if git.wait():
            raise ValueError("incomplete git archive")
    requested = set(ids)
    if missing := requested.difference(records):
        raise ValueError(f"missing accepted claims: {sorted(missing)}")
    sources = set().union(*(publication_keys(records[k]) for k in requested))
    selected = [records[k] for k in sorted(records)
                if k in requested or sources.intersection(publication_keys(records[k]))]
    return {"revision": commit, "requested": sorted(requested), "claims": selected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rev", required=True)
    parser.add_argument("ids", nargs="+")
    args = parser.parse_args()
    try:
        print(json.dumps(packet(args.rev, args.ids), sort_keys=True, ensure_ascii=False))
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        parser.error(str(exc))
