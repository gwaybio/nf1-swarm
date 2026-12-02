#!/usr/bin/env python3
"""Claim validator — PROTECTED (human-owned, do not modify via agent PR).

Validates claims in claims/pending/ against:
  - claims/schema.json (JSON Schema)
  - scientific-governance/scientific-claim-rules/claim_contract.yaml (claim type rules)
  - scientific-governance/scientific-claim-rules/evidence_rubric.yaml (strength/type consistency)
  - scientific-governance/scientific-claim-rules/edge_constraints.yaml (predicate + CURIE checks, post-grounding)

Agents write claims; this validator checks them. The validator is not modifiable
by agents without a PR reviewed and approved by @gwaybio.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

try:
    import jsonschema
    import yaml
except ImportError:
    print("ERROR: Run: pip install jsonschema pyyaml")
    sys.exit(1)

REPO_ROOT = Path(__file__).parent.parent.parent
SCHEMA_PATH = REPO_ROOT / "claims" / "schema.json"
CONTRACT_PATH = REPO_ROOT / "scientific-governance" / "scientific-claim-rules" / "claim_contract.yaml"
RUBRIC_PATH = REPO_ROOT / "scientific-governance" / "scientific-claim-rules" / "evidence_rubric.yaml"
EDGE_CONSTRAINTS_PATH = REPO_ROOT / "scientific-governance" / "scientific-claim-rules" / "edge_constraints.yaml"
PENDING_DIR  = REPO_ROOT / "claims" / "pending"
ACCEPTED_DIR = REPO_ROOT / "claims" / "accepted"
REJECTED_DIR = REPO_ROOT / "claims" / "rejected"

# CURIE format: PREFIX:identifier — no pipes, no whitespace.
# Valid:   NCBIGene:4763  UniProtKB:P21359  MONDO:0009981  HP:0000957
# Invalid: NCBIGene:4974|NCBIGene:5921   (pipe-delimited multi-CURIE)
#          HGNC:7765 (space in identifier)
CURIE_RE = re.compile(r'^[A-Za-z][A-Za-z0-9._-]*:[^\s|]+$')


# --- predicate_mapping (edge_constraints.yaml v2.1) -----------------------------------------
# Each entry is EITHER a string ("biolink:treats") OR an object carrying qualifiers:
#   {biolink_predicate, qualified_predicate, object_aspect_qualifier, object_direction_qualifier}
# normalize_predicate_mapping() turns both into the object form and rejects anything else, so a
# typo in the spec fails loudly instead of silently dropping a qualifier.
BIOLINK_PREDICATE_RE = re.compile(r"^biolink:[a-z][a-z0-9_]*$")
QUALIFIER_KEYS = ("qualified_predicate", "object_aspect_qualifier", "object_direction_qualifier")
MAPPING_KEYS = ("biolink_predicate",) + QUALIFIER_KEYS
DEFAULT_POLARITY = "positive"


class SpecError(ValueError):
    """edge_constraints.yaml (or another spec file) is malformed. Raised, never swallowed."""


def normalize_predicate_mapping(edge_constraints):
    """Return {EDGE: {"biolink_predicate": ..., <qualifier>: ...}} for every predicate_mapping entry."""
    raw = edge_constraints.get("predicate_mapping")
    if not isinstance(raw, dict) or not raw:
        raise SpecError("edge_constraints.yaml: predicate_mapping must be a non-empty mapping")
    out = {}
    for edge, entry in raw.items():
        where = f"edge_constraints.yaml predicate_mapping[{edge}]"
        if isinstance(entry, str):
            entry = {"biolink_predicate": entry}
        elif not isinstance(entry, dict):
            raise SpecError(f"{where}: must be a string or an object, got {type(entry).__name__}")
        unknown = sorted(set(entry) - set(MAPPING_KEYS))
        if unknown:
            raise SpecError(f"{where}: unknown key(s) {unknown} (allowed: {list(MAPPING_KEYS)})")
        for key, val in entry.items():
            if not isinstance(val, str) or not val.strip():
                raise SpecError(f"{where}: {key} must be a non-empty string, got {val!r}")
        pred = entry.get("biolink_predicate")
        if pred is None:
            raise SpecError(f"{where}: object form needs biolink_predicate")
        if not BIOLINK_PREDICATE_RE.match(pred):
            raise SpecError(f"{where}: biolink_predicate {pred!r} must look like biolink:snake_case")
        qp = entry.get("qualified_predicate")
        if qp is not None and not BIOLINK_PREDICATE_RE.match(qp):
            raise SpecError(f"{where}: qualified_predicate {qp!r} must look like biolink:snake_case")
        out[edge] = dict(entry)
    return out


def claim_polarity(claim):
    """result_polarity of a claim: 'positive' unless semantic_triple says 'negative'."""
    triple = claim.get("semantic_triple") or {}
    return triple.get("result_polarity", DEFAULT_POLARITY)


def load_specs():
    schema = json.loads(SCHEMA_PATH.read_text())
    contract = yaml.safe_load(CONTRACT_PATH.read_text())
    rubric = yaml.safe_load(RUBRIC_PATH.read_text())
    edge_constraints = yaml.safe_load(EDGE_CONSTRAINTS_PATH.read_text())
    normalize_predicate_mapping(edge_constraints)      # a malformed spec stops everything here
    return schema, contract, rubric, edge_constraints


def validate_json_schema(claim, schema):
    errors = []
    validator = jsonschema.Draft7Validator(schema)
    for err in validator.iter_errors(claim):
        errors.append(f"Schema: {err.message}")
    return errors


def secondary_evidence_type_override(claim, contract):
    """The evidence_type that is allowed for ANY claim_type on this claim, or None.

    Read from claim_contract.yaml `secondary_evidence_type_override.allow`; it applies only when
    the claim's source_tier is secondary (primary or absent: None, the per-type list is enforced
    as before). A contract without a usable override block is a SpecError for a secondary claim,
    never a silent fall-back to the per-type list or a silent pass.
    """
    if claim.get("source_tier", "primary") != "secondary":
        return None
    rule = contract.get("secondary_evidence_type_override")
    if not isinstance(rule, dict) or not isinstance(rule.get("allow"), str) or not rule["allow"]:
        raise SpecError("claim_contract.yaml: secondary_evidence_type_override block with an "
                        "`allow` evidence_type is missing")
    if rule.get("for_all_claim_types") is not True:
        raise SpecError("claim_contract.yaml: secondary_evidence_type_override.for_all_claim_types "
                        "must be true (per-claim-type overrides are not implemented)")
    return rule["allow"]


def validate_claim_contract(claim, contract):
    errors = []
    claim_type = claim.get("claim_type")
    if claim_type not in contract["claim_types"]:
        return [f"Contract: unknown claim_type '{claim_type}'"]

    rules = contract["claim_types"][claim_type]
    strength = claim.get("evidence_strength", 0)
    min_strength = rules.get("min_evidence_strength", 1)
    if strength < min_strength:
        errors.append(f"Contract: evidence_strength {strength} below minimum {min_strength} for '{claim_type}'")

    evidence_type = claim.get("evidence_type")
    allowed = rules.get("allowed_evidence_types", [])
    override = secondary_evidence_type_override(claim, contract)
    if evidence_type and allowed and evidence_type not in allowed and evidence_type != override:
        errors.append(f"Contract: evidence_type '{evidence_type}' not allowed for '{claim_type}'. Allowed: {allowed}")

    # ID lifecycle rules: pending claims have pending_id, accepted have claim_id
    status = claim.get("status")
    claim_id = claim.get("claim_id")
    pending_id = claim.get("pending_id")
    if status == "pending":
        if claim_id is not None:
            errors.append(
                "Contract: pending claim must not have claim_id set "
                "(C#### is assigned only on acceptance)"
            )
        if not pending_id:
            errors.append(
                "Contract: pending claim must have pending_id set "
                "(8-char hex, generated by generate_pending_id())"
            )
    elif status == "accepted":
        if not claim_id:
            errors.append("Contract: accepted claim must have claim_id (C####) set")
    elif status in ("rejected", "refuted"):
        # Accept both R#### (new system) and C#### (legacy — pre-two-stage-ID claims).
        # Legacy C#### rejected claims are left as-is per Gregory's direction; R####
        # will be used for all rejections going forward.
        if not claim_id or not re.match(r'^[CR][0-9]{4}$', str(claim_id)):
            errors.append(
                f"Contract: rejected/refuted claim must have claim_id set to "
                f"R#### (new) or C#### (legacy), got {claim_id!r}"
            )

    # Graude demands it: accepted claims must have curated_by and curation_date
    if claim.get("status") == "accepted":
        if claim.get("curated_by") not in ("rey", "human"):
            errors.append("Contract: status='accepted' requires curated_by='rey' or 'human'")
        if not claim.get("curation_date"):
            errors.append("Contract: status='accepted' requires curation_date to be set")

    # Rejected/refuted claims must carry a rejection_class so the routing
    # decision (structural→Otto, biological→Kim/graph) is unambiguous.
    if claim.get("status") in ("rejected", "refuted"):
        rc = claim.get("rejection_class")
        if rc not in ("structural", "biological"):
            errors.append(
                f"Contract: status='{claim['status']}' requires rejection_class "
                f"to be 'structural' or 'biological', got {rc!r}"
            )

    return errors


def _norm_text(s):
    """Lower-case, collapse whitespace, drop one trailing period: for comparing quote to claim_text."""
    return re.sub(r"\s+", " ", str(s)).strip().lower().rstrip(".").strip()


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_iso_date(value):
    """Strict YYYY-MM-DD -> date, else None.

    The JSON Schema declares extraction_date as format "date" but Draft7Validator does not
    enforce formats without a format_checker, so malformed values reach this code. Comparing
    them as raw strings is unsafe (" 2026-12-02" sorts before "2026-12-01" and would be
    treated as a legacy claim). date.fromisoformat alone is too lenient ("20261202").
    """
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _source_quote_cutoff(rule):
    """The contract's required_from as a date; a malformed value is a loud configuration error."""
    cutoff = _parse_iso_date(str(rule["required_from"]))
    if cutoff is None:
        raise ValueError(f"claim_contract.yaml source_quote.required_from is not YYYY-MM-DD: "
                         f"{rule['required_from']!r}")
    return cutoff


