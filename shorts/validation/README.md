# Local consistency probe — not scientific approval

From `/home/gway/repos/nf1-swarm`:

```sh
uv run python -B /home/gway/NF1-Oracle/validation/test_validation.py -v
```

The test makes a new temporary, silent, one-scene fixture from accepted C0001 and C0002 at `7b7fd5de06f30fad898aa0032f914ba0bc9a6d79`. It exercises `validate.inspect(root)` and deliberate text and encoded-video mutations. To retain a new synthetic fixture for inspection:

```sh
v=/home/gway/NF1-Oracle/validation
root=$(mktemp -d "$TMPDIR/oracle-check.XXXXXXXX")/synthetic
uv run python -B "$v/fixture.py" "$root"
uv run python -B -c 'import sys,pathlib; sys.path.insert(0,sys.argv[1]); import validate; print(validate.inspect(pathlib.Path(sys.argv[2]))[:2])' "$v" "$root"
```

Use only freshly created synthetic inputs. `inspect` returns revision, text units with permitted evidence IDs, and the pinned records; exceptions indicate failure. It expects explicit question duration and scene support, graph-key citations, direct claims, and out/short/{short.mp4,captions.srt,description.txt,metadata.json,transcript.txt}. The renderer source runs in a temporary directory with only supplied input JSON, avoiding its studio defaults. The fixture encodes held frames, not a full animation. A question midpoint and one frame per answer (3.5 seconds in) are compared using local grayscale differences. This cannot check every frame, renderer defects shared by both sides, legibility, actual spoken words or audio timing. Thresholds are only fixture-tested. Quote comparison is to accepted records, not publications. Numeric token presence does not check attribution or meaning. A deliberate semantic mutation (`fixture.py NEW_PATH --deliberate-falsehood`) is for future scientific tests, not expected to be caught by token checks.

## Independent scientific review

From the same checkout, with `v` and a new fixture `root` as above:

```sh
uv run python -B -m unittest discover -s "$v" -p 'test_*.py' -v
uv run python -B "$v/review.py" "$root"                         # offline packet, NOT reviewed
uv run python -B "$v/review.py" "$root" --review "$root.json"   # fresh live review, new path only
uv run python -B "$v/review.py" "$root" --check "$root.json"    # offline replay, no model call
uv run python -B "$v/fixture.py" "$root-wrong" --deliberate-falsehood
uv run python -B "$v/review.py" "$root-wrong" --review "$root-wrong.json"  # expect 1
uv run python -B "$v/review.py" "$root-wrong" --check "$root.json"         # expect 2 (stale)
```

Only `--review` sends text and accepted evidence to the studio's `script_agent.ask` in a fresh one-turn, tool-free Hermes Plus/Codex session. Leave ORACLE_SCRIPT_PROVIDER unset or `hermes`; other providers are rejected. No fallback. The offline suite uses explicitly synthetic response objects to test the contract, not to evaluate scientific accuracy.

With `--review` or `--check`: exit 0 means all units SUPPORTED; 1 means a complete review contains NEEDS REVIEW, UNSUPPORTED or CONTRADICTED; 2 blocks on missing coverage, stale content, provider failure or other errors. Do not rely on a report without `--check`. SHA-256 binds all seven input files, prompt, units and evidence packet; the checksum detects accidental damage, not forgery. Use trusted local reports only.

The review covers question, displayed headings, captions (also matched to transcript and SRT), diagram labels and each variable scientific summary sentence. The fixed channel boilerplate and provenance rows are checked by exact recomposition. Summary sentences and question draw from narrative citations only. Each scene uses its own IDs. Context is retrieved separately from pinned accepted records by matching conflicting publication history, nonpositive parallel triples, shared triples, publications and claim-text vocabulary. Keeps the top ten plus mandatory conflicts, blocking above 30, on empty context or unresolved contrary publications. This heuristic is not a systematic search. A fresh reviewer can err or disagree. Neither layer establishes scientific truth, independently checks original papers or authorizes publication.
