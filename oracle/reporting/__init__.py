"""ORACLE Investigation Report Generation.

Generate cited investigation reports from ORACLE state and graph provenance.

Usage:
    from oracle.reporting import ReportGenerator

    generator = ReportGenerator()
    md, html = generator.generate_report(state)
    # or
    result = generator.generate_all(state)  # includes pdf, docx if deps available
"""
from oracle.reporting.generator import ReportGenerator, ReportTemplate, get_report_template_html
from oracle.reporting.report_engine import (
    ReportEngine, ReportData, ReportMetadata,
    ClaimData, EvidenceBlock, CitationRef,
    ContradictionData, HypothesisData,
    ConfidenceLevel, ConfidenceCalculator,
    ReportSection,
)
from oracle.reporting.exporters import (
    MarkdownExporter, HTMLExporter, PDFExporter, DOCXExporter,
)

__all__ = [
    "ReportGenerator",
    "ReportTemplate",
    "get_report_template_html",
    "ReportEngine",
    "ReportData",
    "ReportMetadata",
    "ClaimData",
    "EvidenceBlock",
    "CitationRef",
    "ContradictionData",
    "HypothesisData",
    "ConfidenceLevel",
    "ConfidenceCalculator",
    "ReportSection",
    "MarkdownExporter",
    "HTMLExporter",
    "PDFExporter",
    "DOCXExporter",
]
