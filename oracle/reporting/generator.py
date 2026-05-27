"""Unified report generation facade and report templates for ORACLE."""
from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

from oracle.reporting.report_engine import ReportEngine, ReportData, ConfidenceLevel
from oracle.reporting.exporters import (
    MarkdownExporter,
    HTMLExporter,
    PDFExporter,
    DOCXExporter,
)

if TYPE_CHECKING:
    pass


# ===================================================================
# Report Generator (unified facade)
# ===================================================================

class ReportGenerator:
    """Main entry point for generating investigation reports.

    Usage:
        from oracle.investigation_state import InvestigationState
        from oracle.reporting import ReportGenerator

        generator = ReportGenerator()
        markdown, html = generator.generate_report(state)

        # Or generate all formats:
        result = generator.generate_all(state)
        # result = {"markdown": "...", "html": "...", "pdf": b"...", "docx": b""}
    """

    def __init__(self):
        self.engine = ReportEngine()
        self.markdown_exporter = MarkdownExporter()
        self.html_exporter = HTMLExporter()
        self.pdf_exporter = PDFExporter()
        self.docx_exporter = DOCXExporter()

    def generate_report(self, state) -> tuple[str, str]:
        """Generate Markdown and HTML from InvestigationState.

        These two formats always work without external dependencies.

        Returns:
            (markdown_content, html_content)
        """
        report_data = self.engine.build(state)
        md = self.markdown_exporter.export(report_data)
        html_content = self.html_exporter.export(report_data)
        return md, html_content

    def generate_all(self, state) -> dict:
        """Generate all export formats from InvestigationState.

        Returns:
            {
                "markdown": str - always succeeds,
                "html": str - always succeeds,
                "pdf": bytes or None - requires weasyprint,
                "pdf_error": str or None,
                "docx": bytes or None - requires python-docx,
                "docx_error": str or None,
                "report_data": ReportData - the built data structure,
            }
        """
        report_data = self.engine.build(state)

        md = self.markdown_exporter.export(report_data)
        html_content = self.html_exporter.export(report_data)

        pdf_bytes, pdf_error = self.pdf_exporter.export(report_data)
        docx_bytes, docx_error = self.docx_exporter.export(report_data)

        return {
            "markdown": md,
            "html": html_content,
            "pdf": pdf_bytes,
            "pdf_error": pdf_error or None,
            "docx": docx_bytes,
            "docx_error": docx_error or None,
            "report_data": report_data,
        }

    def build_report_data(self, state) -> ReportData:
        """Build ReportData only, without exporting.

        Useful for programmatic access to structured report data.
        """
        return self.engine.build(state)


# ===================================================================
# Report Templates
# ===================================================================

class ReportTemplate:
    """Pre-defined report layout configurations.

    Templates control which sections appear and in what order.
    """

    @staticmethod
    def full_report() -> list:
        """All sections, maximum detail."""
        return [
            "header",
            "executive_summary",
            "methodology",
            "claims",
            "contradictions",
            "hypotheses",
            "evidence_appendix",
            "citations_appendix",
            "footer",
        ]

    @staticmethod
    def executive_brief() -> list:
        """Summarized version for stakeholders."""
        return [
            "header",
            "executive_summary",
            "claims",
            "contradictions",
            "footer",
        ]

    @staticmethod
    def methodology_only() -> list:
        """Focus on process and provenance."""
        return [
            "header",
            "methodology",
            "claims",
            "evidence_appendix",
            "citations_appendix",
            "footer",
        ]


# ===================================================================
# Template HTML files for rendering
# ===================================================================

def get_report_template_html() -> str:
    """Return the HTML template string for reports.

    This is the same CSS as HTMLExporter but exposed for
    external template engines (Jinja2, etc.).
    """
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
  .card { background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 1.25rem; margin: 1rem 0; }
  .badge { display: inline-block; padding: 0.15rem 0.5rem; border-radius: 12px;
    font-size: 0.75rem; font-weight: 600; }
  .badge-high { background: rgba(34,197,94,0.15); color: var(--success); }
  .badge-medium { background: rgba(245,158,11,0.15); color: var(--warning); }
  .badge-low { background: rgba(239,68,68,0.15); color: var(--danger); }
  @media print {
    body { background: #fff; color: #111; padding: 0; }
    h1, h2 { color: #111; }
  }
</style>
</head>
<body>
{{ content }}
</body>
</html>
"""
