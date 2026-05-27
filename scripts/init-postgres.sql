-- ORACLE PostgreSQL Schema
-- Initializes application tables for investigations, hypotheses, named graphs
-- LangGraph checkpoints table is created automatically by PostgresSaver

-- ---------------------------------------------------------------------------
-- Investigations
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS investigations (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    question        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'initializing'
                    CHECK (status IN ('initializing', 'researching', 'synthesizing', 'complete', 'failed', 'cancelled')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completion_pct  FLOAT NOT NULL DEFAULT 0.0
                    CHECK (completion_pct >= 0 AND completion_pct <= 100)
);

CREATE INDEX IF NOT EXISTS idx_investigations_status ON investigations(status);
CREATE INDEX IF NOT EXISTS idx_investigations_created ON investigations(created_at DESC);

-- Auto-update updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

CREATE TRIGGER update_investigations_updated_at
    BEFORE UPDATE ON investigations
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();


-- ---------------------------------------------------------------------------
-- Hypotheses
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS hypotheses (
    id                  TEXT PRIMARY KEY,
    investigation_id    TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    text                TEXT NOT NULL,
    confidence          FLOAT NOT NULL DEFAULT 0.5
                        CHECK (confidence >= 0 AND confidence <= 1),
    status              TEXT NOT NULL DEFAULT 'proposed'
                        CHECK (status IN ('proposed', 'investigating', 'confirmed', 'refuted', 'abandoned')),
    evidence_summary    TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_hypotheses_investigation ON hypotheses(investigation_id);
CREATE INDEX IF NOT EXISTS idx_hypotheses_status ON hypotheses(status);
CREATE INDEX IF NOT EXISTS idx_hypotheses_confidence ON hypotheses(confidence DESC);

CREATE TRIGGER update_hypotheses_updated_at
    BEFORE UPDATE ON hypotheses
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();


-- ---------------------------------------------------------------------------
-- Named graphs (Neo4j graph references)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS named_graphs (
    id                  TEXT PRIMARY KEY,
    investigation_id    TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    name                TEXT NOT NULL,
    graph_type          TEXT NOT NULL,
    description         TEXT,
    node_count          INTEGER DEFAULT 0,
    relationship_count  INTEGER DEFAULT 0,
    neo4j_graph_name    TEXT,  -- Name reference in Neo4j
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_named_graphs_investigation ON named_graphs(investigation_id);
CREATE INDEX IF NOT EXISTS idx_named_graphs_type ON named_graphs(graph_type);


-- ---------------------------------------------------------------------------
-- LiteLLM usage tracking (optional, populated by LiteLLM proxy)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS llm_usage (
    id              SERIAL PRIMARY KEY,
    model           TEXT NOT NULL,
    provider        TEXT NOT NULL,
    request_tokens  INTEGER,
    response_tokens INTEGER,
    total_tokens    INTEGER,
    cost_usd        FLOAT,
    status          TEXT NOT NULL DEFAULT 'success',
    error           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_model ON llm_usage(model);
CREATE INDEX IF NOT EXISTS idx_llm_usage_created ON llm_usage(created_at DESC);


-- ---------------------------------------------------------------------------
-- Entity Staging (for Cross-Document Trigram Dedup & Lean Graph)
-- ---------------------------------------------------------------------------
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS entity_staging (
    canonical_id    TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    name_normalized TEXT NOT NULL,
    entity_type     TEXT NOT NULL,
    aliases         JSONB DEFAULT '[]',
    source_docs     JSONB DEFAULT '[]',
    source_chunks   JSONB DEFAULT '[]',
    confidence      FLOAT DEFAULT 0.5,
    metadata        JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_entity_name_trgm 
    ON entity_staging USING gin (name_normalized gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_entity_type 
    ON entity_staging(entity_type);

