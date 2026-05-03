#!/usr/bin/env python3
"""
ORACLE Configuration CLI

This script provides a command-line interface for managing ORACLE configuration.
It allows you to view, edit, validate, and switch between configurations.

Usage:
    python -m oracle.config_cli [command] [options]

Commands:
    show           Show current configuration
    validate       Validate configuration
    edit           Edit configuration file
    switch         Switch environment
    init           Initialize configuration
    diff           Show differences between configs
    export         Export configuration to file
    import         Import configuration from file
"""

import argparse
import sys
import os
from pathlib import Path
from typing import Optional
import yaml

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from oracle.config import (
    ConfigManager,
    OracleConfig,
    get_config,
    reload_config,
    save_config,
    Environment,
    MachineType,
)


def cmd_show(args):
    """Show current configuration."""
    config = get_config(args.config)
    
    if args.format == 'yaml':
        # Export to YAML
        config_dict = {
            'environment': config.environment.value,
            'machine_type': config.machine_type.value,
            'directories': {
                'root': config.directories.root,
                'data': config.directories.data,
                'corpus': config.directories.corpus,
                'investigations': config.directories.investigations,
                'logs': config.directories.logs,
                'config': config.directories.config,
                'migrations': config.directories.migrations,
                'test_corpus': config.directories.test_corpus,
                'test_corpus_ground_truth': config.directories.test_corpus_ground_truth,
            },
            'neo4j': {
                'uri': config.neo4j.uri,
                'username': config.neo4j.username,
                'password': '***' if config.neo4j.password else '',
                'database': config.neo4j.database,
            },
            'qdrant': {
                'host': config.qdrant.host,
                'port': config.qdrant.port,
                'collection_name': config.qdrant.collection_name,
            },
            'embedding': {
                'host': config.embedding.host,
                'port': config.embedding.port,
                'model': config.embedding.model,
                'dimension': config.embedding.dimension,
            },
            'entity_extraction': {
                'model': config.entity_extraction.model,
                'device': config.entity_extraction.device,
                'batch_size': config.entity_extraction.batch_size,
            },
            'groq': {
                'api_key': '***' if config.groq.api_key else '',
                'model': config.groq.model,
            },
            'gemini': {
                'api_key': '***' if config.gemini.api_key else '',
                'model': config.gemini.model,
            },
            'openrouter': {
                'api_key': '***' if config.openrouter.api_key else '',
                'model': config.openrouter.model,
            },
            'model_routing': {
                'primary_provider': config.model_routing.primary_provider,
                'fallback_provider': config.model_routing.fallback_provider,
                'tertiary_provider': config.model_routing.tertiary_provider,
            },
            'ingestion': {
                'workers': config.ingestion.workers,
                'batch_size': config.ingestion.batch_size,
                'chunk_size': config.ingestion.chunk_size,
            },
            'gpu': {
                'device': config.gpu.device,
                'max_vram_usage_gb': config.gpu.max_vram_usage_gb,
            },
            'visualization': {
                'server_port': config.visualization.server_port,
                'max_nodes': config.visualization.max_nodes,
            },
            'logging': {
                'level': config.logging.level,
                'format': config.logging.format,
            },
        }
        
        print(yaml.dump(config_dict, default_flow_style=False, sort_keys=False))
    
    elif args.format == 'json':
        import json
        config_dict = {
            'environment': config.environment.value,
            'machine_type': config.machine_type.value,
            'neo4j_uri': config.neo4j.uri,
            'neo4j_username': config.neo4j.username,
            'qdrant_host': config.qdrant.host,
            'qdrant_port': config.qdrant.port,
            'embedding_model': config.embedding.model,
            'embedding_dimension': config.embedding.dimension,
            'entity_extraction_model': config.entity_extraction.model,
            'groq_model': config.groq.model,
            'gemini_model': config.gemini.model,
            'openrouter_model': config.openrouter.model,
            'primary_provider': config.model_routing.primary_provider,
            'ingestion_workers': config.ingestion.workers,
            'gpu_device': config.gpu.device,
        }
        print(json.dumps(config_dict, indent=2))
    
    else:
        # Pretty print
        print(f"Environment: {config.environment.value}")
        print(f"Machine Type: {config.machine_type.value}")
        print()
        print("Directories:")
        print(f"  Root: {config.directories.root}")
        print(f"  Data: {config.directories.data}")
        print(f"  Corpus: {config.directories.corpus}")
        print(f"  Investigations: {config.directories.investigations}")
        print(f"  Logs: {config.directories.logs}")
        print()
        print("Services:")
        print(f"  Neo4j: {config.neo4j.uri}")
        print(f"  Qdrant: {config.qdrant.host}:{config.qdrant.port}")
        print(f"  Embedding: {config.embedding.host}:{config.embedding.port}")
        print()
        print("Models:")
        print(f"  Embedding: {config.embedding.model} ({config.embedding.dimension}d)")
        print(f"  Entity Extraction: {config.entity_extraction.model}")
        print(f"  Groq: {config.groq.model}")
        print(f"  Gemini: {config.gemini.model}")
        print(f"  OpenRouter: {config.openrouter.model}")
        print()
        print("Model Routing:")
        print(f"  Primary: {config.model_routing.primary_provider}")
        print(f"  Fallback: {config.model_routing.fallback_provider}")
        print(f"  Tertiary: {config.model_routing.tertiary_provider}")
        print()
        print("Ingestion:")
        print(f"  Workers: {config.ingestion.workers}")
        print(f"  Batch Size: {config.ingestion.batch_size}")
        print(f"  Chunk Size: {config.ingestion.chunk_size}")
        print()
        print("GPU:")
        print(f"  Device: {config.gpu.device}")
        print(f"  Max VRAM: {config.gpu.max_vram_usage_gb} GB")
        print()
        print("Logging:")
        print(f"  Level: {config.logging.level}")
        print(f"  Format: {config.logging.format}")


