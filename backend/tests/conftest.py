import os
os.environ["DATABASE_URL"] = "sqlite:///./test_snr.db"
os.environ["INGEST_API_KEY"] = "testkey"
os.environ["KILLZONE_REMINDERS"] = "false"
