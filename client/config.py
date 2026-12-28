# NKCHAIN FILE SUMMARY
# Purpose: Terminal client environment configuration.
# Why this file matters: separates API endpoint and timeout choices from command behavior so one client can target different environments.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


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