def cmd_validate(args):
    """Validate configuration."""
    config_manager = ConfigManager(args.config)
    
    if config_manager.validate():
        print("✓ Configuration is valid")
        return 0
    else:
        print("✗ Configuration is invalid")
        return 1


def cmd_edit(args):
    """Edit configuration file."""
    config_path = args.config or Path.home() / ".oracle" / "config.yaml"
    
    if not config_path.exists():
        print(f"Config file not found: {config_path}")
        print("Creating new config file...")
        config_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Create default config
        config = get_config()
        save_config(config, str(config_path))
        print(f"Created: {config_path}")
    
    # Open in editor
    editor = os.environ.get('EDITOR', 'vim')
    os.system(f"{editor} {config_path}")
    
    # Validate after edit
    print("\nValidating configuration...")
    config_manager = ConfigManager(str(config_path))
    if config_manager.validate():
        print("✓ Configuration is valid")
    else:
        print("✗ Configuration is invalid")
        return 1


def cmd_switch(args):
    """Switch environment."""
    env = args.environment.lower()
    
    if env not in ['dev', 'staging', 'production']:
        print(f"Invalid environment: {env}")
        print("Valid environments: dev, staging, production")
        return 1
    
    # Set environment variable
    os.environ['ORACLE_ENV'] = env
    
    # Reload config
    config = reload_config()
    
    print(f"Switched to environment: {env}")
    print(f"Current config: {config.environment.value}")
    
    # Save to user config
    user_config_path = Path.home() / ".oracle" / "config.yaml"
    user_config_path.parent.mkdir(parents=True, exist_ok=True)
    
    if user_config_path.exists():
        with open(user_config_path, 'r') as f:
            user_config = yaml.safe_load(f) or {}
    else:
        user_config = {}
    
    user_config['environment'] = env
    
    with open(user_config_path, 'w') as f:
        yaml.dump(user_config, f)
    
    print(f"Saved to: {user_config_path}")


def cmd_init(args):
    """Initialize configuration."""
    config_path = args.config or Path.home() / ".oracle" / "config.yaml"
    
    if config_path.exists():
        print(f"Config file already exists: {config_path}")
        print("Use --force to overwrite")
        return 1
    
    # Create directories
    config_path.parent.mkdir(parents=True, exist_ok=True)
    
    # Create default config
    config = get_config()
    save_config(config, str(config_path))
    
    print(f"Created config file: {config_path}")
    print("Edit the file to customize your configuration")
    print(f"Run: oracle config edit")


