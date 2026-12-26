from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker


def make_engine(url: str):
    # hide_parameters keeps column values out of SQLAlchemy error messages and logs.
    engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": 15}, hide_parameters=True
    )

    # Every transaction takes SQLite's write lock at the start. This makes
    # "check the view limit, then record the view" and "read the last audit
    # hash, then append" atomic, even with parallel requests.
    @event.listens_for(engine, "connect")
    def _connect(dbapi_connection, _record):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def make_session_factory(engine):
    return sessionmaker(engine, expire_on_commit=False)