def source_quote_required(claim, contract):
    """True if this claim must carry a source_quote (extracted on/after the contract cutoff).

    A missing or malformed extraction_date is treated as NEW (strict), never as legacy, so a
    bad date cannot be used to dodge the requirement. validate_source_quote reports it.
    """
    rule = contract.get("source_quote")
    if not rule:
        return False
    extracted = _parse_iso_date(claim.get("extraction_date"))
    return extracted is None or extracted >= _source_quote_cutoff(rule)


def validate_source_quote(claim, contract):
    """source_quote must be present and sane for new claims; legacy claims may omit it.

    Does not check that the quote occurs in the paper (no paper text is stored in the repo).
    """
    rule = contract.get("source_quote")
    if not rule:
        return []
    _source_quote_cutoff(rule)  # fail on a malformed cutoff whether or not this claim has a quote
    quote = claim.get("source_quote")
    has_quote = isinstance(quote, str) and quote.strip() != ""
    date_errors = []
    if "extraction_date" in claim and _parse_iso_date(claim["extraction_date"]) is None:
        date_errors.append(
            f"Contract: extraction_date {claim['extraction_date']!r} is not a valid YYYY-MM-DD "
            f"date; it decides whether source_quote is required, so it is treated as a new claim"
        )
    if not has_quote:
        if source_quote_required(claim, contract):
            return date_errors + [
                f"Contract: source_quote is required for claims extracted on or after "
                f"{rule['required_from']} (copy the verbatim sentence from the paper); "
                f"got {quote!r}"
            ]
        # Legacy claim: not required and not backfilled, but visible so the gap can be worked down.
        return [
            f"WARN: source_quote missing (legacy claim extracted before "
            f"{rule['required_from']}; not required)"
        ]
    errors = list(date_errors)
    min_len = rule.get("min_length", 0)
    if len(quote.strip()) < min_len:
        errors.append(
            f"Contract: source_quote is only {len(quote.strip())} characters; "
            f"a verbatim sentence from the paper needs at least {min_len}"
        )
    if rule.get("must_differ_from_claim_text") and _norm_text(quote) == _norm_text(claim.get("claim_text", "")):
        errors.append(
            "Contract: source_quote is identical to claim_text; it must be the paper's own "
            "sentence, not a copy of the extracted claim"
        )
    return errors