def cmd_diff(args):
    """Show differences between configs."""
    config1 = get_config(args.config1)
    config2 = get_config(args.config2)
    
    print(f"Comparing: {args.config1 or 'default'} vs {args.config2 or 'default'}")
    print()
    
    # Compare key fields
    fields = [
        ('Environment', 'environment.value'),
        ('Machine Type', 'machine_type.value'),
        ('Neo4j URI', 'neo4j.uri'),
        ('Qdrant Host', 'qdrant.host'),
        ('Embedding Model', 'embedding.model'),
        ('Entity Extraction Model', 'entity_extraction.model'),
        ('Groq Model', 'groq.model'),
        ('Gemini Model', 'gemini.model'),
        ('OpenRouter Model', 'openrouter.model'),
        ('Primary Provider', 'model_routing.primary_provider'),
        ('Ingestion Workers', 'ingestion.workers'),
        ('GPU Device', 'gpu.device'),
    ]
    
    for field_name, field_path in fields:
        # Get value from config1
        parts = field_path.split('.')
        val1 = config1
        for part in parts:
            val1 = getattr(val1, part)
        
        # Get value from config2
        val2 = config2
        for part in parts:
            val2 = getattr(val2, part)
        
        # Compare
        if val1 != val2:
            print(f"  {field_name}:")
            print(f"    {args.config1 or 'default'}: {val1}")
            print(f"    {args.config2 or 'default'}: {val2}")
        else:
            print(f"  {field_name}: {val1} (same)")


def cmd_export(args):
    """Export configuration to file."""
    config = get_config(args.config)
    
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    save_config(config, str(output_path))
    
    print(f"Exported configuration to: {output_path}")


def cmd_import(args):
    """Import configuration from file."""
    input_path = Path(args.input)
    
    if not input_path.exists():
        print(f"Config file not found: {input_path}")
        return 1
    
    # Load config from file
    with open(input_path, 'r') as f:
        config_dict = yaml.safe_load(f)
    
    # Convert to OracleConfig
    config_manager = ConfigManager()
    config = config_manager._dict_to_config(config_dict)
    
    # Save to user config
    user_config_path = Path.home() / ".oracle" / "config.yaml"
    user_config_path.parent.mkdir(parents=True, exist_ok=True)
    
    save_config(config, str(user_config_path))
    
    print(f"Imported configuration from: {input_path}")
    print(f"Saved to: {user_config_path}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description='ORACLE Configuration CLI',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  oracle config show                    Show current configuration
  oracle config show --format yaml      Show as YAML
  oracle config validate                Validate configuration
  oracle config edit                    Edit configuration file
  oracle config switch production       Switch to production environment
  oracle config init                    Initialize configuration
  oracle config diff                    Compare default configs
  oracle config export my_config.yaml   Export to file
  oracle config import my_config.yaml   Import from file
        """
    )
    
    subparsers = parser.add_subparsers(dest='command', help='Available commands')
    
    # Show command
    show_parser = subparsers.add_parser('show', help='Show current configuration')
    show_parser.add_argument('--config', help='Path to config file')
    show_parser.add_argument('--format', choices=['yaml', 'json', 'pretty'], default='pretty',
                           help='Output format (default: pretty)')
    
    # Validate command
    validate_parser = subparsers.add_parser('validate', help='Validate configuration')
    validate_parser.add_argument('--config', help='Path to config file')
    
    # Edit command
    edit_parser = subparsers.add_parser('edit', help='Edit configuration file')
    edit_parser.add_argument('--config', help='Path to config file')
    
    # Switch command
    switch_parser = subparsers.add_parser('switch', help='Switch environment')
    switch_parser.add_argument('environment', choices=['dev', 'staging', 'production'],
                             help='Environment to switch to')
    
    # Init command
    init_parser = subparsers.add_parser('init', help='Initialize configuration')
    init_parser.add_argument('--config', help='Path to config file')
    init_parser.add_argument('--force', action='store_true', help='Overwrite existing config')
    
    # Diff command
    diff_parser = subparsers.add_parser('diff', help='Show differences between configs')
    diff_parser.add_argument('--config1', help='Path to first config file')
    diff_parser.add_argument('--config2', help='Path to second config file')
    
    # Export command
    export_parser = subparsers.add_parser('export', help='Export configuration to file')
    export_parser.add_argument('--config', help='Path to config file')
    export_parser.add_argument('output', help='Output file path')
    
    # Import command
    import_parser = subparsers.add_parser('import', help='Import configuration from file')
    import_parser.add_argument('input', help='Input file path')
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        return 1
    
    # Execute command
    command_map = {
        'show': cmd_show,
        'validate': cmd_validate,
        'edit': cmd_edit,
        'switch': cmd_switch,
        'init': cmd_init,
        'diff': cmd_diff,
        'export': cmd_export,
        'import': cmd_import,
    }
    
    return command_map[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
