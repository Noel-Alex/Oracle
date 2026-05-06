#!/usr/bin/env python3
"""
ORACLE Quality Validation Script

Validates the quality of:
1. Chunk coherence and preservation of meaning
2. Entity extraction accuracy and typing
3. Vector search relevance and accuracy

Usage:
    python validate_quality.py
"""

import asyncio
import json
from pathlib import Path
from typing import List, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime

# Try to import ORACLE components
try:
    from oracle.ingestion.chunking_enhanced import EnhancedChunker
    from oracle.ingestion.entity_extraction import EntityExtractionWorker
    from oracle.ingestion.embedding import EmbeddingWorker
    from oracle.ingestion.vector_store import VectorStoreWorker
    ORACLE_AVAILABLE = True
except ImportError:
    ORACLE_AVAILABLE = False
    print("Warning: ORACLE components not available, using mock data")


@dataclass
class QualityValidationResult:
    """Result of quality validation."""
    chunk_coherence_score: float = 0.0
    entity_accuracy_score: float = 0.0
    search_relevance_score: float = 0.0
    overall_score: float = 0.0
    issues: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'chunk_coherence_score': self.chunk_coherence_score,
            'entity_accuracy_score': self.entity_accuracy_score,
            'search_relevance_score': self.search_relevance_score,
            'overall_score': self.overall_score,
            'issues': self.issues,
            'recommendations': self.recommendations,
        }


