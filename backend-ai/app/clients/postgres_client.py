import datetime
import os
import threading
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config.setting import is_placeholder_or_weak_secret

Base = declarative_base()


class ImageEntity(Base):
    __tablename__ = "images"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    uploaded_by = Column(BigInteger, nullable=True)
    original_filename = Column(String(500), nullable=True)
    storage_path = Column(String(1000), nullable=False)
    thumbnail_path = Column(String(1000), nullable=True)
    mime_type = Column(String(100), nullable=True)
    file_size = Column(BigInteger, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    checksum = Column(String(128), nullable=True, unique=True)
    index_status = Column(String(20), default="PENDING")
    indexed_at = Column(DateTime, nullable=True)
    metadata_ai = Column(JSON, nullable=True)
    is_deleted = Column("is_deleted", Boolean, nullable=False, default=False)
    deleted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )


class ImageOcrEntity(Base):
    __tablename__ = "image_ocr"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    image_id = Column(BigInteger, nullable=False)
    extracted_text = Column(Text, nullable=True)
    language = Column(String(20), nullable=True)
    confidence = Column(Numeric(5, 4), nullable=True)
    bounding_boxes = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )


_db_lock = threading.RLock()
_engine = None
_session_factory = None


def get_database_url() -> str:
    explicit_url = os.environ.get("DATABASE_URL", "").strip()
    if explicit_url:
        return explicit_url

    host = os.environ.get("POSTGRES_HOST", "postgres").strip() or "postgres"
    port = os.environ.get("POSTGRES_PORT", "5432").strip() or "5432"
    db = os.environ.get("POSTGRES_DB", "imagesearch").strip() or "imagesearch"
    user = os.environ.get("POSTGRES_USER", "postgres").strip() or "postgres"
    password = os.environ.get("POSTGRES_PASSWORD", "").strip()

    if is_placeholder_or_weak_secret(password):
        raise RuntimeError(
            "POSTGRES_PASSWORD must be configured with a non-placeholder, non-weak value"
        )

    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


def get_engine():
    global _engine
    if _engine is not None:
        return _engine
    with _db_lock:
        if _engine is None:
            _engine = create_engine(get_database_url(), pool_pre_ping=True)
    return _engine


def get_session_factory():
    global _session_factory
    if _session_factory is not None:
        return _session_factory
    engine = get_engine()
    with _db_lock:
        if _session_factory is None:
            _session_factory = sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=engine,
            )
    return _session_factory


def SessionLocal(*args, **kwargs):
    factory = get_session_factory()
    return factory(*args, **kwargs)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