PMID_RE = re.compile(r"[0-9]{6,8}")   # used with fullmatch: "$" would accept a trailing newline


def validate_source_tier(claim, contract):
    """source_tier / cited_pmids rules (claim_contract.yaml v2.2 source_tier block).

    FAIL: secondary without a non-empty cited_pmids; non-empty cited_pmids on a primary (or
          absent source_tier) claim; an entry that is not a 6-8 digit PMID; a secondary claim
          whose status is accepted (accept_claim() refuses it, and a file that got there some
          other way is still wrong); a secondary claim with evidence_strength above strength_cap.
    WARN: a secondary claim whose evidence_type is not expected_evidence_type.
    Absent source_tier means primary, so claims written before v2.2 are unaffected.
    """
    errors, warnings = [], []
    tier = claim.get("source_tier", "primary")
    pmids = claim.get("cited_pmids")
    listed = pmids if isinstance(pmids, list) else []

    for entry in listed:
        if not isinstance(entry, str) or not PMID_RE.fullmatch(entry):
            errors.append(f"Contract: cited_pmids entry {entry!r} is not a 6-8 digit PMID")
    if tier == "secondary":
        if not listed:
            errors.append("Contract: source_tier secondary requires a non-empty cited_pmids "
                          "(the primary paper(s) the review cites)")
        if claim.get("status") == "accepted":
            errors.append("Contract: a source_tier secondary claim cannot be accepted")
        rule = contract.get("source_tier")
        if not isinstance(rule, dict) or "strength_cap" not in rule:
            raise SpecError("claim_contract.yaml: source_tier block with strength_cap is missing")
        strength = claim.get("evidence_strength")
        # Real numbers, not only int: the schema (Draft 7) accepts the integer-valued 3.0 as an
        # integer, and isinstance(3.0, int) is False, which would skip the cap.
        if isinstance(strength, (int, float)) and not isinstance(strength, bool) \
                and strength > rule["strength_cap"]:
            errors.append(f"Contract: source_tier secondary claims are capped at evidence_strength "
                          f"{rule['strength_cap']} until confirmed (got {strength})")
        expected = rule.get("expected_evidence_type")
        if expected and claim.get("evidence_type") != expected:
            warnings.append(f"source_tier secondary claims should have evidence_type '{expected}' "
                            f"(got '{claim.get('evidence_type')}')")
    elif listed:
        errors.append("Contract: cited_pmids is only allowed when source_tier is secondary")
    return errors + [f"WARN: {w}" for w in warnings]


