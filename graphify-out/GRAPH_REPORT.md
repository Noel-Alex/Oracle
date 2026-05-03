# Graph Report - .  (2026-05-03)

## Corpus Check
- 62 files · ~136,640 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 228 nodes · 464 edges · 21 communities detected
- Extraction: 60% EXTRACTED · 40% INFERRED · 0% AMBIGUOUS · INFERRED: 187 edges (avg confidence: 0.57)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- [[_COMMUNITY_GPU Mutex|GPU Mutex]]
- [[_COMMUNITY_Ingestion Parser|Ingestion Parser]]
- [[_COMMUNITY_Configuration Data Classes|Configuration Data Classes]]
- [[_COMMUNITY_CLI Commands|CLI Commands]]
- [[_COMMUNITY_Configuration Manager|Configuration Manager]]
- [[_COMMUNITY_Parser Tests|Parser Tests]]
- [[_COMMUNITY_Config Validation|Config Validation]]
- [[_COMMUNITY_Config Persistence|Config Persistence]]
- [[_COMMUNITY_Parser Initialization|Parser Initialization]]
- [[_COMMUNITY_Config Merging|Config Merging]]
- [[_COMMUNITY_Config Switching|Config Switching]]
- [[_COMMUNITY_Oracle Init|Oracle Init]]
- [[_COMMUNITY_GPU Mutex Rationale|GPU Mutex Rationale]]
- [[_COMMUNITY_Ingestion Init|Ingestion Init]]
- [[_COMMUNITY_Ingestion Tests Init|Ingestion Tests Init]]
- [[_COMMUNITY_Knowledge Graph Init|Knowledge Graph Init]]
- [[_COMMUNITY_Agent Init|Agent Init]]
- [[_COMMUNITY_TUI Init|TUI Init]]
- [[_COMMUNITY_Visualization Init|Visualization Init]]
- [[_COMMUNITY_Reporting Init|Reporting Init]]
- [[_COMMUNITY_Tests Init|Tests Init]]

## God Nodes (most connected - your core abstractions)
1. `DocumentParser` - 32 edges
2. `ConfigManager` - 31 edges
3. `GPUMutex` - 27 edges
4. `DocumentMetadata` - 24 edges
5. `ParsedDocument` - 24 edges
6. `AsyncParserPool` - 22 edges
7. `GPUPriority` - 20 edges
8. `DocumentType` - 19 edges
9. `Environment` - 11 edges
10. `MachineType` - 11 edges

## Surprising Connections (you probably didn't know these)
- `Edit configuration file.` --uses--> `Environment`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Edit configuration file.` --uses--> `MachineType`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Edit configuration file.` --uses--> `OracleConfig`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Show current configuration.` --uses--> `ConfigManager`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Validate configuration.` --uses--> `ConfigManager`  [INFERRED]
  oracle/config_cli.py → oracle/config.py

## Communities

### Community 0 - "GPU Mutex"
Cohesion: 0.07
Nodes (46): Enum, context(), get_gpu_mutex(), GPUMutex, GPUPriority, GPURequest, ORACLE GPU Mutex System  Provides GPU access control with priority queue to prev, Acquire GPU access with priority.                  Args:             priority: P (+38 more)

### Community 1 - "Ingestion Parser"
Cohesion: 0.12
Nodes (38): AsyncParserPool, DocumentMetadata, DocumentParser, DocumentType, ParsedDocument, ORACLE Document Parser  Handles parsing of various document types including PDF,, Parse a document.                  Args:             file_path: Path to the file, Supported document types. (+30 more)

### Community 2 - "Configuration Data Classes"
Cohesion: 0.09
Nodes (30): DirectoryConfig, EmbeddingConfig, EntityExtractionConfig, GeminiConfig, GPUConfig, GroqConfig, IngestionConfig, LoggingConfig (+22 more)

### Community 3 - "CLI Commands"
Cohesion: 0.17
Nodes (20): cmd_diff(), cmd_export(), cmd_import(), cmd_init(), cmd_show(), cmd_validate(), Validate configuration., Initialize configuration. (+12 more)

### Community 4 - "Configuration Manager"
Cohesion: 0.15
Nodes (10): ConfigManager, Configuration manager for ORACLE., Initialize configuration manager.                  Args:             config_path, Load configuration from all sources.                  Returns:             Compl, Load default configuration., Load environment-specific configuration., Load machine-specific configuration., Load user-specific configuration. (+2 more)

