cd /home/nol/Documents/hermes-projects/oracle
set -euo pipefail

# ALL tasks created by this script MUST satisfy docs/ENGINEERING_DEFINITION_OF_DONE.md.
# Workers: read that file before starting implementation. Every handoff must include:
# changed_files, tests_run, commit_hash, residual_risk, and other required metadata.

ORACLE_DIR="/home/nol/Documents/hermes-projects/oracle"

create_task() {
  local title="$1"
  local assignee="$2"
  local priority="$3"
  local parent="${4:-}"
  local body
  body="$(cat)"

  if [ -n "$parent" ]; then
    hermes kanban create "$title" \
      --tenant oracle \
      --assignee "$assignee" \
      --priority "$priority" \
      --parent "$parent" \
      --workspace "dir:$ORACLE_DIR" \
      --body "$body" \
      --json | jq -r .id
  else
    hermes kanban create "$title" \
      --tenant oracle \
      --assignee "$assignee" \
      --priority "$priority" \
      --workspace "dir:$ORACLE_DIR" \
      --body "$body" \
      --json | jq -r .id
  fi
}

create_triage() {
  local title="$1"
  local assignee="$2"
  local priority="$3"
  local body
  body="$(cat)"

  hermes kanban create "$title" \
    --tenant oracle \
    --assignee "$assignee" \
    --priority "$priority" \
    --triage \
    --workspace "dir:$ORACLE_DIR" \
    --body "$body"
}

SWARM_LOCK=$(create_task "Adopt swarm-first ORACLE architecture" "oracle-architect" 1 "" <<'EOF'
Goal:
Replace the previous v1-first execution assumption with a swarm-first implementation plan.

Context:
The project will begin with the full-scale architecture: PostgreSQL checkpointing, NATS JetStream, LiteLLM Gateway, Docker worker pool, shared Neo4j, shared Qdrant, distributed ingestion, and concurrent investigations.

Scope:
- Update/confirm architecture decision notes.
- Identify what existing v1-oriented code can be reused.
- Define the full-scale critical path.
- Do not implement features yet.

Acceptance criteria:
- A short decision note exists saying ORACLE is now swarm-first.
- NATS, PostgreSQL, LiteLLM, worker pool, shared Neo4j, and shared Qdrant are all treated as Phase 0/1 infrastructure.
- Existing v1 docs are not deleted; they are marked as superseded or migration context.
- Clear list of immediate implementation tasks is produced.

Required handoff metadata:
changed_files, decisions, critical_path, reused_v1_components, residual_risk.
EOF
)

DOC_RECON=$(create_task "Reconcile docs with swarm-first plan" "oracle-docs" 1 "$SWARM_LOCK" <<'EOF'
Goal:
Update the documentation index and decision log so future agents stop following the old v1-first assumption.

Scope:
- Mark D016 as superseded-by-swarm-first or add a new decision.
- Update MASTER_TODO references where they conflict with swarm-first execution.
- Add a short "current implementation mode" note.

Acceptance criteria:
- There is one obvious source of truth for the current plan.
- Docs clearly state that PostgreSQL, NATS, LiteLLM, and worker pool are immediate.
- No implementation code changes unless needed for references.

Required handoff metadata:
changed_files, superseded_docs, new_decisions, residual_risk.
EOF
)

AUDIT=$(create_task "Audit duplicate ingestion modules before distributed refactor" "oracle-refactorer" 1 "$SWARM_LOCK" <<'EOF'
Goal:
Audit duplicate ingestion files before they are refactored into distributed workers.

Files to inspect:
- coordinator.py vs coordinator_optimized.py
- parser.py vs parser_v2_backup.py vs parser_v2_optimized.py
- entity_extraction.py vs entity_extraction_optimized.py vs spacy_old
- file_discovery.py vs file_discovery_v2.py
- chunking.py vs chunking_enhanced.py

Acceptance criteria:
- Produce keep/remove/merge table.
- Identify imports that will break.
- Identify which modules become shared library code versus worker runtime code.
- No files deleted in this task.

Required handoff metadata:
duplicate_groups, canonical_files, worker_safe_modules, risky_imports, proposed_followups.
EOF
)