def _claim_only_rule(contract):
    rule = contract.get("claim_only")
    if (not isinstance(rule, dict) or not isinstance(rule.get("field"), str)
            or not isinstance(rule.get("enum"), list) or "claim_only" not in rule["enum"]):
        raise SpecError("claim_contract.yaml: claim_only block (field, enum with claim_only) is missing")
    return rule


def validate_graph_representation(claim, contract):
    """claim_contract.yaml `claim_only` rules (graph_representation).

    FAIL: graph_representation claim_only with a non-null semantic_triple, or with empty or
          missing related_nodes; an ACCEPTED claim whose semantic_triple is null (or missing) and
          whose graph_representation is not claim_only. Pending and rejected claims have null
          triples by design and are exempt from the last rule.
    A non-null semantic_triple with graph_representation absent or direct_edge is the default
    and passes. The block is only required when a claim uses the field or is accepted with a
    null triple.
    """
    mode = claim.get("graph_representation")
    triple = claim.get("semantic_triple")
    accepted_without_triple = claim.get("status") == "accepted" and triple is None
    if mode is None and not accepted_without_triple:
        return []
    rule = _claim_only_rule(contract)
    field = rule["field"]
    errors = []
    if mode == "claim_only":
        if triple is not None:
            errors.append(f"Contract: {field} claim_only requires semantic_triple to be null "
                          "(a claim with a triple is a direct_edge claim)")
        if not claim.get("related_nodes"):
            errors.append(f"Contract: {field} claim_only requires non-empty related_nodes "
                          "(they become the HAS_OBJECT edges)")
    elif accepted_without_triple:
        errors.append(f"Contract: accepted claim with semantic_triple null must set {field} "
                      "to claim_only (otherwise it looks like a claim that lost its edge)")
    return errors


