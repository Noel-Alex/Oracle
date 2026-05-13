"""
ORACLE Experiment and Benchmark Registry

Durable JSONL-based registry for benchmark runs. Each line is one benchmark
entry with run metadata, config hash, git commit, hardware, timings,
throughput, failures, and cost.

Usage (CLI):
    python -m oracle.benchmark_registry record --name e2e --output reports/benchmarks/latest.json
    python -m oracle.benchmark_registry list --limit 10
    python -m oracle.benchmark_registry compare --run-id abc123 --run-id def456
    python -m oracle.benchmark_registry query --benchmark embedding --sort-by chunks_per_sec --desc
    python -m oracle.benchmark_registry latest

Usage (API):
    from oracle.benchmark_registry import BenchmarkRegistry
    registry = BenchmarkRegistry()
    entry = registry.record_from_report("reports/benchmarks/latest.json")
    results = registry.list(limit=10)
    comparison = registry.compare(["run_id_1", "run_id_2"])
"""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Default registry location (next to benchmark reports)
DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent.parent / "reports" / "benchmarks" / "registry.jsonl"


# =====================================================================
# Data Models
# =====================================================================


@dataclass
class BenchmarkEntry:
    """One record in the benchmark registry."""

    # -- Identification --
    run_id: str                                  # UUID for this run
    timestamp: str                               # ISO 8601 UTC
    benchmark_name: str                           # "parser", "e2e", etc.

    # -- Source control --
    git_commit: str                              # current HEAD SHA
    git_branch: str                              # current branch
    git_dirty: bool                              # uncommitted changes?

    # -- Configuration --
    config_hash: str                             # SHA-256 of config snapshot
    config_snapshot: Dict[str, Any]              # relevant config values

    # -- Corpus --
    corpus_id: str                               # identifier for the corpus
    corpus_path: str                             # absolute path to corpus
    corpus_size_bytes: int                       # total bytes in corpus
    corpus_file_count: int                       # number of files

    # -- Execution --
    worker_count: int                            # number of workers
    batch_sizes: Dict[str, int]                  # per-stage batch sizes
    model_choices: Dict[str, str]                # model per stage

    # -- Hardware --
    hardware: Dict[str, Any]                     # CPU, GPU, RAM, OS

    # -- Results --
    status: str                                  # "passed", "failed", "skipped"
    duration_seconds: float
    timings: Dict[str, float]                    # per-stage timings
    throughput: Dict[str, float]                 # per-stage throughput metrics
    failures: List[str]                          # error messages if any
    cost: Optional[float]                        # estimated cost in USD (optional)

    # -- Outputs --
    report_path: Optional[str]                   # path to the benchmark report file
    output_links: List[str]                      # related output files

    # -- Tags/notes --
    tags: List[str]                              # free-form tags
    notes: str                                   # free-form notes

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "BenchmarkEntry":
        fields = cls.__dataclass_fields__
        kwargs = {}
        for k in fields:
            val = d.get(k)
            if val is None:
                # Use field defaults
                if isinstance(fields[k].default_factory, type):
                    kwargs[k] = fields[k].default_factory()
                else:
                    kwargs[k] = fields[k].default
            else:
                kwargs[k] = val
        return cls(**kwargs)


# =====================================================================
# Helpers
# =====================================================================


def _get_git_info(cwd: Optional[str] = None) -> Dict[str, str]:
    """Get git commit, branch, and dirty status."""
    info = {"commit": "", "branch": "", "dirty": False}
    try:
        r = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True, text=True, cwd=cwd, timeout=5,
        )
        if r.returncode == 0:
            info["commit"] = r.stdout.strip()
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, cwd=cwd, timeout=5,
        )
        if r.returncode == 0:
            info["branch"] = r.stdout.strip()
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["git", "diff", "--quiet"],
            capture_output=True, text=True, cwd=cwd, timeout=5,
        )
        info["dirty"] = r.returncode != 0
    except Exception:
        pass
    return info


