from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.clients.analysis_client import AnalysisClient
from app.core.exceptions import (
    InvalidAvatarMediaError,
    InvalidPetDataError,
    PetAccessDeniedError,
    PetAlreadyDeletedError,
    PetLimitReachedError,
    PetNotDeletedError,
    PetNotFoundError,
    PetVersionConflictError,
)
from app.core.settings import Settings
from app.models.pet import Pet, PetSpecies, PetStatus
from app.repositories.pet_repository import PetRepository
from app.schemas.pet import (
    CreatePetRequest,
    PetListResponse,
    PetResponse,
    UpdatePetRequest,
)
from app.services.media_service import MediaService


logger = logging.getLogger(__name__)


class PetService:
    """
    Pet profile business-logic layer.

    Responsibilities:

    - enforce ownership;
    - enforce pet-count limits;
    - validate avatar media;
    - manage transaction boundaries;
    - coordinate soft deletion and restoration;
    - translate persistence conflicts into domain errors.

    HTTP routing and direct SQL queries do not belong in this class.
    """

    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings,
        repository: PetRepository,
        media_service: MediaService,
        analysis_client: AnalysisClient | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._repository = repository
        self._media_service = media_service
        self._analysis_client = analysis_client

    async def create_pet(
        self,
        *,
        user_id: UUID,
        payload: CreatePetRequest,
        request_id: str | None = None,
    ) -> PetResponse:
        """
        Create a new pet profile for an authenticated user.
        """

        active_pet_count = await self._repository.count_by_owner(
            user_id=user_id,
            include_deleted=False,
        )

        if active_pet_count >= self._settings.max_pets_per_user:
            raise PetLimitReachedError(
                limit=self._settings.max_pets_per_user,
            )

        if payload.avatar_media_id is not None:
            await self._media_service.validate_pet_avatar(
                media_id=payload.avatar_media_id,
                user_id=user_id,
                request_id=request_id,
            )

        pet = Pet(
            user_id=user_id,
            name=payload.name,
            species=payload.species,
            breed=payload.breed,
            mixed_breed=payload.mixed_breed,
            sex=payload.sex,
            date_of_birth=payload.date_of_birth,
            approximate_age_months=payload.approximate_age_months,
            weight_kg=payload.weight_kg,
            size=payload.size,
            color=payload.color,
            microchip_id=payload.microchip_id,
            is_neutered=payload.is_neutered,
            medical_notes=payload.medical_notes,
            behavioral_notes=payload.behavioral_notes,
            avatar_media_id=payload.avatar_media_id,
            tags=payload.tags,
            status=PetStatus.ACTIVE,
        )

        try:
            await self._repository.create(pet)
            await self._session.commit()
            await self._session.refresh(pet)

        except IntegrityError as exc:
            await self._session.rollback()

            logger.info(
                "Pet creation violated a database constraint.",
                extra={
                    "user_id": str(user_id),
                    "request_id": request_id,
                },
            )

            raise InvalidPetDataError(
                "A pet with the supplied unique information already exists."
            ) from exc

        return self._to_response(pet)

    async def get_pet(
        self,
        *,
        user_id: UUID,
        pet_id: UUID,
        include_deleted: bool = False,
    ) -> PetResponse:
        """
        Retrieve a pet owned by the authenticated user.
        """

        pet = await self._repository.get_by_id(
            pet_id=pet_id,
            include_deleted=include_deleted,
        )

        self._require_pet(pet, pet_id)
        self._require_owner(pet, user_id)

        if pet.is_deleted and not include_deleted:
            raise PetNotFoundError(pet_id)

        return self._to_response(pet)

    async def list_pets(
        self,
        *,
        user_id: UUID,
        page: int,
        page_size: int,
        include_inactive: bool = False,
        species: PetSpecies | None = None,
        search: str | None = None,
    ) -> PetListResponse:
        """
        Return a paginated collection of pets owned by the user.
        """

        normalized_page = max(page, 1)
        normalized_page_size = min(
            max(page_size, 1),
            self._settings.max_page_size,
        )

        pets, total_items = await self._repository.list_by_owner(
            user_id=user_id,
            page=normalized_page,
            page_size=normalized_page_size,
            include_inactive=include_inactive,
            include_deleted=False,
            species=species,
            search=search,
        )

        total_pages = (
            (total_items + normalized_page_size - 1)
            // normalized_page_size
            if total_items
            else 0
        )

        return PetListResponse(
            items=[
                self._to_response(pet)
                for pet in pets
            ],
            page=normalized_page,
            page_size=normalized_page_size,
            total_items=total_items,
            total_pages=total_pages,
            has_next=normalized_page < total_pages,
            has_previous=normalized_page > 1,
        )

    async def update_pet(
        self,
        *,
        user_id: UUID,
        pet_id: UUID,
        payload: UpdatePetRequest,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> PetResponse:
        """
        Partially update a pet profile.

        The optional expected_version supports explicit optimistic-concurrency
        checks in addition to SQLAlchemy's version_id_col behavior.
        """

        pet = await self._repository.get_by_id(
            pet_id=pet_id,
            include_deleted=True,
            for_update=False,
        )

        self._require_pet(pet, pet_id)
        self._require_owner(pet, user_id)

        if pet.is_deleted:
            raise PetAlreadyDeletedError()

        if (
            expected_version is not None
            and pet.version != expected_version
        ):
            raise PetVersionConflictError(
                expected_version=expected_version,
                actual_version=pet.version,
            )

        update_values = payload.model_dump(
            exclude_unset=True,
        )

        if "avatar_media_id" in update_values:
            avatar_media_id = update_values["avatar_media_id"]

            if avatar_media_id is not None:
                await self._media_service.validate_pet_avatar(
                    media_id=avatar_media_id,
                    user_id=user_id,
                    request_id=request_id,
                )

        if "tags" in update_values:
            tags = update_values.pop("tags")

            if tags is not None:
                pet.update_tags(tags)

        for field_name, field_value in update_values.items():
            if field_name in {
                "id",
                "user_id",
                "created_at",
                "updated_at",
                "deleted_at",
                "version",
            }:
                continue

            setattr(pet, field_name, field_value)

        try:
            await self._session.commit()
            await self._session.refresh(pet)

        except StaleDataError as exc:
            await self._session.rollback()

            raise PetVersionConflictError(
                expected_version=expected_version,
            ) from exc

        except IntegrityError as exc:
            await self._session.rollback()

            raise InvalidPetDataError(
                "The pet update conflicts with existing data."
            ) from exc

        return self._to_response(pet)

    async def delete_pet(
        self,
        *,
        user_id: UUID,
        pet_id: UUID,
        request_id: str | None = None,
    ) -> None:
        """
        Soft-delete a pet profile.

        Downstream behavior and analysis records are not synchronously
        hard-deleted.
        """

        pet = await self._repository.get_by_id(
            pet_id=pet_id,
            include_deleted=True,
            for_update=True,
        )

        self._require_pet(pet, pet_id)
        self._require_owner(pet, user_id)

        if pet.is_deleted:
            # Treat repeated deletion as idempotent.
            return

        pet.mark_deleted(
            deleted_at=datetime.now(timezone.utc),
        )

        try:
            await self._session.commit()

        except StaleDataError as exc:
            await self._session.rollback()
            raise PetVersionConflictError() from exc

        if self._analysis_client is not None:
            try:
                await self._analysis_client.archive_pet_analyses(
                    pet_id=pet_id,
                    user_id=user_id,
                    request_id=request_id,
                )
            except Exception:
                # The pet deletion is already committed. A durable event or
                # outbox should eventually replace this best-effort call.
                logger.exception(
                    "Failed to request downstream analysis archival.",
                    extra={
                        "pet_id": str(pet_id),
                        "user_id": str(user_id),
                        "request_id": request_id,
                    },
                )

    async def restore_pet(
        self,
        *,
        user_id: UUID,
        pet_id: UUID,
    ) -> PetResponse:
        """
        Restore a previously soft-deleted pet profile.
        """

        pet = await self._repository.get_by_id(
            pet_id=pet_id,
            include_deleted=True,
            for_update=True,
        )

        self._require_pet(pet, pet_id)
        self._require_owner(pet, user_id)

        if not pet.is_deleted:
            raise PetNotDeletedError()

        active_pet_count = await self._repository.count_by_owner(
            user_id=user_id,
            include_deleted=False,
        )

        if active_pet_count >= self._settings.max_pets_per_user:
            raise PetLimitReachedError(
                limit=self._settings.max_pets_per_user,
            )

        pet.restore_profile()

        try:
            await self._session.commit()
            await self._session.refresh(pet)

        except StaleDataError as exc:
            await self._session.rollback()
            raise PetVersionConflictError() from exc

        return self._to_response(pet)

    async def validate_pet_owner(
        self,
        *,
        user_id: UUID,
        pet_id: UUID,
        include_deleted: bool = False,
    ) -> bool:
        """
        Validate ownership for internal service operations.
        """

        return await self._repository.exists_for_owner(
            user_id=user_id,
            pet_id=pet_id,
            include_deleted=include_deleted,
        )

    async def count_user_pets(
        self,
        *,
        user_id: UUID,
        include_deleted: bool = False,
    ) -> int:
        return await self._repository.count_by_owner(
            user_id=user_id,
            include_deleted=include_deleted,
        )

    @staticmethod
    def _require_pet(
        pet: Pet | None,
        pet_id: UUID,
    ) -> None:
        if pet is None:
            raise PetNotFoundError(pet_id)

    @staticmethod
    def _require_owner(
        pet: Pet,
        user_id: UUID,
    ) -> None:
        if pet.user_id != user_id:
            # Returning access denied is useful internally. Public routes may
            # choose to translate this into 404 to avoid resource enumeration.
            raise PetAccessDeniedError()

    @staticmethod
    def _to_response(pet: Pet) -> PetResponse:
        return PetResponse.model_validate(
            pet,
            from_attributes=True,
        )
