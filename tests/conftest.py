"""Test setup: no real database or API keys are needed for the unit tests."""

import os

# Make sure nothing in the tests can reach a real database or paid API by accident.
os.environ["DATABASE_URL"] = "postgresql://invalid:invalid@127.0.0.1:1/none"
os.environ.setdefault("OPENAI_API_KEY", "test")
os.environ.setdefault("ANTHROPIC_API_KEY", "test")
os.environ["ADMIN_TOKEN"] = "test-admin"
os.environ["RATE_LIMIT_PER_10MIN"] = "3"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:3000"
