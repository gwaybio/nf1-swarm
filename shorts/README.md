# NF1 Shorts (`shorts/` / `nf1-short`)

Evidence-first YouTube Shorts studio built directly on `nf1-swarm`'s accepted Claims (`claims/accepted/`) and curated Assertions (`assertions/accepted/`).

## Quick start (`nf1-short`)

Runtime media, caches, drafts, playlists, and private `.env` secrets stay outside git in `$NF1_SHORTS_HOME` (default: gitignored `shorts/workspace/`, with automatic read fallback to `~/NF1-Oracle` for `.env`, `music/`, `structures/`, and cached speech clips).

```sh
# Install optional media/narration dependencies (requires FFmpeg/ffprobe on PATH)
uv sync --extra shorts

# Preview a five-scene storyboard (no speech or upload)
./shorts/nf1-short 'What is NF1 haploinsufficiency?' --preview

# Draft from a live accepted Assertion by ID or exact question (reads assertions/accepted/ directly)
./shorts/nf1-short A0001 --draft --preview

# Run offline Layer 1 & Layer 2 validation unit tests
uv run python -B -m unittest discover -s shorts/validation -p 'test_*.py' -v

# Sync & inspect the Assertion-to-Short ledger (shorts/manifest.csv)
uv run python shorts/manifest.py sync --write
uv run python shorts/manifest.py next --limit 5

# Request an on-demand custom icon/diagram from GPT-6.3 Astra (diagrams only)
uv run python shorts/graphic_agent.py --brief "two bars comparing selumetinib vs placebo pain drop" --theme iris --out-png /tmp/icon.png

# One-shot production pipeline: pre-flight guards -> Editorial Agent -> ElevenLabs -> video -> MP3 music -> Layer 1 validate.py
uv run python shorts/produce.py path/to/spec.json --dest shorts/workspace/Playlists/E01/v4 --editorial
```

## Agent Pipeline (`shorts/produce.py`)

1. **Graude (scripting):** Reads accepted Assertions/Claims and drafts a 5-scene `spec.json` against `shorts/EDITORIAL_BRIEF.md`.
2. **Editorial Agent (`shorts/editorial_review.py`):** Independent cross-model pre-render gate checking four viewer criteria — directly answers the question, delivers a real "so what" takeaway, warm/accessible lay tone with restrained numbers, and evidence faithfulness — before spending narration or render time.
3. **Astra Graphics (`shorts/graphic_agent.py`, on demand):** Generates custom declarative vector figures on the NF1 Shorts dark palette when needed (diagrams only).
4. **Deterministic build & Layer 1 (`shorts/produce.py`):** Pre-flight language/spoken/quote-number guards → voice-first ElevenLabs narration + timed captions → 1080×1920 30 fps video render → ducked local MP3 music mix → Layer 1 `shorts/validation/validate.py`.
5. **PI review & private upload:** Watch/listen in gitignored `shorts/workspace/`, then upload privately via `shorts/private_upload.py`.

## Evidence-first drafts

Run `shorts/nf1-short 'How can NF1 affect learning?' --examples` or `shorts/nf1-short 'How common is NF1?' --examples` for a provisional local storyboard.
Use `shorts/nf1-short 'What did the Cuban study of reading and math in children with NF1 find?' --draft` to search for direct findings.
Add `--silent` to render a silent video; both draft modes bypass stored stories and prohibit upload and speech spending.
Read `drafts/<question-id>/draft-*/packet.json`, `draft.json`, `review.json`, `episode.json` and `out/short/preview.png`.
Newly generated stories save the first script in `original.json` and run one independent editorial pass before fact-checking, narration or rendering.
Inspect `editor-input.json`, `editor-feedback.json` and, when a rewrite is requested, `writer-input.json` alongside the resulting `draft.json`.
For direct findings the editor can request a second bounded search (`editor-search.json`); scoped Assertions retain their original evidence.
An editor can keep the draft, request a rewrite or stop for missing evidence.
New scripts use five to twelve six-second scenes, keeping the explanation and consequence intact.
For generated stories, `editor-feedback.json` and `review.json` record `explains_why` and `takeaway_quote`; approval requires a supported consequence in the final two spoken scenes.
Track versioned playlist decisions and follow-ups in [Editorial queue](Playlists/Editorial.md).
The separate factual review can return the script for one correction.
Prepared scripts and versioned playlist renders do not automatically rewrite approved copy.
An evidence gap stops rendering and leaves `request.json` for manual handoff, not an issue or a dispatched message.
Search is bounded; a gap does not imply no relevant publication exists.

