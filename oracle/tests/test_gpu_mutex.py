"""
Tests for GPU Mutex System
"""

import pytest
import asyncio
from oracle.gpu_mutex import GPUMutex, GPUPriority, get_gpu_mutex, with_gpu


@pytest.fixture
def gpu_mutex():
    """Create a fresh GPU mutex for each test."""
    return GPUMutex(timeout=10)


class TestGPUMutex:
    """Test GPU mutex functionality."""
    
    @pytest.mark.asyncio
    async def test_acquire_release(self, gpu_mutex):
        """Test basic acquire and release."""
        request_id = await gpu_mutex.acquire(GPUPriority.INGESTION_EMBEDDING, "test_task")
        assert request_id is not None
        assert gpu_mutex._current_holder == request_id
        
        await gpu_mutex.release(request_id)
        assert gpu_mutex._current_holder is None
    
    @pytest.mark.asyncio
    async def test_context_manager(self, gpu_mutex):
        """Test context manager."""
        async with gpu_mutex.context(GPUPriority.INVESTIGATION_REASONING, "test_task"):
            assert gpu_mutex._current_holder is not None
        
        assert gpu_mutex._current_holder is None
    
    @pytest.mark.asyncio
    async def test_priority_ordering(self, gpu_mutex):
        """Test that higher priority requests are served first."""
        results = []
        
        async def task(priority: GPUPriority, name: str):
            async with gpu_mutex.context(priority, name):
                results.append(name)
                await asyncio.sleep(0.1)
        
        # Start tasks in reverse priority order
        await asyncio.gather(
            task(GPUPriority.VISUALIZATION, "low"),
            task(GPUPriority.INVESTIGATION_REASONING, "medium"),
            task(GPUPriority.INGESTION_EMBEDDING, "high"),
        )
        
        # High priority should be first
        assert results[0] == "high"
    
    @pytest.mark.asyncio
    async def test_concurrent_access(self, gpu_mutex):
        """Test that concurrent access is serialized."""
        counter = 0
        max_concurrent = 0
        
        async def task(name: str):
            nonlocal counter, max_concurrent
            async with gpu_mutex.context(GPUPriority.INGESTION_EMBEDDING, name):
                counter += 1
                max_concurrent = max(max_concurrent, counter)
                await asyncio.sleep(0.1)
                counter -= 1
        
        await asyncio.gather(*[task(f"task_{i}") for i in range(5)])
        
        # Should never have more than 1 concurrent access
        assert max_concurrent == 1
    
    @pytest.mark.asyncio
    async def test_timeout(self, gpu_mutex):
        """Test that timeout works."""
        # Acquire and hold
        request_id = await gpu_mutex.acquire(GPUPriority.INGESTION_EMBEDDING, "holder")
        
        # Try to acquire with short timeout
        gpu_mutex._timeout = 0.1
        
        with pytest.raises(asyncio.TimeoutError):
            await gpu_mutex.acquire(GPUPriority.INGESTION_EMBEDDING, "timeout_task")
        
        # Release
        await gpu_mutex.release(request_id)
    
    @pytest.mark.asyncio
    async def test_get_status(self, gpu_mutex):
        """Test status reporting."""
        status = gpu_mutex.get_status()
        assert "active" in status
        assert "current_holder" in status
        assert "queue_size" in status
        assert "timeout" in status
    
    @pytest.mark.asyncio
    async def test_release_mismatch(self, gpu_mutex):
        """Test that releasing with wrong ID is handled."""
        request_id = await gpu_mutex.acquire(GPUPriority.INGESTION_EMBEDDING, "test_task")
        
        # Try to release with wrong ID (should not raise, just log warning)
        await gpu_mutex.release("wrong_id")
        
        # Should still be holding
        assert gpu_mutex._current_holder == request_id
        
        # Release correctly
        await gpu_mutex.release(request_id)
        assert gpu_mutex._current_holder is None


class TestGlobalGPUMutex:
    """Test global GPU mutex instance."""
    
    @pytest.mark.asyncio
    async def test_get_gpu_mutex_singleton(self):
        """Test that get_gpu_mutex returns singleton."""
        mutex1 = get_gpu_mutex()
        mutex2 = get_gpu_mutex()
        assert mutex1 is mutex2
    
    @pytest.mark.asyncio
    async def test_with_gpu_helper(self):
        """Test with_gpu helper function."""
        async def get_result():
            return "success"
        
        result = await with_gpu(
            GPUPriority.INGESTION_EMBEDDING,
            "test_task",
            get_result
        )
        assert result == "success"
    
    @pytest.mark.asyncio
    async def test_with_gpu_with_args(self):
        """Test with_gpu with function arguments."""
        async def add(a, b):
            return a + b
        
        result = await with_gpu(
            GPUPriority.INGESTION_EMBEDDING,
            "test_task",
            add,
            2,
            3
        )
        assert result == 5


@pytest.mark.asyncio
async def test_gpu_mutex_integration():
    """Integration test for GPU mutex."""
    mutex = get_gpu_mutex()
    
    # Test multiple tasks with different priorities
    execution_order = []
    
    async def task(priority: GPUPriority, name: str, delay: float):
        async with mutex.context(priority, name):
            execution_order.append(name)
            await asyncio.sleep(delay)
    
    # Start tasks
    tasks = [
        task(GPUPriority.VISUALIZATION, "vis", 0.05),
        task(GPUPriority.INGESTION_EMBEDDING, "ingest", 0.02),
        task(GPUPriority.INVESTIGATION_REASONING, "reason", 0.03),
    ]
    
    await asyncio.gather(*tasks)
    
    # Verify priority ordering
    assert execution_order[0] == "ingest"  # Highest priority
    assert execution_order[1] == "reason"  # Medium priority
    assert execution_order[2] == "vis"  # Lowest priority
