"""
ORACLE Worker Pool Manager — process and container management.

Manages the lifecycle of multiple ORACLE worker processes:
- Start N local workers with specific roles
- Stop individual or all workers
- Monitor health via HTTP endpoints
- Graceful drain and shutdown
- Detect dead workers and surface abandoned tasks
- CLI for pool operations
"""
from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

# Registry lives in same module so CLI-only usage doesn't need async setup
from .worker_registry import (
    WorkerRegistry,
    WorkerRecord,
    WorkerStatus,
    VALID_ROLES,
    ROLE_CAPABILITIES,
)

logger = logging.getLogger("oracle.worker_pool.pool_manager")


# ---------------------------------------------------------------------------
# Health probe (sync HTTP — no async dep required)
# ---------------------------------------------------------------------------

def _probe_health(host: str, port: int, timeout: float = 2.0) -> Optional[Dict[str, Any]]:
    """Hit /health then /stats on a worker. Returns JSON dict or None."""
    try:
        import urllib.request
        import urllib.error
        for path in ("/stats", "/health"):
            url = f"http://{host}:{port}{path}"
            req = urllib.request.Request(url, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if resp.status == 200:
                        return json.loads(resp.read().decode()) if path == "/stats" else {"status": "ok"}
            except urllib.error.HTTPError:
                continue
    except Exception:
        pass
    return None


def _check_alive(pid: int) -> bool:
    """Check if a process is alive."""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Pool Manager
# ---------------------------------------------------------------------------

class PoolManager:
    """Manages a pool of ORACLE worker subprocesses.

    Each worker is a python -m oracle.worker subprocess with role-specific
    environment variables. The manager tracks process PIDs, ports, and
    health state in a WorkerRegistry.
    """

    def __init__(
        self,
        project_root: Optional[str] = None,
        nats_url: str = "nats://localhost:4222",
        nats_auth_token: Optional[str] = None,
        base_health_port: int = 18080,
        heartbeat_interval: float = 15.0,
        heartbeat_timeout: float = 30.0,
        python_executable: Optional[str] = None,
    ):
        self.project_root = Path(project_root) if project_root else Path(__file__).resolve().parents[1]
        self.nats_url = nats_url
        self.nats_auth_token = nats_auth_token
        self.base_health_port = base_health_port
        self.heartbeat_interval = heartbeat_interval
        self.registry = WorkerRegistry(heartbeat_timeout=heartbeat_timeout)
        self.python = python_executable or sys.executable
        self._next_port = base_health_port
        self._shutdown_event = asyncio.Event()
        self._hb_task: Optional[asyncio.Task] = None
        self._processes: Dict[str, subprocess.Popen] = {}

        atexit.register(self._exit_cleanup)

    # --- Process management ---

    def _allocate_port(self) -> int:
        port = self._next_port
        self._next_port += 1
        return port

    def start_worker(
        self,
        role: str,
        extra_capabilities: Optional[Set[str]] = None,
        worker_id: Optional[str] = None,
    ) -> WorkerRecord:
        """Start a new worker subprocess with the given role.

        Returns the WorkerRecord with pid and health_port populated.
        """
        if role not in VALID_ROLES:
            raise ValueError(f"Unknown role '{role}', must be one of {sorted(VALID_ROLES)}")

        capabilities = ROLE_CAPABILITIES.get(role, set())
        if extra_capabilities:
            capabilities = capabilities | extra_capabilities
        caps_str = ",".join(sorted(capabilities)) if capabilities else "all"

        health_port = self._allocate_port()
        wid = worker_id or f"{role}-{time.strftime('%H%M%S')}-{os.getpid()}"

        # Register in registry first
        record = self.registry.register(
            worker_id=wid,
            role=role,
            capabilities=capabilities,
            health_port=health_port,
        )

        # Build environment
        env = os.environ.copy()
        env.update({
            "ORACLE_WORKER_ID": wid,
            "ORACLE_NATS_URL": self.nats_url,
            "ORACLE_HEALTH_PORT": str(health_port),
            "ORACLE_CAPABILITIES": caps_str,
            "PYTHONUNBUFFERED": "1",
        })
        if self.nats_auth_token:
            env["NATS_AUTH_TOKEN"] = self.nats_auth_token

        # Build command
        cmd = [
            self.python, "-m", "oracle.worker",
            "--nats-url", self.nats_url,
            "--capabilities", caps_str,
            "--worker-id", wid,
            "--health-port", str(health_port),
        ]

        # Launch process
        proc = subprocess.Popen(
            cmd,
            cwd=str(self.project_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            preexec_fn=os.setsid,  # process group for clean kill
        )

        self._processes[wid] = proc
        logger.info("worker_started pid=%d wid=%s role=%s port=%d caps=%s",
                      proc.pid, wid, role, health_port, caps_str)

        # Update registry with PID
        rec = self.registry.get(wid)
        if rec:
            # We need to update PID — do a new register or just update
            new_rec = WorkerRecord(
                worker_id=rec.worker_id,
                role=rec.role,
                capabilities=rec.capabilities,
                status=WorkerStatus.RUNNING,
                pid=proc.pid,
                started_at=rec.started_at,
                last_heartbeat=time.time(),
                health_port=rec.health_port,
                current_task=None,
                metadata={"cmd": " ".join(cmd)},
            )
            # Direct dict update since we have the lock
            with self.registry._lock:
                self.registry._workers[wid] = new_rec

        rec = self.registry.get(wid)
        assert rec is not None
        return rec

    def stop_worker(self, worker_id: str, graceful: bool = True, timeout: float = 10.0) -> bool:
        """Stop a single worker.

        If graceful=True, sends SIGTERM and waits for drain.
        If graceful=False, sends SIGKIMmediately.
        """
        proc = self._processes.get(worker_id)
        if proc is None:
            logger.warning("worker_not_found_in_processes id=%s — checking registry", worker_id)
            rec = self.registry.get(worker_id)
            if rec and rec.pid:
                proc = self._find_process_by_pid(rec.pid)
            if proc is None:
                self.registry.update_status(worker_id, WorkerStatus.STOPPED)
                return False

        rec = self.registry.get(worker_id)

        if graceful:
            self.registry.update_status(worker_id, WorkerStatus.DRAINING)
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except OSError:
                pass
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                logger.warning("worker_drain_timeout id=%s — force killing", worker_id)
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    pass
                proc.wait(timeout=5)
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                pass
            proc.wait(timeout=5)

        self.registry.update_status(worker_id, WorkerStatus.STOPPED)
        if worker_id in self._processes:
            del self._processes[worker_id]
        logger.info("worker_stopped id=%s graceful=%s", worker_id, graceful)
        return True

    def _find_process_by_pid(self, pid: int) -> Optional[subprocess.Popen]:
        """Look up a Popen object by PID."""
        for wid, proc in self._processes.items():
            if proc.pid == pid:
                return proc
        return None

    def stop_all(self, graceful: bool = True, timeout_per_worker: float = 10.0) -> Dict[str, bool]:
        """Stop all workers. Returns {worker_id: success}."""
        results = {}
        for wid in list(self._processes.keys()):
            results[wid] = self.stop_worker(wid, graceful=graceful, timeout=timeout_per_worker)
        return results

    async def drain_all(self, timeout: float = 15.0) -> Dict[str, bool]:
        """Gracefully drain all workers (SIGTERM, wait, then SIGKILL)."""
        # First signal all to drain
        for wid, proc in self._processes.items():
            self.registry.update_status(wid, WorkerStatus.DRAINING)
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except OSError:
                pass

        # Wait for each
        results = {}
        for wid, proc in self._processes.items():
            try:
                await asyncio.get_event_loop().run_in_executor(None, proc.wait, timeout)
                results[wid] = True
            except Exception:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    await asyncio.get_event_loop().run_in_executor(None, proc.wait, 5)
                except OSError:
                    pass
                results[wid] = False
            self.registry.update_status(wid, WorkerStatus.STOPPED)

        self._processes.clear()
        return results

    # --- Health monitoring ---

    def check_health(self, worker_id: str) -> Dict[str, Any]:
        """Check a single worker's health via HTTP + process check."""
        rec = self.registry.get(worker_id)
        if rec is None:
            return {"worker_id": worker_id, "error": "not found"}

        probe_start = time.monotonic()
        process_alive = _check_alive(rec.pid) if rec.pid else False
        http_data = _probe_health("127.0.0.1", rec.health_port) if rec.pid else None
        probe_duration = time.monotonic() - probe_start

        # Record health probe latency
        try:
            from oracle.telemetry.metrics import get_metrics_collector
            reg = get_metrics_collector()
            reg.health_check(rec.role, probe_duration)
        except Exception:
            pass

        if not process_alive and rec.status != WorkerStatus.STOPPED:
            self.registry.update_status(worker_id, WorkerStatus.DEAD)
            self.registry.record_abandoned_task(
                worker_id,
                task_id=rec.current_task or "unknown",
                capability=rec.role,
            )

        return {
            "worker_id": worker_id,
            "role": rec.role,
            "status": rec.status.value,
            "pid": rec.pid,
            "process_alive": process_alive,
            "http_healthy": http_data is not None,
            "http_stats": http_data,
            "uptime": round(rec.uptime, 1),
            "last_heartbeat_age": round(time.time() - rec.last_heartbeat, 1),
            "probe_duration_ms": round(probe_duration * 1000, 2),
        }

    def check_all_health(self) -> List[Dict[str, Any]]:
        """Check health of all registered workers."""
        return [self.check_health(w.worker_id) for w in self.registry.list_all()]

    def detect_and_handle_dead_workers(self) -> List[str]:
        """Detect dead workers via heartbeat timeout, mark them dead, record abandoned tasks."""
        newly_dead = self.registry.mark_heartbeat_timeouts_as_dead()
        for wid in newly_dead:
            rec = self.registry.get(wid)
            if rec and rec.pid:
                self.registry.record_abandoned_task(
                    wid,
                    task_id=rec.current_task or "unknown",
                    capability=rec.role,
                )
                # Clean up zombie process
                proc = self._processes.get(wid)
                if proc and not _check_alive(proc.pid):
                    proc.wait()  # reap
                    del self._processes[wid]
        return newly_dead

    # --- Heartbeat loop ---

    async def start_heartbeat_loop(self, interval: Optional[float] = None) -> None:
        """Start the background heartbeat monitor loop."""
        if self._hb_task is not None:
            return
        self._hb_task = asyncio.create_task(
            self._heartbeat_loop(interval or self.heartbeat_interval)
        )

    async def _heartbeat_loop(self, interval: float) -> None:
        """Periodically check for dead workers and re-emit heartbeat for alive ones."""
        while not self._shutdown_event.is_set():
            try:
                dead = self.detect_and_handle_dead_workers()
                if dead:
                    logger.warning("dead_workers_detected ids=%s", dead)

                # Check process health for alive workers
                for rec in self.registry.list_alive():
                    proc = self._processes.get(rec.worker_id)
                    if proc and not _check_alive(proc.pid):
                        # Process exited — heartbeat won't come anymore
                        self.registry.update_status(rec.worker_id, WorkerStatus.DEAD)
                        self.registry.record_abandoned_task(
                            rec.worker_id,
                            task_id=rec.current_task or "unknown",
                            capability=rec.role,
                        )
                        logger.warning("worker_process_exited id=%s pid=%s", rec.worker_id, rec.pid)

                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("heartbeat_loop_error")
                await asyncio.sleep(interval)

    async def stop_heartbeat_loop(self) -> None:
        if self._hb_task:
            self._hb_task.cancel()
            try:
                await self._hb_task
            except asyncio.CancelledError:
                pass
            self._hb_task = None

    # --- NATS heartbeat listener ---

    async def start_nats_heartbeat_listener(
        self,
        nats_subject: str = "oracle.agents.>",
    ) -> None:
        """Subscribe to NATS heartbeat messages and update registry.

        Workers publish AgentHeartbeatMessage to oracle.agents.<investigation_id>.heartbeat.
        This listener extracts the worker_id and updates the registry heartbeat.
        """
        try:
            import nats
            from nats.js.api import ConsumerConfig, AckPolicy, DeliverPolicy
        except ImportError:
            logger.warning("nats-py not installed, skipping NATS heartbeat listener")
            return

        self._heartbeat_listener_task = asyncio.create_task(
            self._nats_heartbeat_loop(nats_subject)
        )

    async def _nats_heartbeat_loop(self, subject: str) -> None:
        """Background loop: consume heartbeat messages via wildcard subscription."""
        import json
        try:
            import nats
        except ImportError:
            return

        try:
            nc = await nats.connect(
                self.nats_url,
                name="pool-manager-listener",
            )

            # Wildcard subscription catches all heartbeats across investigations
            async def cb(msg):
                try:
                    data = json.loads(msg.data.decode())
                    worker_id = data.get("worker_id") or data.get("agent_id")
                    if worker_id:
                        self.registry.heartbeat(worker_id)
                        await msg.ack()
                except Exception:
                    logger.exception("heartbeat_parse_error")

            sub = await nc.subscribe(subject, cb=cb)
            logger.info("nats_heartbeat_listener_started subject=%s", subject)

            # Keep running until shutdown
            while not self._shutdown_event.is_set():
                await asyncio.sleep(1)

            await nc.close()
            logger.info("nats_heartbeat_listener_stopped")
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("nats_heartbeat_listener_error")

    async def stop_nats_heartbeat_listener(self) -> None:
        if hasattr(self, "_heartbeat_listener_task") and self._heartbeat_listener_task:
            self._heartbeat_listener_task.cancel()
            try:
                await self._heartbeat_listener_task
            except asyncio.CancelledError:
                pass
            self._heartbeat_listener_task = None

    # --- Task recovery ---

    async def recover_abandoned_tasks(
        self,
        target_role: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Re-publish abandoned tasks to NATS for recovery.

        Tasks are re-published to the appropriate capability subject
        so that any available worker of that role can pick them up.

        Args:
            target_role: If specified, only recover tasks of this role.

        Returns dict with recovered task details.
        """
        try:
            import nats
        except ImportError:
            return {"error": "nats-py not installed"}

        abandoned = self.get_abandoned_tasks()
        if not abandoned:
            return {"recovered": 0, "tasks": []}

        try:
            nc = await nats.connect(
                self.nats_url,
                token=self.nats_auth_token,
                name="task-recovery",
                connect_timeout=5.0,
            )
            js = nc.jetstream()
        except Exception as e:
            return {"error": f"NATS connection failed: {e}", "abandoned_count": len(abandoned)}

        from oracle.ingestion.nats_protocol import (
            TaskCommandMessage,
            TaskAction,
            validate_message,
        )

        recovered = []
        failed = []

        for entry in abandoned:
            if target_role and entry.get("capability") != target_role:
                continue

            wid = entry["worker_id"]
            task_id = entry["task_id"]
            capability = entry["capability"]

            # Map capability back to subject
            capability_subjects = {
                "parsing": "oracle.tasks.parsing",
                "extraction": "oracle.tasks.extraction",
                "embedding": "oracle.tasks.embedding",
                "graph_writes": "oracle.tasks.graph_writes",
                "investigation": "oracle.tasks.investigation",
            }
            subject = capability_subjects.get(capability, f"oracle.tasks.{capability}")

            # Build a TaskCommandMessage for re-dispatch
            msg = TaskCommandMessage(
                correlation_id=f"recovered-{task_id}",
                investigation_id="recovery",
                action=TaskAction.CREATE,
                capability=capability,
                payload={
                    "original_task_id": task_id,
                    "recovered_from": wid,
                    "recovered_at": entry["died_at"],
                    "retry_count": 1,
                },
                priority=8,  # high priority for recovered tasks
            )

            try:
                ack = await js.publish(
                    subject=subject,
                    payload=msg.to_json(),
                    timeout=10.0,
                )
                recovered.append({
                    "original_task_id": task_id,
                    "new_correlation_id": msg.correlation_id,
                    "recovered_from": wid,
                    "capability": capability,
                    "nats_stream_seq": ack.seq if hasattr(ack, "seq") else None,
                })
                logger.info("task_recovered original=%s new_correlation=%s", task_id, msg.correlation_id)
            except Exception as e:
                failed.append({
                    "task_id": task_id,
                    "error": str(e),
                })
                logger.error("task_recovery_failed task_id=%s error=%s", task_id, e)

        await nc.close()

        return {
            "recovered": len(recovered),
            "failed": len(failed),
            "tasks": recovered,
            "errors": failed,
        }

    # --- Abandoned tasks ---

    def get_abandoned_tasks(self) -> List[Dict[str, Any]]:
        """Return tasks that were in-flight when workers died."""
        return self.registry.drain_abandoned_tasks()

    # --- Status ---

    def status(self) -> Dict[str, Any]:
        """Full pool status snapshot."""
        snap = self.registry.snapshot()
        alive_workers = []
        for w in snap["workers"]:
            wid = w["worker_id"]
            proc = self._processes.get(wid)
            if proc:
                w["process_exit_code"] = proc.poll()
            alive_workers.append(w)
        snap["workers"] = alive_workers
        return snap

    def _exit_cleanup(self) -> None:
        """atexit handler — try to stop workers cleanly."""
        for wid in list(self._processes.keys()):
            proc = self._processes[wid]
            if proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except OSError:
                    pass

    async def close(self) -> None:
        """Async cleanup: stop heartbeat, drain workers."""
        await self.stop_heartbeat_loop()
        await self.drain_all()
        self._shutdown_event.set()


# ---------------------------------------------------------------------------
# Factory — create a PoolManager from environment / defaults
# ---------------------------------------------------------------------------

def create_pool_manager(
    project_root: Optional[str] = None,
) -> PoolManager:
    """Create a PoolManager reading from environment variables."""
    nats_url = os.getenv("ORACLE_NATS_URL", "nats://localhost:4222")
    token = os.getenv("NATS_AUTH_TOKEN") or os.getenv("ORACLE_NATS_TOKEN")
    port = int(os.getenv("ORACLE_POOL_BASE_PORT", "18080"))
    return PoolManager(
        project_root=project_root,
        nats_url=nats_url,
        nats_auth_token=token,
        base_health_port=port,
    )


__all__ = [
    "PoolManager",
    "create_pool_manager",
    "WorkerRegistry",
    "WorkerRecord",
    "WorkerStatus",
    "VALID_ROLES",
    "ROLE_CAPABILITIES",
]
