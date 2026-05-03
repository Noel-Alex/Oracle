# ORACLE Deployment Automation

**Version:** 1.0  
**Date:** 2026-05-02  
**Status:** COMPREHENSIVE DEPLOYMENT AUTOMATION GUIDE  
**Purpose:** Complete deployment automation documentation for ORACLE system

---

## Table of Contents

1. [Deployment Automation Overview](#deployment-automation-overview)
2. [CI/CD Pipeline](#cicd-pipeline)
3. [Infrastructure as Code](#infrastructure-as-code)
4. [Automated Deployment](#automated-deployment)
5. [Configuration Management](#configuration-management)
6. [Testing Automation](#testing-automation)
7. [Rollback Procedures](#rollback-procedures)
8. [Deployment Monitoring](#deployment-monitoring)
9. [Deployment Best Practices](#deployment-best-practices)
10. [Deployment Checklist](#deployment-checklist)

---

## Deployment Automation Overview

### 1.1 Deployment Automation Purpose

**Purpose:** Automate ORACLE deployment to ensure consistency, reliability, and efficiency

**Deployment Automation Goals:**

1. **Consistency:** Ensure consistent deployments across environments
2. **Reliability:** Minimize deployment failures and downtime
3. **Efficiency:** Reduce deployment time and effort
4. **Repeatability:** Enable repeatable deployments
5. **Traceability:** Track deployment history and changes

### 1.2 Deployment Environments

**Environments:**

| Environment | Purpose | Access | Deployment Frequency |
|-------------|---------|--------|---------------------|
| **Development** | Development and testing | Developers | Daily |
| **Staging** | Pre-production testing | QA team | Weekly |
| **Production** | Production deployment | Operations | Monthly |

**Environment Configuration:**

| Configuration | Development | Staging | Production |
|---------------|-------------|---------|------------|
| **Neo4j Memory** | 4GB | 8GB | 8GB |
| **Qdrant Memory** | 2GB | 4GB | 4GB |
| **Ingestion Workers** | 2 | 4 | 4 |
| **Log Level** | DEBUG | INFO | WARNING |
| **Monitoring** | Basic | Full | Full |

---

## CI/CD Pipeline

### 2.1 CI/CD Architecture

**CI/CD Stack:**

```
Git Repository
├── GitHub Actions (CI)
│   ├── Build
│   ├── Test
│   ├── Package
│   └── Deploy to Development
├── GitLab CI (CD)
│   ├── Deploy to Staging
│   ├── Deploy to Production
│   └── Rollback
└── ArgoCD (GitOps)
    ├── Sync to Development
    ├── Sync to Staging
    └── Sync to Production
```

### 2.2 GitHub Actions Configuration

**GitHub Actions Workflow:**

```yaml
# .github/workflows/ci.yml
name: CI

on:
  push:
    branches: [ main, develop ]
  pull_request:
    branches: [ main ]

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      
      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.11'
      
      - name: Install dependencies
        run: |
          pip install uv
          uv sync
      
      - name: Run tests
        run: |
          uv run pytest tests/
      
      - name: Build package
        run: |
          uv build
      
      - name: Upload artifact
        uses: actions/upload-artifact@v3
        with:
          name: oracle-package
          path: dist/
```

**GitHub Actions Deployment:**

```yaml
# .github/workflows/deploy-development.yml
name: Deploy to Development

on:
  push:
    branches: [ develop ]

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      
      - name: Deploy to Development
        run: |
          ansible-playbook -i inventory/development deploy.yml
```

### 2.3 GitLab CI Configuration

**GitLab CI Pipeline:**

```yaml
# .gitlab-ci.yml
stages:
  - build
  - test
  - deploy-staging
  - deploy-production

build:
  stage: build
  script:
    - pip install uv
    - uv sync
    - uv build
  artifacts:
    paths:
      - dist/

test:
  stage: test
  script:
    - uv run pytest tests/
  dependencies:
    - build

deploy-staging:
  stage: deploy-staging
  script:
    - ansible-playbook -i inventory/staging deploy.yml
  only:
    - main
  when: manual

deploy-production:
  stage: deploy-production
  script:
    - ansible-playbook -i inventory/production deploy.yml
  only:
    - tags
  when: manual
```

---

## Infrastructure as Code

### 3.1 Docker Compose Configuration

**Docker Compose File:**

```yaml
# docker-compose.yml
version: '3.8'

services:
  neo4j:
    image: neo4j:5.26-community
    container_name: oracle_neo4j
    restart: unless-stopped
    ports:
      - "7474:7474"
      - "7687:7687"
    environment:
      NEO4J_AUTH: "neo4j/${NEO4J_PASSWORD}"
      NEO4J_PLUGINS: '["graph-data-science", "apoc"]'
      NEO4J_dbms_memory_heap_max__size: "8G"
      NEO4J_dbms_memory_pagecache_size: "4G"
    volumes:
      - ${ORACLE_DATA_DIR}/neo4j/data:/data
      - ${ORACLE_DATA_DIR}/neo4j/logs:/logs
      - ${ORACLE_DATA_DIR}/neo4j/plugins:/plugins
    healthcheck:
      test: ["CMD", "cypher-shell", "-u", "neo4j", "-p", "${NEO4J_PASSWORD}", "RETURN 1"]
      interval: 30s
      timeout: 10s
      retries: 5

  qdrant:
    image: qdrant/qdrant:latest
    container_name: oracle_qdrant
    restart: unless-stopped
    ports:
      - "6333:6333"
      - "6334:6334"
    volumes:
      - ${ORACLE_DATA_DIR}/qdrant:/qdrant/storage
    environment:
      QDRANT__SERVICE__GRPC_PORT: "6334"
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:6333/healthz"]
      interval: 30s
      timeout: 10s
      retries: 5

  oracle:
    build: .
    container_name: oracle
    restart: unless-stopped
    ports:
      - "8000:8000"
    environment:
      - NEO4J_URI=bolt://neo4j:7687
      - NEO4J_USERNAME=neo4j
      - NEO4J_PASSWORD=${NEO4J_PASSWORD}
      - QDRANT_HOST=qdrant
      - QDRANT_PORT=6333
    volumes:
      - ${ORACLE_DATA_DIR}:/oracle/data
      - ${ORACLE_CORPUS_DIR}:/oracle/corpus
      - ${ORACLE_INVESTIGATIONS_DIR}:/oracle/investigations
    depends_on:
      neo4j:
        condition: service_healthy
      qdrant:
        condition: service_healthy
```

### 3.2 Ansible Configuration

**Ansible Playbook:**

```yaml
# deploy.yml
---
- name: Deploy ORACLE
  hosts: all
  become: yes
  vars:
    oracle_user: oracle
    oracle_dir: /oracle
    oracle_data_dir: /oracle/data
    oracle_corpus_dir: /oracle/corpus
    oracle_investigations_dir: /oracle/investigations
    neo4j_password: "{{ vault_neo4j_password }}"

  tasks:
    - name: Create oracle user
      user:
        name: "{{ oracle_user }}"
        shell: /bin/bash
        system: yes

    - name: Create oracle directories
      file:
        path: "{{ item }}"
        state: directory
        owner: "{{ oracle_user }}"
        group: "{{ oracle_user }}"
        mode: '0750'
      loop:
        - "{{ oracle_dir }}"
        - "{{ oracle_data_dir }}"
        - "{{ oracle_corpus_dir }}"
        - "{{ oracle_investigations_dir }}"
        - "{{ oracle_data_dir }}/neo4j"
        - "{{ oracle_data_dir }}/qdrant"
        - "{{ oracle_data_dir }}/sqlite"

    - name: Copy docker-compose.yml
      copy:
        src: docker-compose.yml
        dest: "{{ oracle_dir }}/docker-compose.yml"
        owner: "{{ oracle_user }}"
        group: "{{ oracle_user }}"
        mode: '0640'

    - name: Copy .env file
      copy:
        src: .env
        dest: "{{ oracle_dir }}/.env"
        owner: "{{ oracle_user }}"
        group: "{{ oracle_user }}"
        mode: '0600'

    - name: Start services
      docker_compose:
        project_src: "{{ oracle_dir }}"
        state: present

    - name: Wait for services to be healthy
      wait_for:
        timeout: 300
```

**Ansible Inventory:**

```ini
# inventory/development
[development]
localhost ansible_connection=local

[development:vars]
ansible_python_interpreter=/usr/bin/python3
```

```ini
# inventory/staging
[staging]
staging.example.com ansible_user=oracle

[staging:vars]
ansible_python_interpreter=/usr/bin/python3
```

```ini
# inventory/production
[production]
production.example.com ansible_user=oracle

[production:vars]
ansible_python_interpreter=/usr/bin/python3
```

---

## Automated Deployment

### 4.1 Deployment Script

**Deployment Script:**

```bash
#!/bin/bash
# deploy.sh

set -euo pipefail

ENVIRONMENT=${1:-development}
VERSION=${2:-latest}

echo "Deploying ORACLE to ${ENVIRONMENT} (version: ${VERSION})"

# Check environment
if [[ ! -f "inventory/${ENVIRONMENT}" ]]; then
    echo "Error: Environment ${ENVIRONMENT} not found"
    exit 1
fi

# Run pre-deployment checks
echo "Running pre-deployment checks..."
ansible-playbook -i "inventory/${ENVIRONMENT}" pre-deploy-checks.yml

# Backup current deployment
echo "Backing up current deployment..."
ansible-playbook -i "inventory/${ENVIRONMENT}" backup.yml

# Deploy new version
echo "Deploying new version..."
ansible-playbook -i "inventory/${ENVIRONMENT}" deploy.yml \
  -e "version=${VERSION}"

# Run post-deployment tests
echo "Running post-deployment tests..."
ansible-playbook -i "inventory/${ENVIRONMENT}" post-deploy-tests.yml

# Verify deployment
echo "Verifying deployment..."
ansible-playbook -i "inventory/${ENVIRONMENT}" verify-deployment.yml

echo "Deployment complete!"
```

### 4.2 Pre-Deployment Checks

**Pre-Deployment Checks Playbook:**

```yaml
# pre-deploy-checks.yml
---
- name: Pre-deployment checks
  hosts: all
  become: yes
  tasks:
    - name: Check disk space
      shell: df -h /oracle | awk 'NR==2 {print $4}' | sed 's/G//'
      register: disk_space
      failed_when: disk_space.stdout|int < 100

    - name: Check memory
      shell: free -m | awk 'NR==2 {print $7}'
      register: available_memory
      failed_when: available_memory.stdout|int < 8000

    - name: Check Docker
      command: docker --version
      register: docker_version
      failed_when: docker_version.rc != 0

    - name: Check Docker Compose
      command: docker compose version
      register: docker_compose_version
      failed_when: docker_compose_version.rc != 0
```

### 4.3 Post-Deployment Tests

**Post-Deployment Tests Playbook:**

```yaml
# post-deploy-tests.yml
---
- name: Post-deployment tests
  hosts: all
  become: yes
  tasks:
    - name: Check Neo4j health
      uri:
        url: http://localhost:7474
        method: GET
        status_code: 200
      register: neo4j_health
      until: neo4j_health.status == 200
      retries: 10
      delay: 5

    - name: Check Qdrant health
      uri:
        url: http://localhost:6333/healthz
        method: GET
        status_code: 200
      register: qdrant_health
      until: qdrant_health.status == 200
      retries: 10
      delay: 5

    - name: Check Oracle service
      uri:
        url: http://localhost:8000/health
        method: GET
        status_code: 200
      register: oracle_health
      until: oracle_health.status == 200
      retries: 10
      delay: 5
```

---

## Configuration Management

### 5.1 Configuration Files

**Environment Configuration:**

```bash
# .env.development
ORACLE_ROOT=/oracle
ORACLE_DATA_DIR=/oracle/data
ORACLE_CORPUS_DIR=/oracle/corpus
ORACLE_INVESTIGATIONS_DIR=/oracle/investigations

NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=dev_password

QDRANT_HOST=localhost
QDRANT_PORT=6333

LOG_LEVEL=DEBUG
INGESTION_WORKERS=2
```

```bash
# .env.staging
ORACLE_ROOT=/oracle
ORACLE_DATA_DIR=/oracle/data
ORACLE_CORPUS_DIR=/oracle/corpus
ORACLE_INVESTIGATIONS_DIR=/oracle/investigations

NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=staging_password

QDRANT_HOST=localhost
QDRANT_PORT=6333

LOG_LEVEL=INFO
INGESTION_WORKERS=4
```

```bash
# .env.production
ORACLE_ROOT=/oracle
ORACLE_DATA_DIR=/oracle/data
ORACLE_CORPUS_DIR=/oracle/corpus
ORACLE_INVESTIGATIONS_DIR=/oracle/investigations

NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=prod_password

QDRANT_HOST=localhost
QDRANT_PORT=6333

LOG_LEVEL=WARNING
INGESTION_WORKERS=4
```

### 5.2 Secrets Management

**Vault Configuration:**

```bash
# HashiCorp Vault
vault kv put secret/oracle/neo4j password="prod_password"
vault kv put secret/oracle/qdrant password="prod_password"
vault kv put secret/oracle/api_keys anthropic="sk-ant-..." google="..."
```

**Ansible Vault:**

```bash
# Create encrypted vault file
ansible-vault create vault.yml

# Edit encrypted vault file
ansible-vault edit vault.yml

# Use encrypted vault in playbook
ansible-playbook -i inventory/production deploy.yml --ask-vault-pass
```

---

## Testing Automation

### 6.1 Unit Tests

**Unit Test Configuration:**

```python
# tests/test_ingestion.py
import pytest
from oracle.ingestion.parser import DocumentParser

def test_parser_initialization():
    parser = DocumentParser()
    assert parser is not None

def test_parse_pdf():
    parser = DocumentParser()
    result = parser.parse(Path("test.pdf"))
    assert result.file_type == "pdf"
    assert len(result.markdown_content) > 0
```

**Run Unit Tests:**

```bash
# Run all tests
uv run pytest tests/

# Run specific test
uv run pytest tests/test_ingestion.py::test_parse_pdf

# Run with coverage
uv run pytest tests/ --cov=oracle --cov-report=html
```

### 6.2 Integration Tests

**Integration Test Configuration:**

```python
# tests/integration/test_graph.py
import pytest
from oracle.graph.neo4j_client import Neo4jClient

@pytest.fixture
def neo4j_client():
    client = Neo4jClient(
        uri="bolt://localhost:7687",
        username="neo4j",
        password="test_password"
    )
    yield client
    client.close()

def test_create_entity(neo4j_client):
    result = neo4j_client.create_entity(
        normalized="John Doe",
        type="PERSON"
    )
    assert result is not None
```

**Run Integration Tests:**

```bash
# Run integration tests
uv run pytest tests/integration/

# Run with Docker Compose
docker compose up -d
uv run pytest tests/integration/
docker compose down
```

### 6.3 End-to-End Tests

**End-to-End Test Configuration:**

```python
# tests/e2e/test_investigation.py
import pytest
from oracle.agents.orchestrator import InvestigationOrchestrator

@pytest.fixture
def orchestrator():
    orchestrator = InvestigationOrchestrator()
    yield orchestrator
    orchestrator.cleanup()

def test_investigation(orchestrator):
    result = orchestrator.start_investigation(
        question="Test question",
        model="claude"
    )
    assert result.investigation_id is not None
    assert result.status == "researching"
```

**Run End-to-End Tests:**

```bash
# Run end-to-end tests
uv run pytest tests/e2e/

# Run with staging environment
ENVIRONMENT=staging uv run pytest tests/e2e/
```

---

## Rollback Procedures

### 7.1 Rollback Script

**Rollback Script:**

```bash
#!/bin/bash
# rollback.sh

set -euo pipefail

ENVIRONMENT=${1:-production}
BACKUP_VERSION=${2:-latest}

echo "Rolling back ORACLE in ${ENVIRONMENT} to ${BACKUP_VERSION}"

# Stop current deployment
echo "Stopping current deployment..."
ansible-playbook -i "inventory/${ENVIRONMENT}" stop.yml

# Restore from backup
echo "Restoring from backup..."
ansible-playbook -i "inventory/${ENVIRONMENT}" restore.yml \
  -e "backup_version=${BACKUP_VERSION}"

# Start services
echo "Starting services..."
ansible-playbook -i "inventory/${ENVIRONMENT}" start.yml

# Verify rollback
echo "Verifying rollback..."
ansible-playbook -i "inventory/${ENVIRONMENT}" verify-deployment.yml

echo "Rollback complete!"
```

### 7.2 Backup Strategy

**Backup Script:**

```bash
#!/bin/bash
# backup.sh

set -euo pipefail

ENVIRONMENT=${1:-production}
BACKUP_DIR="/backups/oracle/${ENVIRONMENT}"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)

echo "Backing up ORACLE in ${ENVIRONMENT}..."

# Create backup directory
mkdir -p "${BACKUP_DIR}/${TIMESTAMP}"

# Backup Neo4j
echo "Backing up Neo4j..."
docker exec oracle_neo4j neo4j-admin database dump neo4j \
  --to="/backup/neo4j-${TIMESTAMP}.dump"

# Backup Qdrant
echo "Backing up Qdrant..."
docker exec oracle_qdrant tar -czf "/backup/qdrant-${TIMESTAMP}.tar.gz" /qdrant/storage

# Backup SQLite
echo "Backing up SQLite..."
tar -czf "${BACKUP_DIR}/${TIMESTAMP}/sqlite-${TIMESTAMP}.tar.gz" \
  /oracle/data/sqlite

# Backup configuration
echo "Backing up configuration..."
tar -czf "${BACKUP_DIR}/${TIMESTAMP}/config-${TIMESTAMP}.tar.gz" \
  /oracle/.env /oracle/docker-compose.yml

# Clean old backups (keep last 7 days)
echo "Cleaning old backups..."
find "${BACKUP_DIR}" -type d -mtime +7 -exec rm -rf {} \;

echo "Backup complete: ${BACKUP_DIR}/${TIMESTAMP}"
```

---

## Deployment Monitoring

### 8.1 Deployment Metrics

**Deployment Metrics:**

| Metric | Description | Target |
|--------|-------------|--------|
| **Deployment Time** | Time to complete deployment | <30 minutes |
| **Deployment Success Rate** | Percentage of successful deployments | >95% |
| **Rollback Rate** | Percentage of rollbacks | <5% |
| **Downtime** | Time system is unavailable | <5 minutes |
| **Error Rate** | Percentage of errors during deployment | <1% |

### 8.2 Deployment Monitoring

**Monitoring Deployment:**

```bash
# Monitor deployment logs
docker compose logs -f

# Monitor service health
watch -n 5 'curl -s http://localhost:8000/health | jq'

# Monitor system resources
htop

# Monitor database connections
docker exec oracle_neo4j cypher-shell -u neo4j -p password \
  "SHOW DATABASES"
```

---

## Deployment Best Practices

### 9.1 Deployment Best Practices

**Best Practices:**

| Practice | Description | Implementation |
|----------|-------------|----------------|
| **Version Control** | Use version control for all code and configuration | Git |
| **Automated Testing** | Run automated tests before deployment | CI/CD pipeline |
| **Blue-Green Deployment** | Use blue-green deployment for zero downtime | Docker Compose |
| **Canary Deployment** | Deploy to subset of users first | Feature flags |
| **Rollback Plan** | Have rollback plan ready | Backup and restore |
| **Monitoring** | Monitor deployment in real-time | Prometheus, Grafana |
| **Documentation** | Document deployment procedures | This guide |
| **Communication** | Communicate deployment to stakeholders | Email, Slack |

### 9.2 Deployment Anti-Patterns

**Anti-Patterns to Avoid:**

| Anti-Pattern | Why to Avoid | Alternative |
|--------------|--------------|-------------|
| **Manual Deployment** | Error-prone, inconsistent | Automated deployment |
| **Direct Production Changes** | Risky, no testing | Staging environment |
| **No Rollback Plan** | Can't recover from failures | Backup and rollback |
| **No Monitoring** | Can't detect issues | Real-time monitoring |
| **No Testing** | Deploy broken code | Automated testing |
| **No Documentation** | Can't repeat deployment | Comprehensive documentation |

---

## Deployment Checklist

### 10.1 Pre-Deployment Checklist

- [ ] Review changes
- [ ] Run automated tests
- [ ] Review test results
- [ ] Update documentation
- [ ] Create backup
- [ ] Notify stakeholders
- [ ] Schedule deployment window
- [ ] Prepare rollback plan

### 10.2 Deployment Checklist

- [ ] Run pre-deployment checks
- [ ] Deploy to staging
- [ ] Run post-deployment tests
- [ ] Verify deployment
- [ ] Monitor deployment
- [ ] Deploy to production
- [ ] Run post-deployment tests
- [ ] Verify deployment
- [ ] Monitor deployment

### 10.3 Post-Deployment Checklist

- [ ] Verify system health
- [ ] Monitor metrics
- [ ] Review logs
- [ ] Update documentation
- [ ] Notify stakeholders
- [ ] Document lessons learned
- [ ] Update deployment procedures

---

**Document Status:** ✅ COMPLETE  
**Last Updated:** 2026-05-02  
**Next Review:** After Phase 0 implementation
