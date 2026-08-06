from __future__ import annotations

from uuid import UUID

from app.clients.media_client import (
    MediaClient,
    MediaResource,
    MediaStatus,
    MediaType,
)
from app.core.exceptions import (
    InvalidAvatarMediaError,
    MediaNotFoundError,
)


class MediaService:
    """
    Pet-domain adapter around MediaClient.

    MediaClient understands HTTP communication. MediaService understands
    whether a media resource is valid for a pet profile.
    """

    ALLOWED_AVATAR_CONTENT_TYPES = {
        "image/jpeg",
        "image/png",
        "image/webp",
    }

    def __init__(
        self,
        *,
        media_client: MediaClient,
    ) -> None:
        self._media_client = media_client

    async def validate_pet_avatar(
        self,
        *,
        media_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> MediaResource:
        """
        Verify that media can safely be assigned as a pet avatar.
        """

        media = await self._media_client.get_media(
            media_id=media_id,
            request_id=request_id,
        )

        if media is None:
            raise MediaNotFoundError()

        if media.user_id != user_id:
            raise InvalidAvatarMediaError(
                "The selected media does not belong to the pet owner."
            )

        if media.media_type != MediaType.IMAGE:
            raise InvalidAvatarMediaError(
                "A pet avatar must be an image."
            )

        if media.status != MediaStatus.READY:
            raise InvalidAvatarMediaError(
                "The selected image has not completed processing."
            )

        if (
            media.content_type.lower()
            not in self.ALLOWED_AVATAR_CONTENT_TYPES
        ):
            raise InvalidAvatarMediaError(
                "The image format is not supported for pet avatars."
            )

        if media.width is not None and media.width < 128:
            raise InvalidAvatarMediaError(
                "The avatar image must be at least 128 pixels wide."
            )

        if media.height is not None and media.height < 128:
            raise InvalidAvatarMediaError(
                "The avatar image must be at least 128 pixels high."
            )

        return media

    async def get_avatar_url(
        self,
        *,
        media_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> str | None:
        """
        Return a short-lived avatar access URL after ownership validation.
        """

        media = await self.validate_pet_avatar(
            media_id=media_id,
            user_id=user_id,
            request_id=request_id,
        )

        if media.access_url is not None:
            return str(media.access_url)

        signed_url = await self._media_client.create_access_url(
            media_id=media_id,
            user_id=user_id,
            request_id=request_id,
        )

        return str(signed_url) if signed_url else None

    async def detach_avatar(
        self,
        *,
        media_id: UUID,
        pet_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> None:
        """
        Notify Media Service that an avatar association was removed.

        The media object itself is not deleted.
        """

        await self._media_client.remove_pet_reference(
            media_id=media_id,
            pet_id=pet_id,
            user_id=user_id,
            request_id=request_id,
        )
