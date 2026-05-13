# ORACLE Security Baseline

**Version:** 1.0
**Date:** 2026-05-13
**Status:** Baseline security requirements and hardening checklist

## 1. Secrets Management

### Policy
- All secrets live in `.env` (gitignored) or external secret files
- `.env.example` contains placeholders only — empty strings or `change_me_...` values
- Never commit actual API keys, passwords, or tokens
- Never pass secrets via command-line arguments
- Secrets are injected into containers via `docker-compose.yml` environment variable references (`${VAR:}` syntax)
- LiteLLM master key (`LITELLM_MASTER_KEY`) should be set to a strong random string

### Current secrets inventory

| Variable | Service | Purpose |
|---|---|---|
| `POSTGRES_PASSWORD` | PostgreSQL | Database auth |
| `NEO4J_PASSWORD` | Neo4j | Graph DB auth |
| `NATS_AUTH_TOKEN` | NATS JetStream | Message bus auth |
| `QDRANT_API_KEY` | Qdrant | Vector DB auth |
| `GROQ_API_KEY` | LiteLLM | Groq provider key |
| `GOOGLE_API_KEY` | LiteLLM | Gemini provider key |
| `OPENROUTER_API_KEY` | LiteLLM | OpenRouter provider key |
| `LITELLM_MASTER_KEY` | LiteLLM | Gateway admin key |

### Generating secrets

```bash
# Strong random password (for DBs)
openssl rand -base64 32

# LiteLLM master key
openssl rand -hex 32

# NATS auth token
openssl rand -hex 16
```

## 2. Secrets in Logs

### Audit result: PASS
- `oracle/config.py` logs only static identifiers (`groq_api_key_missing`, `config_loaded`, etc.)
- No API key values, passwords, or tokens are written to log output
- Log messages use structured logging with non-sensitive parameters only

## 3. Service Authentication

| Service | Auth mechanism | Status |
|---|---|---|
| PostgreSQL | Password (`POSTGRES_PASSWORD`) | Enforced by image |
| NATS JetStream | Token (`NATS_AUTH_TOKEN`) | Configured via `--auth` flag |
| Neo4j | Password (`NEO4J_PASSWORD`) | Enforced by image |
| Qdrant | API key (`QDRANT_API_KEY`) | Configurable via env var |
| LiteLLM | Master key (`LITELLM_MASTER_KEY`) | Set in config.yaml |
| TEI embedding | None (local, internal only) | Acceptable |
| GLiNER | None (local, internal only) | Acceptable |

## 4. Network Exposure

### Port bindings (all localhost by default)

| Service | Host binding | Port | Purpose |
|---|---|---|---|
| PostgreSQL | 127.0.0.1:15432 | Internal DB | Local debugging/inspection |
| NATS client | 127.0.0.1:4222 | Message bus | Local debugging/inspection |
| NATS monitor | 127.0.0.1:8222 | Monitoring | Local debugging |
| NATS route | 0.0.0.0:6222 | Clustering | Required for future swarm nodes |
| LiteLLM | 127.0.0.1:4000 | LLM proxy | Local debugging |
| Neo4j browser | 127.0.0.1:17474 | Web UI | Local debugging |
| Neo4j Bolt | 127.0.0.1:17687 | Protocol | Local debugging |
| Qdrant HTTP | 127.0.0.1:16333 | REST API | Local debugging |
| Qdrant gRPC | 127.0.0.1:16334 | gRPC API | Local debugging |

### Design decision
All ports except the NATS route port (6222, needed for future cluster routing) are bound to `127.0.0.1`. This means:
- Services are accessible from the host machine but not from other machines on the network
- Inter-container communication uses the `oracle-swarm` Docker bridge network (no host port exposure needed)
- To expose services for remote access, use SSH port forwarding or reverse proxy with TLS

## 5. Remote Worker Connection Requirements

When running Hermes Agent workers on remote nodes that need to communicate with ORACLE services:

### Minimal requirements
1. **SSH tunnel** — the primary recommended method
   ```bash
   ssh -L 15432:localhost:15432 -L 4222:localhost:4222 -L 4000:localhost:4000 user@oracle-host
   ```

2. **NATS cluster routing** — for multi-host swarm mode
   - NATS route port (6222) is the only port exposed to `0.0.0.0`
   - Remote nodes join as NATS cluster members using their own auth tokens
   - Configure `NATS_AUTH_TOKEN` to be unique per cluster member

3. **LiteLLM remote access** — if remote agents need LLM routing
   - Set `LITELLM_MASTER_KEY` for authentication
   - Use HTTPS reverse proxy (nginx/caddy) in front of LiteLLM
   - Never expose LiteLLM directly on the internet without auth + TLS

### Do NOT
- Do not put credentials in `docker-compose.yml` directly
- Do not expose database ports (PostgreSQL 15432, Neo4j 17687, Qdrant 16333) to `0.0.0.0`
- Do not write credentials in documentation, runbooks, or remote worker task bodies
- Do not NAT the NATS route port unless you have a specific swarm topology planned

### Credential distribution
- Remote workers receive their connection config via `.env` file or machine-specific config (`machine.yaml`)
- Each remote worker should have its own restricted credentials (read-only where possible)
- Rotate credentials immediately after offboarding a worker

## 6. Threat Checklist ORACLE threat checklist

| Threat | Likelihood | Impact | Current Mitigation | Residual Risk |
|---|---|---|---|---|
| Accidental .env commit | Low | Critical | .gitignore blocks .env and *.env.local | Medium — still possible with manual override |
| Secrets in Docker image | Low | Critical | .env not in Dockerfile, use docker-compose env | Low |
| Database port exposed to network | None | High | All ports bound to 127.0.0.1 | Low — requires intentional override |
| NATS unauthorized access | Low | High | NATS_AUTH_TOKEN configured | Medium — token is shared, not per-client |
| Qdrant unauthorized access | Low | High | QDRANT_API_KEY configurable | Low — bound to 127.0.0.1 |
| LiteLLM key exposure in logs | None | Critical | No key values in logging statements | Low |
| Unauthenticated GLiNER/TEI access | Low | Medium | Internal-only services, no host ports | Low |
| Docker daemon breakout | Very Low | Critical | Standard Docker isolation | Low — requires host compromise first |
| GPU privilege escalation | Low | Medium | GPU mutex file, container GPU access limited | Medium — GPU passthrough shares one device |

## 7. Residual Risk Summary

The main remaining risks are:

1. **Shared GPU** — GLiNER and TEI share one GPU device; a compromised container could interfere with the other (mitigated by Docker device passthrough limits, but not eliminated)
2. **Shared NATS token** — all clients use the same auth token; no per-client identity or ACLs yet
3. **No database TLS** — PostgreSQL and Neo4j communication within the Docker network is unencrypted (acceptable for localhost-only, but not for remote access)
4. **No LiteLLM TLS** — LiteLLM speaks HTTP on the internal network; reverse proxy needed for remote access
