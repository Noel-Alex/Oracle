"""Exporters for ORACLE investigation reports.

These modules take a ReportData object and produce formatted output for
each export format. Every claim includes inline citations linking back
to evidence and provenance chains.
"""
from __future__ import annotations

import html
import textwrap
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from oracle.reporting.report_engine import ReportData


# ===================================================================
# Markdown exporter
# ===================================================================

class MarkdownExporter:
    """Export ReportData to Markdown with inline citations."""

    def export(self, report: "ReportData") -> str:
        sections = []
        sections.append(self._header(report))
        sections.append(self._summary(report))
        sections.append(self._methodology(report))

        if report.claims:
            sections.append(self._claims(report))

        if report.contradictions:
            sections.append(self._contradictions(report))

        if report.hypotheses:
            sections.append(self._hypotheses(report))

        if report.all_evidence:
            sections.append(self._evidence_appendix(report))

        if report.all_citations:
            sections.append(self._citations_appendix(report))

        sections.append(self._footer(report))
        return "\n\n".join(sections) + "\n"

    @staticmethod
    def _header(report) -> str:
        meta = report.metadata
        lines = [
            "# Investigation Report",
            "",
        ]
        if meta.question:
            lines.append("**Question:** " + meta.question)
            lines.append("")
        lines.append("**Report ID:** `" + meta.report_id + "`")
        lines.append("**Investigation ID:** `" + meta.investigation_id + "`")
        lines.append("**Generated:** " + datetime.fromtimestamp(meta.generated_at).isoformat())
        lines.append("**Status:** " + meta.status)
        lines.append(
            "**Claims:** " + str(meta.total_claims)
            + " | **Evidence:** " + str(meta.total_evidence)
            + " | **Citations:** " + str(meta.total_citations)
        )
        return "\n".join(lines)

    @staticmethod
    def _summary(report) -> str:
        return "## Executive Summary\n\n" + report.summary

    @staticmethod
    def _methodology(report) -> str:
        return "## Methodology\n\n" + report.methodology

    @staticmethod
    def _format_confidence(confidence: float, level: str) -> str:
        labels = {
            "very_high": "Very High",
            "high": "High",
            "medium": "Medium",
            "low": "Low",
            "very_low": "Very Low",
        }
        badge = labels.get(level, level)
        return "[" + badge + " " + "{:.2f}".format(confidence) + "]"

    def _claims(self, report) -> str:
        lines = ["## Claims"]
        for i, claim in enumerate(report.claims, 1):
            conf = self._format_confidence(claim.confidence, claim.confidence_level)
            lines.append("")
            lines.append("### Claim " + str(i) + " -- " + conf)
            lines.append("")
            lines.append(claim.statement)
            lines.append("")

            if claim.evidence:
                lines.append("**Evidence (" + str(len(claim.evidence)) + " items):**")
                lines.append("")
                for ev in claim.evidence:
                    citation_refs = ""
                    if ev.citations:
                        refs = ", ".join("[^" + c.citation_id[:8] + "]" for c in ev.citations)
                        citation_refs = " " + refs
                    content_snippet = ev.content[:200]
                    if len(ev.content) > 200:
                        content_snippet += "..."
                    lines.append("- " + content_snippet + citation_refs)
                lines.append("")

            if claim.contradictions:
                lines.append("**Contradictions (" + str(len(claim.contradictions)) + "):**")
                lines.append("")
                for c in claim.contradictions:
                    sev = c["severity"].upper()
                    lines.append("- " + sev + ": " + c["description"])
                lines.append("")

            if claim.citations:
                cit_str = " ".join("[^" + c.citation_id[:8] + "]" for c in claim.citations)
                lines.append("**Citations:** " + cit_str)
                lines.append("")

            if claim.provenance_chain:
                prov_parts = []
                for p in claim.provenance_chain:
                    pt = p.get("node_type", "")
                    pid = str(p.get("node_id", ""))[:8]
                    prov_parts.append("`" + pt + ":" + pid + "`")
                lines.append("**Provenance:** " + " -> ".join(prov_parts))
                lines.append("")

        return "\n".join(lines)

    def _contradictions(self, report) -> str:
        lines = ["## Contradictions"]
        for i, c in enumerate(report.contradictions, 1):
            lines.append("")
            lines.append("### Contradiction " + str(i) + " -- " + c.severity.upper() + " [" + c.status + "]")
            lines.append("")
            lines.append(c.description)
            lines.append("")
            if c.hypothesis_ids:
                lines.append("**Involving hypotheses:** " + ", ".join("`" + hid + "`" for hid in c.hypothesis_ids))
            if c.claim_ids:
                lines.append("**Involving claims:** " + ", ".join("`" + cid + "`" for cid in c.claim_ids))
            if c.resolution:
                lines.append("")
                lines.append("**Resolution:** " + c.resolution)
            if c.detection_method:
                lines.append("**Detection method:** " + c.detection_method)

        return "\n".join(lines)

    def _hypotheses(self, report) -> str:
        lines = ["## Hypotheses"]
        for i, h in enumerate(report.hypotheses, 1):
            lines.append("")
            lines.append("### Hypothesis " + str(i) + " -- [" + h.status + "]")
            lines.append("")
            lines.append(h.statement)
            lines.append("")
            lines.append("**Confidence:** " + "{:.2f}".format(h.confidence))
            if h.supporting_evidence_ids:
                lines.append("**Supporting evidence:** " + ", ".join(
                    "`" + eid + "`" for eid in h.supporting_evidence_ids))
            if h.contradicting_evidence_ids:
                lines.append("**Contradicting evidence:** " + ", ".join(
                    "`" + eid + "`" for eid in h.contradicting_evidence_ids))
            if h.reasoning:
                lines.append("")
                lines.append("**Reasoning:** " + h.reasoning)

        return "\n".join(lines)

    @staticmethod
    def _evidence_appendix(report) -> str:
        lines = ["## Evidence Appendix"]
        for ev in report.all_evidence:
            lines.append("")
            lines.append("### `" + ev.evidence_id + "`")
            lines.append("")
            lines.append("Source: `" + ev.source_id + "`  ")
            lines.append("Confidence: " + "{:.2f}".format(ev.confidence))
            lines.append("")
            lines.append(textwrap.shorten(ev.content, width=500))

        return "\n".join(lines)

    @staticmethod
    def _citations_appendix(report) -> str:
        lines = ["## Citations"]
        for c in report.all_citations:
            lines.append("")
            lines.append("### [^" + c.citation_id[:8] + "] " + c.title)
            lines.append("")
            if c.source_id:
                lines.append("Source: `" + c.source_id + "`  ")
            if c.location:
                loc = ", ".join(k + ": " + str(v) for k, v in c.location.items())
                lines.append("Location: " + loc + "  ")
            if c.quote:
                lines.append("")
                lines.append("> " + textwrap.shorten(c.quote, width=200))

        return "\n".join(lines)

    @staticmethod
    def _footer(report) -> str:
        meta = report.metadata
        parts = [
            "---",
            "*Generated by ORACLE Report Engine v1.0 in {}ms*".format(int(meta.elapsed_ms)),
            "*Claims: {} | Contradictions: {} (active: {})*".format(
                meta.total_claims,
                meta.total_contradictions,
                meta.active_contradictions,
            ),
        ]
        return "\n".join(parts)


