"""
Sequence Packing Optimization for Entity Extraction

This module implements sequence packing to maximize GPU utilization
by packing multiple short chunks into a single batch.
"""

import torch
from typing import List, Tuple, Optional
import structlog

logger = structlog.get_logger()


class SequencePacker:
    """
    Packs multiple short chunks into a single batch to maximize GPU utilization.
    
    This is particularly useful when processing many short chunks, as it
    reduces the number of forward passes and improves throughput.
    """
    
    def __init__(
        self,
        max_sequence_length: int = 512,
        min_sequence_length: int = 64,
        padding_token: str = " ",
    ):
        """
        Initialize sequence packer.
        
        Args:
            max_sequence_length: Maximum sequence length for a single batch
            min_sequence_length: Minimum sequence length to consider packing
            padding_token: Token to use for padding between sequences
        """
        self.max_sequence_length = max_sequence_length
        self.min_sequence_length = min_sequence_length
        self.padding_token = padding_token
        
        logger.info(
            "sequence_packer_initialized",
            max_sequence_length=max_sequence_length,
            min_sequence_length=min_sequence_length,
        )
    
    def pack_sequences(
        self,
        chunks: List[Tuple[str, str]],
    ) -> List[Tuple[List[str], List[str]]]:
        """
        Pack multiple short chunks into batches.
        
        Args:
            chunks: List of (text, chunk_id) tuples
            
        Returns:
            List of (packed_texts, chunk_ids) tuples
        """
        if not chunks:
            return []
        
        # Filter out chunks that are too long to pack
        packable_chunks = [
            (text, chunk_id)
            for text, chunk_id in chunks
            if len(text) < self.max_sequence_length
        ]
        
        # Sort by length (shortest first) for better packing
        packable_chunks.sort(key=lambda x: len(x[0]))
        
        packed_batches = []
        current_batch_texts = []
        current_batch_ids = []
        current_length = 0
        
        for text, chunk_id in packable_chunks:
            text_length = len(text)
            
            # Check if this chunk can fit in the current batch
            if current_length + text_length + len(self.padding_token) <= self.max_sequence_length:
                # Add to current batch
                if current_batch_texts:
                    current_batch_texts.append(self.padding_token)
                    current_length += len(self.padding_token)
                current_batch_texts.append(text)
                current_batch_ids.append(chunk_id)
                current_length += text_length
            else:
                # Start a new batch
                if current_batch_texts:
                    packed_batches.append((current_batch_texts, current_batch_ids))
                
                current_batch_texts = [text]
                current_batch_ids = [chunk_id]
                current_length = text_length
        
        # Add the last batch
        if current_batch_texts:
            packed_batches.append((current_batch_texts, current_batch_ids))
        
        # Add chunks that were too long to pack as individual batches
        unpackable_chunks = [
            (text, chunk_id)
            for text, chunk_id in chunks
            if len(text) >= self.max_sequence_length
        ]
        
        for text, chunk_id in unpackable_chunks:
            packed_batches.append(([text], [chunk_id]))
        
        logger.info(
            "sequences_packed",
            total_chunks=len(chunks),
            packed_batches=len(packed_batches),
            packable_chunks=len(packable_chunks),
            unpackable_chunks=len(unpackable_chunks),
        )
        
        return packed_batches
    
    def unpack_results(
        self,
        packed_results: List[List[dict]],
        packed_batches: List[Tuple[List[str], List[str]]],
    ) -> List[Tuple[str, List[dict]]]:
        """
        Unpack results from packed batches back to individual chunks.
        
        Args:
            packed_results: Results from packed batches
            packed_batches: Original packed batch information
            
        Returns:
            List of (chunk_id, entities) tuples
        """
        unpacked_results = []
        
        for batch_results, (batch_texts, batch_ids) in zip(packed_results, packed_batches):
            # Map results back to individual chunks
            for chunk_id, entities in zip(batch_ids, batch_results):
                unpacked_results.append((chunk_id, entities))
        
        return unpacked_results
    
    def calculate_packing_efficiency(
        self,
        chunks: List[Tuple[str, str]],
    ) -> dict:
        """
        Calculate packing efficiency statistics.
        
        Args:
            chunks: List of (text, chunk_id) tuples
            
        Returns:
            Dictionary with efficiency statistics
        """
        if not chunks:
            return {
                'total_chunks': 0,
                'total_length': 0,
                'avg_length': 0,
                'packable_chunks': 0,
                'unpackable_chunks': 0,
                'packing_ratio': 0.0,
            }
        
        total_length = sum(len(text) for text, _ in chunks)
        avg_length = total_length / len(chunks)
        
        packable_chunks = sum(
            1 for text, _ in chunks
            if len(text) < self.max_sequence_length
        )
        unpackable_chunks = len(chunks) - packable_chunks
        
        packing_ratio = packable_chunks / len(chunks) if chunks else 0
        
        return {
            'total_chunks': len(chunks),
            'total_length': total_length,
            'avg_length': avg_length,
            'packable_chunks': packable_chunks,
            'unpackable_chunks': unpackable_chunks,
            'packing_ratio': packing_ratio,
        }


