#!/usr/bin/env python3
"""Enable 8-bit scalar quantization on Qdrant oracle_embeddings collections."""
import os
import requests

qdrant_key = os.environ.get("QDRANT_API_KEY", "oracle_qdrant_key_2026")
headers = {"api-key": qdrant_key} if qdrant_key else {}

config = {
    "quantization_config": {
        "scalar": {
            "type": "int8",
            "quantile": 0.99,
            "always_ram": True
        }
    }
}

for col in ["oracle_embeddings", "oracle_test_embeddings"]:
    url = f"http://localhost:16333/collections/{col}"
    try:
        r = requests.patch(url, json=config, headers=headers, timeout=10)
        print(f"Collection: {col} - Status: {r.status_code}")
        print(r.text)
    except Exception as e:
        print(f"Failed for {col}: {e}")