INFRA_COMPOSE=$(create_task "Build full-scale docker-compose infrastructure" "oracle-architect" 1 "$SWARM_LOCK" <<'EOF'
Goal:
Create the full-scale local/distributed infrastructure compose stack.

Services:
- PostgreSQL for LangGraph checkpointing and durable metadata.
- NATS JetStream for task distribution.
- LiteLLM Gateway for multi-provider routing and failover.
- Neo4j with GDS plugin.
- Qdrant.
- TEI or infinity-emb embedding service.
- GLiNER2 service or worker-local extraction path.
- Optional monitoring services if already planned.

Acceptance criteria:
- docker-compose includes all required services.
- Volumes are persistent.
- Health checks exist.
- .env.example documents all required variables.
- docker compose up starts the stack.
- Smoke test script verifies service connectivity.

Required handoff metadata:
changed_files, services, ports, env_vars, health_checks, smoke_test_result, residual_risk.
EOF
)

CONFIG=$(create_task "Implement swarm-ready configuration management" "oracle-architect" 1 "$INFRA_COMPOSE" <<'EOF'
Goal:
Make ORACLE configuration support local controller, worker nodes, shared services, and multiple environments.

Scope:
- Add config fields for PostgreSQL, NATS, LiteLLM, Neo4j, Qdrant, worker identity, queue names, concurrency limits, and model routing.
- Support dev/staging/production config.
- Keep secrets in .env, not committed YAML.

Acceptance criteria:
- Config loads from defaults, env-specific files, machine config, user config, and env vars.
- Worker config can point to remote NATS/LiteLLM/Neo4j/Qdrant.
- Missing required secrets fail with clear messages.
- Tests cover config merge priority.

Required handoff metadata:
changed_files, config_keys, env_vars, tests_run, residual_risk.
EOF
)

NATS_PROTOCOL=$(create_task "Implement ORACLE NATS JetStream protocol foundation" "oracle-ingestion" 1 "$INFRA_COMPOSE" <<'EOF'
Goal:
Implement the base NATS JetStream message protocol for distributed ORACLE workers.

Scope:
- Streams for ingestion, extraction, embedding, graph writes, investigation tasks, and results.
- Message schemas for task.create, task.update, task.complete, task.fail, agent.heartbeat, investigation.start, investigation.pause, investigation.resume, investigation.complete.
- Explicit ACKs and retry/dead-letter behavior.
- Correlation IDs and investigation IDs.

Acceptance criteria:
- NATS stream setup script exists.
- Python client module can publish and consume messages.
- Sample consumer receives, ACKs, and retries correctly.
- Tests cover publish, consume, retry, timeout, and malformed message validation.

Required handoff metadata:
changed_files, streams, subjects, message_schema, tests_run, residual_risk.
EOF
)

POSTGRES_CHECKPOINT=$(create_task "Implement PostgreSQL LangGraph checkpointing" "oracle-agent" 1 "$INFRA_COMPOSE" <<'EOF'
Goal:
Use PostgreSQL as the primary checkpoint backend for full-scale multi-investigation ORACLE.

Scope:
- Add AsyncPostgresSaver initialization.
- Store per-investigation thread IDs.
- Add connection pooling.
- Add migration/init script.
- Add checkpoint smoke tests.

Acceptance criteria:
- Investigation state can be saved and resumed from PostgreSQL.
- Multiple investigation thread IDs can checkpoint independently.
- PostgreSQL connection failure produces clear error.
- Tests prove pause/resume works.

Required handoff metadata:
changed_files, checkpoint_tables, config_keys, tests_run, residual_risk.
EOF
)

