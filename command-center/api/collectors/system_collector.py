"""System metrics collector using psutil and pynvml.

Polls CPU, memory, disk, network, and GPU metrics on a configurable interval.
Provides async methods to start polling in the background and retrieve the latest snapshot.
"""

import asyncio
import logging
import time
from datetime import datetime

import psutil

logger = logging.getLogger(__name__)

# Attempt to import pynvml -- graceful fallback if unavailable
try:
    import pynvml

    _pynvml_available = True
except ImportError:
    _pynvml_available = False
    pynvml = None  # type: ignore
    logger.warning("pynvml not available -- GPU metrics will be disabled")


def _nvml_init_or_none():
    """Initialise NVML and return True on success, False otherwise."""
    if not _pynvml_available:
        return False
    try:
        pynvml.nvmlInit()
        return True
    except Exception:
        logger.exception("Failed to initialise NVML")
        return False


def _nvml_shutdown():
    """Shut down NVML gracefully."""
    if _pynvml_available and pynvml is not None:
        try:
            pynvml.nvmlShutdown()
        except Exception:
            pass


def _get_cpu_metrics() -> dict:
    """Collect CPU metrics."""
    pct = psutil.cpu_percent(interval=0.1)
    per_cpu = psutil.cpu_percent(interval=0, percpu=True)

    freq = psutil.cpu_freq()
    cpu_freq_current = round(freq.current, 1) if freq else None
    cpu_freq_max = round(freq.max, 1) if freq else None

    try:
        load_avg = psutil.getloadavg()
    except (OSError, AttributeError):
        load_avg = None

    return {
        "percent": pct,
        "per_cpu": [round(v, 1) for v in per_cpu],
        "cpu_count": psutil.cpu_count(logical=True),
        "cpu_freq_current": cpu_freq_current,
        "cpu_freq_max": cpu_freq_max,
        "load_avg_1": round(load_avg[0], 2) if load_avg else None,
        "load_avg_5": round(load_avg[1], 2) if load_avg else None,
        "load_avg_15": round(load_avg[2], 2) if load_avg else None,
    }


def _get_memory_metrics() -> dict:
    """Collect system and swap memory metrics."""
    vm = psutil.virtual_memory()
    swp = psutil.swap_memory()
    return {
        "total": vm.total,
        "used": vm.used,
        "available": vm.available,
        "percent": round(vm.percent, 1),
        "swap_total": swp.total,
        "swap_used": swp.used,
        "swap_free": swp.free,
        "swap_percent": round(swp.percent, 1),
    }


def _get_disk_metrics() -> list[dict]:
    """Collect disk metrics for all physical mount points."""
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append({
                "mountpoint": part.mountpoint,
                "device": part.device,
                "fstype": part.fstype,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": round(usage.percent, 1),
            })
        except PermissionError:
            logger.warning("Permission denied reading disk %s", part.mountpoint)
        except OSError:
            pass
    return disks


def _get_gpu_metrics() -> list[dict]:
    """Collect per-GPU metrics via pynvml."""
    if not _pynvml_available:
        return []

    gpu_count = 0
    try:
        gpu_count = pynvml.nvmlDeviceGetCount()
    except Exception:
        logger.exception("Failed to get GPU count from NVML")
        return []

    gpus = []
    for idx in range(gpu_count):
        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(idx)
            name = pynvml.nvmlDeviceGetName(handle)
            # Handle bytes vs str on newer pynvml
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="replace")

            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)

            util = pynvml.nvmlDeviceGetUtilizationRates(handle)

            # Power values may not be available on all GPUs
            power_watts = None
            power_limit = None
            try:
                power_mw = pynvml.nvmlDeviceGetPowerUsage(handle)
                power_watts = round(power_mw / 1000.0, 1)
            except Exception:
                pass
            try:
                power_limit_mw = pynvml.nvmlDeviceGetPowerManagementLimit(handle)
                power_limit = round(power_limit_mw / 1000.0, 1)
            except Exception:
                pass

            fan_speed = 0
            try:
                fan_speed = pynvml.nvmlDeviceGetFanSpeed(handle)
            except Exception:
                pass

            gpus.append({
                "index": idx,
                "name": name,
                "memory_total": mem_info.total,
                "memory_used": mem_info.used,
                "memory_free": mem_info.free,
                "memory_percent": round(mem_info.used / mem_info.total * 100, 1) if mem_info.total else 0.0,
                "temperature_c": temp,
                "utilization_gpu": float(util.gpu),
                "utilization_memory": float(util.memory),
                "power_watts": power_watts,
                "power_limit_watts": power_limit,
                "fan_speed_percent": float(fan_speed),
            })
        except Exception:
            logger.exception("Failed to read GPU %d metrics", idx)
    return gpus


