"""
ORACLE GPU Mutex System

Provides GPU access control with priority queue to prevent VRAM exhaustion.
Supports multiple priority levels and fair scheduling.
"""

import asyncio
from enum import Enum
from typing import Optional, Callable, Any
from dataclasses import dataclass, field
from contextlib import asynccontextmanager
import structlog

log = structlog.get_logger()


class GPUPriority(Enum):
    """GPU access priority levels."""
    INGESTION_EMBEDDING = 1  # Highest priority - ingestion is time-critical
    INVESTIGATION_REASONING = 2  # Medium priority - investigations are important
    VISUALIZATION = 3  # Lowest priority - visualization is nice-to-have


@dataclass(order=True)
class GPURequest:
    """GPU access request with priority."""
    priority: int
    request_id: str
    task_name: str
    future: asyncio.Future = field(compare=False, default=None)
    
    def __post_init__(self):
        if self.future is None:
            self.future = asyncio.Future()


class GPUMutex:
    """
    GPU mutex with priority queue for fair GPU access.
    
    Prevents VRAM exhaustion by serializing GPU access and
    prioritizing critical operations.
    """
    
    def __init__(self, timeout: int = 300):
        """
        Initialize GPU mutex.
        
        Args:
            timeout: Maximum time to wait for GPU access (seconds)
        """
        self._lock = asyncio.Lock()
        self._timeout = timeout
        self._current_holder: Optional[str] = None
        self._request_queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._active = False
        self._processor_task: Optional[asyncio.Task] = None
        self._processor_started = False
        log.info("gpu_mutex_initialized", timeout=timeout)
    
    async def _ensure_processor_started(self):
        """Ensure the background processor is running."""
        if not self._processor_started:
            self._processor_started = True
            self._processor_task = asyncio.create_task(self._process_queue())
            log.debug("gpu_mutex_processor_started")
    
    async def _process_queue(self):
        """Background task to process the request queue."""
        while True:
            try:
                # Wait for a request with timeout
                try:
                    request = await asyncio.wait_for(
                        self._request_queue.get(),
                        timeout=0.1
                    )
                except asyncio.TimeoutError:
                    # No requests, check if we should stop
                    await self._lock.acquire()
                    should_stop = self._request_queue.empty() and self._current_holder is None
                    self._lock.release()
                    
                    if should_stop:
                        # No requests and no holder, stop processing
                        self._processor_started = False
                        break
                    continue
                
                # Wait for lock to be free
                await self._lock.acquire()
                while self._current_holder is not None:
                    self._lock.release()
                    await asyncio.sleep(0.01)
                    await self._lock.acquire()
                
                # Grant access
                self._current_holder = request.request_id
                self._lock.release()
                
                # Notify the waiting task
                if not request.future.done():
                    request.future.set_result(True)
                
                log.debug("gpu_access_granted_by_processor",
                        request_id=request.request_id,
                        task_name=request.task_name)
                
            except asyncio.CancelledError:
                log.info("gpu_mutex_processor_cancelled")
                break
            except Exception as e:
                log.error("gpu_mutex_processor_error", error=str(e))
    
    async def acquire(self, priority: GPUPriority, task_name: str) -> str:
        """
        Acquire GPU access with priority.
        
        Args:
            priority: Priority level for this request
            task_name: Name of the task requesting GPU access
            
        Returns:
            Request ID for tracking
            
        Raises:
            asyncio.TimeoutError: If timeout is exceeded
        """
        # Ensure processor is running
        await self._ensure_processor_started()
        
        request_id = f"{task_name}_{id(asyncio.current_task())}"
        request = GPURequest(
            priority=priority.value,
            request_id=request_id,
            task_name=task_name
        )
        
        log.debug("gpu_access_requested", 
                 request_id=request_id, 
                 priority=priority.name,
                 task_name=task_name)
        
        # Add to queue
        await self._request_queue.put(request)
        
        # Wait for our turn
        try:
            await asyncio.wait_for(request.future, timeout=self._timeout)
        except asyncio.TimeoutError:
            log.error("gpu_access_timeout", 
                     request_id=request_id,
                     task_name=task_name)
            raise
        
        log.info("gpu_access_granted",
                request_id=request_id,
                task_name=task_name,
                queue_size=self._request_queue.qsize())
        
        return request_id
    
    async def release(self, request_id: str):
        """
        Release GPU access.
        
        Args:
            request_id: Request ID from acquire()
        """
        if self._current_holder != request_id:
            log.warning("gpu_release_mismatch",
                      expected=self._current_holder,
                      provided=request_id)
            return
        
        log.debug("gpu_access_released", request_id=request_id)
        
        # Acquire lock to update holder and process queue
        await self._lock.acquire()
        self._current_holder = None
        
        # Grant access to next request in queue
        if not self._request_queue.empty():
            next_request = await self._request_queue.get()
            self._current_holder = next_request.request_id
            self._lock.release()
            
            if not next_request.future.done():
                next_request.future.set_result(True)
                
            log.info("gpu_access_granted_to_next",
                    request_id=next_request.request_id,
                    task_name=next_request.task_name)
        else:
            self._lock.release()
    
    @asynccontextmanager
    async def context(self, priority: GPUPriority, task_name: str):
        """
        Context manager for GPU access.
        
        Args:
            priority: Priority level for this request
            task_name: Name of the task requesting GPU access
            
        Yields:
            Request ID for tracking
        """
        request_id = await self.acquire(priority, task_name)
        try:
            yield request_id
        finally:
            await self.release(request_id)
    
    def get_status(self) -> dict:
        """
        Get current mutex status.
        
        Returns:
            Dictionary with mutex status
        """
        return {
            "active": self._active,
            "current_holder": self._current_holder,
            "queue_size": self._request_queue.qsize(),
            "timeout": self._timeout
        }


# Global GPU mutex instance
_gpu_mutex: Optional[GPUMutex] = None


def get_gpu_mutex() -> GPUMutex:
    """
    Get global GPU mutex instance.
    
    Returns:
        Global GPU mutex instance
    """
    global _gpu_mutex
    if _gpu_mutex is None:
        _gpu_mutex = GPUMutex()
    return _gpu_mutex


async def with_gpu(priority: GPUPriority, task_name: str, func: Callable, *args, **kwargs) -> Any:
    """
    Execute function with GPU access.
    
    Args:
        priority: Priority level for GPU access
        task_name: Name of the task
        func: Function to execute
        *args: Positional arguments for func
        **kwargs: Keyword arguments for func
        
    Returns:
        Result from func
    """
    mutex = get_gpu_mutex()
    async with mutex.context(priority, task_name):
        return await func(*args, **kwargs)