def validate_treats_threshold(claim, contract):
    """claim_contract.yaml `treats_strength_threshold`: a claim whose semantic_triple.predicate is
    the block's `predicate` and whose evidence_strength is below `min_evidence_strength` should use
    `alternative_predicate`. `enforcement` (WARN or FAIL) is read from the contract. Rejected claims
    are exempt: they are a record of what was refused, not input to the graph.
    """
    triple = claim.get("semantic_triple")
    if not isinstance(triple, dict) or claim.get("status") == "rejected":
        return []
    rule = contract.get("treats_strength_threshold")
    if (not isinstance(rule, dict) or not isinstance(rule.get("predicate"), str)
            or isinstance(rule.get("min_evidence_strength"), bool)
            or not isinstance(rule.get("min_evidence_strength"), (int, float))
            or rule.get("enforcement") not in ("WARN", "FAIL")):
        raise SpecError("claim_contract.yaml: treats_strength_threshold block with predicate, "
                        "min_evidence_strength and enforcement WARN|FAIL is missing or malformed")
    strength = claim.get("evidence_strength")
    if (triple.get("predicate") != rule["predicate"] or isinstance(strength, bool)
            or not isinstance(strength, (int, float)) or strength >= rule["min_evidence_strength"]):
        return []
    alt = rule.get("alternative_predicate")
    msg = (f"{rule['predicate']} needs evidence_strength >= {rule['min_evidence_strength']} "
           f"(got {strength})" + (f"; use {alt} instead" if alt else ""))
    return [f"WARN: {msg}"] if rule["enforcement"] == "WARN" else [f"Contract: {msg}"]


def validate_domain_range(claim, contract, edge_constraints):
    """claim_contract.yaml `domain_range_check`: the node types of a triple's subject and object
    must match the predicate's `from` and `to` lists in edge_constraints.yaml edge_types.

    The type of each CURIE is the `label` of the related_nodes entry whose `identifier` equals the
    CURIE (never a CURIE prefix). A node with several labels in one claim passes if any is allowed.
    - subject_id or object_id with no matching related_nodes entry: `missing_related_node`
      (FAIL in the contract; read from it).
    - a label outside from/to: `enforcement` (WARN or FAIL, read from the contract).
    Only claims whose status is in `applies_to` are checked (rejected claims are exempt), only
    when semantic_triple is non-null (claim-only claims have none), and only for a predicate that
    has an edge_types entry (an unknown predicate is the predicate check's finding).
    """
    triple = claim.get("semantic_triple")
    if not isinstance(triple, dict):
        return []
    rule = contract.get("domain_range_check")
    if (not isinstance(rule, dict) or rule.get("enforcement") not in ("WARN", "FAIL")
            or rule.get("missing_related_node") not in ("WARN", "FAIL")
            or not isinstance(rule.get("applies_to"), list)):
        raise SpecError("claim_contract.yaml: domain_range_check block with enforcement, "
                        "missing_related_node (WARN|FAIL) and applies_to is missing or malformed")
    if claim.get("status") not in rule["applies_to"]:
        return []
    edge = (edge_constraints.get("edge_types") or {}).get(triple.get("predicate"))
    if not isinstance(edge, dict) or not isinstance(edge.get("from"), list) or not isinstance(edge.get("to"), list):
        return []

    labels = {}
    for node in claim.get("related_nodes") or []:
        if isinstance(node, dict) and "identifier" in node:
            labels.setdefault(node["identifier"], set()).add(node.get("label"))

    def tag(level, text):
        return f"WARN: {text}" if level == "WARN" else f"Contract: {text}"

    messages = []
    for side, key, allowed in (("subject", "subject_id", edge["from"]), ("object", "object_id", edge["to"])):
        curie = triple.get(key)
        found = labels.get(curie)
        if not found:
            messages.append(tag(rule["missing_related_node"],
                                f"domain/range: {side} {curie} has no related_nodes entry with that identifier"))
        elif not found & set(allowed):
            messages.append(tag(rule["enforcement"],
                                f"domain/range: {triple.get('predicate')} {side} {curie} is labelled "
                                f"{sorted(map(str, found))} in related_nodes; edge_constraints allows {allowed}"))
    return messages


