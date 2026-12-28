
"""
Configuration for the NKChain terminal client.

Environment variables allow the client to connect to
different backend environments without changing source code.
"""

import os

from dotenv import load_dotenv

# The terminal client and backend share the project environment file.
load_dotenv()


API_BASE_URL = os.getenv(
    "NKCHAIN_API_URL",
    "http://127.0.0.1:8000",
).rstrip("/")

REQUEST_TIMEOUT = float(
    os.getenv("NKCHAIN_TIMEOUT", "10")
)