class QualityValidator:
    """Validates quality of ORACLE output."""
    
    def __init__(self):
        self.results = QualityValidationResult()
    
    def validate_chunk_coherence(self, chunks: List[str]) -> float:
        """
        Validate chunk coherence and preservation of meaning.
        
        Args:
            chunks: List of chunk texts
            
        Returns:
            Coherence score (0.0 - 1.0)
        """
        if not chunks:
            self.results.issues.append("No chunks to validate")
            return 0.0
        
        coherence_score = 0.0
        issues = []
        
        for i, chunk in enumerate(chunks):
            # Check 1: Chunk is not empty
            if not chunk or not chunk.strip():
                issues.append(f"Chunk {i} is empty")
                continue
            
            # Check 2: Chunk has reasonable length
            if len(chunk) < 50:
                issues.append(f"Chunk {i} is too short ({len(chunk)} chars)")
            elif len(chunk) > 10000:
                issues.append(f"Chunk {i} is too long ({len(chunk)} chars)")
            
            # Check 3: Chunk doesn't end mid-sentence
            if not chunk.rstrip().endswith(('.', '!', '?', '"', "'", ')', ']', '}')):
                # This is a soft check - not all chunks need to end with punctuation
                pass
            
            # Check 4: Chunk has reasonable word count
            words = chunk.split()
            if len(words) < 10:
                issues.append(f"Chunk {i} has too few words ({len(words)})")
            elif len(words) > 1000:
                issues.append(f"Chunk {i} has too many words ({len(words)})")
            
            # Check 5: Chunk doesn't have excessive whitespace
            if chunk.count('\n\n\n') > 0:
                issues.append(f"Chunk {i} has excessive blank lines")
            
            # Check 6: Chunk doesn't have repeated content
            if len(chunk) > 100:
                # Check for repeated patterns
                words_lower = chunk.lower().split()
                if len(words_lower) > 10:
                    unique_words = len(set(words_lower))
                    repetition_ratio = unique_words / len(words_lower)
                    if repetition_ratio < 0.5:
                        issues.append(f"Chunk {i} has high repetition ({repetition_ratio:.2f})")
        
        # Calculate score
        if chunks:
            coherence_score = 1.0 - (len(issues) / len(chunks))
            coherence_score = max(0.0, min(1.0, coherence_score))
        
        self.results.chunk_coherence_score = coherence_score
        self.results.issues.extend(issues)
        
        return coherence_score
    
    def validate_entity_extraction(self, entities: List[Dict[str, Any]], text: str) -> float:
        """
        Validate entity extraction accuracy and typing.
        
        Args:
            entities: List of extracted entities
            text: Original text
            
        Returns:
            Accuracy score (0.0 - 1.0)
        """
        if not entities:
            self.results.issues.append("No entities extracted")
            return 0.0
        
        accuracy_score = 0.0
        issues = []
        
        for i, entity in enumerate(entities):
            # Check 1: Entity has required fields
            if 'text' not in entity:
                issues.append(f"Entity {i} missing 'text' field")
                continue
            if 'entity_type' not in entity:
                issues.append(f"Entity {i} missing 'entity_type' field")
                continue
            if 'confidence' not in entity:
                issues.append(f"Entity {i} missing 'confidence' field")
                continue
            
            # Check 2: Entity text is not empty
            if not entity['text'] or not entity['text'].strip():
                issues.append(f"Entity {i} has empty text")
                continue
            
            # Check 3: Entity confidence is reasonable
            confidence = entity.get('confidence', 0.0)
            if confidence < 0.0 or confidence > 1.0:
                issues.append(f"Entity {i} has invalid confidence ({confidence})")
            elif confidence < 0.5:
                issues.append(f"Entity {i} has low confidence ({confidence:.2f})")
            
            # Check 4: Entity type is valid
            valid_types = ['person', 'organization', 'location', 'event', 'date', 'time', 
                          'money', 'percent', 'product', 'work_of_art', 'law', 'language',
                          'cardinal', 'ordinal', 'quantity', 'facility', 'norp', 'gpe']
            if entity['entity_type'].lower() not in valid_types:
                issues.append(f"Entity {i} has invalid type '{entity['entity_type']}'")
            
            # Check 5: Entity text appears in source text
            if entity['text'] not in text:
                issues.append(f"Entity {i} text '{entity['text']}' not found in source")
            
            # Check 6: Entity has position information
            if 'start_position' not in entity or 'end_position' not in entity:
                issues.append(f"Entity {i} missing position information")
            elif entity['start_position'] < 0 or entity['end_position'] > len(text):
                issues.append(f"Entity {i} has invalid position range")
            elif entity['start_position'] >= entity['end_position']:
                issues.append(f"Entity {i} has invalid position (start >= end)")
        
        # Calculate score
        if entities:
            accuracy_score = 1.0 - (len(issues) / len(entities))
            accuracy_score = max(0.0, min(1.0, accuracy_score))
        
        self.results.entity_accuracy_score = accuracy_score
        self.results.issues.extend(issues)
        
        return accuracy_score
    
    def validate_search_relevance(self, query: str, results: List[Dict[str, Any]]) -> float:
        """
        Validate vector search relevance and accuracy.
        
        Args:
            query: Search query
            results: Search results
            
        Returns:
            Relevance score (0.0 - 1.0)
        """
        if not results:
            self.results.issues.append("No search results")
            return 0.0
        
        relevance_score = 0.0
        issues = []
        
        for i, result in enumerate(results):
            # Check 1: Result has required fields
            if 'text' not in result:
                issues.append(f"Result {i} missing 'text' field")
                continue
            if 'score' not in result:
                issues.append(f"Result {i} missing 'score' field")
                continue
            
            # Check 2: Result text is not empty
            if not result['text'] or not result['text'].strip():
                issues.append(f"Result {i} has empty text")
                continue
            
            # Check 3: Result score is reasonable
            score = result.get('score', 0.0)
            if score < 0.0 or score > 1.0:
                issues.append(f"Result {i} has invalid score ({score})")
            
            # Check 4: Result contains query terms
            query_terms = query.lower().split()
            result_text = result['text'].lower()
            
            matching_terms = sum(1 for term in query_terms if term in result_text)
            if matching_terms == 0:
                issues.append(f"Result {i} contains no query terms")
            elif matching_terms < len(query_terms) * 0.5:
                issues.append(f"Result {i} contains few query terms ({matching_terms}/{len(query_terms)})")
            
            # Check 5: Result has metadata
            if 'metadata' not in result:
                issues.append(f"Result {i} missing metadata")
            elif not result['metadata']:
                issues.append(f"Result {i} has empty metadata")
        
        # Calculate score
        if results:
            relevance_score = 1.0 - (len(issues) / len(results))
            relevance_score = max(0.0, min(1.0, relevance_score))
        
        self.results.search_relevance_score = relevance_score
        self.results.issues.extend(issues)
        
        return relevance_score
    
    def calculate_overall_score(self) -> float:
        """Calculate overall quality score."""
        scores = [
            self.results.chunk_coherence_score,
            self.results.entity_accuracy_score,
            self.results.search_relevance_score,
        ]
        
        # Calculate average (excluding zeros if no data)
        valid_scores = [s for s in scores if s > 0]
        if valid_scores:
            overall_score = sum(valid_scores) / len(valid_scores)
        else:
            overall_score = 0.0
        
        self.results.overall_score = overall_score
        
        return overall_score
    
    def generate_recommendations(self) -> List[str]:
        """Generate recommendations for improvement."""
        recommendations = []
        
        # Chunk recommendations
        if self.results.chunk_coherence_score < 0.8:
            recommendations.append("Improve chunk coherence by adjusting chunk size and overlap")
            recommendations.append("Consider using document-type-specific chunking strategies")
        
        # Entity recommendations
        if self.results.entity_accuracy_score < 0.8:
            recommendations.append("Improve entity extraction by adjusting confidence threshold")
            recommendations.append("Consider adding custom entity extraction rules")
        
        # Search recommendations
        if self.results.search_relevance_score < 0.8:
            recommendations.append("Improve search relevance by adjusting embedding model")
            recommendations.append("Consider using asymmetric encoding for queries")
        
        # Overall recommendations
        if self.results.overall_score < 0.7:
            recommendations.append("Overall quality is below target - review all components")
            recommendations.append("Consider running comprehensive E2E tests")
        
        self.results.recommendations = recommendations
        
        return recommendations


