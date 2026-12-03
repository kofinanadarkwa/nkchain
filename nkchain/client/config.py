import os

API_BASE_URL = os.getenv("NKCHAIN_API_URL", "http://127.0.0.1:8000").rstrip("/")
REQUEST_TIMEOUT = float(os.getenv("NKCHAIN_TIMEOUT", "10"))
