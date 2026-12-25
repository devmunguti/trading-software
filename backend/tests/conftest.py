import os
from sqlalchemy import inspect

os.environ["DATABASE_URL"] = "sqlite:///./test_snr.db"
os.environ["INGEST_API_KEY"] = "testkey"
os.environ["KILLZONE_REMINDERS"] = "false"
os.environ["WEB_AUTH_MODE"] = "multi_user"
os.environ["WEB_BOOTSTRAP_ADMIN_EMAIL"] = ""
os.environ["WEB_BOOTSTRAP_ADMIN_PASSWORD"] = ""


def reset_database():
    from app.db import Base, engine

    Base.metadata.drop_all(engine)
    with engine.begin() as connection:
        if inspect(connection).has_table("alembic_version"):
            connection.exec_driver_sql("DROP TABLE alembic_version")