LITELLM=$(create_task "Configure LiteLLM Gateway for ORACLE model routing" "oracle-agent" 1 "$INFRA_COMPOSE" <<'EOF'
Goal:
Set up LiteLLM Gateway as the central model router for reasoning models.

Scope:
- Configure Groq, Gemini, OpenRouter, and any local/vLLM endpoints if available.
- Add fallback chains.
- Add retry/backoff behavior.
- Add model aliases for ORACLE task classes.
- Add health checks.

Acceptance criteria:
- LiteLLM starts from docker-compose.
- At least one model call succeeds through LiteLLM.
- Simulated provider failure triggers fallback.
- Rate-limit handling is tested or stub-tested.
- ORACLE code calls LiteLLM instead of direct provider APIs.

Required handoff metadata:
changed_files, model_aliases, fallback_policy, tests_run, residual_risk.
EOF
)

WORKER_IMAGE=$(create_task "Build base Docker worker image" "oracle-architect" 1 "$CONFIG" <<'EOF'
Goal:
Create the base Docker image used by ORACLE distributed workers.

Scope:
- Worker runtime image with Python, uv dependencies, ORACLE package, NATS client, config loader, health endpoint/logging.
- Worker entrypoint reads WORKER_ID, NATS_URL, LITELLM_URL, NEO4J_URI, QDRANT_URL, POSTGRES_DSN.
- Support CPU-only and GPU-capable variants if practical.

Acceptance criteria:
- docker build succeeds.
- Worker starts and registers/heartbeats.
- Worker exits cleanly on SIGTERM.
- Worker logs include worker_id and queue subscriptions.

Required handoff metadata:
changed_files, image_names, env_vars, smoke_test_result, residual_risk.
EOF
)

hermes kanban link "$NATS_PROTOCOL" "$WORKER_IMAGE"
hermes kanban link "$LITELLM" "$WORKER_IMAGE"

WORKER_POOL=$(create_task "Implement worker pool manager" "oracle-architect" 1 "$WORKER_IMAGE" <<'EOF'
Goal:
Implement process/container management for multiple ORACLE workers.

Scope:
- Start/stop/list workers.
- Assign worker roles: parser, extractor, embedder, graph-writer, reasoning-worker.
- Worker heartbeats.
- Worker health status.
- Graceful drain/shutdown.

Acceptance criteria:
- Can start N local workers.
- Workers subscribe to correct NATS subjects.
- Dead worker is detected.
- Tasks are not lost when a worker dies mid-task.
- Basic CLI or script exists for worker pool operations.

Required handoff metadata:
changed_files, worker_roles, commands, tests_run, residual_risk.
EOF
)

LEDGER=$(create_task "Implement distributed ingestion ledger" "oracle-ingestion" 1 "$POSTGRES_CHECKPOINT" <<'EOF'
Goal:
Create a durable ingestion ledger suitable for distributed workers.

Scope:
- Track file path, content hash, parse status, chunk status, extraction status, embedding status, graph-write status, timestamps, retries, worker_id, and error state.
- Use PostgreSQL or another shared durable store, not worker-local SQLite.
- Make ingestion idempotent.

Acceptance criteria:
- Same file is not processed twice accidentally.
- Failed files can be retried.
- Multiple workers cannot claim the same file unsafely.
- Tests cover new, unchanged, changed, failed, and retried files.

Required handoff metadata:
changed_files, schema, locking_strategy, tests_run, residual_risk.
EOF
)

CLEANUP=$(create_task "Consolidate ingestion modules for worker-safe reuse" "oracle-refactorer" 1 "$AUDIT" <<'EOF'
Goal:
Clean duplicate ingestion code and make canonical modules reusable by distributed workers.

Acceptance criteria:
- One canonical parser module.
- One canonical chunking module.
- One canonical entity extraction module.
- One canonical embedding client.
- One canonical file discovery module.
- Old duplicate modules removed or clearly deprecated.
- Imports updated.
- Existing ingestion E2E still passes.

Required handoff metadata:
changed_files, removed_files, migration_notes, tests_run, residual_risk.
EOF
)

