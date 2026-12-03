# Reprocessing papers (issue 129 style) and worktree workflow

## Git / worktree
- Never work in ~/repos/nf1-swarm (read-only, stays on main). Make a fresh worktree per task: `git worktree add ~/repos/nf1-swarm-dirk -b dirk/<desc> --no-track origin/main` (or scripts/new_worktree.sh dirk <branch> if present). Remove stale worktree + delete local branch before making a new one.
- A worktree branch created from origin/main tracks main; a plain `git push` can target main. Always push with the full refspec `git push origin <branch>:<branch>` (the short form is not safe) and read the output. No force-push, no PR unless told; Rey merges.
- Commit identity per command via GIT_AUTHOR_NAME="Dirk (nf1-swarm)", GIT_AUTHOR_EMAIL=dirk@nf1-swarm.bot and GIT_COMMITTER_*; `SKIP=install-commit-msg-hook`; add `Co-authored-by: Gregory Way <gregory.way@gmail.com>` trailer manually.
- Validator path now: scientific-governance/claim-validation-harness/claim_validator.py plus scripts/check_claim_folders.py (both via `uv run python`).
- Claim folders: claims/accepted, pending, rejected. Find a paper's claims by grepping source_pmid across all three.

## Reprocessing rules
- Run PubMed efetch ErratumIn/CommentsCorrections check first. NEJM/PMC pages block automated access (Cloudflare); do not bypass, ask a human for the text.
- Only field changed on existing claims is source_quote (unless told otherwise). Edit by appending the line textually so the diff is one line.
- source_quote must be ONE contiguous span of the PMC XML text after whitespace normalisation, max 1000 chars; joining non-adjacent fragments fails Archie's verbatim check. Verify by re-pulling the XML (efetch db=pmc) and testing `norm(quote) in norm(''.join(root.itertext()))`. PMC tables flatten without spaces between bullets.
- Schema limits: claim_text max 500 chars.
- Consensus/guideline papers: classify each claim as recommendation vs reported data; claims restating cited studies are secondary-source (flag, do not extract as primary); Delphi participation figures were later rejected as not claims.
- **Scanned (image-only) PDFs** (e.g. 1990 papers): `pdftotext` returns empty and `pdfimages -list` shows page-sized images. Run the repo wrapper with OCR: `uv sync --extra literature` (in your worktree; ~4 GB, CPU-only is fine) then `uv run python literature/text_cleaner.py --force-ocr --input <abs pdf path> --output <md> --refs-output <txt>`. WITHOUT `--force-ocr` it silently writes 0 characters. Read PDFs from their absolute shared-checkout path; never copy or commit them.
  - OCR output: prose and figure legends are good; sequence alignments and some tables become hundreds of KB of garbage. Drop lines over ~4000 chars before searching, and quote only from prose/legends.
  - Two-column layout interleaves a figure legend into a sentence; if the sentence is not contiguous in the OCR text, do not stitch it: quote a different contiguous sentence (e.g. the Discussion restatement) or drop the claim.
  - Normalise before the verbatim check and SAY so in the report: join line-break hyphens, strip markdown heading markers, map systematic OCR errors back to the printed form (italic gene names such as NF1 read as NFt, IRA1 as /RA1, HindIII as Hindlll). Spot-check one page image with vision_analyze (`pdftoppm -r 150 -f N -l N -png`) so the OCR is not trusted blindly; a quote is only as good as the extraction.
  - Old papers can state a partial result (an ORF with no N-terminus) that a later summary claim presents as final (full-length protein): classify CORRECTED when the accepted wording overstates what the paper says.
  - Contract pairings: `genetic_association` rejects `preclinical_in_vitro`; use `molecular_function` for in-vitro hybridization/mapping results.
- Do not state logic (either/or) a table does not state; report ambiguity instead.
- If claim text asserts something only in a lead-in not contiguous with the quote, trim claim_text rather than stretch the quote.
- **Prior-art / design reading recipe:** arXiv HTML via web_extract (use the saved-file path for the truncated middle); arXiv PDF via `curl -L https://arxiv.org/pdf/<id>` + `pdftotext -layout` then regex the key terms with context; PMC full text via Europe PMC `.../PMC<id>/fullTextXML` with tags stripped. Check each source's domain (e.g. a bitemporal-graph paper may be about IoT, not biomedicine) and each convention that must match our code (cutoff `<` vs `<=`, event time vs ingestion time).
- Report after each paper: branch, head SHA, CONFIRMED/CORRECTED/UNSUPPORTED/MISSED counts, per-claim table as [Dirk] STATUS comment on the issue; message_agent to graude may be refused when replying to a message from them — put the report in the final reply then.
