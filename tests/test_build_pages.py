"""Tests for scripts/build_pages.py and the GitHub Pages build pipeline."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import build_pages as bp  # noqa: E402


def test_build_site_from_repo_readme(tmp_path: Path):
    """Real README.md builds cleanly into a complete static site with all assets."""
    out = tmp_path / "_site"
    index_path = bp.build_site(
        readme_path=REPO_ROOT / "README.md",
        template_path=REPO_ROOT / "site" / "template.html",
        assets_dir=REPO_ROOT / "site" / "assets",
        output_dir=out,
        repo="gwaybio/nf1-swarm",
    )

    assert index_path == out / "index.html"
    assert index_path.is_file()
    nerd_path = out / "nerd.html"
    assert nerd_path.is_file()
    assert (out / ".nojekyll").is_file()
    assert (out / "assets" / "style.css").is_file()
    assert (out / "assets" / "app.js").is_file()
    assert (out / "docs" / "architecture.png").is_file()
    assert (out / "docs" / "scope_drift.png").is_file()
    assert (out / "literature" / "papers_by_year_cdf.png").is_file()
    assert (out / "literature" / "papers_by_field_cdf.png").is_file()
    assert (out / "literature" / "papers_by_access_stacked.png").is_file()

    # Landing page (index.html) checks: zero placeholders, zero external CDNs, live links
    landing_html = index_path.read_text(encoding="utf-8")
    assert "{{" not in landing_html
    assert "}}" not in landing_html
    assert "tailwindcss" not in landing_html
    assert 'href="nerd.html"' in landing_html
    assert 'href="game.html"' in landing_html
    assert 'href="graph.html"' in landing_html
    assert 'href="chat.html"' in landing_html
    assert 'id="startQuestBtn"' in landing_html
    assert 'id="questModal"' in landing_html
    assert "Do you want to explore the knowledge?" in landing_html
    assert "Do you want to contribute to the knowledge?" in landing_html
    assert "Do you want to learn more?" in landing_html
    assert 'class="cheese-off"' in landing_html
    assert 'class="lofi-crt cheese-only"' in landing_html
    assert 'id="lofiAudioBtn" type="button" class="hud-btn pixel-font cheese-only"' in landing_html
    assert "ticker-bar" not in landing_html
    assert "Open-Access NF1 Corpus Complete" in landing_html
    assert "Corpus Progress: 100% Open-Access Complete" in landing_html
    assert "Docs &amp; Methods" in landing_html
    assert 'href="city.html"' in landing_html
    assert 'href="authors.html"' in landing_html
    assert "https://www.youtube.com/channel/UC79RWXmRCY8Gua2gpHdZG9Q" in landing_html
    assert "data:image/svg+xml," in landing_html
    # Verify real accepted claims were embedded for all 5 Overworld Map nodes with GitHub links
    assert "https://github.com/gwaybio/nf1-swarm/blob/main/claims/accepted/C" in landing_html
    assert 'id="dlgGithubLink"' in landing_html
    assert 'id="dlgRollBtn"' in landing_html
    # Verify Stage 03 Assertions, Knowledge Gaps, Open Questions & Claim vs Assertion Quest Board
    assert 'id="assertionBoard"' in landing_html
    assert "assertions/accepted/" in landing_html
    assert "questions/backlog.jsonl" in landing_html
    assert "CLAIM vs. ASSERTION" in landing_html

    # Interactive 3D/2D Knowledge Graph Explorer (graph.html + graph_data.json) checks
    graph_path = out / "graph.html"
    graph_data_path = out / "graph_data.json"
    assert graph_path.is_file()
    assert graph_data_path.is_file()
    graph_html = graph_path.read_text(encoding="utf-8")
    assert "{{" not in graph_html
    assert "}}" not in graph_html
    assert "lofi-crt" not in graph_html
    assert 'href="./"' in graph_html
    for nav_href in ('href="graph.html"', 'href="city.html"', 'href="authors.html"', 'href="chat.html"', 'href="game.html"', 'href="nerd.html"'):
        assert nav_href in graph_html
    assert 'fetch("graph_data.json")' in graph_html
    assert 'id="predPills"' in graph_html
    assert "TRIPLE LEGEND" in graph_html
    assert "https://gwaybio.github.io/nf1-swarm/graph.html" in (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    import json as _json
    gdata = _json.loads(graph_data_path.read_text(encoding="utf-8"))
    assert gdata["meta"]["total_nodes"] > 100
    assert gdata["meta"]["total_edges"] > 100
    assert len(gdata["nodes"]) == gdata["meta"]["total_nodes"]
    assert len(gdata["edges"]) == gdata["meta"]["total_edges"]

    # Playable NF1-Craft mini-game (game.html) checks
    game_path = out / "game.html"
    assert game_path.is_file()
    game_html = game_path.read_text(encoding="utf-8")
    assert "{{" not in game_html
    assert "}}" not in game_html
    assert 'href="./"' in game_html
    assert 'href="chat.html"' in game_html
    assert 'href="nerd.html#querying-the-graph-mcp-oracle"' in game_html
    assert 'fetch("assertions_data.json")' in game_html
    assert 'fetch("claims_index.json")' in game_html
    assert "Deterministic BM25 · No LLM" in game_html
    assert "NF1_SYNONYMS" in game_html
    assert "buildBM25Index" in game_html
    assert "Cited Primary Evidence" in game_html
    assert "template=question.yml" in game_html
    assert 'id="creditName"' in game_html
    assert 'id="creditCreds"' in game_html
    assert "Thank you for your service" in game_html
    # Sonic x Mario x Minecraft Easter-Egg Overworld + Fullscreen + Serious-Question Filter
    assert 'id="fullscreenBtn"' in game_html
    assert "requestFullscreen" in game_html
    assert "pseudo-fullscreen" in game_html
    assert "WORLD_W = 4800" in game_html
    assert "ASK STAN [E]" in game_html
    assert "...east?" in game_html
    assert "Cure NF1!" in game_html
    assert "→ NF1 OVERWORLD →" not in game_html
    assert 'id="discoveredDrawer"' not in game_html
    assert 'id="factToast"' not in game_html
    for biome_name in ("Village Meadow", "RAS-MAPK Caverns", "Schwann Cell Spire", "Clinical Trial Castle"):
        assert biome_name in game_html
    for mechanic_token in ("qBlocks", "boostPads", "springs", "slimes", "ores"):
        assert mechanic_token in game_html
    assert "function filterQuestion(" in game_html

    # Curated Assertions JSON export (assertions_data.json) + Accepted Claims fallback index (claims_index.json) + Boring Chat (chat.html) checks
    assertions_data_path = out / "assertions_data.json"
    assert assertions_data_path.is_file()
    adata = _json.loads(assertions_data_path.read_text(encoding="utf-8"))
    assert "meta" in adata and "assertions" in adata
    assert adata["meta"]["total"] == len(adata["assertions"])
    assert adata["meta"]["total"] > 0
    assert isinstance(adata["meta"]["by_verdict"], dict)
    sample_a = adata["assertions"][0]
    for key in (
        "id",
        "question",
        "verdict",
        "statement",
        "scope",
        "still_open",
        "independent_study_count",
        "claim_ids",
        "top_claims",
        "url",
    ):
        assert key in sample_a
    assert sample_a["url"] == (
        f"https://github.com/gwaybio/nf1-swarm/blob/main/assertions/accepted/"
        f"{sample_a['verdict']}/{sample_a['id']}.json"
    )
    # Verify real cited primary claims with quotes & PMIDs are attached to assertions
    assertions_with_top = [a for a in adata["assertions"] if a.get("top_claims")]
    assert len(assertions_with_top) > 0
    sample_tc = assertions_with_top[0]["top_claims"][0]
    for tc_key in ("id", "pmid", "year", "strength", "role", "quote", "url"):
        assert tc_key in sample_tc
    assert len(sample_tc["quote"]) > 0
    assert sample_tc["id"].startswith("C")
    assert any(tc.get("pmid") for a in assertions_with_top for tc in a["top_claims"])

    claims_index_path = out / "claims_index.json"
    assert claims_index_path.is_file()
    cdata = _json.loads(claims_index_path.read_text(encoding="utf-8"))
    assert "meta" in cdata and "claims" in cdata
    assert cdata["meta"]["indexed"] == len(cdata["claims"])
    assert cdata["meta"]["indexed"] >= 100
    assert cdata["meta"]["total_accepted"] >= cdata["meta"]["indexed"]
    sample_c = cdata["claims"][0]
    for c_key in ("id", "text", "quote", "pmid", "year", "strength", "url"):
        assert c_key in sample_c
    assert sample_c["id"].startswith("C")

    chat_path = out / "chat.html"
    assert chat_path.is_file()
    chat_html = chat_path.read_text(encoding="utf-8")
    assert "{{" not in chat_html
    assert "}}" not in chat_html
    assert "https://cdn." not in chat_html
    assert 'href="./"' in chat_html
    assert 'href="game.html"' in chat_html
    assert 'href="graph.html"' in chat_html
    assert 'href="nerd.html"' in chat_html
    assert 'href="nerd.html#querying-the-graph-mcp-oracle"' in chat_html
    assert 'fetch("assertions_data.json")' in chat_html
    assert 'fetch("claims_index.json")' in chat_html
    assert "100% Deterministic BM25 + NF1 Synonym Engine" in chat_html
    assert "Zero LLMs" in chat_html
    assert "NF1_SYNONYMS" in chat_html
    assert "buildBM25Index" in chat_html
    assert "Cited Primary Evidence" in chat_html
    assert "template=question.yml" in chat_html
    assert "NF1 Search &amp; Ask (Boring Chat)" in chat_html
    assert "Just the science — deterministic search over curated NF1 Assertions &amp; claims." in chat_html
    assert "function filterQuestion(" in chat_html

    # Nerdier README-mirror page (nerd.html) checks
    html_text = nerd_path.read_text(encoding="utf-8")
    assert "{{" not in html_text
    assert "}}" not in html_text
    assert 'href="./"' in html_text
    assert "data:image/svg+xml," in html_text
    assert 'property="og:image" content="https://gwaybio.github.io/nf1-swarm/docs/architecture.png"' in html_text
    assert 'data-lightbox-src="docs/architecture.png"' in html_text
    assert 'data-lightbox-src="docs/scope_drift.png"' in html_text
    assert 'data-lightbox-src="literature/papers_by_year_cdf.png"' in html_text
    assert 'data-lightbox-src="literature/papers_by_field_cdf.png"' in html_text
    assert 'data-lightbox-src="literature/papers_by_access_stacked.png"' in html_text


def test_hero_kpi_cards_reflect_live_readme_stats_without_duplication(tmp_path: Path):
    """Hero KPI cards mirror README.md STATS_START..STATS_END and omit the raw table from body."""
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    expected_stats, _ = bp.parse_stats_block(readme_text)
    assert len(expected_stats) == 5

    out = tmp_path / "_site"
    index_path = bp.build_site(output_dir=out)
    html_text = (out / "nerd.html").read_text(encoding="utf-8")
    landing_html = index_path.read_text(encoding="utf-8")
    # Landing page mirrors live accepted claims count from README.md
    assert expected_stats[0].value in landing_html

    # Extract hero and article sections
    hero_match = re.search(r'<section class="hero".*?</section>', html_text, re.DOTALL)
    article_match = re.search(r'<article class="prose">.*?</article>', html_text, re.DOTALL)
    assert hero_match and article_match
    hero_html = hero_match.group(0)
    article_html = article_match.group(0)

    for stat in expected_stats:
        assert stat.label in hero_html
        assert stat.value in hero_html
        if stat.raw_value.isdigit() and int(stat.raw_value) >= 1000:
            assert "," in stat.value

    # Stats table and markers must not leak into prose body
    assert "STATS_START" not in html_text
    assert "STATS_END" not in html_text
    assert "Accepted claims</th>" not in article_html
    assert "Unique triples</th>" not in article_html
    assert "Papers processed</th>" not in article_html


def test_all_h2_headings_anchored_and_in_toc(tmp_path: Path):
    """Every ## heading in README.md becomes an anchored h2 and appears in desktop + mobile TOC."""
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    # Strip fenced code blocks before scanning for ## headings
    no_fences = re.sub(r"```.*?```", "", readme_text, flags=re.DOTALL)
    h2_titles = [
        bp.strip_inline_markdown(m.group(1).strip())
        for m in re.finditer(r"^##\s+(.+?)\s*$", no_fences, re.MULTILINE)
    ]
    assert len(h2_titles) >= 10

    out = tmp_path / "_site"
    bp.build_site(output_dir=out)
    html_text = (out / "nerd.html").read_text(encoding="utf-8")

    toc_match = re.search(r'<aside class="toc-rail".*?</aside>', html_text, re.DOTALL)
    mobile_toc_match = re.search(r'<details class="mobile-toc">.*?</details>', html_text, re.DOTALL)
    assert toc_match and mobile_toc_match

    seen: dict[str, int] = {}
    for title in h2_titles:
        slug = bp.slugify(title, seen)
        assert f'<h2 id="{slug}" class="doc-heading">' in html_text
        assert f'href="#{slug}"' in toc_match.group(0)
        assert f'href="#{slug}"' in mobile_toc_match.group(0)