`EDITORIAL_BRIEF.md` is the standalone editorial brief, loaded explicitly on every generation and review call.
By default, `shorts/evidence.py` reads accepted, non-insufficient Assertions directly from `assertions/accepted/{established,supported,conflicting,refuted}/A####.json` (matched by normalized question or Assertion ID); `ORACLE_ASSERTIONS` may still override this with a local JSON file shaped like `examples/assertions.json`.
Match normalized questions against explicit aliases, then resolve all contributing Claims and optional context at the pinned revision and check for changes against the current checkout.
Only the local examples flag permits provisional records.
For new production episodes, a matching accepted export takes precedence over prepared stories; otherwise prepared stories and then direct findings are used.
Existing cached episodes stay frozen, so use `--draft` to check new evidence.
No agent role, named synthesis skill, or draft research branch is required.

## Performance and evidence review

Discovery uses a claim index; the editor sees full records for draft citations and the revising writer also sees records named in feedback.
`packet.json` and `editor-evidence.json` retain retrieved evidence locally, including quotes and notes when available.
`review-input.json` records the independent factual check, including diagram citations, scoped Assertion dependencies and explicit conflicts.
The graph projection in `cache/projections-v1/` is reused only for the same research commit and retains at most three revisions.
`performance.jsonl` groups timings by run ID; the enclosing `run` includes nested stages, so do not add them together.
Model rows record provider-reported input and output tokens when available, otherwise null; payload characters are not tokens or billing data.
From `~/repos/nf1-swarm`, run `uv run --frozen python ~/NF1-Oracle/benchmark.py` for a quota-consuming, script-only G01–G05 comparison in a new `benchmarks/` directory.
Both arms share one projection and identical initial search results, alternate order and independently choose editorial searches, revisions and factual verdicts.
`summary.json` excludes the shared projection and initial term generation from both arms and includes stopped drafts; compare outcomes as well as time and tokens.
No benchmark generates speech or uploads anything.

## Single-question workflow (sun logo, ElevenLabs and local music)

Run `~/NF1-Oracle/oracle 'What is NF1 haploinsufficiency?' --preview` for the five-scene storyboard or `--silent` for a local silent video.
Omit the flag to request paid ElevenLabs narration and local timed captions, or use `--upload` to request narration and a private, unscheduled YouTube upload.
By default, `oracle` picks one MP3 from `~/NF1-Oracle/music/` by question, lowers it during speech and writes `short.mp4` for playback and private upload.
Add only tracks cleared for your use without attribution; new MP3s are discovered automatically and short tracks loop.
The same question and library yield the same track; `mix.json` records the selection and start offset.
Use `--track 'Patrick Patrikios - The Awakening.mp3'` to choose a file or `--no-music` to use only `voice.mp4`.
The voice-only and silent masters remain available; changing music does not replace an existing YouTube upload.
Results live under `queue/<question-id>/out/short/`; the first graph snapshot and storyboard are reused for a repeated question, and `--redraw` refreshes only the pictures.
Review the dated sources, script and narration before release.
Write for advanced high-school or early college biology students: assume intelligence, not specialist vocabulary.
Define unfamiliar terms at first use in speech and on screen, and close with a specific evidence-backed implication rather than advice or a recap.
Generated stories receive model review for those requirements; prepared and cached stories use local checks for common missing definitions and weak endings, not a full semantic review.
If the upload status is uncertain, inspect Studio before removing any pending receipt; the same question will not be uploaded twice while its receipt exists.

The shared uv environment also needs `elevenlabs==2.86.0`, `google-auth-oauthlib==1.6.0`, `python-dotenv` and `openai`.
Store `ELEVENLABS_API_KEY` in the private studio `.env`; optional `ELEVENLABS_VOICE_ID` and `ELEVENLABS_MODEL_ID` override George and `eleven_v4`.
Prepared questions: What is NF1? / What are some signs of NF1? / What does neurofibromin do? / What is NF1 haploinsufficiency?
Additional prepared questions are discovered in `stories/*.json` by matching the question without case or trailing punctuation.
Use `stories/cutaneous-neurofibroma.json` as a five-scene example with existing `episode.json` link keys and accepted supporting claim IDs; test with `oracle "What is a cutaneous neurofibroma?" --preview`.
New questions use isolated Hermes calls for search as needed, scripting and independent review, even for previews.
`ORACLE_PROFILE` selects an authenticated CLI profile (default `graude`); safe mode excludes its persona and tools.
This uses Codex plan limits; no `OPENAI_API_KEY` is needed and no fallback to paid API calls is attempted.
Check login with `hermes -p graude auth status openai-codex` and sign in if needed with `hermes -p graude auth add openai-codex`.
Only send nonpersonal questions: selected accepted evidence, the question and draft are processed remotely.
Use `ORACLE_CODEX_MODEL` for a model override or opt into separately billed API mode with `ORACLE_SCRIPT_PROVIDER=openai` and `OPENAI_API_KEY`.
YouTube requires `YOUTUBE_CHANNEL_ID` (UC… ID, not handle) and the desktop OAuth client in `~/.config/nf1-oracle/client_secret.json` as described in YouTube-setup.md.
Keep `.env`, tokens and local caches out of archives.

