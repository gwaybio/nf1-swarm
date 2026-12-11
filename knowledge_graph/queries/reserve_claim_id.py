"""
Helper: atomically reserve the next claim ID from Neo4j.
Agents MUST use this — never manually assign claim IDs.

Usage:
    from knowledge_graph.queries.reserve_claim_id import next_claim_id
    with driver.session() as session:
        cid = next_claim_id(session)   # e.g. "C0042" (or "C10000" past 9999)
"""
from neo4j import Session


def next_claim_id(session: Session) -> str:
    """Atomically increment the counter and return the next claim ID."""
    result = session.run("""
        MATCH (c:Counter {name: 'claim_id'})
        CALL apoc.lock.nodes([c])
        SET c.value = c.value + 1
        RETURN c.value AS value
    """)
    record = result.single()
    if record is None:
        raise RuntimeError(
            "Counter 'claim_id' not found in Neo4j. "
            "Run bootstrap.py to initialise the counters."
        )
    val = record["value"]
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise ValueError(f"Counter value must be a positive integer, got {val!r}")
    return f"C{val:04d}"