DIST_INGEST=$(create_task "Implement distributed ingestion dispatch pipeline" "oracle-ingestion" 1 "$CLEANUP" <<'EOF'
Goal:
Turn ingestion into a distributed NATS-backed pipeline.

Pipeline:
file discovery -> parse task -> chunk task -> entity extraction task -> embedding task -> Qdrant write -> graph write event

Acceptance criteria:
- File discovery publishes tasks.
- Parser workers consume parse tasks.
- Chunking preserves lineage.
- Extraction and embedding can run as independent worker stages.
- Qdrant writes are idempotent.
- Ledger reflects each stage.
- E2E test ingests a sample corpus through NATS.

Required handoff metadata:
changed_files, subjects_used, queue_groups, tests_run, throughput_notes, residual_risk.
EOF
)

hermes kanban link "$NATS_PROTOCOL" "$DIST_INGEST"
hermes kanban link "$WORKER_POOL" "$DIST_INGEST"
hermes kanban link "$LEDGER" "$DIST_INGEST"

NEO4J_SCHEMA=$(create_task "Implement Neo4j schema and migrations" "oracle-graph" 1 "$INFRA_COMPOSE" <<'EOF'
Goal:
Create the initial ORACLE knowledge graph schema with migration support.

Node types:
- Document
- Chunk
- Entity
- Claim
- Inference
- Investigation
- Source

Relationship types:
- CONTAINS
- MENTIONED_IN
- RELATES_TO
- SUPPORTS
- CONTRADICTS
- DERIVED_FROM
- INVESTIGATED_BY
- CITED_BY

Acceptance criteria:
- Constraints and indexes exist.
- Migration runner exists.
- Rollback strategy is documented.
- Smoke test creates and deletes sample graph safely.

Required handoff metadata:
changed_files, migration_ids, constraints, indexes, tests_run, residual_risk.
EOF
)

GRAPH_WRITER=$(create_task "Implement distributed graph writer service" "oracle-graph" 1 "$NEO4J_SCHEMA" <<'EOF'
Goal:
Create a graph writer worker that consumes graph-write events and writes to Neo4j safely.

Scope:
- Consume graph write events from NATS.
- Batch writes where safe.
- Use MERGE/idempotent writes.
- Track provenance.
- Handle retries without duplicate graph objects.

Acceptance criteria:
- Sample parsed/chunked/extracted document becomes Document/Chunk/Entity graph.
- Duplicate events do not create duplicate nodes.
- Failed graph writes are retried or dead-lettered.
- Tests cover idempotency.

Required handoff metadata:
changed_files, subjects_used, batch_strategy, tests_run, residual_risk.
EOF
)

hermes kanban link "$DIST_INGEST" "$GRAPH_WRITER"

ENTITY_RESOLUTION=$(create_task "Implement entity resolution and deduplication" "oracle-graph" 2 "$GRAPH_WRITER" <<'EOF'
Goal:
Merge duplicate entities across documents and chunks.

Scope:
- Canonical entity IDs.
- Alias handling.
- Confidence thresholds.
- Human-reviewable uncertain merges.
- Provenance-preserving merge strategy.

Acceptance criteria:
- Same entity mentioned in multiple chunks links to one canonical Entity.
- Ambiguous entities are not aggressively merged.
- Resolution decisions are explainable.
- Tests cover exact, fuzzy, alias, and ambiguous cases.

Required handoff metadata:
changed_files, resolution_strategy, tests_run, residual_risk.
EOF
)

GDS=$(create_task "Integrate Neo4j GDS algorithms" "oracle-graph" 2 "$ENTITY_RESOLUTION" <<'EOF'
Goal:
Add graph analytics for investigation support.

Scope:
- Named graph projections.
- PageRank.
- Louvain/community detection.
- Basic centrality queries.
- Store algorithm outputs on graph nodes.

Acceptance criteria:
- Sample graph projection works.
- PageRank results are stored and queryable.
- Louvain communities are stored and queryable.
- Tests verify expected behavior on a known graph.

Required handoff metadata:
changed_files, algorithms, sample_results, tests_run, residual_risk.
EOF
)