# ===================================================================
# HTML exporter
# ===================================================================

class HTMLExporter:
    """Export ReportData to styled HTML."""

    def export(self, report: "ReportData") -> str:
        parts = []
        parts.append(self._doc_head())
        parts.append(self._header_html(report))
        parts.append(self._summary_html(report))
        parts.append(self._methodology_html(report))
        if report.claims:
            parts.append(self._claims_html(report))
        if report.contradictions:
            parts.append(self._contradictions_html(report))
        if report.hypotheses:
            parts.append(self._hypotheses_html(report))
        if report.all_evidence:
            parts.append(self._evidence_html(report))
        if report.all_citations:
            parts.append(self._citations_html(report))
        parts.append(self._footer_html(report))
        parts.append("</body>\n</html>")
        return "\n".join(parts)

    @staticmethod
    def _esc(text: str) -> str:
        return html.escape(text)

    @staticmethod
    def _doc_head() -> str:
        return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ORACLE Investigation Report</title>
<style>
  :root {
    --bg: #0e0e11; --surface: #16161a; --border: #232328;
    --text: #e2e2e6; --muted: #8b8b95; --accent: #3dd9b6;
    --accent2: #a78dfa; --danger: #ef4444; --warning: #f59e0b;
    --success: #22c55e; --radius: 8px;
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto,
    'Helvetica Neue', sans-serif; background: var(--bg); color: var(--text);
    line-height: 1.6; padding: 2rem; max-width: 900px; margin: 0 auto; }
  h1 { font-size: 1.75rem; font-weight: 600; color: var(--accent);
    margin-bottom: 1rem; padding-bottom: 0.5rem; border-bottom: 2px solid var(--border); }
  h2 { font-size: 1.35rem; font-weight: 600; color: var(--accent2);
    margin: 2rem 0 1rem; padding-bottom: 0.4rem; border-bottom: 1px solid var(--border); }
  h3 { font-size: 1.1rem; font-weight: 600; margin: 1rem 0 0.5rem; color: var(--text); }
  p, li { margin-bottom: 0.5rem; }
  ul { padding-left: 1.5rem; }
  code { font-family: 'SF Mono', Consolas, monospace; background: var(--surface);
    padding: 0.1rem 0.4rem; border-radius: 4px; font-size: 0.9em; }
  blockquote { border-left: 3px solid var(--accent); padding-left: 1rem;
    margin: 1rem 0; color: var(--muted); }
  .card { background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 1.25rem; margin: 1rem 0; }
  .card-header { display: flex; justify-content: space-between;
    align-items: center; margin-bottom: 0.75rem; }
  .badge { display: inline-block; padding: 0.15rem 0.5rem; border-radius: 12px;
    font-size: 0.75rem; font-weight: 600; margin-right: 0.25rem; }
  .badge-high { background: rgba(34,197,94,0.15); color: var(--success); }
  .badge-medium { background: rgba(245,158,11,0.15); color: var(--warning); }
  .badge-low { background: rgba(239,68,68,0.15); color: var(--danger); }
  .badge-critical { background: rgba(239,68,68,0.3); color: var(--danger); }
  .badge-very_high { background: rgba(34,197,94,0.3); color: var(--success); }
  .badge-status { background: rgba(61,217,182,0.15); color: var(--accent); }
  .badge-draft { background: rgba(139,139,149,0.2); color: var(--muted); }
  .meta-grid { display: grid; grid-template-columns: repeat(auto-fill,
    minmax(180px, 1fr)); gap: 0.75rem; margin: 1rem 0; }
  .meta-item { background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 0.75rem; }
  .meta-item .label { color: var(--muted); font-size: 0.8rem; }
  .meta-item .value { color: var(--text); font-weight: 500; }
  .provenance { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin: 0.5rem 0; }
  .prov-node { background: var(--bg); border: 1px solid var(--border);
    padding: 0.2rem 0.5rem; border-radius: 4px; font-size: 0.85em; }
  .prov-arrow { color: var(--muted); }
  .severity-bar { height: 3px; border-radius: 2px; margin-top: 0.5rem; }
  .severity-critical .severity-bar { background: var(--danger); height: 5px; }
  .severity-high .severity-bar { background: var(--warning); height: 4px; }
  .severity-medium .severity-bar { background: #8b8b95; height: 3px; }
  .severity-low .severity-bar { background: var(--success); height: 2px; }
  hr { border-color: var(--border); margin: 2rem 0; }
  @media print {
    body { background: #fff; color: #111; padding: 0; max-width: 100%; }
    .card { border: 1px solid #ddd; }
    h1, h2 { color: #111; }
  }
</style>
</head>
<body>
"""

    def _header_html(self, report) -> str:
        meta = report.metadata
        q = self._esc(meta.question or "N/A")
        rid = self._esc(meta.report_id)
        iid = self._esc(meta.investigation_id)
        status = self._esc(meta.status)
        gen = datetime.fromtimestamp(meta.generated_at).strftime("%Y-%m-%d %H:%M")
        return (
            "<h1>ORACLE Investigation Report</h1>\n"
            '<div class="meta-grid">\n'
            '<div class="meta-item"><div class="label">Question</div><div class="value">' + q + "</div></div>\n"
            '<div class="meta-item"><div class="label">Report ID</div><div class="value"><code>' + rid + "</code></div></div>\n"
            '<div class="meta-item"><div class="label">Investigation</div><div class="value"><code>' + iid + "</code></div></div>\n"
            '<div class="meta-item"><div class="label">Status</div><div class="value"><span class="badge badge-status">' + status + "</span></div></div>\n"
            '<div class="meta-item"><div class="label">Total Claims</div><div class="value">' + str(meta.total_claims) + "</div></div>\n"
            '<div class="meta-item"><div class="label">Evidence Items</div><div class="value">' + str(meta.total_evidence) + "</div></div>\n"
            '<div class="meta-item"><div class="label">Citations</div><div class="value">' + str(meta.total_citations) + "</div></div>\n"
            '<div class="meta-item"><div class="label">Generated</div><div class="value">' + gen + "</div></div>\n"
            "</div>"
        )

    def _summary_html(self, report) -> str:
        return "<h2>Executive Summary</h2>\n<p>" + self._esc(report.summary) + "</p>"

    def _methodology_html(self, report) -> str:
        return "<h2>Methodology</h2>\n<p>" + self._esc(report.methodology) + "</p>"

    @staticmethod
    def _confidence_badge(level: str, confidence: float) -> str:
        cls_map = {
            "very_high": "high", "high": "high", "medium": "medium",
            "low": "low", "very_low": "low",
        }
        cls = cls_map.get(level, "medium")
        label = level.replace("_", " ").title()
        return '<span class="badge badge-{0}">{1} ({2:.2f})</span>'.format(cls, label, confidence)

    @staticmethod
    def _severity_badge(severity: str) -> str:
        return '<span class="badge badge-{0}">{1}</span>'.format(severity, severity.upper())

    def _claims_html(self, report) -> str:
        parts = ["<h2>Claims</h2>"]
        for i, claim in enumerate(report.claims, 1):
            badge = self._confidence_badge(claim.confidence_level, claim.confidence)
            status_badge = '<span class="badge badge-{0}">{0}</span>'.format(claim.status)
            parts.append('<div class="card">')
            parts.append('<div class="card-header">')
            parts.append('<h3>Claim ' + str(i) + "</h3>")
            parts.append("<div>" + badge + " " + status_badge + "</div>")
            parts.append("</div>")
            parts.append("<p>" + self._esc(claim.statement) + "</p>")

            if claim.evidence:
                parts.append("<ul>")
                for ev in claim.evidence:
                    ref_str = ""
                    if ev.citations:
                        refs = []
                        for c in ev.citations:
                            if c.title:
                                refs.append(
                                    '<a href="#cite-{0}">[{1}]</a>'.format(
                                        c.citation_id[:8], self._esc(c.title[:30])
                                    )
                                )
                        if refs:
                            ref_str = " " + " ".join(refs)
                    content_snippet = self._esc(ev.content[:200])
                    if len(ev.content) > 200:
                        content_snippet += "..."
                    parts.append("<li>" + content_snippet + ref_str + "</li>")
                parts.append("</ul>")

            if claim.contradictions:
                parts.append('<p style="margin-top:0.75rem"><strong>Contradictions:</strong></p><ul>')
                for c in claim.contradictions:
                    parts.append(
                        "<li>" + self._severity_badge(c["severity"])
                        + " " + self._esc(c["description"]) + "</li>"
                    )
                parts.append("</ul>")

            if claim.provenance_chain:
                parts.append('<div class="provenance"><strong>Provenance:</strong>')
                for j, p in enumerate(claim.provenance_chain):
                    if j > 0:
                        parts.append('<span class="prov-arrow">&gt;</span>')
                    pt = self._esc(p.get("node_type", ""))
                    pid = self._esc(str(p.get("node_id", ""))[:8])
                    parts.append('<span class="prov-node">' + pt + ":" + pid + "</span>")
                parts.append("</div>")

            parts.append("</div>")

        return "\n".join(parts)

    def _contradictions_html(self, report) -> str:
        parts = ["<h2>Contradictions</h2>"]
        for i, c in enumerate(report.contradictions, 1):
            sev = c.severity
            parts.append('<div class="card severity-{0}">'.format(sev))
            parts.append("<h3>Contradiction " + str(i) + " -- " + self._esc(c.status) + "</h3>")
            parts.append('<div style="margin:0.5rem 0">' + self._severity_badge(sev) + "</div>")
            parts.append("<p>" + self._esc(c.description) + "</p>")
            parts.append('<div class="severity-bar"></div>')
            if c.hypothesis_ids:
                parts.append(
                    "<p><strong>Hypotheses:</strong> "
                    + ", ".join("<code>" + self._esc(h) + "</code>" for h in c.hypothesis_ids)
                    + "</p>"
                )
            if c.claim_ids:
                parts.append(
                    "<p><strong>Claims:</strong> "
                    + ", ".join("<code>" + self._esc(cid) + "</code>" for cid in c.claim_ids)
                    + "</p>"
                )
            if c.resolution:
                parts.append("<p><strong>Resolution:</strong> " + self._esc(c.resolution) + "</p>")
            if c.detection_method:
                parts.append("<p><strong>Method:</strong> " + self._esc(c.detection_method) + "</p>")
            parts.append("</div>")
        return "\n".join(parts)

    def _hypotheses_html(self, report) -> str:
        parts = ["<h2>Hypotheses</h2>"]
        for i, h in enumerate(report.hypotheses, 1):
            parts.append('<div class="card">')
            parts.append('<div class="card-header">')
            parts.append("<h3>Hypothesis " + str(i) + "</h3>")
            parts.append('<span class="badge badge-status">' + self._esc(h.status) + "</span>")
            parts.append("</div>")
            parts.append("<p>" + self._esc(h.statement) + "</p>")
            parts.append("<p><strong>Confidence:</strong> " + "{0:.2f}".format(h.confidence) + "</p>")
            if h.supporting_evidence_ids:
                parts.append(
                    "<p><strong>Supporting:</strong> "
                    + ", ".join("<code>" + self._esc(eid) + "</code>" for eid in h.supporting_evidence_ids)
                    + "</p>"
                )
            if h.contradicting_evidence_ids:
                parts.append(
                    "<p><strong>Contradicting:</strong> "
                    + ", ".join("<code>" + self._esc(eid) + "</code>" for eid in h.contradicting_evidence_ids)
                    + "</p>"
                )
            if h.reasoning:
                parts.append("<blockquote>" + self._esc(h.reasoning) + "</blockquote>")
            parts.append("</div>")
        return "\n".join(parts)

    def _evidence_html(self, report) -> str:
        parts = ["<h2>Evidence Appendix</h2>"]
        for ev in report.all_evidence:
            content_snippet = self._esc(ev.content[:300])
            if len(ev.content) > 300:
                content_snippet += "..."
            parts.append('<div class="card">')
            parts.append("<h3><code>" + self._esc(ev.evidence_id) + "</code></h3>")
            parts.append(
                "<p><strong>Source:</strong> <code>" + self._esc(ev.source_id)
                + "</code> | <strong>Confidence</strong> " + "{0:.2f}".format(ev.confidence)
                + "</p>"
            )
            parts.append("<p>" + content_snippet + "</p>")
            parts.append("</div>")
        return "\n".join(parts)

    def _citations_html(self, report) -> str:
        parts = ["<h2>Citations</h2>"]
        for c in report.all_citations:
            anchor = '<a id="cite-{0}"></a>'.format(c.citation_id[:8])
            title = self._esc(c.title) or "Untitled Source"
            parts.append('<div class="card">' + anchor)
            parts.append("<h3>" + title + "</h3>")
            parts.append("<p><strong>Source:</strong> <code>" + self._esc(c.source_id) + "</code></p>")
            if c.location:
                loc = ", ".join(k + ": " + str(v) for k, v in c.location.items())
                parts.append("<p><strong>Location:</strong> " + self._esc(loc) + "</p>")
            if c.quote:
                quote = self._esc(c.quote[:300])
                if len(c.quote) > 300:
                    quote += "..."
                parts.append("<blockquote>" + quote + "</blockquote>")
            parts.append("</div>")
        return "\n".join(parts)

    def _footer_html(self, report) -> str:
        meta = report.metadata
        return (
            "<hr>\n"
            '<p style="color: var(--muted); font-size: 0.85rem">\n'
            "  Generated by ORACLE Report Engine v1.0 | {0}ms |\n"
            "  Claims: {1} | Contradictions: {2} (active: {3})\n"
            "</p>"
        ).format(
            int(meta.elapsed_ms),
            meta.total_claims,
            meta.total_contradictions,
            meta.active_contradictions,
        )


# ===================================================================
# PDF exporter
# ===================================================================

class PDFExporter:
    """Export ReportData to PDF via weasyprint."""

    def export(self, report: "ReportData") -> tuple[bytes | None, str]:
        """Export to PDF. Returns (pdf_bytes, error_message)."""
        try:
            import weasyprint
        except ImportError:
            return None, (
                "PDF export requires weasyprint. "
                "Install it with: pip install weasyprint"
            )
        html_exporter = HTMLExporter()
        html_content = html_exporter.export(report)
        try:
            pdf_file = weasyprint.HTML(string=html_content).write_pdf()
            return pdf_file, ""
        except Exception as e:
            return None, "PDF generation failed: " + str(e)


# ===================================================================
# DOCX exporter
# ===================================================================

class DOCXExporter:
    """Export ReportData to DOCX via python-docx."""

    def export(self, report: "ReportData") -> tuple[bytes | None, str]:
        """Export to DOCX. Returns (docx_bytes, error_message)."""
        try:
            import docx
        except ImportError:
            return None, (
                "DOCX export requires python-docx. "
                "Install with: pip install python-docx"
            )
        try:
            doc = docx.Document()
            style = doc.styles["Normal"]
            font = style.font
            font.name = "Calibri"
            from docx.shared import Pt
            font.size = Pt(11)

            # Title
            doc.add_heading("ORACLE Investigation Report", level=0)

            # Metadata
            meta = report.metadata
            self._add_metadata(doc, meta)

            # Summary
            doc.add_heading("Executive Summary", level=2)
            doc.add_paragraph(report.summary)

            # Methodology
            doc.add_heading("Methodology", level=2)
            doc.add_paragraph(report.methodology)

            # Claims
            if report.claims:
                doc.add_heading("Claims", level=2)
                for i, claim in enumerate(report.claims, 1):
                    heading_text = "Claim {} -- {}".format(
                        i, claim.confidence_level.replace("_", " ").title()
                    )
                    doc.add_heading(heading_text, level=3)
                    doc.add_paragraph(claim.statement)
                    self._add_confidence_bar(doc, claim.confidence)

                    if claim.evidence:
                        for ev in claim.evidence:
                            doc.add_paragraph(ev.content[:500], style="List Bullet")

                    if claim.contradictions:
                        p = doc.add_paragraph(style="Normal")
                        run = p.add_run("Contradictions: ")
                        run.bold = True
                        for c in claim.contradictions:
                            doc.add_paragraph(
                                "[{}] {}".format(c["severity"].upper(), c["description"]),
                                style="List Bullet"
                            )

                    if claim.citations:
                        cit_str = "Citations: " + ", ".join(
                            "[{}]".format(c.title[:30] if c.title else c.citation_id[:8])
                            for c in claim.citations
                        )
                        doc.add_paragraph(cit_str, style="Normal")

            # Contradictions
            if report.contradictions:
                doc.add_heading("Contradictions", level=2)
                for i, c in enumerate(report.contradictions, 1):
                    doc.add_heading(
                        "Contradiction {}: {}".format(i, c.status.upper()),
                        level=3
                    )
                    doc.add_paragraph(c.description)
                    doc.add_paragraph("Severity: " + c.severity.upper())
                    if c.resolution:
                        doc.add_paragraph("Resolution: " + c.resolution)

            # Hypotheses
            if report.hypotheses:
                doc.add_heading("Hypotheses", level=2)
                for i, h in enumerate(report.hypotheses, 1):
                    doc.add_heading("Hypothesis {} [{}]".format(i, h.status), level=3)
                    doc.add_paragraph(h.statement)
                    doc.add_paragraph("Confidence: {:.2f}".format(h.confidence))
                    if h.reasoning:
                        doc.add_paragraph("Reasoning: " + h.reasoning)

            # Appendix
            if report.all_citations:
                doc.add_heading("Citations", level=2)
                for c in report.all_citations:
                    doc.add_paragraph(
                        "{} -- {}".format(c.title or "Untitled", c.source_id)
                    )

            # Save to bytes
            from io import BytesIO
            buf = BytesIO()
            doc.save(buf)
            buf.seek(0)
            return buf.read(), ""

        except Exception as e:
            return None, "DOCX generation failed: " + str(e)

    @staticmethod
    def _add_metadata(doc, meta):
        meta_items = [
            ("Question", meta.question or "N/A"),
            ("Report ID", meta.report_id),
            ("Investigation", meta.investigation_id),
            ("Status", meta.status),
            ("Claims", str(meta.total_claims)),
            ("Evidence", str(meta.total_evidence)),
            ("Generated", datetime.fromtimestamp(meta.generated_at).strftime("%Y-%m-%d %H:%M")),
        ]
        table = doc.add_table(rows=0, cols=2)
        table.style = "Light Shading Accent 1"
        for label, value in meta_items:
            row = table.add_row()
            row.cells[0].text = label
            row.cells[1].text = value

    @staticmethod
    def _add_confidence_bar(doc, confidence):
        filled = int(confidence * 10)
        bar = "[{}{}] {:.2f}".format("#" * filled, "." * (10 - filled), confidence)
        doc.add_paragraph(bar)
