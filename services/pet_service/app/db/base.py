from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    MetaData,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    declared_attr,
    mapped_column,
)


NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": (
        "fk_%(table_name)s_%(column_0_name)s_"
        "%(referred_table_name)s"
    ),
    "pk": "pk_%(table_name)s",
}


metadata = MetaData(
    naming_convention=NAMING_CONVENTION,
)


class Base(DeclarativeBase):
    """
    Base class for all Pet Service SQLAlchemy ORM models.

    The shared metadata naming convention gives indexes and constraints
    deterministic names, which makes Alembic migrations easier to review
    and maintain.
    """

    metadata = metadata

    def __repr__(self) -> str:
        attribute_values = self._repr_attributes()

        formatted_values = ", ".join(
            f"{name}={value!r}"
            for name, value in attribute_values.items()
        )

        return (
            f"{self.__class__.__name__}"
            f"({formatted_values})"
        )

    def _repr_attributes(self) -> dict[str, Any]:
        """
        Return safe attributes for model representation.

        ORM models may override this method to include useful identifiers.
        Sensitive or large fields should never be returned.
        """

        values: dict[str, Any] = {}

        if hasattr(self, "id"):
            values["id"] = getattr(self, "id", None)

        return values


class UUIDPrimaryKeyMixin:
    """
    Add a UUID primary key to an ORM model.
    """

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        nullable=False,
    )


class TimestampMixin:
    """
    Add server-managed creation and modification timestamps.

    Timestamps are stored as timezone-aware values.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SoftDeleteMixin:
    """
    Add soft-deletion support to an ORM model.
    """

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    def soft_delete(
        self,
        *,
        deleted_at: datetime,
    ) -> None:
        """
        Mark the entity as deleted.

        The caller supplies the timestamp so the service layer controls
        time generation and can use a consistent timestamp across several
        entities in the same operation.
        """

        self.deleted_at = deleted_at

    def restore(self) -> None:
        """
        Restore a previously soft-deleted entity.
        """

        self.deleted_at = None


class VersionMixin:
    """
    Add an integer version used for optimistic concurrency control.

    Individual models can declare this column as SQLAlchemy's
    ``version_id_col`` through their mapper configuration.
    """

    version: Mapped[int] = mapped_column(
        nullable=False,
        default=1,
        server_default="1",
    )


class TableNameMixin:
    """
    Generate a snake_case table name from the model class name.

    Models with special naming requirements may define ``__tablename__``
    explicitly instead.
    """

    @declared_attr.directive
    def __tablename__(cls) -> str:
        class_name = cls.__name__

        characters: list[str] = []

        for index, character in enumerate(class_name):
            if (
                character.isupper()
                and index > 0
                and not class_name[index - 1].isupper()
            ):
                characters.append("_")

            characters.append(character.lower())

        return "".join(characters)


class StandardModelMixin(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
):
    """
    Common fields for ordinary persisted entities.
    """


class SoftDeletableModelMixin(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    SoftDeleteMixin,
    VersionMixin,
):
    """
    Common fields for versioned entities supporting soft deletion.
    """