GRAPH_EXPORT=$(create_task "Implement graph export for visualization" "oracle-graph" 2 "$GDS" <<'EOF'
Goal:
Export ORACLE graph data to frontend-friendly JSON.

Scope:
- Export subgraphs by investigation, entity, claim, document, and time range.
- Include node/edge types, labels, weights, provenance, and GDS scores.
- Keep export size bounded for browser rendering.

Acceptance criteria:
- JSON works for 3d-force-graph.
- Large graph exports are paginated or filtered.
- Tests validate export shape.

Required handoff metadata:
changed_files, export_schema, tests_run, residual_risk.
EOF
)

LANGGRAPH=$(create_task "Implement swarm LangGraph orchestrator state" "oracle-agent" 2 "$POSTGRES_CHECKPOINT" <<'EOF'
Goal:
Implement the core LangGraph InvestigationState for distributed ORACLE.

Scope:
- InvestigationState with plan, tasks, evidence, tool results, hypotheses, claims, citations, provenance references, and worker task IDs.
- PostgreSQL checkpointing.
- Pause/resume.
- Multi-investigation thread IDs.

Acceptance criteria:
- Smoke graph starts, checkpoints, resumes, and completes.
- State can reference graph/vector/provenance IDs.
- Multiple investigations can run without state collision.

Required handoff metadata:
changed_files, state_fields, checkpoint_tests, residual_risk.
EOF
)

hermes kanban link "$NATS_PROTOCOL" "$LANGGRAPH"

AGENT_NATS=$(create_task "Refactor agent nodes to publish distributed tasks via NATS" "oracle-agent" 2 "$LANGGRAPH" <<'EOF'
Goal:
Make LangGraph agent nodes dispatch work to NATS-backed workers instead of doing everything inline.

Scope:
- Publish investigation subtasks.
- Await correlated results.
- Handle timeout/failure/retry.
- Store task state in checkpoint.
- Preserve ability to run selected tools locally for debugging if useful.

Acceptance criteria:
- Agent can publish a task and receive a correlated result.
- Timeout and worker failure are handled.
- Checkpoint resume does not lose in-flight task state.
- Tests cover success, timeout, retry, and failure.

Required handoff metadata:
changed_files, subjects_used, result_protocol, tests_run, residual_risk.
EOF
)

hermes kanban link "$WORKER_POOL" "$AGENT_NATS"

TOOL_REGISTRY=$(create_task "Implement distributed tool registry" "oracle-agent" 2 "$LANGGRAPH" <<'EOF'
Goal:
Create ORACLE's tool registry for graph, vector, entity, web, model, and reasoning tools.

Tools:
- graph_search
- vector_search
- entity_lookup
- claim_trace
- source_fetch
- contradiction_check
- model_call
- report_note

Acceptance criteria:
- Tools have typed inputs/outputs.
- Tools can be called from LangGraph nodes.
- Tool failures are structured.
- Tests cover each tool with mocks or sample services.

Required handoff metadata:
changed_files, tool_list, schemas, tests_run, residual_risk.
EOF
)

MODEL_ROUTER=$(create_task "Integrate ORACLE model router with LiteLLM" "oracle-agent" 2 "$LITELLM" <<'EOF'
Goal:
Build a task-aware model router on top of LiteLLM.

Scope:
- Classify tasks: complex reasoning, summarization, source criticism, extraction assistance, report writing, numerical/statistical reasoning.
- Route to LiteLLM aliases.
- Apply fallback and retry.
- Track latency, failures, and token usage if available.

Acceptance criteria:
- Each task class maps to a model alias.
- Provider failure falls back cleanly.
- Rate limit errors back off.
- Tests mock provider failures.

Required handoff metadata:
changed_files, routing_table, fallback_policy, tests_run, residual_risk.
EOF
)

