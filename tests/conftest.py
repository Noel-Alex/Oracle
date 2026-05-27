import os
from pathlib import Path
from dotenv import load_dotenv

# Load project .env file at the root before running any tests
project_root = Path(__file__).parent.parent
env_path = project_root / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
