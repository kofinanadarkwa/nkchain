
import os
# Imports Python's built-in os module.
#
# The os module provides functionality for interacting
# with the operating system.
#
# Here, we use os.getenv() to retrieve environment variables.


API_BASE_URL = os.getenv(
    "NKCHAIN_API_URL",
    "http://127.0.0.1:8000"
).rstrip("/")
# Retrieves the NKCHAIN_API_URL environment variable.
#
# os.getenv() accepts two arguments:
# 1. The name of the environment variable.
# 2. A default value if that variable does not exist.
#
# If NKCHAIN_API_URL has been configured, its value is used.
#
# Otherwise, the application defaults to:
# http://127.0.0.1:8000
#
# 127.0.0.1 is the loopback IP address.
# It refers to the local machine.
#
# Port 8000 is the port on which the NKChain backend
# is expected to be running.
#
# .rstrip("/") removes any trailing forward slashes.
#
# Example:
# "http://127.0.0.1:8000/" becomes
# "http://127.0.0.1:8000"
#
# This helps prevent malformed URLs when combining
# the base URL with API endpoint paths.


REQUEST_TIMEOUT = float(os.getenv("NKCHAIN_TIMEOUT", "10"))
# Retrieves the NKCHAIN_TIMEOUT environment variable.
#
# If it exists, its value is used.
# Otherwise, the default value is "10".
#
# Environment variables are retrieved as strings.
# Therefore, float() converts the retrieved value into
# a floating-point number.
#
# Example:
# "10" becomes 10.0
#
# This value determines how long the HTTP client will
# wait for a response before timing out.
#
# It is used when initializing httpx.Client in the
# NKChainClient class.