SPECIALISTS=$(create_task "Implement specialist investigation agents" "oracle-agent" 2 "$TOOL_REGISTRY" <<'EOF'
Goal:
Implement the specialist agents used by the investigation orchestrator.

Agents:
- SourceCritic
- Historian
- Statistician
- DevilsAdvocate
- PatternDetector
- ReportWriter

Acceptance criteria:
- Each specialist has a clear role prompt and tool permissions.
- Specialists produce structured outputs.
- Outputs include evidence/provenance references.
- Tests cover at least one successful run per specialist.

Required handoff metadata:
changed_files, specialist_list, output_schemas, tests_run, residual_risk.
EOF
)

hermes kanban link "$MODEL_ROUTER" "$SPECIALISTS"
hermes kanban link "$AGENT_NATS" "$SPECIALISTS"

HYPOTHESIS=$(create_task "Implement hypothesis and contradiction management" "oracle-agent" 2 "$SPECIALISTS" <<'EOF'
Goal:
Track hypotheses, evidence, contradictions, and confidence over long-running investigations.

Scope:
- Hypothesis objects.
- Supporting/opposing evidence.
- Confidence updates.
- Contradiction detection.
- Links to graph provenance.

Acceptance criteria:
- Hypotheses can be created, updated, rejected, merged, and cited.
- Contradictions are represented in state and graph.
- Tests cover lifecycle.

Required handoff metadata:
changed_files, schema, tests_run, residual_risk.
EOF
)

TUI=$(create_task "Build Textual TUI for swarm investigations" "oracle-ui" 3 "$LANGGRAPH" <<'EOF'
Goal:
Build the terminal UI for controlling and observing ORACLE investigations.

Panels:
- Investigation list
- Current plan
- Running workers
- Evidence feed
- Hypotheses
- Graph/query panel
- Logs/events
- Command input

Acceptance criteria:
- TUI can start/pause/resume an investigation.
- TUI shows worker and task status.
- TUI can query evidence and graph summaries.
- Keyboard navigation works.

Required handoff metadata:
changed_files, commands, screenshots_or_notes, tests_run, residual_risk.
EOF
)

hermes kanban link "$WORKER_POOL" "$TUI"
hermes kanban link "$AGENT_NATS" "$TUI"

VIS=$(create_task "Build FastAPI graph visualization backend" "oracle-ui" 3 "$GRAPH_EXPORT" <<'EOF'
Goal:
Build visualization backend for knowledge graph and reasoning graph.

Scope:
- FastAPI endpoints for graph export.
- Investigation graph endpoint.
- Entity neighborhood endpoint.
- Claim provenance endpoint.
- Frontend-compatible 3d-force-graph JSON.

Acceptance criteria:
- API serves graph JSON.
- Large graphs are filterable.
- Basic browser view can load sample graph.
- Tests cover endpoints.

Required handoff metadata:
changed_files, endpoints, sample_payloads, tests_run, residual_risk.
EOF
)

REPORTS=$(create_task "Build report generation system" "oracle-reports" 3 "$HYPOTHESIS" <<'EOF'
Goal:
Generate cited investigation reports from ORACLE state and graph provenance.

Formats:
- Markdown
- HTML
- PDF
- DOCX if practical

Acceptance criteria:
- Report includes claims, evidence, citations, contradictions, and confidence notes.
- Every major claim links back to source chunks/provenance.
- Markdown and HTML export work.
- PDF/DOCX export either works or has a documented fallback.

Required handoff metadata:
changed_files, templates, export_formats, tests_run, residual_risk.
EOF
)

hermes kanban link "$GRAPH_EXPORT" "$REPORTS"

