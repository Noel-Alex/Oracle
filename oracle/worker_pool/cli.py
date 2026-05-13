"""
ORACLE Pool Manager CLI — control worker pool via command line.

Usage:
    python -m oracle.worker_pool.cli start --role parser --count 2
    python -m oracle.worker_pool.cli stop --worker-id parser-01 --all
    python -m oracle.worker_pool.cli list
    python -m oracle.worker_pool.cli health
    python -m oracle.worker_pool.cli drain
    python -m oracle.worker_pool.cli status
    python -m oracle.worker_pool.cli start --role embedder --count 3 --role parser --count 1
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("oracle.pool_cli")


def _get_project_root() -> Path:
    """Find the project root (oracle/ directory's parent)."""
    return Path(__file__).resolve().parents[2]


def cmd_start(args, pm):
    """Start workers by role."""
    # Parse role pairs: --role parser --count 2 --role embedder --count 1
    role_counts = []
    for i in range(0, len(args.role), 2):
        role = args.role[i]
        count = int(args.role[i + 1]) if i + 1 < len(args.role) and args.role[i + 1].isdigit() else 1
        role_counts.append((role, count))

    results = []
    for role, count in role_counts:
        for i in range(count):
            try:
                rec = pm.start_worker(role=role)
                results.append({
                    "worker_id": rec.worker_id,
                    "role": rec.role,
                    "pid": rec.pid,
                    "health_port": rec.health_port,
                    "capabilities": sorted(rec.capabilities),
                })
            except Exception as e:
                results.append({"role": role, "error": str(e)})

    # Also handle the shorthand: --role parser parser --count 2
    if hasattr(args, 'count') and args.count:
        role = args.role[0] if args.role else "parser"
        for i in range(args.count):
            try:
                rec = pm.start_worker(role=role)
                results.append({
                    "worker_id": rec.worker_id,
                    "role": rec.role,
                    "pid": rec.pid,
                    "health_port": rec.health_port,
                    "capabilities": sorted(rec.capabilities),
                })
            except Exception as e:
                results.append({"role": role, "error": str(e)})

    print(json.dumps(results, indent=2))


def cmd_stop(args, pm):
    """Stop workers."""
    graceful = not getattr(args, 'force', False)
    if getattr(args, 'all', False):
        results = pm.stop_all(graceful=graceful)
        print(json.dumps(results, indent=2))
    elif getattr(args, 'worker_id', None):
        ok = pm.stop_worker(args.worker_id, graceful=graceful)
        print(json.dumps({"worker_id": args.worker_id, "stopped": ok}, indent=2))
    else:
        logger.error("specify --all or --worker-id")
        sys.exit(1)


def cmd_list(args, pm):
    """List all workers."""
    workers = []
    for rec in pm.registry.list_all():
        d = rec.to_dict()
        proc = pm._processes.get(rec.worker_id)
        if proc:
            d["process_exit_code"] = proc.poll()
        workers.append(d)
    print(json.dumps(workers, indent=2))


def cmd_health(args, pm):
    """Check health of workers."""
    wid = getattr(args, 'worker_id', None)
    if wid:
        result = pm.check_health(wid)
    else:
        result = pm.check_all_health()
    print(json.dumps(result, indent=2))


def cmd_drain(args, pm):
    """Gracefully drain all workers."""
    result = asyncio.run(pm.drain_all(timeout=float(getattr(args, 'timeout', 15))))
    print(json.dumps(result, indent=2))


def cmd_status(args, pm):
    """Full pool status."""
    snap = pm.status()
    print(json.dumps(snap, indent=2))


def cmd_dead(args, pm):
    """Detect and handle dead workers."""
    dead = pm.detect_and_handle_dead_workers()
    abandoned = pm.get_abandoned_tasks()
    print(json.dumps({
        "newly_dead": dead,
        "abandoned_tasks": abandoned,
    }, indent=2))


def cmd_recover(args, pm):
    """Recover abandoned tasks by re-publishing to NATS."""
    target_role = getattr(args, 'role', None)
    result = asyncio.run(pm.recover_abandoned_tasks(target_role=target_role))
    print(json.dumps(result, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="oracle-pool",
        description="ORACLE Worker Pool Manager CLI",
    )
    ap.add_argument("--nats-url", default=os.getenv("ORACLE_NATS_URL", "nats://localhost:4222"))
    ap.add_argument("--project-root", default=str(_get_project_root()))
    sub = ap.add_subparsers(dest="action", required=True)

    # start
    sp = sub.add_parser("start", help="Start workers")
    sp.add_argument("--role", action="append", required=True, help="Role name(s), e.g. parser embedder")
    sp.add_argument("--count", type=int, help="Count (applied to first role)")
    sp.set_defaults(func=cmd_start)

    # stop
    sp = sub.add_parser("stop", help="Stop workers")
    sp.add_argument("--worker-id")
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_stop)

    # list
    sp = sub.add_parser("list", help="List workers")
    sp.set_defaults(func=cmd_list)

    # health
    sp = sub.add_parser("health", help="Check health")
    sp.add_argument("--worker-id")
    sp.set_defaults(func=cmd_health)

    # drain
    sp = sub.add_parser("drain", help="Graceful drain")
    sp.add_argument("--timeout", default=15, type=int)
    sp.set_defaults(func=cmd_drain)

    # status
    sp = sub.add_parser("status", help="Pool status")
    sp.set_defaults(func=cmd_status)

    # dead
    sp = sub.add_parser("dead", help="Detect dead workers")
    sp.set_defaults(func=cmd_dead)

    # recover
    sp = sub.add_parser("recover", help="Recover abandoned tasks")
    sp.add_argument("--role", help="Filter by role")
    sp.set_defaults(func=cmd_recover)

    args = ap.parse_args()
    from oracle.worker_pool import create_pool_manager
    pm = create_pool_manager(project_root=args.project_root)
    pm.nats_url = args.nats_url
    args.func(args, pm)


if __name__ == "__main__":
    main()
