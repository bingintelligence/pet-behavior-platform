from __future__ import annotations

"""
Public ORM base interface for Pet Service models.

The canonical SQLAlchemy Base and reusable model mixins live in
``app.db.base``. Model modules should import them through this file:

    from app.models.base import Base, SoftDeletableModelMixin

This keeps the models package independent from the internal location of
database infrastructure and prevents multiple SQLAlchemy MetaData instances
from being created accidentally.
"""

from app.db.base import (
    Base,
    NAMING_CONVENTION,
    SoftDeletableModelMixin,
    SoftDeleteMixin,
    StandardModelMixin,
    TableNameMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    VersionMixin,
    metadata,
)


__all__ = [
    "Base",
    "NAMING_CONVENTION",
    "metadata",
    "UUIDPrimaryKeyMixin",
    "TimestampMixin",
    "SoftDeleteMixin",
    "VersionMixin",
    "TableNameMixin",
    "StandardModelMixin",
    "SoftDeletableModelMixin",
]