OBSERVABILITY=$(create_task "Implement monitoring and observability for swarm" "oracle-architect" 3 "$WORKER_POOL" <<'EOF'
Goal:
Add observability for distributed ORACLE operation.

Scope:
- Metrics for workers, queues, ingestion throughput, extraction throughput, embedding throughput, graph writes, model calls, failures, retries, and GPU/VRAM.
- Structured logs with investigation_id and worker_id.
- Health endpoints.
- Basic dashboard or docs for metrics.

Acceptance criteria:
- Metrics exist for critical services.
- Logs can trace one document through the pipeline.
- Failed tasks are visible.
- Worker health is visible.

Required handoff metadata:
changed_files, metrics, log_fields, dashboard_notes, residual_risk.
EOF
)

SECURITY=$(create_task "Implement security hardening baseline" "oracle-architect" 4 "$INFRA_COMPOSE" <<'EOF'
Goal:
Apply a practical security baseline for the distributed system.

Scope:
- Secrets management via .env or secret files.
- No secrets in logs.
- Service auth where supported.
- Network exposure minimized.
- Document remote worker connection requirements.
- Basic threat checklist.

Acceptance criteria:
- .env.example has placeholders only.
- Actual secrets are gitignored.
- Remote worker docs do not expose credentials.
- Services are not unnecessarily public.

Required handoff metadata:
changed_files, secrets_policy, exposed_ports, residual_risk.
EOF
)

E2E=$(create_task "Run full-scale distributed E2E validation" "oracle-qa" 4 "$REPORTS" <<'EOF'
Goal:
Validate the full ORACLE swarm flow end-to-end.

Flow:
- Start infrastructure.
- Start multiple workers.
- Ingest sample corpus through NATS.
- Write Qdrant vectors.
- Write Neo4j graph.
- Run investigation through LangGraph + PostgreSQL.
- Use LiteLLM model routing.
- Generate cited report.
- Visualize graph.

Acceptance criteria:
- E2E test is scripted.
- At least 2 workers participate.
- No data loss in sample corpus.
- Failed worker recovery is tested.
- Report contains citations/provenance.
- Validation report is written.

Required handoff metadata:
changed_files, commands_run, pass_fail, metrics, bugs_found, residual_risk.
EOF
)

hermes kanban link "$DIST_INGEST" "$E2E"
hermes kanban link "$GRAPH_WRITER" "$E2E"
hermes kanban link "$VIS" "$E2E"
hermes kanban link "$OBSERVABILITY" "$E2E"
hermes kanban link "$SECURITY" "$E2E"

DOCS=$(create_task "Write full-scale user and developer docs" "oracle-docs" 4 "$E2E" <<'EOF'
Goal:
Create docs for installing, operating, debugging, and extending full-scale ORACLE.

Docs:
- README
- install guide
- distributed worker guide
- environment variables
- architecture overview
- troubleshooting
- development guide
- E2E validation guide

Acceptance criteria:
- Fresh install path is documented.
- Worker setup path is documented.
- Common failures are documented.
- Commands are copy-pasteable.

Required handoff metadata:
changed_files, docs_written, gaps, residual_risk.
EOF
)

create_triage "Plan production deployment automation" "oracle-architect" 5 <<'EOF'
Future hardening task after local swarm E2E passes.
Use deployment automation docs to create CI/CD, rollback, staging/production deployment, and release process.
EOF

create_triage "Plan disaster recovery and backup system" "oracle-architect" 5 <<'EOF'
Future hardening task after storage schemas stabilize.
Use disaster recovery docs to design backups for PostgreSQL, Neo4j, Qdrant, config, corpus, and logs.
EOF

create_triage "Plan multi-machine remote worker rollout" "oracle-architect" 5 <<'EOF'
Future expansion task after local multi-worker E2E passes.
Define how friends' GPUs or remote machines connect securely to NATS, LiteLLM, Neo4j, Qdrant, and PostgreSQL.
EOF

echo
echo "Seed complete."
echo "Now go to the dashboard, click REFRESH, set Tenant = oracle, and click NUDGE DISPATCHER."
echo
hermes kanban list --tenant oracle
