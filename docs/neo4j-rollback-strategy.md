# Neo4j Schema Rollback Strategy

> Documented at 2026-05-13 · Migration `001_initial_schema`

## Overview

Every constraint and index in the ORACLE knowledge graph is created with
`IF NOT EXISTS` and dropped with `IF EXISTS`.  This makes all DDL operations
idempotent -- running a migration twice, or mixing partial forward/rollback
cycles, will never raise a `SchemaError`.

## Automatic rollback via the migration runner

```python
from neo4j import GraphDatabase
from oracle.migrations import MigrationRunner

driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "secret"))
runner = MigrationRunner(driver)

# Roll back the most recent migration
result = runner.rollback_latest()
assert result.ok

# Roll back everything
results = runner.rollback_all()
for r in results:
    print(f"  {r.migration_id}: {'ok' if r.ok else 'FAIL: ' + r.error}")
```

## Manual rollback (emergency)

If the migration runner itself is unusable (corrupted _MigrationHistory, driver
unavailable, etc.), the raw Cypher rollback statements live in
`001_initial_schema.py` under the `ROLLBACK` constant.  Paste them into the
Neo4j Browser (`http://localhost:7474`) or `cypher-shell`:

```bash
# Roll back ALL constraints and indexes from 001_initial_schema
# WARNING: deletes any _MigrationHistory node for this migration too.
cypher-shell -u neo4j -p <password> <<'CYPHER'
DROP CONSTRAINT document_id IF EXISTS;
DROP CONSTRAINT chunk_id IF EXISTS;
DROP CONSTRAINT entity_id IF EXISTS;
DROP CONSTRAINT claim_id IF EXISTS;
DROP CONSTRAINT inference_id IF EXISTS;
DROP CONSTRAINT investigation_id IF EXISTS;
DROP CONSTRAINT source_id IF EXISTS;
DROP INDEX document_title IF EXISTS;
...  (see ROLLBACK list in 001_initial_schema.py for the full set)
CYPHER
```

## Node data safety

Constraints and indexes are metadata-only -- dropping them does **not** delete
any node or relationship data.  After a rollback + re-apply cycle:
- All Document / Chunk / Entity / Claim / Inference / Investigation / Source
  nodes remain intact.
- Relationships (CONTAINS, MENTIONED_IN, etc.) are untouched.
- Only the performance guarantees (index-backed lookups) and uniqueness
  guarantees (constraints) are temporarily absent during the window between
  DROP and CREATE.

## Rollback order

Statements run in reverse dependency order:
1. Drop unique constraints (implicitly removes the backing B-tree index)
2. Drop manually-created non-unique indexes

This order is important because some non-unique indexes may depend on a
constraint having *not* yet been dropped (in older Neo4j versions).  Neo4j 5
handles `IF EXISTS` gracefully regardless, but the ordered list is kept for
correctness.

## Residual risks

| Risk | Mitigation |
|------|-----------|
| Data already has duplicates when re-applying UNIQUE constraint | The `IF NOT EXISTS` prevents errors, but the constraint won't be created. Run a `MATCH ... WITH ... COUNT > 1` query first to check for duplicates before relying on uniqueness. |
| `FORWARD` partially fails (e.g. out of memory mid-way) | Each Cypher runs in its own transaction. Already-executed statements are committed. The migration runner records the failure in `MigrationResult.error` and stops. Re-running applies only the remaining `IF NOT EXISTS` statements. |
| Neo4j version upgrade changes DDL syntax | The migration modules are version-pinned to Neo4j 5. A future migration (002_) would handle syntax changes. Old migrations stay idempotent. |