### Community 5 - "Parser Tests"
Cohesion: 0.24
Nodes (10): Parse a document with pool limiting.                  Args:             file_pat, Parse multiple documents concurrently.                  Args:             file_p, test_concurrent_limit(), test_parse_batch(), test_parse_empty_file(), test_parse_nonexistent_file(), test_parse_single_file(), test_parse_text_file() (+2 more)

### Community 6 - "Config Validation"
Cohesion: 0.32
Nodes (5): cmd_edit(), Edit configuration file., Validate configuration.                  Args:             config: Configuration, Get current configuration.                  Returns:             Current ORACLE, Validate current configuration.                  Returns:             True if co

### Community 7 - "Config Persistence"
Cohesion: 0.33
Nodes (4): Save configuration to file.                  Args:             config: Configura, Convert OracleConfig to dictionary.                  Args:             config: O, Save ORACLE configuration.          Args:         config: Configuration to save, save_config()

### Community 8 - "Parser Initialization"
Cohesion: 0.33
Nodes (3): Initialize document parser.                  Args:             use_fallback: Whe, Check if Docling is available., Check if LiteParse is available.

### Community 9 - "Config Merging"
Cohesion: 0.5
Nodes (2): Merge all configuration sources.                  Returns:             Merged co, Deep merge two dictionaries.                  Args:             base: Base dicti

### Community 10 - "Config Switching"
Cohesion: 0.67
Nodes (3): cmd_switch(), Reload ORACLE configuration.          Args:         config_path: Optional path t, reload_config()

### Community 11 - "Oracle Init"
Cohesion: 1.0
Nodes (0): 

### Community 12 - "GPU Mutex Rationale"
Cohesion: 1.0
Nodes (1): Context manager for GPU access.                  Args:             priority: Pri

### Community 13 - "Ingestion Init"
Cohesion: 1.0
Nodes (0): 

### Community 14 - "Ingestion Tests Init"
Cohesion: 1.0
Nodes (0): 

### Community 15 - "Knowledge Graph Init"
Cohesion: 1.0
Nodes (0): 

### Community 16 - "Agent Init"
Cohesion: 1.0
Nodes (0): 

### Community 17 - "TUI Init"
Cohesion: 1.0
Nodes (0): 

### Community 18 - "Visualization Init"
Cohesion: 1.0
Nodes (0): 

### Community 19 - "Reporting Init"
Cohesion: 1.0
Nodes (0): 

### Community 20 - "Tests Init"
Cohesion: 1.0
Nodes (0): 

## Knowledge Gaps
- **70 isolated node(s):** `ORACLE Configuration Management System  This module provides a comprehensive con`, `ORACLE deployment environments.`, `ORACLE machine types.`, `Directory configuration.`, `Qdrant configuration.` (+65 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **Thin community `Oracle Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `GPU Mutex Rationale`** (1 nodes): `Context manager for GPU access.                  Args:             priority: Pri`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Ingestion Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Ingestion Tests Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Knowledge Graph Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Agent Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `TUI Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Visualization Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Reporting Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Tests Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `DocumentParser` connect `Ingestion Parser` to `Parser Initialization`, `Parser Tests`?**
  _High betweenness centrality (0.175) - this node is a cross-community bridge._
- **Why does `ConfigManager` connect `Configuration Manager` to `Configuration Data Classes`, `CLI Commands`, `Config Validation`, `Config Persistence`, `Config Merging`, `Config Switching`?**
  _High betweenness centrality (0.161) - this node is a cross-community bridge._
- **Are the 18 inferred relationships involving `DocumentParser` (e.g. with `TestDocumentParser` and `TestAsyncParserPool`) actually correct?**
  _`DocumentParser` has 18 INFERRED edges - model-reasoned connections that need verification._
- **Are the 10 inferred relationships involving `ConfigManager` (e.g. with `Show current configuration.` and `Validate configuration.`) actually correct?**
  _`ConfigManager` has 10 INFERRED edges - model-reasoned connections that need verification._
- **Are the 18 inferred relationships involving `GPUMutex` (e.g. with `TestGPUMutex` and `TestGlobalGPUMutex`) actually correct?**
  _`GPUMutex` has 18 INFERRED edges - model-reasoned connections that need verification._
- **Are the 16 inferred relationships involving `DocumentMetadata` (e.g. with `TestDocumentParser` and `TestAsyncParserPool`) actually correct?**
  _`DocumentMetadata` has 16 INFERRED edges - model-reasoned connections that need verification._
- **Are the 16 inferred relationships involving `ParsedDocument` (e.g. with `TestDocumentParser` and `TestAsyncParserPool`) actually correct?**
  _`ParsedDocument` has 16 INFERRED edges - model-reasoned connections that need verification._