class DynamicBatchSizer:
    """
    Dynamically adjusts batch size based on sequence lengths and GPU memory.
    """
    
    def __init__(
        self,
        initial_batch_size: int = 32,
        max_batch_size: int = 128,
        min_batch_size: int = 8,
        target_gpu_memory: float = 0.8,
        adjustment_factor: float = 0.1,
    ):
        """
        Initialize dynamic batch sizer.
        
        Args:
            initial_batch_size: Starting batch size
            max_batch_size: Maximum batch size
            min_batch_size: Minimum batch size
            target_gpu_memory: Target GPU memory usage (0.0-1.0)
            adjustment_factor: Factor for adjusting batch size
        """
        self.current_batch_size = initial_batch_size
        self.max_batch_size = max_batch_size
        self.min_batch_size = min_batch_size
        self.target_gpu_memory = target_gpu_memory
        self.adjustment_factor = adjustment_factor
        
        self._history = []
        
        logger.info(
            "dynamic_batch_sizer_initialized",
            initial_batch_size=initial_batch_size,
            max_batch_size=max_batch_size,
            min_batch_size=min_batch_size,
            target_gpu_memory=target_gpu_memory,
        )
    
    def get_batch_size(self) -> int:
        """Get current batch size."""
        return self.current_batch_size
    
    def update_batch_size(
        self,
        gpu_memory_used: float,
        processing_time: float,
    ) -> int:
        """
        Update batch size based on GPU memory and processing time.
        
        Args:
            gpu_memory_used: GPU memory used (0.0-1.0)
            processing_time: Processing time for the batch
            
        Returns:
            New batch size
        """
        # Record history
        self._history.append({
            'batch_size': self.current_batch_size,
            'gpu_memory_used': gpu_memory_used,
            'processing_time': processing_time,
        })
        
        # Keep only last 10 entries
        if len(self._history) > 10:
            self._history = self._history[-10:]
        
        # Adjust batch size based on GPU memory
        if gpu_memory_used > self.target_gpu_memory:
            # Reduce batch size
            new_batch_size = int(
                self.current_batch_size * (1 - self.adjustment_factor)
            )
            new_batch_size = max(new_batch_size, self.min_batch_size)
            
            logger.debug(
                "reducing_batch_size",
                old_size=self.current_batch_size,
                new_size=new_batch_size,
                gpu_memory_used=gpu_memory_used,
            )
        elif gpu_memory_used < self.target_gpu_memory * 0.8:
            # Increase batch size
            new_batch_size = int(
                self.current_batch_size * (1 + self.adjustment_factor)
            )
            new_batch_size = min(new_batch_size, self.max_batch_size)
            
            logger.debug(
                "increasing_batch_size",
                old_size=self.current_batch_size,
                new_size=new_batch_size,
                gpu_memory_used=gpu_memory_used,
            )
        else:
            # Keep current batch size
            new_batch_size = self.current_batch_size
        
        self.current_batch_size = new_batch_size
        return new_batch_size
    
    def get_stats(self) -> dict:
        """Get statistics about batch size adjustments."""
        if not self._history:
            return {
                'current_batch_size': self.current_batch_size,
                'adjustments': 0,
                'avg_gpu_memory': 0.0,
                'avg_processing_time': 0.0,
            }
        
        avg_gpu_memory = sum(
            h['gpu_memory_used'] for h in self._history
        ) / len(self._history)
        
        avg_processing_time = sum(
            h['processing_time'] for h in self._history
        ) / len(self._history)
        
        return {
            'current_batch_size': self.current_batch_size,
            'adjustments': len(self._history),
            'avg_gpu_memory': avg_gpu_memory,
            'avg_processing_time': avg_processing_time,
        }


def estimate_sequence_length(text: str) -> int:
    """
    Estimate sequence length for a text.
    
    This is a rough estimate - actual tokenization may differ.
    
    Args:
        text: Input text
        
    Returns:
        Estimated sequence length
    """
    # Rough estimate: ~4 characters per token
    return int(len(text) // 4)


def calculate_optimal_batch_size(
    chunks: List[Tuple[str, str]],
    max_sequence_length: int = 512,
    target_tokens_per_batch: int = 4096,
) -> int:
    """
    Calculate optimal batch size based on sequence lengths.
    
    Args:
        chunks: List of (text, chunk_id) tuples
        max_sequence_length: Maximum sequence length
        target_tokens_per_batch: Target tokens per batch
        
    Returns:
        Optimal batch size
    """
    if not chunks:
        return 1
    
    # Calculate average sequence length
    avg_length = sum(len(text) for text, _ in chunks) / len(chunks)
    # Estimate average tokens (rough estimate: ~4 characters per token)
    avg_tokens = int(avg_length // 4)
    
    # Calculate batch size
    optimal_batch_size = int(target_tokens_per_batch / avg_tokens)
    
    # Clamp to reasonable bounds
    optimal_batch_size = max(1, min(optimal_batch_size, 128))
    
    logger.info(
        "optimal_batch_size_calculated",
        avg_length=avg_length,
        avg_tokens=avg_tokens,
        optimal_batch_size=optimal_batch_size,
    )
    
    return optimal_batch_size