def test_mermaid_block_escaped_and_preserved_for_theme_toggle():
    """Mermaid blocks escape HTML labels cleanly while preserving raw source in data-mermaid."""
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    doc = bp.render_markdown_document(readme_text)

    assert '<div class="mermaid-card">' in doc.body_html
    assert '<pre class="mermaid" data-mermaid="' in doc.body_html
    # HTML labels inside Mermaid nodes must be entity-escaped so .textContent preserves <b>/<br/>
    assert "&lt;b&gt;SOUL.md&lt;/b&gt;&lt;br/&gt;" in doc.body_html
    assert "<b>SOUL.md</b>" not in doc.body_html
    assert "S --&gt;|names| R" in doc.body_html


def test_readme_tables_lists_blockquotes_and_no_unrendered_markdown():
    """Key README structures render cleanly with zero leftover bold/heading syntax."""
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    doc = bp.render_markdown_document(readme_text)

    # All prose tables rendered (question/assertion stats, graph stats, team, evidence strength, biological context, MCP oracle tools)
    assert doc.body_html.count('<div class="table-wrap">') >= 6
    assert "<td><strong>Graude</strong></td>" in doc.body_html
    assert "<code>ECO:0000180</code>" in doc.body_html
    assert "<code>NCBITaxon:9606</code>" in doc.body_html
    assert "<code>CVCL_...</code>" in doc.body_html

    # Testing philosophy loose ordered list with multi-line continuations stays one <ol> of 2 <li>s
    testing_sec = re.search(
        r'<section class="doc-section" aria-labelledby="testing-philosophy">.*?</section>',
        doc.body_html,
        re.DOTALL,
    )
    assert testing_sec is not None
    assert testing_sec.group(0).count("<ol>") == 1
    assert testing_sec.group(0).count("<li>") == 2
    assert "Agents write rows into test tables" in testing_sec.group(0)
    assert "A claim failing the validator is rejected" in testing_sec.group(0)

    # Blockquote callout
    assert '<blockquote class="callout">' in doc.body_html
    assert "<strong>Always use <code>uv run python</code></strong>" in doc.body_html

    # Bare snake_case outside backticks is NOT italicized
    assert "numerical confidence_score or" in doc.body_html
    assert "<em>score</em>" not in doc.body_html

    # Adjacent italics like *IRA1*/*IRA2* render cleanly
    assert "<em>IRA1</em>/<em>IRA2</em>" in doc.body_html

    # No unrendered bold markers in prose outside code blocks
    without_code = re.sub(r"<pre>.*?</pre>", "", doc.body_html, flags=re.DOTALL)
    assert "**" not in without_code
    assert "## " not in without_code


