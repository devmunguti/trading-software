import os
os.environ["DATABASE_URL"] = "sqlite:///./test_snr.db"
os.environ["INGEST_API_KEY"] = "testkey"
os.environ["KILLZONE_REMINDERS"] = "false"
os.environ["WEB_AUTH_MODE"] = "multi_user"
os.environ["WEB_BOOTSTRAP_ADMIN_EMAIL"] = ""
os.environ["WEB_BOOTSTRAP_ADMIN_PASSWORD"] = ""
