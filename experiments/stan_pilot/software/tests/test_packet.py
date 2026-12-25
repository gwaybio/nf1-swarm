"""Packet assembly: cap, ordering, token ceiling, withdrawals, hash, retrieval timing kept apart."""
import pytest
from fixtures import claim, make_corpus
from contract import errors, validate_input
from packet import PacketError, build_input, estimate_tokens, packet_hash


def many(n=30, big=()):
    recs = {"C1": claim(1, "seed claim about pain", "PMID:1", ["E:x", "E:y"])}
    for i in range(2, n + 2):
        recs[f"C{i}"] = claim(i, f"claim {i}", f"PMID:{i}", ["E:x"], notes="x" * 6000 if i in big else "")
    return recs


def test_cap_includes_seed_orders_by_number_and_counts_the_rest():
    c = make_corpus(many())
    doc, _ = build_input(c, "C1", "q", "entities", "run0001", max_records=5)
    ids = doc["packet"]["requested"]
    assert len(ids) == 5 and ids[0] == "C1" and ids[1:] == sorted(ids[1:], key=lambda x: int(x[1:]))
    assert doc["provenance"]["omitted_cap_count"] == 30 - 4
    assert doc["provenance"]["eligible"]["count"] == 30 and errors(validate_input(doc, c)) == []


def test_ordering_is_the_same_whichever_route_chose_the_claims():
    c = make_corpus(many())
    a, _ = build_input(c, "C1", "claim", "entities", "run0001", max_records=6)
    b, _ = build_input(c, "C1", "claim", "text", "run0002", max_records=6)
    for d in (a, b):
        rest = d["packet"]["requested"][1:]
        assert rest == sorted(rest, key=lambda x: int(x[1:]))


def test_token_ceiling_omits_whole_records_and_logs_them():
    c = make_corpus(many(8, big=(2, 3)))
    ceiling = estimate_tokens(c.record("C1")) + 3 * estimate_tokens(c.record("C4")) + 100
    doc, _ = build_input(c, "C1", "q", "entities", "run0003", max_input_tokens=ceiling)
    omitted = {o["claim_id"] for o in doc["provenance"]["omitted"] if o["reason"] == "token_ceiling"}
    assert {"C2", "C3"} <= omitted and not omitted & set(doc["packet"]["requested"])
    assert doc["provenance"]["caps"]["packet_token_estimate"] <= ceiling
    for rec in doc["packet"]["claims"]:                                   # nothing was cut down to fit
        assert rec == c.record(rec["claim_id"])


def test_seed_larger_than_the_ceiling_is_refused_not_truncated():
    c = make_corpus(many(3))
    with pytest.raises(PacketError):
        build_input(c, "C1", "q", "entities", "run0004", max_input_tokens=5)


def test_withdrawal_removes_the_claim_everywhere_and_records_it():
    c = make_corpus(many(6))
    doc, _ = build_input(c, "C1", "q", "entities", "run0005", kind="withdrawal", withdrawn=["C3"], base_run_id="run0001")
    assert "C3" not in doc["packet"]["requested"]
    assert doc["provenance"]["diagnostic"] == {"kind": "withdrawal", "withdrawn": ["C3"], "base_run_id": "run0001"}
    assert {"claim_id": "C3", "reason": "withdrawn"} in doc["provenance"]["omitted"]
    assert "C3" not in doc["provenance"]["eligible"]["ranked_head"]
    with pytest.raises(PacketError):
        build_input(c, "C1", "q", "entities", "run0006", withdrawn=["C1"])


def test_retrieval_timing_is_a_separate_record_not_part_of_the_input():
    doc, retrieval = build_input(make_corpus(many(5)), "C1", "q", "text", "run0007")
    assert "retrieval_seconds" not in str(doc) and retrieval["retrieval_seconds"] >= 0 and retrieval["run_id"] == "run0007"
    assert set(doc) == {"run_id", "question", "packet", "provenance"} and set(doc["packet"]) == {"revision", "requested", "claims"}


def test_hash_is_stable_and_detects_a_change():
    c = make_corpus(many(5))
    a, _ = build_input(c, "C1", "q", "entities", "run0008")
    b, _ = build_input(c, "C1", "q", "entities", "run0008")
    assert a["provenance"]["packet_sha256"] == b["provenance"]["packet_sha256"] == packet_hash(a["packet"])
    a["packet"]["claims"][0]["claim_text"] += "!"
    assert packet_hash(a["packet"]) != a["provenance"]["packet_sha256"]


def test_sparse_retrieval_is_a_result_with_a_warning():
    c = make_corpus()
    doc, _ = build_input(c, "C7", "retina", "paths", "run0009")
    assert doc["packet"]["requested"] == ["C7"] and doc["provenance"]["eligible"]["count"] == 0
    assert [i["code"] for i in validate_input(doc, c)] == ["retrieval_empty"]


def test_unknown_route_and_missing_seed_are_refused():
    c = make_corpus()
    with pytest.raises(PacketError):
        build_input(c, "C1", "q", "mcp", "run0010")
    with pytest.raises(KeyError):
        build_input(c, "C999", "q", "entities", "run0011")


def test_packet_order_is_numeric_while_provenance_keeps_the_route_ranking():
    recs = {"C1": claim(1, "seed", "PMID:1", ["E:x"]), "C2": claim(2, "tumour", "PMID:2", ["E:x"]),
            "C3": claim(3, "tumour volume", "PMID:3", ["E:x"]), "C9": claim(9, "tumour tumour volume volume", "PMID:9", ["E:x"])}
    c = make_corpus(recs)
    doc, _ = build_input(c, "C1", "tumour volume", "text", "run0012")
    assert doc["provenance"]["eligible"]["ranked_head"][0] == "C9"            # best match first in the ranking
    assert doc["packet"]["requested"] == ["C1", "C2", "C3", "C9"]             # but ascending in the packet
