"""Test configuration. Environment is fixed before any app module reads settings."""

import os
import tempfile

os.environ.setdefault("TEST_ADMIN_DATABASE_URL", "postgresql://twm:twm@127.0.0.1:5434/twm")
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://twm:twm@127.0.0.1:5434/twm_test"
)
os.environ["LLM_PROVIDER"] = "mock"
os.environ["DEMO_PASSWORD"] = "test-password"
os.environ["SESSION_SECRET"] = "test-secret"
os.environ["INVOICE_STORAGE_PATH"] = tempfile.mkdtemp(prefix="twm-invoices-")
os.environ["PII_USE_NER"] = "false"