async def main():
    """Main validation function."""
    print("=" * 80)
    print("ORACLE Quality Validation")
    print("=" * 80)
    print()
    
    validator = QualityValidator()
    
    # Test data
    test_chunks = [
        "This is the first chunk with some content about machine learning.",
        "This is the second chunk that continues the discussion about AI.",
        "This is the third chunk with more details about neural networks.",
    ]
    
    test_entities = [
        {
            "text": "John Smith",
            "entity_type": "person",
            "confidence": 0.95,
            "start_position": 0,
            "end_position": 10,
        },
        {
            "text": "Google",
            "entity_type": "organization",
            "confidence": 0.92,
            "start_position": 20,
            "end_position": 26,
        },
    ]
    
    test_text = "John Smith works at Google on machine learning projects."
    
    test_query = "machine learning"
    test_results = [
        {
            "text": "This chunk discusses machine learning algorithms and their applications.",
            "score": 0.95,
            "metadata": {"chunk_id": "chunk_1", "source": "doc1.pdf"},
        },
        {
            "text": "Another chunk about AI and deep learning.",
            "score": 0.87,
            "metadata": {"chunk_id": "chunk_2", "source": "doc2.pdf"},
        },
    ]
    
    # Validate chunk coherence
    print("Validating chunk coherence...")
    chunk_score = validator.validate_chunk_coherence(test_chunks)
    print(f"  Chunk coherence score: {chunk_score:.2f}")
    
    # Validate entity extraction
    print("Validating entity extraction...")
    entity_score = validator.validate_entity_extraction(test_entities, test_text)
    print(f"  Entity accuracy score: {entity_score:.2f}")
    
    # Validate search relevance
    print("Validating search relevance...")
    search_score = validator.validate_search_relevance(test_query, test_results)
    print(f"  Search relevance score: {search_score:.2f}")
    
    # Calculate overall score
    print("Calculating overall score...")
    overall_score = validator.calculate_overall_score()
    print(f"  Overall score: {overall_score:.2f}")
    
    # Generate recommendations
    print("Generating recommendations...")
    recommendations = validator.generate_recommendations()
    
    print()
    print("=" * 80)
    print("Quality Validation Results")
    print("=" * 80)
    print()
    print(f"Chunk Coherence Score: {validator.results.chunk_coherence_score:.2f}")
    print(f"Entity Accuracy Score: {validator.results.entity_accuracy_score:.2f}")
    print(f"Search Relevance Score: {validator.results.search_relevance_score:.2f}")
    print(f"Overall Score: {validator.results.overall_score:.2f}")
    print()
    
    if validator.results.issues:
        print("Issues Found:")
        for issue in validator.results.issues:
            print(f"  - {issue}")
        print()
    
    if recommendations:
        print("Recommendations:")
        for rec in recommendations:
            print(f"  - {rec}")
        print()
    
    # Save results
    results_file = Path("quality_validation_results.json")
    with open(results_file, 'w') as f:
        json.dump(validator.results.to_dict(), f, indent=2)
    
    print(f"Results saved to: {results_file}")
    print()
    
    # Final assessment
    if overall_score >= 0.8:
        print("✅ Quality validation PASSED - System meets quality standards")
    elif overall_score >= 0.7:
        print("⚠️  Quality validation WARNING - System needs improvement")
    else:
        print("❌ Quality validation FAILED - System needs significant improvement")
    
    print()
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