def _compute_config_hash(config_dir: Optional[str] = None) -> tuple[str, Dict[str, Any]]:
    """Compute SHA-256 hash of config files + return summary."""
    config_path = Path(config_dir) if config_dir else Path(__file__).resolve().parent / "config"
    hasher = hashlib.sha256()
    snapshot = {}

    if config_path.exists():
        for cfg_file in sorted(config_path.glob("*.yaml")):
            content = cfg_file.read_bytes()
            hasher.update(cfg_file.name.encode())
            hasher.update(content)
            # Extract key settings for snapshot
            try:
                import yaml
                cfg = yaml.safe_load(content) or {}
                snapshot[cfg_file.name] = {
                    k: str(v) for k, v in _flatten_dict(cfg).items()
                }
            except ImportError:
                snapshot[cfg_file.name] = "(yaml not available)"

    # Also hash key env vars that affect benchmarks
    for env_key in ["NATS_AUTH_TOKEN", "TEI_URL", "GLINER_URL", "QDRANT_URL"]:
        val = os.environ.get(env_key)
        if val:
            hasher.update(f"{env_key}=".encode())

    return hasher.hexdigest()[:16], snapshot


def _flatten_dict(d: Dict, parent_key: str = "", sep: str = ".") -> Dict[str, Any]:
    """Flatten a nested dict for config snapshots."""
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(_flatten_dict(v, new_key, sep).items())
        else:
            items.append((new_key, v))
    return dict(items)


def _get_corpus_info(corpus_path: Optional[str] = None) -> Dict[str, Any]:
    """Gather corpus metadata."""
    path = Path(corpus_path) if corpus_path else Path(__file__).resolve().parent.parent / "oracle" / "test_corpus"
    if not path.exists():
        return {
            "id": "none",
            "path": str(path),
            "size_bytes": 0,
            "file_count": 0,
        }
    total_size = 0
    file_count = 0
    for p in path.rglob("*"):
        if p.is_file():
            file_count += 1
            total_size += p.stat().st_size
    return {
        "id": path.stem,
        "path": str(path.resolve()),
        "size_bytes": total_size,
        "file_count": file_count,
    }


def _get_hardware_info() -> Dict[str, Any]:
    """Capture hardware snapshot."""
    info = {
        "hostname": platform.node(),
        "cpu_model": platform.processor(),
        "cpu_count": os.cpu_count() or 0,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "gpu": [],
    }
    try:
        import pynvml
        pynvml.nvmlInit()
        for i in range(pynvml.nvmlDeviceGetCount()):
            h = pynvml.nvmlDeviceGetHandleByIndex(i)
            mi = pynvml.nvmlDeviceGetMemoryInfo(h)
            info["gpu"].append({
                "name": pynvml.nvmlDeviceGetName(h),
                "memory_total_mb": mi.total // (1024 ** 2),
            })
    except Exception:
        info["gpu"] = [{"name": "N/A", "memory_total_mb": 0}]
    return info


def _extract_from_report(report_path: str) -> Dict[str, Any]:
    """Parse a benchmark JSON report and extract all metrics per benchmark."""
    with open(report_path) as f:
        report = json.load(f)

    entries = []
    meta = report.get("metadata", {})
    hardware = meta.get("system", {})
    timestamp = meta.get("timestamp", datetime.now(timezone.utc).isoformat())
    git_info = _get_git_info()
    config_hash, config_snapshot = _compute_config_hash()
    corpus_info = _get_corpus_info()
    hw = _get_hardware_info()

    for bench_name, bench_data in report.get("benchmarks", {}).items():
        metrics = bench_data.get("metrics", {})

        # Extract batch sizes from metrics
        batch_sizes = {}
        for k in ["batch_size", "embedding_batch_size", "entity_batch_size"]:
            if k in metrics:
                batch_sizes[k] = metrics[k]

        # Extract model choices if available
        model_choices = {}

        # Extract per-stage timings
        timings = {}
        if "stage_times" in metrics:
            timings = metrics["stage_times"]
        timings["total_seconds"] = bench_data.get("duration_seconds", 0)

        # Extract throughput metrics
        throughput = {}
        for mk, mv in metrics.items():
            if isinstance(mv, (int, float)) and "per_sec" in mk:
                throughput[mk] = mv

        # Resource usage
        resource = report.get("resource_usage", {}).get(bench_name, {})
        if resource:
            for rk, rv in resource.items():
                if isinstance(rv, (int, float)):
                    throughput[rk] = rv

        # Detect corpus path from report metadata if available
        run_id = str(uuid.uuid4())[:8]

        entry = BenchmarkEntry(
            run_id=run_id,
            timestamp=timestamp,
            benchmark_name=bench_name,
            git_commit=git_info["commit"],
            git_branch=git_info["branch"],
            git_dirty=git_info["dirty"],
            config_hash=config_hash,
            config_snapshot=config_snapshot,
            corpus_id=corpus_info["id"],
            corpus_path=corpus_info["path"],
            corpus_size_bytes=corpus_info["size_bytes"],
            corpus_file_count=corpus_info["file_count"],
            worker_count=1,  # default; can be overridden
            batch_sizes=batch_sizes,
            model_choices=model_choices,
            hardware=hw,
            status=bench_data.get("status", "unknown"),
            duration_seconds=bench_data.get("duration_seconds", 0),
            timings=timings,
            throughput=throughput,
            failures=[bench_data["error"]] if bench_data.get("error") else [],
            cost=None,
            report_path=str(Path(report_path).resolve()),
            output_links=[],
            tags=[],
            notes="",
        )
        entries.append(entry)

    return entries


