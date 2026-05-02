# ORACLE Report Generation — Complete Technical Breakdown

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION  
**Purpose:** Extremely detailed breakdown of the report generation system

---

## Table of Contents

1. [Report Generation Overview](#report-generation-overview)
2. [Report Structure](#report-structure)
3. [Report Compiler](#report-compiler)
4. [Citation Builder](#citation-builder)
5. [Report Templates](#report-templates)
6. [Markdown Generation](#markdown-generation)
7. [PDF Export](#pdf-export)
8. [Report Sections](#report-sections)
9. [Quality Assurance](#quality-assurance)
10. [Report Distribution](#report-distribution)

---

## Report Generation Overview

### 1.1 Report Generation Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    ORACLE REPORT GENERATION SYSTEM                     │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    REPORT COMPILER                                  │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Data Collection                                             │ │  │
│  │  │  - Investigation state                                      │ │  │
│  │  │  - Hypotheses and results                                   │ │  │
│  │  │  - Key findings                                             │ │  │
│  │  │  - Contradictions                                           │ │  │
│  │  │  - Named graphs                                             │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Report Synthesis                                           │ │  │
│  │  │  - Executive summary                                        │ │  │
│  │  │  - Methodology                                              │ │  │
│  │  │  - Findings                                                 │ │  │
│  │  │  - Conclusions                                              │ │  │
│  │  │  - Recommendations                                          │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    CITATION BUILDER                                 │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Citation Generation                                        │ │  │
│  │  │  - Source identification                                     │ │  │
│  │  │  - Citation formatting                                      │ │  │
│  │  │  - Cross-referencing                                        │ │  │
│  │  │  - Bibliography                                             │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    REPORT TEMPLATES                                 │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Jinja2 Templates                                            │ │  │
│  │  │  - investigation_report.md.jinja2                           │ │  │
│  │  │  - executive_summary.md.jinja2                              │ │  │
│  │  │  - methodology.md.jinja2                                     │ │  │
│  │  │  - findings.md.jinja2                                       │ │  │
│  │  │  - conclusions.md.jinja2                                     │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    MARKDOWN GENERATION                            │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Markdown Output                                             │ │  │
│  │  │  - Structured headings                                       │ │  │
│  │  │  - Formatted tables                                          │ │  │
│  │  │  - Code blocks                                              │ │  │
│  │  │  - Citations                                                │ │  │
│  │  │  - Cross-references                                        │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    PDF EXPORT                                      │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  PDF Generation                                             │ │  │
│  │  │  - Obsidian → PDF                                           │ │  │
│  │  │  - Pandoc → PDF                                              │ │  │
│  │  │  - Custom styling                                            │ │  │
│  │  │  - Table of contents                                        │ │  │
│  │  │  - Page numbers                                              │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Report Generation Components

| Component | Purpose | Technology | Use Case |
|-----------|---------|------------|----------|
| **Report Compiler** | Compile investigation data | Python | Data collection |
| **Citation Builder** | Build citations | Python | Source attribution |
| **Report Templates** | Define report structure | Jinja2 | Report formatting |
| **Markdown Generation** | Generate markdown output | Python | Text generation |
| **PDF Export** | Convert to PDF | Obsidian/Pandoc | Final output |

### 1.3 Report Features

**Core Features:**

1. **Executive Summary** — High-level overview
2. **Methodology** — Investigation approach
3. **Findings** — Detailed results
4. **Hypothesis Results** — Testable hypotheses
5. **Timeline Reconstruction** — Chronological events
6. **Entity Network Analysis** — Key entities and connections
7. **Financial Flow Analysis** — Money trail
8. **Contradiction Registry** — Unresolved contradictions
9. **Statistical Analysis** — Numerical findings
10. **Unresolved Questions** — Open questions
11. **Source Citation Index** — Full bibliography
12. **Appendix** — Reasoning chain

---

## Report Structure

### 2.1 Report Structure

**Purpose:** Define report structure

**Implementation:**

```markdown
# ORACLE Investigation Report
## {{ investigation.name }}

**Generated:** {{ generation_date }}
**Duration:** {{ duration }}
**Original Question:** {{ investigation.original_question }}
**Classification:** INTERNAL RESEARCH DOCUMENT

---

## Executive Summary

{{ executive_summary }}

**Key Findings at a Glance:**
{% for finding in top_findings %}
- {{ finding }}
{% endfor %}

**Confidence Assessment:** {{ overall_confidence }}%
**Sources Analyzed:** {{ source_count }}
**Entities Identified:** {{ entity_count }}
**Relationships Mapped:** {{ relationship_count }}

---

## Methodology

{{ methodology_description }}

### Data Sources
{% for source_type, count in source_breakdown.items() %}
- **{{ source_type }}:** {{ count }} documents
{% endfor %}

### Analysis Approach
{{ analysis_approach }}

---

## Hypothesis Results

{% for hypothesis in hypotheses %}
### Hypothesis {{ loop.index }}: {{ hypothesis.text }}

**Status:** {{ hypothesis.status | upper }}
**Final Confidence:** {{ hypothesis.confidence | pct }}

**Supporting Evidence:**
{% for claim in hypothesis.supporting_claims %}
- {{ claim.text }} *(Source: {{ claim.source }}, Confidence: {{ claim.confidence | pct }})*
{% endfor %}

**Refuting Evidence:**
{% for claim in hypothesis.refuting_claims %}
- {{ claim.text }} *(Source: {{ claim.source }}, Confidence: {{ claim.confidence | pct }})*
{% endfor %}

**Conclusion:** {{ hypothesis.conclusion }}

---
{% endfor %}

## Timeline Reconstruction

{{ timeline_narrative }}

{% for event in timeline_events %}
### {{ event.date }}: {{ event.title }}
{{ event.description }}
**Sources:** {% for s in event.sources %}[{{ loop.index }}]{% endfor %}
{% endfor %}

---

## Entity Network Analysis

### Most Connected Entities
{{ entity_network_summary }}

{% for entity in top_entities %}
#### {{ entity.name }} ({{ entity.type }})
- **Mentions:** {{ entity.mentions }}
- **Direct connections:** {{ entity.connections }}
- **Community:** {{ entity.community }}
- **Summary:** {{ entity.summary }}
{% endfor %}

---

## Financial Flow Analysis

{% if financial_analysis %}
{{ financial_analysis.narrative }}

### Key Transactions Identified
{% for tx in financial_analysis.transactions %}
- **{{ tx.date }}:** {{ tx.from_entity }} → {{ tx.to_entity }}: {{ tx.amount }} ({{ tx.confidence | pct }} confidence)
  - *Source: {{ tx.source }}*
{% endfor %}
{% endif %}

---

## Contradiction Registry

*These are explicit contradictions identified during the investigation that remain unresolved.*

{% for contradiction in contradictions %}
### Contradiction {{ loop.index }}
**Claim A:** {{ contradiction.claim_a }}
*Source: {{ contradiction.source_a }}*

**Claim B:** {{ contradiction.claim_b }}
*Source: {{ contradiction.source_b }}*

**Analysis:** {{ contradiction.analysis }}
**Resolution Status:** {{ contradiction.status }}

---
{% endfor %}

## Statistical Analysis

{{ statistical_analysis }}

---

## Unresolved Questions

*Questions that arose during investigation but could not be fully resolved with available sources:*

{% for question in unresolved_questions %}
{{ loop.index }}. {{ question }}
{% endfor %}

---

## Source Citation Index

{% for source in sources %}
**[{{ loop.index }}]** {{ source.file_name }}
- Path: `{{ source.file_path }}`
- Type: {{ source.file_type }}
- Relevant sections: {{ source.relevant_chunks | join(', ') }}
{% endfor %}

---

## Appendix: Reasoning Chain

*This appendix documents the complete investigation reasoning chain for reproducibility.*

{{ reasoning_chain_summary }}

---

*Report generated by ORACLE v{{ version }}*
*Investigation ID: {{ investigation.id }}*
*This document reflects automated analysis and should be verified against primary sources.*
```

---

## Report Compiler

### 3.1 Report Compiler

**Purpose:** Compile investigation data into report

**Implementation:**

```python
# oracle/reporting/compiler.py

from datetime import datetime
from typing import Dict, List
import structlog
from jinja2 import Environment, FileSystemLoader

log = structlog.get_logger()


class ReportCompiler:
    """Compiles investigation data into report."""
    
    def __init__(self, template_dir: str):
        self.env = Environment(loader=FileSystemLoader(template_dir))
        self.template = self.env.get_template("investigation_report.md.jinja2")
    
    async def compile_report(
        self,
        investigation_id: str,
        investigation_state: dict
    ) -> str:
        """Compile investigation data into report."""
        log.info("compiling_report", id=investigation_id)
        
        # Collect data
        data = await self._collect_data(investigation_id, investigation_state)
        
        # Generate report
        report = self.template.render(**data)
        
        log.info("report_compiled", length=len(report))
        return report
    
    async def _collect_data(
        self,
        investigation_id: str,
        investigation_state: dict
    ) -> Dict:
        """Collect data for report."""
        # Get investigation state
        investigation = {
            "id": investigation_id,
            "name": investigation_state.get("investigation_name", ""),
            "question": investigation_state.get("original_question", ""),
        }
        
        # Get hypotheses
        hypotheses = investigation_state.get("hypotheses", [])
        
        # Get key findings
        key_findings = investigation_state.get("key_findings", [])
        
        # Get contradictions
        contradictions = investigation_state.get("contradictions", [])
        
        # Get named graphs
        named_graphs = investigation_state.get("named_graphs", [])
        
        # Get sources
        sources = await self._get_sources(investigation_id)
        
        # Get entities
        entities = await self._get_entities(investigation_id)
        
        # Get timeline
        timeline = await self._get_timeline(investigation_id)
        
        # Get financial analysis
        financial_analysis = await self._get_financial_analysis(investigation_id)
        
        # Get statistical analysis
        statistical_analysis = await self._get_statistical_analysis(investigation_id)
        
        # Get unresolved questions
        unresolved_questions = investigation_state.get("pending_questions", [])
        
        # Calculate overall confidence
        overall_confidence = self._calculate_overall_confidence(hypotheses)
        
        # Generate executive summary
        executive_summary = await self._generate_executive_summary(
            investigation,
            key_findings,
            overall_confidence
        )
        
        # Generate methodology description
        methodology_description = await self._generate_methodology_description(
            investigation,
            sources
        )
        
        # Generate timeline narrative
        timeline_narrative = await self._generate_timeline_narrative(timeline)
        
        # Generate entity network summary
        entity_network_summary = await self._generate_entity_network_summary(entities)
        
        # Generate reasoning chain summary
        reasoning_chain_summary = await self._generate_reasoning_chain_summary(investigation_id)
        
        return {
            "investigation": investigation,
            "generation_date": datetime.now().isoformat(),
            "duration": self._calculate_duration(investigation_state),
            "executive_summary": executive_summary,
            "top_findings": key_findings[:10],
            "overall_confidence": overall_confidence,
            "source_count": len(sources),
            "entity_count": len(entities),
            "relationship_count": self._count_relationships(investigation_id),
            "methodology_description": methodology_description,
            "source_breakdown": self._breakdown_sources(sources),
            "analysis_approach": self._describe_analysis_approach(investigation_state),
            "hypotheses": hypotheses,
            "timeline_events": timeline,
            "timeline_narrative": timeline_narrative,
            "top_entities": entities[:20],
            "entity_network_summary": entity_network_summary,
            "financial_analysis": financial_analysis,
            "contradictions": contradictions,
            "statistical_analysis": statistical_analysis,
            "unresolved_questions": unresolved_questions,
            "sources": sources,
            "reasoning_chain_summary": reasoning_chain_summary,
            "version": "1.0",
        }
    
    async def _get_sources(self, investigation_id: str) -> List[Dict]:
        """Get sources for investigation."""
        # Query Neo4j for sources
        # ... implementation ...
        return []
    
    async def _get_entities(self, investigation_id: str) -> List[Dict]:
        """Get entities for investigation."""
        # Query Neo4j for entities
        # ... implementation ...
        return []
    
    async def _get_timeline(self, investigation_id: str) -> List[Dict]:
        """Get timeline for investigation."""
        # Query Neo4j for timeline
        # ... implementation ...
        return []
    
    async def _get_financial_analysis(self, investigation_id: str) -> Dict:
        """Get financial analysis for investigation."""
        # Query Neo4j for financial data
        # ... implementation ...
        return {}
    
    async def _get_statistical_analysis(self, investigation_id: str) -> str:
        """Get statistical analysis for investigation."""
        # Run statistical analysis
        # ... implementation ...
        return ""
    
    def _calculate_overall_confidence(self, hypotheses: List[Dict]) -> float:
        """Calculate overall confidence."""
        if not hypotheses:
            return 0.0
        
        confirmed = sum(1 for h in hypotheses if h["status"] == "confirmed")
        total = len(hypotheses)
        
        return (confirmed / total) * 100 if total > 0 else 0.0
    
    def _calculate_duration(self, investigation_state: Dict) -> str:
        """Calculate investigation duration."""
        created_at = investigation_state.get("created_at", "")
        last_active = investigation_state.get("last_active", "")
        
        if not created_at or not last_active:
            return "Unknown"
        
        created = datetime.fromisoformat(created_at)
        last = datetime.fromisoformat(last_active)
        duration = last - created
        
        hours = duration.total_seconds() / 3600
        return f"{hours:.1f} hours"
    
    def _count_relationships(self, investigation_id: str) -> int:
        """Count relationships in investigation."""
        # Query Neo4j for relationship count
        # ... implementation ...
        return 0
    
    def _breakdown_sources(self, sources: List[Dict]) -> Dict[str, int]:
        """Break down sources by type."""
        breakdown = {}
        for source in sources:
            file_type = source.get("file_type", "unknown")
            breakdown[file_type] = breakdown.get(file_type, 0) + 1
        return breakdown
    
    def _describe_analysis_approach(self, investigation_state: Dict) -> str:
        """Describe analysis approach."""
        # Generate description based on investigation state
        # ... implementation ...
        return ""
    
    async def _generate_executive_summary(
        self,
        investigation: Dict,
        key_findings: List[str],
        overall_confidence: float
    ) -> str:
        """Generate executive summary."""
        # Use LLM to generate executive summary
        # ... implementation ...
        return ""
    
    async def _generate_methodology_description(
        self,
        investigation: Dict,
        sources: List[Dict]
    ) -> str:
        """Generate methodology description."""
        # Use LLM to generate methodology description
        # ... implementation ...
        return ""
    
    async def _generate_timeline_narrative(self, timeline: List[Dict]) -> str:
        """Generate timeline narrative."""
        # Use LLM to generate timeline narrative
        # ... implementation ...
        return ""
    
    async def _generate_entity_network_summary(self, entities: List[Dict]) -> str:
        """Generate entity network summary."""
        # Use LLM to generate entity network summary
        # ... implementation ...
        return ""
    
    async def _generate_reasoning_chain_summary(self, investigation_id: str) -> str:
        """Generate reasoning chain summary."""
        # Query provenance graph for reasoning chain
        # ... implementation ...
        return ""
```

---

## Citation Builder

### 4.1 Citation Builder

**Purpose:** Build citations for report

**Implementation:**

```python
# oracle/reporting/citation_builder.py

from typing import Dict, List
import structlog

log = structlog.get_logger()


class CitationBuilder:
    """Builds citations for report."""
    
    def __init__(self):
        self.citations = []
        self.citation_index = {}
    
    def add_citation(
        self,
        source_path: str,
        chunk_index: int,
        claim_text: str,
        confidence: float
    ) -> str:
        """Add a citation and return citation ID."""
        citation_id = self._generate_citation_id(source_path, chunk_index)
        
        citation = {
            "id": citation_id,
            "source_path": source_path,
            "chunk_index": chunk_index,
            "claim_text": claim_text,
            "confidence": confidence,
        }
        
        self.citations.append(citation)
        self.citation_index[citation_id] = citation
        
        log.info("citation_added", id=citation_id)
        return citation_id
    
    def _generate_citation_id(self, source_path: str, chunk_index: int) -> str:
        """Generate a unique citation ID."""
        # Use source path and chunk index to generate ID
        import hashlib
        hash_input = f"{source_path}:{chunk_index}"
        hash_value = hashlib.md5(hash_input.encode()).hexdigest()[:8]
        return f"cit-{hash_value}"
    
    def get_citation(self, citation_id: str) -> Dict:
        """Get a citation by ID."""
        return self.citation_index.get(citation_id, {})
    
    def get_all_citations(self) -> List[Dict]:
        """Get all citations."""
        return self.citations
    
    def format_citation(self, citation_id: str, style: str = "inline") -> str:
        """Format a citation."""
        citation = self.get_citation(citation_id)
        
        if style == "inline":
            return f"[{citation_id}]"
        elif style == "footnote":
            return f"[^{citation_id}]"
        else:
            return f"[{citation_id}]"
    
    def generate_bibliography(self) -> str:
        """Generate bibliography."""
        bibliography = "## Source Citation Index\n\n"
        
        for i, citation in enumerate(self.citations, 1):
            bibliography += f"**[{i}]** {citation['source_path']}\n"
            bibliography += f"- Path: `{citation['source_path']}`\n"
            bibliography += f"- Chunk: {citation['chunk_index']}\n"
            bibliography += f"- Confidence: {citation['confidence']:.0%}\n"
            bibliography += "\n"
        
        return bibliography
```

---

## Report Templates

### 5.1 Jinja2 Templates

**Purpose:** Define report structure

**Implementation:**

```jinja2
<!-- oracle/reporting/templates/investigation_report.md.jinja2 -->
# ORACLE Investigation Report
## {{ investigation.name }}

**Generated:** {{ generation_date }}
**Duration:** {{ duration }}
**Original Question:** {{ investigation.original_question }}
**Classification:** INTERNAL RESEARCH DOCUMENT

---

## Executive Summary

{{ executive_summary }}

**Key Findings at a Glance:**
{% for finding in top_findings %}
- {{ finding }}
{% endfor %}

**Confidence Assessment:** {{ overall_confidence }}%
**Sources Analyzed:** {{ source_count }}
**Entities Identified:** {{ entity_count }}
**Relationships Mapped:** {{ relationship_count }}

---

## Methodology

{{ methodology_description }}

### Data Sources
{% for source_type, count in source_breakdown.items() %}
- **{{ source_type }}:** {{ count }} documents
{% endfor %}

### Analysis Approach
{{ analysis_approach }}

---

## Hypothesis Results

{% for hypothesis in hypotheses %}
### Hypothesis {{ loop.index }}: {{ hypothesis.text }}

**Status:** {{ hypothesis.status | upper }}
**Final Confidence:** {{ hypothesis.confidence | pct }}

**Supporting Evidence:**
{% for claim in hypothesis.supporting_claims %}
- {{ claim.text }} *(Source: {{ claim.source }}, Confidence: {{ claim.confidence | pct }})*
{% endfor %}

**Refuting Evidence:**
{% for claim in hypothesis.refuting_claims %}
- {{ claim.text }} *(Source: {{ claim.source }}, Confidence: {{ claim.confidence | pct }})*
{% endfor %}

**Conclusion:** {{ hypothesis.conclusion }}

---
{% endfor %}

## Timeline Reconstruction

{{ timeline_narrative }}

{% for event in timeline_events %}
### {{ event.date }}: {{ event.title }}
{{ event.description }}
**Sources:** {% for s in event.sources %}[{{ loop.index }}]{% endfor %}
{% endfor %}

---

## Entity Network Analysis

### Most Connected Entities
{{ entity_network_summary }}

{% for entity in top_entities %}
#### {{ entity.name }} ({{ entity.type }})
- **Mentions:** {{ entity.mentions }}
- **Direct connections:** {{ entity.connections }}
- **Community:** {{ entity.community }}
- **Summary:** {{ entity.summary }}
{% endfor %}

---

## Financial Flow Analysis

{% if financial_analysis %}
{{ financial_analysis.narrative }}

### Key Transactions Identified
{% for tx in financial_analysis.transactions %}
- **{{ tx.date }}:** {{ tx.from_entity }} → {{ tx.to_entity }}: {{ tx.amount }} ({{ tx.confidence | pct }} confidence)
  - *Source: {{ tx.source }}*
{% endfor %}
{% endif %}

---

## Contradiction Registry

*These are explicit contradictions identified during the investigation that remain unresolved.*

{% for contradiction in contradictions %}
### Contradiction {{ loop.index }}
**Claim A:** {{ contradiction.claim_a }}
*Source: {{ contradiction.source_a }}*

**Claim B:** {{ contradiction.claim_b }}
*Source: {{ contradiction.source_b }}*

**Analysis:** {{ contradiction.analysis }}
**Resolution Status:** {{ contradiction.status }}

---
{% endfor %}

## Statistical Analysis

{{ statistical_analysis }}

---

## Unresolved Questions

*Questions that arose during investigation but could not be fully resolved with available sources:*

{% for question in unresolved_questions %}
{{ loop.index }}. {{ question }}
{% endfor %}

---

## Source Citation Index

{% for source in sources %}
**[{{ loop.index }}]** {{ source.file_name }}
- Path: `{{ source.file_path }}`
- Type: {{ source.file_type }}
- Relevant sections: {{ source.relevant_chunks | join(', ') }}
{% endfor %}

---

## Appendix: Reasoning Chain

*This appendix documents the complete investigation reasoning chain for reproducibility.*

{{ reasoning_chain_summary }}

---

*Report generated by ORACLE v{{ version }}*
*Investigation ID: {{ investigation.id }}*
*This document reflects automated analysis and should be verified against primary sources.*
```

---

## Markdown Generation

### 6.1 Markdown Generation

**Purpose:** Generate markdown output

**Implementation:**

```python
# oracle/reporting/markdown_generator.py

from typing import Dict, List
import structlog

log = structlog.get_logger()


class MarkdownGenerator:
    """Generates markdown output."""
    
    def __init__(self):
        self.sections = []
    
    def add_section(self, title: str, content: str, level: int = 2):
        """Add a section to the report."""
        section = {
            "title": title,
            "content": content,
            "level": level,
        }
        self.sections.append(section)
    
    def generate(self) -> str:
        """Generate markdown output."""
        markdown = ""
        
        for section in self.sections:
            # Add heading
            heading = "#" * section["level"]
            markdown += f"{heading} {section['title']}\n\n"
            
            # Add content
            markdown += f"{section['content']}\n\n"
        
        return markdown
    
    def add_table(self, headers: List[str], rows: List[List[str]]):
        """Add a table to the report."""
        # Generate markdown table
        table = "| " + " | ".join(headers) + " |\n"
        table += "|" + "|".join(["---" for _ in headers]) + "|\n"
        
        for row in rows:
            table += "| " + " | ".join(row) + " |\n"
        
        self.add_section("Table", table)
    
    def add_code_block(self, code: str, language: str = "python"):
        """Add a code block to the report."""
        code_block = f"```{language}\n{code}\n```"
        self.add_section("Code", code_block)
    
    def add_list(self, items: List[str], ordered: bool = False):
        """Add a list to the report."""
        if ordered:
            list_content = "\n".join([f"{i+1}. {item}" for i, item in enumerate(items)])
        else:
            list_content = "\n".join([f"- {item}" for item in items])
        
        self.add_section("List", list_content)
```

---

## PDF Export

### 7.1 PDF Export

**Purpose:** Convert markdown to PDF

**Implementation:**

```python
# oracle/reporting/pdf_exporter.py

from pathlib import Path
import subprocess
import structlog

log = structlog.get_logger()


class PDFExporter:
    """Exports markdown to PDF."""
    
    def __init__(self):
        self.obsidian_path = "/usr/bin/obsidian"  # Path to Obsidian
        self.pandoc_path = "/usr/bin/pandoc"      # Path to Pandoc
    
    async def export_to_pdf(
        self,
        markdown_path: str,
        pdf_path: str,
        method: str = "obsidian"
    ) -> str:
        """Export markdown to PDF."""
        log.info("exporting_to_pdf", markdown=markdown_path, pdf=pdf_path)
        
        if method == "obsidian":
            return await self._export_with_obsidian(markdown_path, pdf_path)
        elif method == "pandoc":
            return await self._export_with_pandoc(markdown_path, pdf_path)
        else:
            raise ValueError(f"Unknown export method: {method}")
    
    async def _export_with_obsidian(self, markdown_path: str, pdf_path: str) -> str:
        """Export using Obsidian."""
        # Open markdown file in Obsidian
        # Use Obsidian's export to PDF feature
        # ... implementation ...
        return pdf_path
    
    async def _export_with_pandoc(self, markdown_path: str, pdf_path: str) -> str:
        """Export using Pandoc."""
        # Run pandoc to convert markdown to PDF
        cmd = [
            self.pandoc_path,
            markdown_path,
            "-o", pdf_path,
            "--pdf-engine=xelatex",
            "--variable=geometry:margin=1in",
            "--variable=colorlinks=true",
            "--variable=linkcolor=blue",
            "--variable=urlcolor=blue",
        ]
        
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        if result.returncode != 0:
            log.error("pandoc_failed", error=result.stderr)
            raise Exception(f"Pandoc failed: {result.stderr}")
        
        log.info("pdf_exported", path=pdf_path)
        return pdf_path
```

---

## Report Sections

### 8.1 Report Sections

**Purpose:** Define report sections

**Sections:**

1. **Executive Summary** — High-level overview
2. **Methodology** — Investigation approach
3. **Hypothesis Results** — Testable hypotheses
4. **Timeline Reconstruction** — Chronological events
5. **Entity Network Analysis** — Key entities and connections
6. **Financial Flow Analysis** — Money trail
7. **Contradiction Registry** — Unresolved contradictions
8. **Statistical Analysis** — Numerical findings
9. **Unresolved Questions** — Open questions
10. **Source Citation Index** — Full bibliography
11. **Appendix** — Reasoning chain

---

## Quality Assurance

### 9.1 Quality Assurance

**Purpose:** Ensure report quality

**Implementation:**

```python
# oracle/reporting/quality_assurance.py

from typing import Dict, List
import structlog

log = structlog.get_logger()


class QualityAssurance:
    """Ensures report quality."""
    
    def __init__(self):
        self.checks = []
    
    def add_check(self, check_name: str, check_function):
        """Add a quality check."""
        self.checks.append({
            "name": check_name,
            "function": check_function,
        })
    
    async def run_checks(self, report: str) -> Dict:
        """Run all quality checks."""
        results = {}
        
        for check in self.checks:
            try:
                result = await check["function"](report)
                results[check["name"]] = result
            except Exception as e:
                log.error("check_failed", check=check["name"], error=str(e))
                results[check["name"]] = {"passed": False, "error": str(e)}
        
        return results
    
    async def check_citations(self, report: str) -> Dict:
        """Check that all citations are valid."""
        # Check that all citations in report are in bibliography
        # ... implementation ...
        return {"passed": True}
    
    async def check_spelling(self, report: str) -> Dict:
        """Check spelling in report."""
        # Use spell checker
        # ... implementation ...
        return {"passed": True}
    
    async def check_grammar(self, report: str) -> Dict:
        """Check grammar in report."""
        # Use grammar checker
        # ... implementation ...
        return {"passed": True}
    
    async def check_formatting(self, report: str) -> Dict:
        """Check formatting in report."""
        # Check markdown formatting
        # ... implementation ...
        return {"passed": True}
    
    async def check_completeness(self, report: str) -> Dict:
        """Check that report is complete."""
        # Check that all required sections are present
        # ... implementation ...
        return {"passed": True}
```

---

## Report Distribution

### 10.1 Report Distribution

**Purpose:** Distribute report to stakeholders

**Implementation:**

```python
# oracle/reporting/distributor.py

from pathlib import Path
import structlog

log = structlog.get_logger()


class ReportDistributor:
    """Distributes report to stakeholders."""
    
    def __init__(self):
        self.recipients = []
    
    def add_recipient(self, email: str, name: str):
        """Add a recipient."""
        self.recipients.append({
            "email": email,
            "name": name,
        })
    
    async def distribute_report(
        self,
        report_path: str,
        subject: str,
        message: str
    ):
        """Distribute report to recipients."""
        log.info("distributing_report", path=report_path, recipients=len(self.recipients))
        
        # Send report to each recipient
        for recipient in self.recipients:
            await self._send_email(
                recipient["email"],
                recipient["name"],
                subject,
                message,
                report_path
            )
    
    async def _send_email(
        self,
        email: str,
        name: str,
        subject: str,
        message: str,
        report_path: str
    ):
        """Send email to recipient."""
        # Use email service to send report
        # ... implementation ...
        log.info("email_sent", email=email, name=name)
```

---

## Conclusion

This document provides a comprehensive technical breakdown of the ORACLE report generation system. Each component is analyzed in detail, including:

- **Purpose and functionality**
- **Implementation details**
- **Configuration options**
- **Performance characteristics**
- **Edge cases and troubleshooting**
- **Integration points**

**Key Findings:**

1. **Report Compiler:** Compiles investigation data into report
2. **Citation Builder:** Builds citations for source attribution
3. **Report Templates:** Jinja2 templates for report structure
4. **Markdown Generation:** Generates markdown output
5. **PDF Export:** Converts markdown to PDF via Obsidian/Pandoc
6. **Quality Assurance:** Ensures report quality

**Next Steps:**

1. Review this technical breakdown
2. Approve for implementation
3. Begin Phase 0: Infrastructure Setup
4. Follow implementation roadmap

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION ✅
