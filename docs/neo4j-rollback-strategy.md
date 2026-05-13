# Neo4j Schema Rollback Strategy

**Created:** 2026-05-13  **Migration:** `001_initial_schema`

## Summary

All schema objects (constraints + indexes) in the ORACLE knowledge graph are
created with `IF NOT EXISTS` and dropped with `IF EXISTS`.  This makes forward
migrations and rollbacks inherently idempotent -- safe to re-run at any time.

## How rollback works

### Via MigrationRunner (recommended)

```python
from neo4j import GraphDatabase
from oracle.migrations import MigrationRunner

driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
runner = MigrationRunner(driver)

# Roll back the most recent migration
runner.rollback_latest()

# Roll back everything
runner.rollback_all()

# Roll back to (but not including) a specific migration
runner.rollback_to("001_initial_schema")
```

### Manual Cypher (emergency)

The complete ROLLBACK Cypher list lives in:
`oracle/migrations/001_initial_schema.py` (the `ROLLBACK` constant).

Run in Neo4j Browser (http://localhost:7474) or cypher-shell:

```sql
DROP CONSTRAINT document_id IF EXISTS;
DROP CONSTRAINT chunk_id IF EXISTS;
DROP CONSTRAINT entity_id IF EXISTS;
DROP CONSTRAINT claim_id IF EXISTS;
DROP CONSTRAINT inference_id IF EXISTS;
DROP CONSTRAINT investigation_id IF EXISTS;
DROP CONSTRAINT source_id IF EXISTS;
DROP INDEX document_title IF EXISTS;
-- ... (see file for all 24 ROLLBACK statements)
```

## Data safety

- **Constraints/indexes are metadata only.** Dropping them does NOT delete nodes
  or relationships. After rollback + re-apply, all data survives intact.
- _MigrationHistory tracking nodes are the ONLY nodes affected by rollback._
- If duplicate `unique_property` values exist when re-applying, the UNIQUE
  constraint will silently fail to create (IF NOT EXISTS).  Run a duplicate
  check query before re-applying if data integrity is critical.

## Residual risks

| Risk | Likelihood | Mitigation |
|------|-----------|-----------|
| Partial migration failure (mid-way DDL error) | Low | Each statement is its own implicit transaction; already-applied statements stay. Re-run applies remaining IF NOT EXISTS statements. |
| Neo4j version upgrade changes DDL syntax | Low (pinned to 5.x) | Future migrations (002_...) handle syntax changes. Old migrations stay idempotent via IF NOT EXISTS. |
| Data has duplicates preventing UNIQUE constraint | Medium | Run duplicate detection query before re-apply: `MATCH (n:Label) RETURN n.id, count(*) HAVING count(*) > 1` |
| _MigrationHistory node corrupted | Very low | Manual cleanup: `MATCH (h:_MigrationHistory) DELETE h` then re-run migrations. |

## Migration ordering

Constraints are created before indexes (some indexes may depend on constraint
backing). Rollback drops constraints first (which implicitly removes their
backing index), then manually-created non-unique indexes.

## Verification after rollback

Run in Neo4j Browser:

```sql
SHOW CONSTRAINTS;   -- should NOT list ORACLE constraints
SHOW INDEXES;       -- should NOT list ORACLE indexes
```

Or programmatically:

```python
for mig_id, applied in runner.status():
    assert not applied, f"{mig_id} should be rolled back"
```
