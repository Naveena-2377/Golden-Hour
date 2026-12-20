"""Test-only defaults for the v2 API.

Production defaults to SERVICE_MODE=real. Tests that import the app at module load need a mode
without a live service, so the test process sets mock mode here. Nothing in the application
runtime reads this file.
"""

import os

os.environ.setdefault("SERVICE_MODE", "mock")
