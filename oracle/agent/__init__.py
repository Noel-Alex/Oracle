"""ORACLE distributed agent nodes — NATS-backed task dispatch and execution.

Specialist investigation agents:
- SourceCritic: Source credibility and evidence quality assessment
- Historian: Historical context, timelines, and analogous cases
- Statistician: Numerical and statistical analysis
- DevilsAdvocate: Challenges conclusions and proposes alternatives
- PatternDetector: Identifies patterns, anomalies, and clusters
- ReportWriter: Synthesizes findings into structured reports
"""

from oracle.agent.dispatcher import (
    DistributedDispatcher,
    DispatchConfig,
    PendingTask,
)
from oracle.agent.specialists import (
    BaseSpecialist,
    SourceCritic,
    Historian,
    Statistician,
    DevilsAdvocate,
    PatternDetector,
    ReportWriter,
    get_specialist,
    list_specialists,
    SPECIALIST_REGISTRY,
    SPECIALIST_PERMISSIONS,
)
from oracle.agent.specialist_schemas import (
    Finding,
    ProvenanceRef,
    SourceCriticOutput,
    HistorianOutput,
    StatisticianOutput,
    DevilsAdvocateOutput,
    PatternDetectorOutput,
    ReportWriterOutput,
    SpecialistOutput,
)

__all__ = [
    # Dispatcher
    "DistributedDispatcher",
    "DispatchConfig",
    "PendingTask",
    # Specialists
    "BaseSpecialist",
    "SourceCritic",
    "Historian",
    "Statistician",
    "DevilsAdvocate",
    "PatternDetector",
    "ReportWriter",
    "get_specialist",
    "list_specialists",
    "SPECIALIST_REGISTRY",
    "SPECIALIST_PERMISSIONS",
    # Schemas
    "Finding",
    "ProvenanceRef",
    "SourceCriticOutput",
    "HistorianOutput",
    "StatisticianOutput",
    "DevilsAdvocateOutput",
    "PatternDetectorOutput",
    "ReportWriterOutput",
    "SpecialistOutput",
]