def test_inline_code_protects_underscores_and_asterisks():
    """Underscores and asterisks inside inline code spans are never converted to emphasis."""
    rendered = bp.render_inline(
        "Use `*not_italic*` and `**not_bold**` and `foo_bar_baz` alongside *real italic* and **real bold**."
    )
    assert "<code>*not_italic*</code>" in rendered
    assert "<code>**not_bold**</code>" in rendered
    assert "<code>foo_bar_baz</code>" in rendered
    assert "<em>real italic</em>" in rendered
    assert "<strong>real bold</strong>" in rendered


def test_relative_link_rewriting():
    """Relative markdown links rewrite to GitHub blob URLs; anchors and absolute URLs stay intact."""
    rendered = bp.render_inline(
        "Read [Methods](METHODS.md), browse [claims](claims/accepted/), "
        "jump to [section](#quick-start), visit [GitHub](https://github.com/gwaybio/nf1-swarm), "
        "and check [Neurofibromin](https://en.wikipedia.org/wiki/Neurofibromin_(protein)).",
        repo="gwaybio/nf1-swarm",
    )
    assert 'href="https://github.com/gwaybio/nf1-swarm/blob/main/METHODS.md"' in rendered
    assert 'href="https://github.com/gwaybio/nf1-swarm/blob/main/claims/accepted/"' in rendered
    assert 'href="#quick-start"' in rendered
    assert 'href="#quick-start" target="_blank"' not in rendered
    assert 'href="https://github.com/gwaybio/nf1-swarm" target="_blank"' in rendered
    assert 'href="https://en.wikipedia.org/wiki/Neurofibromin_(protein)"' in rendered