class SystemCollector:
    """Async background collector that periodically snapshots system metrics.

    Usage::

        collector = SystemCollector(poll_interval=5.0)
        await collector.start()
        snapshot = collector.get_latest()       # blocking, returns dict/None
        snapshot = await collector.get_latest_async()
        await collector.stop()
    """

    def __init__(self, poll_interval: float = 5.0):
        self._interval = poll_interval
        self._latest: dict | None = None
        self._task: asyncio.Task | None = None
        self._nvml_init = False
        self._prev_network: psutil._common.snetio | None = None
        self._prev_net_time: float | None = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        """Start the background polling loop."""
        if self._task is not None:
            return

        self._nvml_init = _nvml_init_or_none()
        # Prime previous network snapshot (instant so the first delta makes sense)
        self._prev_network = psutil.net_io_counters(pernic=False)
        self._prev_net_time = time.monotonic()
        # Take an initial snapshot so get_latest() returns something immediately
        self._latest = self._collect_snapshot()

        self._task = asyncio.create_task(self._poll_loop(), name="system-collector")
        logger.info("SystemCollector started (poll interval: %.1fs, GPU: %s)",
                     self._interval, "enabled" if self._nvml_init else "disabled")

    async def stop(self) -> None:
        """Stop the background polling loop and clean up NVML."""
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        _nvml_shutdown()
        self._nvml_init = False
        logger.info("SystemCollector stopped")

    # ------------------------------------------------------------------ public API
    def get_latest(self) -> dict | None:
        """Return the latest snapshot (or None if polling hasn't produced one)."""
        return self._latest

    async def get_latest_async(self) -> dict | None:
        """Async wrapper for get_latest()."""
        return self.get_latest()

    # ------------------------------------------------------------------ internals
    async def _poll_loop(self) -> None:
        """Main background loop that collects and stores snapshots."""
        while True:
            try:
                self._latest = self._collect_snapshot()
            except Exception:
                logger.exception("Error during metrics collection")
            await asyncio.sleep(self._interval)

    def _collect_snapshot(self) -> dict:
        """Collect one full snapshot synchronously (runs inside asyncio.to_thread)."""
        cpu = _get_cpu_metrics()
        memory = _get_memory_metrics()
        disks = _get_disk_metrics()
        gpus = _get_gpu_metrics()
        network = self._get_network_metrics()

        return {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "cpu": cpu,
            "memory": memory,
            "disks": disks,
            "network": network,
            "gpus": gpus,
            "gpu_available": self._nvml_init,
        }

    def _get_network_metrics(self) -> dict:
        """Collect aggregate and per-interface network metrics with rate calculation."""
        now_net = psutil.net_io_counters(pernic=False)
        now_time = time.monotonic()

        rx_rate = 0.0
        tx_rate = 0.0

        if self._prev_network is not None and self._prev_net_time is not None:
            elapsed = now_time - self._prev_net_time
            if elapsed > 0:
                rx_rate = max(0, (now_net.bytes_recv - self._prev_network.bytes_recv) / elapsed)
                tx_rate = max(0, (now_net.bytes_sent - self._prev_network.bytes_sent) / elapsed)

        self._prev_network = now_net
        self._prev_net_time = now_time

        # Per-interface breakdown
        per_if = psutil.net_io_counters(pernic=True)
        interfaces = []
        for iface, counters in per_if.items():
            interfaces.append({
                "interface": iface,
                "bytes_sent": counters.bytes_sent,
                "bytes_recv": counters.bytes_recv,
                "packets_sent": counters.packets_sent,
                "packets_recv": counters.packets_recv,
            })

        return {
            "total_bytes_sent": now_net.bytes_sent,
            "total_bytes_recv": now_net.bytes_recv,
            "total_packets_sent": now_net.packets_sent,
            "total_packets_recv": now_net.packets_recv,
            "per_interface": interfaces,
            "send_rate_bytes_per_sec": round(tx_rate, 1),
            "recv_rate_bytes_per_sec": round(rx_rate, 1),
        }