def validate_related_nodes_unique(claim, contract):
    """claim_contract.yaml `related_nodes_unique_identifier`: within one claim's related_nodes each
    identifier appears at most once; the same identifier with two labels (or twice with one) is
    a data-integrity error at the contract's `enforcement` level (FAIL).

    The block has no `applies_to`, and the rule is stated per claim, so it applies to every status.
    """
    rule = contract.get("related_nodes_unique_identifier")
    if not isinstance(rule, dict) or rule.get("enforcement") not in ("WARN", "FAIL"):
        raise SpecError("claim_contract.yaml: related_nodes_unique_identifier block with "
                        "enforcement (WARN|FAIL) is missing or malformed")
    seen = {}
    for node in claim.get("related_nodes") or []:
        if isinstance(node, dict) and "identifier" in node:
            seen.setdefault(node["identifier"], []).append(node.get("label"))
    messages = []
    for identifier, labels in seen.items():
        if len(labels) > 1:
            text = (f"related_nodes: identifier {identifier} appears {len(labels)} times "
                    f"(labels {', '.join(map(str, labels))}); each identifier may appear once")
            messages.append(f"WARN: {text}" if rule["enforcement"] == "WARN" else f"Contract: {text}")
    return messages


def validate_rubric(claim, rubric):
    errors = []
    strength = claim.get("evidence_strength")
    evidence_type = claim.get("evidence_type")
    if strength is None or evidence_type is None:
        return errors
    for rule in rubric.get("consistency_rules", []):
        if rule["evidence_strength"] == strength:
            if evidence_type in rule.get("forbidden_evidence_types", []):
                errors.append(f"Rubric: '{evidence_type}' inconsistent with strength {strength}")
    return errors


def retired_predicate_behaviour(retired, status):
    """FAIL / WARN / EXEMPT for a claim of `status` that uses a retired predicate.

    Driven by the entry's `validator_behaviour: {accepted, pending, rejected}` block. A status
    that block does not name (under_verification, verified, refuted) gets FAIL, the strict
    reading, so nothing slips through on a status the spec did not think about. Entries with no
    block keep the v2.0 rule: `transitional: true` is WARN, otherwise FAIL.
    """
    block = retired.get("validator_behaviour")
    if block is None:
        return "WARN" if retired.get("transitional") else "FAIL"
    if not isinstance(block, dict):
        raise SpecError("edge_constraints.yaml retired_edges: validator_behaviour must be a mapping")
    value = str(block.get(status, "FAIL")).upper()
    if value not in ("FAIL", "WARN", "EXEMPT"):
        raise SpecError(f"edge_constraints.yaml retired_edges: validator_behaviour {status}={value!r} "
                        "must be FAIL, WARN or EXEMPT")
    return value


