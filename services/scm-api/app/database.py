import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def driver_url(url: str) -> str:
    """Lengkapi nama driver. Railway memberi `mysql://…`, SQLAlchemy butuh `mysql+pymysql://…`."""
    if url.startswith("mysql://"):
        return "mysql+pymysql://" + url[len("mysql://"):]
    return url


DATABASE_URL = driver_url(
    os.getenv(
        "DATABASE_URL",
        os.getenv("SCM_DATABASE_URL", "mysql+pymysql://telconusa:telconusa123@localhost:3306/telconusa_scm"),
    )
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
