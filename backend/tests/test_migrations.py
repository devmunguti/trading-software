from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL

from app.db import init_db


def _test_engine(tmp_path, name: str):
    return create_engine(URL.create("sqlite", database=str(tmp_path / name)))


def test_fresh_database_runs_to_head(tmp_path):
    test_engine = _test_engine(tmp_path, "fresh.db")
    try:
        init_db(test_engine)
        inspector = inspect(test_engine)
        assert inspector.has_table("candles")
        assert inspector.has_table("web_users")
        assert inspector.has_table("storylines")
        assert inspector.has_table("storyline_targets")
        assert inspector.has_table("quotes")
        assert inspector.has_table("market_schedules")
        assert inspector.has_table("alert_deliveries")
        assert inspector.has_table("alert_rules")
        assert "last_quote_received_at" in {
            column["name"] for column in inspector.get_columns("symbol_meta")
        }
        setup_columns = {column["name"] for column in inspector.get_columns("setups")}
        assert {"initial_sl", "result_price", "result_r"} <= setup_columns
        assert "last_live_received_at" in {
            column["name"] for column in inspector.get_columns("symbol_meta")
        }
        with test_engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() \
                == "5ce956503304"
    finally:
        test_engine.dispose()


def test_legacy_database_is_adopted_and_keeps_candles(tmp_path):
    test_engine = _test_engine(tmp_path, "legacy.db")
    with test_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE candles (symbol TEXT, tf TEXT, t BIGINT, o FLOAT, h FLOAT, "
            "l FLOAT, c FLOAT, v BIGINT, PRIMARY KEY (symbol, tf, t))"
        )
        connection.exec_driver_sql("INSERT INTO candles VALUES ('EURUSD', 'H1', 123, 1, 2, 0, 1, 10)")
        connection.exec_driver_sql("CREATE TABLE setups (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE deals (ticket BIGINT PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE symbol_meta (symbol TEXT PRIMARY KEY)")

    try:
        init_db(test_engine)
        inspector = inspect(test_engine)
        assert "sl_stage" in {column["name"] for column in inspector.get_columns("setups")}
        assert "position_id" in {column["name"] for column in inspector.get_columns("deals")}
        assert "last_live_received_at" in {
            column["name"] for column in inspector.get_columns("symbol_meta")
        }
        assert inspector.has_table("web_users")
        with test_engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT count(*) FROM candles WHERE symbol='EURUSD' AND t=123"
            ).scalar_one() == 1
            assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() \
                == "5ce956503304"
    finally:
        test_engine.dispose()