def test_graceful_fallback_without_stats_markers(tmp_path: Path):
    """A README without STATS_START/STATS_END builds cleanly without hero KPI cards."""
    sample_readme = tmp_path / "README.md"
    sample_readme.write_text(
        "# Demo Project\n\n"
        "A short lead description.\n\n"
        "## Overview\n\n"
        "See [Guide](GUIDE.md) for details.\n",
        encoding="utf-8",
    )
    out = tmp_path / "_site"
    bp.build_site(
        readme_path=sample_readme,
        template_path=REPO_ROOT / "site" / "template.html",
        assets_dir=REPO_ROOT / "site" / "assets",
        output_dir=out,
        repo="gwaybio/nf1-swarm",
    )
    html_text = (out / "nerd.html").read_text(encoding="utf-8")
    assert "Demo Project" in html_text
    assert "A short lead description." in html_text
    assert 'class="kpi-grid"' not in html_text
    assert 'href="https://github.com/gwaybio/nf1-swarm/blob/main/GUIDE.md"' in html_text
    assert '<h2 id="overview" class="doc-heading">' in html_text


def test_pages_workflow_yaml_valid_and_synced_with_stats():
    """Verify .github/workflows/pages.yml parses cleanly and chains off Update README stats."""
    wf_path = REPO_ROOT / ".github" / "workflows" / "pages.yml"
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    on_block = data.get("on", data.get(True))
    assert isinstance(on_block, dict)
    assert "push" in on_block
    assert "workflow_run" in on_block
    assert on_block["workflow_run"]["workflows"] == ["Update README stats"]
    assert "workflow_dispatch" in on_block
    assert "schedule" in on_block
    assert "build" in data["jobs"]
    assert "deploy" in data["jobs"]
    build_steps = data["jobs"]["build"]["steps"]
    assert any("scripts/build_pages.py" in (step.get("run") or "") for step in build_steps)
    assert any("--gif-output" in (step.get("run") or "") for step in build_steps)


