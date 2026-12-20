"""SQLAlchemy engine, SessionLocal, declarative Base and the get_db dependency. Imports app.models to register
mappers.
"""

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

if settings.database_url:
    _url = settings.database_url
else:
    _url = URL.create(
        drivername="postgresql",
        username=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )

engine = create_engine(
    _url,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=30,
    max_overflow=60,
    connect_args={"options": "-c statement_timeout=30000"},  # 30 s per statement
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


import app.models  # noqa: E402,F401  # Register SQLAlchemy models with Base metadata.