## Legacy studio (separate music and voice workflow)
It creates 1080×1920, 30 fps MP4s from reviewed graph relationships and family-facing explanations.
A, B and C explain NF1 through the gene, signs and signaling; D explains NF1 haploinsufficiency.
Each episode uses five six-second scenes and returns to the first frame.

## Quick start

Use the existing NF1 project environment on Linux, with FFmpeg, ffprobe, Lato fonts in `/usr/share/fonts/truetype/lato/`, NumPy, OpenCV, SciPy and Pillow.
The renderer uses multiprocessing with fork.
The included graph export and cached voice clips work offline.
From `~/repos/nf1-swarm`:

```sh
STUDIO="$HOME/NF1-Oracle"
uv run python "$STUDIO/render.py" D --preview
uv run python "$STUDIO/render.py" D --clean
uv run python "$STUDIO/check.py" D
```

Omit the D to build all four stories, or list several IDs separated by spaces.
The studio archive contains source code, editable data, logo assets and voice clips, but not the large videos.
Extract the finished videos archive into the same parent directory to use immediate audio replacement without regenerating frames.

## Change the soundtrack without animating again

`--remix` uses `out/<ID>/<ID>-music.mp4` as the video master and copies the compressed picture stream unchanged.
It writes `-music-remix.mp4` and `-narrated-remix.mp4` alongside the originals.
The examples below are alternatives; a later remix overwrites the previous remix, not the original.

```sh
uv run python "$STUDIO/render.py" B --remix --preset D
uv run python "$STUDIO/render.py" B --remix --track "$HOME/Music/my-licensed-track.wav" --offset 12.5
```

`--track` accepts an authorized local MP3, WAV, FLAC, OGG, AAC, AIFF or M4A file; offset is in seconds.
It never fetches tracks from a URL.
Choose a passage that loops musically; the local-file mixer blends the boundary but cannot guarantee harmonic or beat alignment on arbitrary tracks.
The four original 128 BPM scores in `beats.py` wrap their tails into a 16-bar loop.
The music-only file includes all educational text; the narrated file mixes the same score underneath speech.
`--clean` also exports a silent video and a narration-only video for platform-native music selection, subject to each platform's permissions.
If needed, select the track separately on each platform rather than assuming rights transfer between services.

## New question or narrator

Edit the cut’s `question`, `name`, `theme`, `score`, and `scenes` in `episode.json`.
A new cut uses a unique single-letter ID and a score preset A–D.
Each scene has a short `title`, `copy` with manual line breaks, an `icon`, an evidence `link`, and a `voice` script.
Use `spoken` only for pronunciation overrides, never to change the meaning of captions.
Existing icons include `pair`, `single`, `half`, `dna`, `pulse`, `brain`, `person`, `nerve`, `orbit`, `binary`, `family`, `spots`, `eye`, `spine`, `cell`, and `brake`.
`sky.py` contains the palette and drawing presets, `universe.py` positions graph nodes, and `brand.py` exports the eye-and-node N logo.

```sh
uv run python "$STUDIO/render.py" D --speak --clean
uv run python "$STUDIO/render.py" D --voice en-GB-RyanNeural --rate=-4% --remix
```

Changing the script or narrator requires the optional `edge-tts` CLI on PATH and sends spoken lines to its online speech service.
`--speak` regenerates only changed clips; the current speaker and rate are stored in `episode.json`.
`--voice` and `--rate` override those defaults for one generation and update the cached recordings.
`--remix` is audio-only: after changing text or graph content use a full render.
Captions are saved as SRT files; source notes include PubMed URLs.
Review pronunciation and the final mix on a phone before publishing.

## Evidence and editorial policy

This edition uses gwaybio/nf1-swarm snapshot f8a0ba4320f1ce668addebf4191a6822cf8f69a2.
The export includes 524 local positive-result relationships, eight selected triples and 13 accepted claims.
The lab example in D is one study of human cells, not a general prediction about protein levels in a person.
The background uses graph edges; the illustrative shapes, nebulae, locations and star dust are artistic.
A positive-result edge is a reported finding, not proof of causation.

For new evidence, edit `nodes` and `links` and run `uv run python "$STUDIO/project.py" "$HOME/repos/nf1-swarm"` from the NF1-swarm project.
A link contains subject alias, object alias, predicate, plain-language verb and an accepted claim ID.
A scene may also cite `extra` claims that are not graph triples.
The exporter validates directed edges against the accepted claims; it does not fact-check the script or make scientific decisions.
Review the evidence, scope and source of every scene, especially statements based on a single study.

For people living with NF1, families and friends, use descriptive, nonjudgmental language that allows for individual differences.
Educational content only: no instructions, advice, appeals or calls to action in the narration, titles, visuals or captions.
The renderer flags some common directive openings as an editorial reminder, not a substitute for human review.
Public-facing notes cite years and PubMed links without repeating outdated terminology from historical titles.
`check.py` verifies timing, format, sound presence and exact equality of the decoded first and last frames of the main cuts.