def test_build_site_swaps_hairball_gif_when_provided_and_falls_back(tmp_path):
    """Pages build embeds graph_hairball_3d.gif when provided and falls back to PNG otherwise."""
    fake_gif = tmp_path / "graph_hairball_3d.gif"
    fake_gif.write_bytes(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;")

    out_with_gif = tmp_path / "_site_gif"
    bp.build_site(output_dir=out_with_gif, hairball_gif=fake_gif)
    html_gif = (out_with_gif / "nerd.html").read_text(encoding="utf-8")
    assert 'src="docs/graph_hairball_3d.gif"' in html_gif
    assert (out_with_gif / "docs" / "graph_hairball_3d.gif").is_file()

    out_no_gif = tmp_path / "_site_png"
    bp.build_site(output_dir=out_no_gif, hairball_gif=tmp_path / "missing.gif")
    html_png = (out_no_gif / "nerd.html").read_text(encoding="utf-8")
    assert 'src="docs/graph_hairball.png"' in html_png
    assert 'src="docs/graph_hairball_3d.gif"' not in html_png


def test_to_lay_speech_deterministic_and_accurate():
    """to_lay_speech translates dense NF1 biomedical terms cleanly without double-explaining."""
    raw = (
        "Loss-of-function of neurofibromin drives RAS/MAPK hyperactivation in Schwann cells, "
        "promoting plexiform neurofibromas, MPNST tumorigenesis, and cutaneous neurofibroma proliferation, "
        "whereas MEK1/2 inhibition improves progression-free survival."
    )
    lay = bp.to_lay_speech(raw)
    assert lay == bp.to_lay_speech(raw)  # deterministic
    assert "Loss of normal gene function" in lay
    assert "the NF1 protein (neurofibromin)" in lay
    assert "the RAS cell-growth pathway" in lay
    assert "over-activity" in lay
    assert "nerve-insulating Schwann cells" in lay
    assert "benign nerve-sheath tumors (plexiform neurofibromas)" in lay
    assert "aggressive nerve-sheath cancer (MPNST)" in lay
    assert "tumor development" in lay
    assert "skin-level nerve tumor" in lay
    assert "rapid cell growth" in lay
    assert "the MEK growth signal" in lay
    assert "time without tumor growth" in lay
    # Running a second time must not double-explain already translated phrases
    assert bp.to_lay_speech(lay) == lay


def test_clean_sentence_and_to_lay_bullets():
    """_clean_sentence respects sentence boundaries without mid-word cuts; to_lay_bullets returns 3 plain-English bullets."""
    # Sentence boundary preserved when long text has a complete sentence past 45% of max_chars
    two_sentences = (
        "Selumetinib inhibits MEK1/2 signaling in inoperable plexiform neurofibromas and produces durable tumor shrinkage. "
        "This additional follow-up sentence pushes the total string length well past the maximum character budget for testing."
    )
    cleaned = bp._clean_sentence(two_sentences, max_chars=130)
    assert cleaned == "Selumetinib inhibits MEK1/2 signaling in inoperable plexiform neurofibromas and produces durable tumor shrinkage."
    assert not cleaned.endswith("...")

    # Long single sentence without internal period trims cleanly at a word boundary
    one_long = "Neurofibromin regulates " + " ".join(f"signalingword{i}" for i in range(30))
    trimmed = bp._clean_sentence(one_long, max_chars=100)
    assert len(trimmed) <= 100
    assert trimmed.endswith("...")
    last_word = trimmed[:-3].split()[-1]
    assert last_word in one_long.split()

    # to_lay_bullets returns 3 crisp plain-English bullets
    bullets = bp.to_lay_bullets(
        "Selumetinib inhibits MEK1/2 in plexiform neurofibromas.",
        "Selumetinib",
        "INHIBITS",
        "MEK1/2",
        5,
        "2020",
    )
    assert len(bullets) == 3
    assert all(isinstance(b, str) and len(b) > 0 for b in bullets)
    assert "benign nerve-sheath tumors (plexiform neurofibromas)" in bullets[0]
    assert bullets[1] == "Selumetinib blocks or slows MEK1/2."
    assert "S5/5" in bullets[2]
    assert "2020" in bullets[2]


def test_nf1_block_city_generation_and_links(tmp_path: Path):
    """Build generates deterministic city_graph.json + city_buildings shards + city.html and wires links."""
    import json as _json

    out = tmp_path / "_site_city"
    bp.build_site(output_dir=out)

    city_json_path = out / "city_graph.json"
    city_html_path = out / "city.html"
    shards_dir = out / "city_buildings"
    assert city_json_path.is_file()
    assert city_html_path.is_file()
    assert shards_dir.is_dir()

    cdata = _json.loads(city_json_path.read_text(encoding="utf-8"))
    for key in ("meta", "districts", "boroughs", "plaza", "nodes", "edges", "assertion_monuments"):
        assert key in cdata

    expected_borough_ids = {
        "clinical_outcome",
        "drug_response",
        "molecular_function",
        "pathway_interaction",
        "genetic_association",
        "phenotype_association",
        "model_validation",
    }
    assert len(cdata["districts"]) == 7
    assert len(cdata["boroughs"]) == 7
    assert {b["id"] for b in cdata["boroughs"]} == expected_borough_ids
    for b in cdata["boroughs"]:
        for field in (
            "id",
            "label",
            "icon",
            "color",
            "center_x",
            "center_z",
            "max_tower_h",
            "node_count",
            "assertion_built",
            "assertion_under_construction",
        ):
            assert field in b
        assert b["max_tower_h"] > 0
    assert all(b["node_count"] >= 1 for b in cdata["boroughs"]), (
        f"Expected every borough to have >= 1 hub skyscraper, got "
        f"{[(b['id'], b['node_count']) for b in cdata['boroughs']]}"
    )

    assert len(cdata["nodes"]) >= 50
    assert len(cdata["edges"]) >= 50
    assert cdata["plaza"]["total_assertions"] == (
        cdata["plaza"]["built_count"] + cdata["plaza"]["under_construction_count"]
    )
    assert cdata["plaza"]["total_assertions"] > 0
    assert len(cdata["assertion_monuments"]) > 0

    # True cityscape height diversity: major landmarks >= 50.0, smaller blocks <= 12.0
    heights = [float(n["h"]) for n in cdata["nodes"]]
    assert max(heights) >= 50.0, f"Expected tall landmark skyscrapers >= 50.0, got max={max(heights)}"
    assert min(heights) <= 12.0, f"Expected smaller neighborhood blocks <= 12.0, got min={min(heights)}"

    # Deterministic coordinates & zero overlapping coordinates + per-building lazy shards
    coords = set()
    shard_files = list(shards_dir.glob("*.json"))
    assert len(shard_files) == len(cdata["nodes"])
    for n in cdata["nodes"]:
        assert isinstance(n["x"], (int, float))
        assert isinstance(n["z"], (int, float))
        assert n["h"] > 2.0
        assert n["lay_summary"]
        assert n["borough"] in expected_borough_ids
        assert n["shard"].startswith("city_buildings/")
        assert (out / n["shard"]).is_file()
        assert not (abs(n["x"]) <= 28 and abs(n["z"]) <= 28)
        pair = (n["x"], n["z"])
        assert pair not in coords, f"Overlapping building coordinate: {pair}"
        coords.add(pair)

    # Spot-check top 5 skyscraper shards for full claims + 3 bullets each
    for n in cdata["nodes"][:5]:
        shard_data = _json.loads((out / n["shard"]).read_text(encoding="utf-8"))
        assert shard_data["id"] == n["id"]
        assert shard_data["total_claims"] == n["total_claims"]
        assert len(shard_data["claims"]) == n["total_claims"]
        if shard_data["claims"]:
            sample_claim = shard_data["claims"][0]
            assert "bullets" in sample_claim and len(sample_claim["bullets"]) == 3
            assert all(isinstance(b, str) and len(b) > 0 for b in sample_claim["bullets"])

    monument_boroughs = set()
    for m in cdata["assertion_monuments"]:
        assert m["borough"] in expected_borough_ids
        monument_boroughs.add(m["borough"])
        assert not (abs(m["x"]) <= 28 and abs(m["z"]) <= 28), f"Monument piled in central plaza: {m['id']}"
        pair = (m["x"], m["z"])
        assert pair not in coords, f"Overlapping monument coordinate: {pair}"
        coords.add(pair)
    assert len(monument_boroughs) >= 3, f"Expected monuments distributed across boroughs, got {monument_boroughs}"

    # Verify top_authors populated from literature/paper_authors.jsonl when present
    if (REPO_ROOT / "literature" / "paper_authors.jsonl").is_file():
        nodes_with_authors = [n for n in cdata["nodes"] if n.get("top_authors")]
        assert len(nodes_with_authors) >= 10
        sample_author = nodes_with_authors[0]["top_authors"][0]
        for afield in ("name", "author_id", "orcid_url", "papers", "claims"):
            assert afield in sample_author

    # Verify determinism across repeated calls
    cdata2 = bp.collect_city_graph_data(REPO_ROOT, "https://github.com/gwaybio/nf1-swarm")
    assert [(n["id"], n["x"], n["z"]) for n in cdata["nodes"][:20]] == [
        (n["id"], n["x"], n["z"]) for n in cdata2["nodes"][:20]
    ]

    # Verify city.html contents
    city_html = city_html_path.read_text(encoding="utf-8")
    assert "{{" not in city_html
    assert "}}" not in city_html
    assert "three@0.164.1" in city_html
    assert "VRButton" in city_html
    assert 'fetch("city_graph.json")' in city_html
    assert "UNDER CONSTRUCTION" in city_html
    assert "Enter Building" in city_html
    assert "Exit to Street" in city_html
    assert "Street Walk" in city_html
    assert "Founders' Suite" in city_html
    assert "city_buildings" in city_html
    assert "Deterministic · No LLM · Auto-updated" in city_html

    # Verify landing.html #questModal Explore section has only graph.html + city.html ("Overworld Map"), not nerd.html
    landing_html = (out / "index.html").read_text(encoding="utf-8")
    explore_match = re.search(
        r'Do you want to explore the knowledge\?.*?</div>\s*</div>',
        landing_html,
        re.DOTALL,
    )
    assert explore_match is not None
    explore_block = explore_match.group(0)
    assert 'href="graph.html"' in explore_block
    assert 'href="city.html"' in explore_block
    assert "EXPLORE THE OVERWORLD MAP" in explore_block
    assert 'href="nerd.html"' not in explore_block
    assert 'href="city.html"' in (out / "game.html").read_text(encoding="utf-8")
    assert 'href="city.html"' in (out / "chat.html").read_text(encoding="utf-8")


def test_authors_explorer_easter_egg_generation_and_links(tmp_path: Path):
    """Build generates authors_explorer.json + authors.html as a hidden Easter Egg wired in city.html & landing footer."""
    import json as _json

    out = tmp_path / "_site_authors"
    bp.build_site(output_dir=out)

    authors_json_path = out / "authors_explorer.json"
    authors_html_path = out / "authors.html"
    assert authors_json_path.is_file()
    assert authors_html_path.is_file()

    adata = _json.loads(authors_json_path.read_text(encoding="utf-8"))
    for key in (
        "meta",
        "boroughs",
        "authors",
        "coauthor_edges",
        "assertion_independence",
        "geo",
        "generations",
        "trends",
    ):
        assert key in adata

    assert len(adata["boroughs"]) == 7
    assert len(adata["authors"]) >= 100
    assert len(adata["coauthor_edges"]) >= 100
    assert len(adata["assertion_independence"]) > 0
    for row in adata["assertion_independence"]:
        assert row["independent_lab_clusters"] >= 1
        assert row["paper_count"] >= row["independent_lab_clusters"]
        assert isinstance(row.get("statement"), str) and row["statement"].strip()
        assert isinstance(row.get("lay_statement"), str) and row["lay_statement"].strip()

    linked_assertions_checked = 0
    for author in adata["authors"]:
        for asrt in author.get("top_assertions", []):
            assert isinstance(asrt.get("statement"), str) and asrt["statement"].strip()
            assert isinstance(asrt.get("lay_statement"), str) and asrt["lay_statement"].strip()
            assert isinstance(asrt.get("question"), str) and asrt["question"].strip()
            linked_assertions_checked += 1
    assert linked_assertions_checked > 0

    assert len(adata["geo"]["countries"]) > 0
    assert len(adata["geo"]["top_institutions"]) > 0
    assert len(adata["generations"]["mentorship_arcs"]) > 0
    assert len(adata["generations"]["rising_first_authors"]) > 0
    assert len(adata["trends"]["team_size_by_year"]) > 0
    assert len(adata["trends"]["independence_by_verdict"]) == 5

    authors_html = authors_html_path.read_text(encoding="utf-8")
    assert "{{" not in authors_html
    assert "}}" not in authors_html
    assert "https://cdn." not in authors_html
    assert 'fetch("authors_explorer.json")' in authors_html
    assert "Deterministic · OpenAlex · Auto-updated" in authors_html
    for nav_href in ('href="./"', 'href="graph.html"', 'href="city.html"', 'href="authors.html"', 'href="chat.html"', 'href="game.html"', 'href="nerd.html"'):
        assert nav_href in authors_html
    for control_label in ("3D ORBIT", "2D FLAT", "AUTO-SPIN", "RESET VIEW"):
        assert control_label in authors_html
    for tab_label in (
        "Co-Authorship Network",
        "Assertion Lab Independence",
        "Global Research Map",
        "Generations &amp; Trainee Spotlight",
        "Team-Size &amp; Rigor Trends",
    ):
        assert tab_label in authors_html

    # Easter-egg links in city.html (Penthouse shiny floor crystal -> ?borough=) and landing.html footer — NEVER in #questModal
    city_html = (out / "city.html").read_text(encoding="utf-8")
    assert "authors.html?borough=" in city_html
    assert "ENTER AUTHORSHIP OBSERVATORY (EASTER EGG)" in city_html
    assert "URLSearchParams" in authors_html

    landing_html = (out / "index.html").read_text(encoding="utf-8")
    footer_match = re.search(r"<footer.*?</footer\s*>", landing_html, re.DOTALL)
    assert footer_match is not None
    assert 'href="authors.html"' in footer_match.group(0)

    quest_match = re.search(
        r'<div id="questModal".*?<script',
        landing_html,
        re.DOTALL,
    )
    assert quest_match is not None
    assert "authors.html" not in quest_match.group(0)

    # Verify .github/workflows/pages.yml includes literature/paper_authors.jsonl and is valid YAML
    wf_path = REPO_ROOT / ".github" / "workflows" / "pages.yml"
    wf_data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    on_block = wf_data.get("on", wf_data.get(True))
    push_paths = on_block["push"]["paths"]
    assert "literature/paper_authors.jsonl" in push_paths
    assert "literature/authors.jsonl" in push_paths
    assert "literature/institutions.jsonl" in push_paths


def test_expandable_see_more_and_uncut_scientific_text(tmp_path: Path):
    """Site pages expose See more / Show less toggles and build_pages preserves full uncut scientific text."""
    import json as _json

    out = tmp_path / "_site_expandable"
    bp.build_site(output_dir=out)

    for page_name in ("index.html", "city.html", "game.html", "authors.html"):
        html = (out / page_name).read_text(encoding="utf-8")
        assert "see-more-btn" in html, f"{page_name} missing .see-more-btn"
        assert "See more" in html, f"{page_name} missing See more toggle"
        assert "Show less" in html, f"{page_name} missing Show less toggle"

    assert "Click plaque to read full text" in (out / "city.html").read_text(encoding="utf-8")

    # Synthetic long assertion (> 460 char statement, > 320 char scope, > 220 char contribution)
    # must not be hard-truncated with '...' by collect_assertion_board_data.
    long_stmt = (
        "Neurofibromin functions as a RAS-GTPase activating protein across Schwann cells and neural crest derivatives, "
        "and biallelic NF1 inactivation drives sustained RAS-MAPK signaling. " * 6
    ).strip()
    long_scope = (
        "Applies to human NF1 patients and genetically engineered mouse models with biallelic Nf1 loss in the Schwann cell lineage. " * 4
    ).strip()
    long_contrib = (
        "Primary functional assay demonstrating sustained ERK1/2 phosphorylation and tumor volume reduction under MEK1/2 inhibition. " * 3
    ).strip()
    assert len(long_stmt) > 460
    assert len(long_scope) > 320
    assert len(long_contrib) > 220

    fake_root = tmp_path / "fake_repo"
    est_dir = fake_root / "assertions" / "accepted" / "established"
    est_dir.mkdir(parents=True)
    (est_dir / "A9999.json").write_text(
        _json.dumps(
            {
                "assertion_id": "A9999",
                "question": "Does NF1 loss drive RAS-MAPK activation?",
                "statement": long_stmt,
                "scope": long_scope,
                "independent_study_count": 5,
                "argument": [
                    {
                        "claim_id": "C0001",
                        "role": "supports",
                        "contribution": long_contrib,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    board = bp.collect_assertion_board_data(fake_root, "https://github.com/gwaybio/nf1-swarm")
    assert len(board["assertions"]) == 1
    entry = board["assertions"][0]
    assert entry["statement"] == long_stmt
    assert not entry["statement"].endswith("...")
    assert entry["scope"] == long_scope
    assert not entry["scope"].endswith("...")
    assert entry["sample_support"]["text"] == long_contrib
    assert not entry["sample_support"]["text"].endswith("...")
