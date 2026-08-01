from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum as SQLAlchemyEnum,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    UUID as PostgreSQLUUID,
)
from sqlalchemy.ext.mutable import MutableList
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    SoftDeletableModelMixin,
)


class PetSpecies(StrEnum):
    DOG = "dog"
    CAT = "cat"
    BIRD = "bird"
    RABBIT = "rabbit"
    OTHER = "other"


class PetSex(StrEnum):
    MALE = "male"
    FEMALE = "female"
    UNKNOWN = "unknown"


class PetSize(StrEnum):
    EXTRA_SMALL = "extra_small"
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    EXTRA_LARGE = "extra_large"
    UNKNOWN = "unknown"


class PetStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    DELETED = "deleted"


def enum_values(enum_class: type[StrEnum]) -> list[str]:
    """
    Store enum values such as ``dog`` rather than member names such as
    ``DOG`` in PostgreSQL.
    """

    return [
        member.value
        for member in enum_class
    ]


class Pet(
    SoftDeletableModelMixin,
    Base,
):
    """
    Persisted pet profile owned by one platform user.

    This model contains database mapping and lightweight entity-state
    operations only. Ownership rules, pet limits, avatar validation, and
    other business logic belong to the PetService layer.
    """

    __tablename__ = "pets"

    __table_args__ = (
        CheckConstraint(
            "length(trim(name)) > 0",
            name="pet_name_not_blank",
        ),
        CheckConstraint(
            "approximate_age_months IS NULL "
            "OR approximate_age_months >= 0",
            name="pet_approximate_age_nonnegative",
        ),
        CheckConstraint(
            "approximate_age_months IS NULL "
            "OR approximate_age_months <= 600",
            name="pet_approximate_age_maximum",
        ),
        CheckConstraint(
            "weight_kg IS NULL OR weight_kg > 0",
            name="pet_weight_positive",
        ),
        CheckConstraint(
            "weight_kg IS NULL OR weight_kg <= 500",
            name="pet_weight_maximum",
        ),
        CheckConstraint(
            "date_of_birth IS NULL "
            "OR approximate_age_months IS NULL",
            name="pet_single_age_source",
        ),
        UniqueConstraint(
            "user_id",
            "microchip_id",
            name="uq_pets_user_microchip",
        ),
        Index(
            "ix_pets_user_status",
            "user_id",
            "status",
        ),
        Index(
            "ix_pets_user_created_at",
            "user_id",
            "created_at",
        ),
        Index(
            "ix_pets_user_species",
            "user_id",
            "species",
        ),
        Index(
            "ix_pets_active_owner_created",
            "user_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    __mapper_args__ = {
        "version_id_col": SoftDeletableModelMixin.version,
        "version_id_generator": lambda current_version: (
            1
            if current_version is None
            else current_version + 1
        ),
    }

    user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=False,
        index=True,
        comment="ID of the user who owns this pet profile.",
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    species: Mapped[PetSpecies] = mapped_column(
        SQLAlchemyEnum(
            PetSpecies,
            name="pet_species",
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
        ),
        nullable=False,
        index=True,
    )

    breed: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    mixed_breed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    sex: Mapped[PetSex] = mapped_column(
        SQLAlchemyEnum(
            PetSex,
            name="pet_sex",
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
        ),
        nullable=False,
        default=PetSex.UNKNOWN,
        server_default=PetSex.UNKNOWN.value,
    )

    date_of_birth: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    approximate_age_months: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    weight_kg: Mapped[Decimal | None] = mapped_column(
        Numeric(
            precision=6,
            scale=2,
        ),
        nullable=True,
    )

    size: Mapped[PetSize] = mapped_column(
        SQLAlchemyEnum(
            PetSize,
            name="pet_size",
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
        ),
        nullable=False,
        default=PetSize.UNKNOWN,
        server_default=PetSize.UNKNOWN.value,
    )

    color: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    microchip_id: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    is_neutered: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )

    medical_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    behavioral_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    avatar_media_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
        index=True,
        comment=(
            "Media Service resource ID. This is not a database foreign key "
            "because Media Service owns the media database."
        ),
    )

    tags: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(
            ARRAY(
                String(50),
                dimensions=1,
            )
        ),
        nullable=False,
        default=list,
        server_default=text("'{}'::varchar[]"),
    )

    status: Mapped[PetStatus] = mapped_column(
        SQLAlchemyEnum(
            PetStatus,
            name="pet_status",
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
        ),
        nullable=False,
        default=PetStatus.ACTIVE,
        server_default=PetStatus.ACTIVE.value,
        index=True,
    )

    @property
    def is_active(self) -> bool:
        """
        Return whether the pet is available through normal user APIs.
        """

        return (
            self.status == PetStatus.ACTIVE
            and self.deleted_at is None
        )

    @property
    def is_inactive(self) -> bool:
        return (
            self.status == PetStatus.INACTIVE
            and self.deleted_at is None
        )

    @property
    def display_name(self) -> str:
        return self.name.strip()

    def deactivate(self) -> None:
        """
        Mark the pet inactive without deleting the profile.
        """

        if not self.is_deleted:
            self.status = PetStatus.INACTIVE

    def activate(self) -> None:
        """
        Mark a non-deleted pet active.
        """

        if self.is_deleted:
            raise ValueError(
                "A deleted pet must be restored before activation."
            )

        self.status = PetStatus.ACTIVE

    def mark_deleted(
        self,
        *,
        deleted_at: datetime | None = None,
    ) -> None:
        """
        Soft-delete this pet profile.

        The service layer should normally provide one shared operation
        timestamp when multiple records are updated in a transaction.
        """

        resolved_deleted_at = (
            deleted_at
            or datetime.now(timezone.utc)
        )

        self.soft_delete(
            deleted_at=resolved_deleted_at,
        )
        self.status = PetStatus.DELETED

    def restore_profile(self) -> None:
        """
        Restore a soft-deleted pet and return it to active status.
        """

        self.restore()
        self.status = PetStatus.ACTIVE

    def update_tags(
        self,
        tags: list[str],
    ) -> None:
        """
        Normalize tags before assigning them to the mutable array.

        Full validation and configured limits remain the responsibility of
        schemas and the service layer.
        """

        normalized_tags = list(
            dict.fromkeys(
                tag.strip().lower()
                for tag in tags
                if tag.strip()
            )
        )

        self.tags = normalized_tags

    def _repr_attributes(self) -> dict[str, Any]:
        """
        Keep model representations small and free of sensitive notes.
        """

        return {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "species": self.species.value,
            "status": self.status.value,
            "version": self.version,
        }