# =====================================================================
# Registry
# =====================================================================


class BenchmarkRegistry:
    """JSONL-based benchmark registry with record/query/compare."""

    def __init__(self, path: Optional[str] = None):
        self.path = Path(path) if path else DEFAULT_REGISTRY_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, entry: BenchmarkEntry) -> BenchmarkEntry:
        """Append one entry to the registry."""
        with open(self.path, "a") as f:
            f.write(json.dumps(entry.to_dict(), default=str) + "\n")
        return entry

    def record_from_report(self, report_path: str, **overrides) -> List[BenchmarkEntry]:
        """Parse a benchmark report JSON and record all entries.

        **overrides: passed as kwargs to override fields on each entry
        (e.g. worker_count=4, corpus_path="/path/to/corpus").
        """
        entries = _extract_from_report(report_path)
        recorded = []
        for entry in entries:
            # Apply overrides
            obj = entry.to_dict()
            for k, v in overrides.items():
                if k in obj:
                    obj[k] = v
            entry = BenchmarkEntry.from_dict(obj)
            self.record(entry)
            recorded.append(entry)
        return recorded

    def record_from_test(self, test_name: str, metrics: Dict[str, Any],
                         duration: float, status: str = "passed",
                         error: Optional[str] = None, **kwargs) -> BenchmarkEntry:
        """Record a single test result directly (no report file needed).

        Use this from pytest hooks or test scripts to write results
        directly to the registry.
        """
        git_info = _get_git_info()
        config_hash, config_snapshot = _compute_config_hash()
        corpus_info = _get_corpus_info(kwargs.get("corpus_path"))
        hw = _get_hardware_info()

        entry = BenchmarkEntry(
            run_id=str(uuid.uuid4())[:8],
            timestamp=datetime.now(timezone.utc).isoformat(),
            benchmark_name=test_name,
            git_commit=git_info["commit"],
            git_branch=git_info["branch"],
            git_dirty=git_info["dirty"],
            config_hash=config_hash,
            config_snapshot=config_snapshot,
            corpus_id=corpus_info["id"],
            corpus_path=corpus_info["path"],
            corpus_size_bytes=corpus_info["size_bytes"],
            corpus_file_count=corpus_info["file_count"],
            worker_count=kwargs.get("worker_count", 1),
            batch_sizes=kwargs.get("batch_sizes", {}),
            model_choices=kwargs.get("model_choices", {}),
            hardware=hw,
            status=status,
            duration_seconds=duration,
            timings=kwargs.get("timings", {}),
            throughput={k: v for k, v in metrics.items() if "per_sec" in k and isinstance(v, (int, float))},
            failures=[error] if error else [],
            cost=kwargs.get("cost"),
            report_path=None,
            output_links=[],
            tags=kwargs.get("tags", []),
            notes=kwargs.get("notes", ""),
        )
        self.record(entry)
        return entry

    def list(self, limit: int = 20, benchmark: Optional[str] = None,
             status: Optional[str] = None) -> List[BenchmarkEntry]:
        """List entries, most recent first, with optional filters."""
        entries = self._load_all()
        if benchmark:
            entries = [e for e in entries if e.benchmark_name == benchmark]
        if status:
            entries = [e for e in entries if e.status == status]
        # Sort by timestamp descending
        entries.sort(key=lambda e: e.timestamp, reverse=True)
        return entries[:limit]

    def get(self, run_id: str) -> Optional[BenchmarkEntry]:
        """Get a single entry by run_id."""
        for e in self._load_all():
            if e.run_id == run_id:
                return e
        return None

    def query(self, benchmark: Optional[str] = None,
              sort_by: Optional[str] = None,
              desc: bool = True,
              status: Optional[str] = None,
              config_hash: Optional[str] = None) -> List[BenchmarkEntry]:
        """Query registry with filters and sorting."""
        entries = self._load_all()
        if benchmark:
            entries = [e for e in entries if e.benchmark_name == benchmark]
        if status:
            entries = [e for e in entries if e.status == status]
        if config_hash:
            entries = [e for e in entries if e.config_hash == config_hash]
        if sort_by:
            entries.sort(
                key=lambda e: e.throughput.get(sort_by,
                                               e.timings.get(sort_by, 0)),
                reverse=desc
            )
        return entries

    def compare(self, run_ids: List[str]) -> Dict[str, Any]:
        """Compare multiple runs side by side."""
        all_entries = self._load_all()
        runs = []
        for rid in run_ids:
            for e in all_entries:
                if e.run_id == rid:
                    runs.append(e)
                    break

        if not runs:
            return {"error": "No runs found for given IDs"}

        # Build comparison table
        comparison = {
            "run_ids": run_ids,
            "runs": [],
        }

        for r in runs:
            comparison["runs"].append({
                "run_id": r.run_id,
                "timestamp": r.timestamp,
                "git_commit": r.git_commit[:8] if r.git_commit else "",
                "status": r.status,
                "duration_seconds": r.duration_seconds,
                "throughput": r.throughput,
                "corpus_file_count": r.corpus_file_count,
                "config_hash": r.config_hash,
            })

        return comparison

    def migrate_existing_reports(self, reports_dir: Optional[str] = None) -> List[BenchmarkEntry]:
        """Scan existing benchmark JSON reports and migrate them into the registry."""
        rdir = Path(reports_dir) if reports_dir else self.path.parent
        if not rdir.exists():
            return []

        entries = []
        # Only process timestamped files, skip symlinks and registry itself
        for report_file in sorted(rdir.glob("benchmark_*.json")):
            if report_file.is_symlink():
                continue
            try:
                new_entries = self.record_from_report(str(report_file))
                entries.extend(new_entries)
            except Exception as e:
                print(f"  Skipping {report_file.name}: {e}", file=sys.stderr)
        return entries

    def _load_all(self) -> List[BenchmarkEntry]:
        """Load all entries from the JSONL file."""
        if not self.path.exists():
            return []
        entries = []
        with open(self.path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                    entries.append(BenchmarkEntry.from_dict(d))
                except (json.JSONDecodeError, TypeError, KeyError):
                    continue
        return entries


# =====================================================================
# CLI
# =====================================================================


def cli():
    """Command-line interface for the benchmark registry."""
    parser = argparse.ArgumentParser(description="ORACLE Benchmark Registry")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # record
    p_record = subparsers.add_parser("record", help="Record a benchmark run from a report file")
    p_record.add_argument("--name", help="Benchmark name (if not extracting from report)")
    p_record.add_argument("--output", help="Path to benchmark report JSON")
    p_record.add_argument("--corpus-path", help="Path to corpus used")
    p_record.add_argument("--worker-count", type=int, help="Number of workers")
    p_record.add_argument("--tags", nargs="*", help="Free-form tags")

    # list
    p_list = subparsers.add_parser("list", help="List benchmark entries")
    p_list.add_argument("--limit", type=int, default=20)
    p_list.add_argument("--benchmark", help="Filter by benchmark name")
    p_list.add_argument("--status", help="Filter by status")

    # query
    p_query = subparsers.add_parser("query", help="Query benchmark entries")
    p_query.add_argument("--benchmark", help="Filter by benchmark name")
    p_query.add_argument("--sort-by", help="Sort by throughput metric name")
    p_query.add_argument("--desc", action="store_true", help="Sort descending")
    p_query.add_argument("--status", help="Filter by status")
    p_query.add_argument("--limit", type=int, default=50, help="Max results")

    # compare
    p_compare = subparsers.add_parser("compare", help="Compare runs")
    p_compare.add_argument("--run-id", action="append", required=True, help="Run IDs to compare")

    # latest
    p_latest = subparsers.add_parser("latest", help="Show the latest benchmark entry")

    # migrate
    p_migrate = subparsers.add_parser("migrate", help="Migrate existing reports to registry")
    p_migrate.add_argument("--reports-dir", help="Directory containing benchmark JSON files")

    args = parser.parse_args()
    registry = BenchmarkRegistry()

    if args.command == "record":
        if args.output:
            overrides = {}
            if args.corpus_path:
                overrides["corpus_path"] = args.corpus_path
            if args.worker_count:
                overrides["worker_count"] = args.worker_count
            if args.tags:
                overrides["tags"] = args.tags
            entries = registry.record_from_report(args.output, **overrides)
            for e in entries:
                print(f"  Recorded: {e.benchmark_name} run_id={e.run_id} status={e.status} duration={e.duration_seconds:.2f}s")
        else:
            print("Error: --output required", file=sys.stderr)
            sys.exit(1)

    elif args.command == "list":
        entries = registry.list(limit=args.limit, benchmark=args.benchmark, status=args.status)
        if not entries:
            print("No entries found.")
            return
        print(f"{'run_id':>10} {'timestamp':>20} {'name':<20} {'status':<10} {'duration':>10} {'throughput':>15} {'git':>8}")
        print("-" * 100)
        for e in entries:
            tp = next(iter(e.throughput.values()), "")
            tp_str = f"{tp:.1f}" if isinstance(tp, float) else str(tp)
            git = e.git_commit[:8] if e.git_commit else "unknown"
            print(f"{e.run_id:>10} {e.timestamp[:19]:>20} {e.benchmark_name:<20} {e.status:<10} {e.duration_seconds:>10.2f} {tp_str:>15} {git:>8}")

    elif args.command == "query":
        entries = registry.query(
            benchmark=args.benchmark,
            sort_by=args.sort_by,
            desc=args.desc,
            status=args.status,
        )
        if not entries:
            print("No entries found.")
            return
        entries = entries[:args.limit]
        print(f"{'run_id':>10} {'timestamp':>20} {'name':<20} {'status':<10} {'duration':>10} {'sort_metric':>15}")
        print("-" * 95)
        for e in entries:
            if args.sort_by:
                metric = e.throughput.get(args.sort_by, e.timings.get(args.sort_by, 0))
            else:
                metric = ""
            metric_str = f"{metric:.1f}" if isinstance(metric, (int, float)) else str(metric)
            print(f"{e.run_id:>10} {e.timestamp[:19]:>20} {e.benchmark_name:<20} {e.status:<10} {e.duration_seconds:>10.2f} {metric_str:>15}")

    elif args.command == "compare":
        result = registry.compare(args.run_id)
        if "error" in result:
            print(result["error"])
            sys.exit(1)
        # Print comparison table
        runs = result["runs"]
        headers = ["run_id", "timestamp", "git", "status", "duration"]
        # Collect all throughput keys
        tp_keys = set()
        for r in runs:
            tp_keys.update(r["throughput"].keys())
        headers.extend(sorted(tp_keys))

        col_widths = {h: max(len(h), max(len(str(r.get(h, ""))) for r in runs)) for h in headers}
        print("  ".join(h.ljust(col_widths[h]) for h in headers))
        print("-" * sum(col_widths.values()))
        for r in runs:
            row = []
            for h in headers:
                if h in r:
                    val = r[h]
                elif h in tp_keys:
                    val = r["throughput"].get(h, "")
                else:
                    val = ""
                if isinstance(val, float):
                    val = f"{val:.2f}"
                elif h == "git" and len(str(val)) > 8:
                    val = str(val)[:8]
                row.append(str(val).ljust(col_widths[h]))
            print("  ".join(row))

    elif args.command == "latest":
        entries = registry.list(limit=1)
        if not entries:
            print("No entries found.")
            return
        e = entries[0]
        print(f"Run ID:        {e.run_id}")
        print(f"Timestamp:     {e.timestamp}")
        print(f"Benchmark:     {e.benchmark_name}")
        print(f"Status:        {e.status}")
        print(f"Duration:      {e.duration_seconds:.2f}s")
        print(f"Git commit:    {e.git_commit[:12] if e.git_commit else 'unknown'}")
        print(f"Config hash:   {e.config_hash}")
        print(f"Corpus:        {e.corpus_id} ({e.corpus_file_count} files, {e.corpus_size_bytes / 1024 / 1024:.1f} MB)")
        print(f"Throughput:    {json.dumps(e.throughput, indent=2)}")
        print(f"Timings:       {json.dumps(e.timings, indent=2)}")

    elif args.command == "migrate":
        entries = registry.migrate_existing_reports(args.reports_dir)
        print(f"Migrated {len(entries)} benchmark entries into registry at {registry.path}")
        if entries:
            print(f"  Latest entry: {entries[-1].benchmark_name} run_id={entries[-1].run_id}")


if __name__ == "__main__":
    cli()
