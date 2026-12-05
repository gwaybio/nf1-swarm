# Orchestration lessons (2026-11 sessions)

- Verify agent reports against GitHub/git (diff the branch, check main) before relaying; reports have been right on content but wrong on process (direct pushes to main, mislabelled scientific-governance status).
- Messaging: message_agent hits a 4-message loop guard on turns started by an agent notification. Draft the message, say it is unsent, send it on the next user-started turn. Do not retry in a loop.
- Retract or cancel a dispatch with message_agent cancel=<delivery_id>; then check the branch for stray commits and send a retraction to anyone already notified.
- Spec PRs (scientific-governance) are spec-only; the validator side is a separate Emily PR. Rey owns spec wording; route ambiguities to her, not into Emily's branch.
- Version bumps in claim_contract.yaml collide when two spec PRs are open: the second to merge merges main and bumps.
- Accepted-claim edits (text, predicate, objects) need Rey review and Gregory review via PR; wording-only quote fixes on accepted claims were pre-approved by Gregory for the Legius reprocessing.
- Paywalled papers are still filed as issues (Gregory: do not skip them); PDFs go in literature/paywalled_pdfs/ (gitignored, shared checkout, absolute path for Dirk). Image-only scans need OCR, so quotes are only as good as the OCR: have Archie check gene names against page images.
- Secondary-source claims restating a cited study: queue the primary paper as an issue, keep accepted claims in place until replaced (Gregory decision 2026-11-30).
- Consensus-process statistics (Delphi participation, agreement %) are not claims; rejected structural, rule in the Dirk role skill.