def validate_post_grounding(claim, edge_constraints):
    """Checks that only run when semantic_triple is present (after Otto grounds the claim).

    Three mechanical checks:
      1. subject_id / object_id must be single valid CURIEs (no pipes, no whitespace).
      2. predicate must be a biological predicate listed in predicate_mapping in
         scientific-governance/scientific-claim-rules/edge_constraints.yaml (string or object
         entries). A RETIRED predicate (retired_edges) is handled by that entry's
         validator_behaviour, keyed by claim status: FAIL, WARN or EXEMPT. ASSOCIATED_WITH is
         FAIL for accepted and pending claims and EXEMPT for rejected ones. Without a
         validator_behaviour block, `transitional: true` means WARN and anything else FAIL.
      3. related_nodes must not be empty when semantic_triple is populated.

    result_polarity (optional, positive|negative) is validated by claims/schema.json; absent
    means positive (see claim_polarity()).
    """
    errors = []
    warnings: list[str] = []
    triple = claim.get("semantic_triple")
    if not triple:
        return errors  # pre-grounding claim — skip all post-grounding checks

    # 1. CURIE format
    for field in ("subject_id", "object_id"):
        val = triple.get(field)
        if val and not CURIE_RE.match(val):
            errors.append(
                f"Grounding: {field} \"{val}\" is not a valid CURIE "
                f"(must match PREFIX:identifier — no pipes, no spaces)"
            )

    # 2. Predicate must exist in edge_constraints.yaml
    predicate = triple.get("predicate")
    # predicate_mapping is the authoritative list of *biological* predicates.
    # edge_types also holds structural claim-reification edges (HAS_SUBJECT,
    # HAS_OBJECT, EXTRACTED_FROM, SUPPORTS, ...) which are not valid claim predicates.
    allowed_predicates = set(normalize_predicate_mapping(edge_constraints))
    retired_edges = edge_constraints.get("retired_edges") or {}
    if predicate and predicate not in allowed_predicates:
        if predicate in retired_edges:
            behaviour = retired_predicate_behaviour(retired_edges[predicate], claim.get("status"))
            msg = (
                f"Grounding: predicate \"{predicate}\" is retired "
                f"({retired_edges[predicate].get('retired_in', 'v2.0')}) — "
                f"re-ground to a current predicate (see edge_constraints.yaml retired_edges)"
            )
            if behaviour == "WARN":
                warnings.append(msg)
            elif behaviour == "FAIL":
                errors.append(msg + f" [status={claim.get('status')}]")
            # EXEMPT: deliberately silent; the claim is already rejected
        else:
            errors.append(
                f"Grounding: predicate \"{predicate}\" not in edge_constraints.yaml predicate_mapping "
                f"(allowed: {', '.join(sorted(allowed_predicates))})"
            )

    # 3. related_nodes must not be empty when semantic_triple is set
    if not claim.get("related_nodes"):
        errors.append(
            "Grounding: semantic_triple is populated but related_nodes is empty — "
            "list at least the subject and object nodes"
        )

    # Prefix warnings with WARN: so callers can distinguish them from errors
    return errors + [f"WARN: {w}" for w in warnings]


def validate_file(path, schema, contract, rubric, edge_constraints):
    try:
        claim = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return False, [f"JSON parse error: {e}"]
    messages = validate_json_schema(claim, schema)
    if not messages:
        messages += validate_claim_contract(claim, contract)
        messages += validate_source_quote(claim, contract)
        messages += validate_source_tier(claim, contract)
        messages += validate_graph_representation(claim, contract)
        messages += validate_treats_threshold(claim, contract)
        messages += validate_rubric(claim, rubric)
        messages += validate_post_grounding(claim, edge_constraints)
        messages += validate_domain_range(claim, contract, edge_constraints)
        messages += validate_related_nodes_unique(claim, contract)
    errors = [m for m in messages if not m.startswith("WARN:")]
    return len(errors) == 0, messages


def main():
    try:
        schema, contract, rubric, edge_constraints = load_specs()
    except SpecError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    claim_files = sorted(
        list(PENDING_DIR.glob("*.json"))
        + list(ACCEPTED_DIR.glob("*.json"))
        + list(REJECTED_DIR.glob("*.json"))
    )
    claim_files = [f for f in claim_files if f.name != ".gitkeep"]

    if not claim_files:
        print("No claims to validate.")
        return 0

    passed = failed = 0
    for path in claim_files:
        try:
            ok, errors = validate_file(path, schema, contract, rubric, edge_constraints)
        except SpecError as e:       # a contract block this claim needs is missing or malformed
            print(f"ERROR: {path.name}: {e}", file=sys.stderr)
            return 2
        if ok:
            print(f"  PASS  {path.name}")
            for w in errors:          # on success these are WARN: messages only
                print(f"        {w}")
            passed += 1
        else:
            print(f"  FAIL  {path.name}")
            for e in errors:
                print(f"        {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
