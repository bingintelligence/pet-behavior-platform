from __future__ import annotations

import logging
from datetime import datetime
from enum import StrEnum
from uuid import UUID

import httpx
from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
)

from app.core.exceptions import (
    MediaNotFoundError,
    MediaServiceUnavailableError,
)
from app.core.settings import Settings


logger = logging.getLogger(__name__)


class MediaType(StrEnum):
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


class MediaStatus(StrEnum):
    CREATED = "created"
    UPLOADING = "uploading"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    DELETED = "deleted"


class MediaResource(BaseModel):
    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
    )

    id: UUID
    user_id: UUID
    pet_id: UUID | None = None
    media_type: MediaType
    status: MediaStatus
    content_type: str
    size_bytes: int = Field(ge=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    access_url: AnyHttpUrl | None = None
    access_url_expires_at: datetime | None = None


class SignedAccessUrlResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    access_url: AnyHttpUrl
    expires_at: datetime


class MediaClient:
    """
    Asynchronous internal client for Media Service.
    """

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient,
        settings: Settings,
    ) -> None:
        self._http_client = http_client
        self._base_url = str(
            settings.media_service_url
        ).rstrip("/")
        self._service_name = settings.service_name
        self._service_token = (
            settings.internal_service_token_value
        )

    async def get_media(
        self,
        *,
        media_id: UUID,
        request_id: str | None = None,
    ) -> MediaResource | None:
        url = f"{self._base_url}/internal/v1/media/{media_id}"

        response = await self._request(
            "GET",
            url,
            request_id=request_id,
        )

        if response.status_code == 404:
            return None

        self._raise_for_status(response)

        try:
            return MediaResource.model_validate(
                response.json()
            )
        except (ValueError, ValidationError) as exc:
            logger.exception(
                "Media Service returned an invalid media response.",
                extra={
                    "media_id": str(media_id),
                    "request_id": request_id,
                },
            )

            raise MediaServiceUnavailableError(
                "Media Service returned an invalid response."
            ) from exc

    async def create_access_url(
        self,
        *,
        media_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> AnyHttpUrl | None:
        url = (
            f"{self._base_url}/internal/v1/media/"
            f"{media_id}/access-url"
        )

        response = await self._request(
            "POST",
            url,
            request_id=request_id,
            json={
                "user_id": str(user_id),
            },
        )

        if response.status_code == 404:
            raise MediaNotFoundError()

        self._raise_for_status(response)

        try:
            payload = SignedAccessUrlResponse.model_validate(
                response.json()
            )
        except (ValueError, ValidationError) as exc:
            raise MediaServiceUnavailableError(
                "Media Service returned an invalid access URL."
            ) from exc

        return payload.access_url

    async def remove_pet_reference(
        self,
        *,
        media_id: UUID,
        pet_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> None:
        url = (
            f"{self._base_url}/internal/v1/media/"
            f"{media_id}/pet-reference"
        )

        response = await self._request(
            "DELETE",
            url,
            request_id=request_id,
            json={
                "pet_id": str(pet_id),
                "user_id": str(user_id),
            },
        )

        if response.status_code == 404:
            return

        self._raise_for_status(response)

    async def _request(
        self,
        method: str,
        url: str,
        *,
        request_id: str | None = None,
        json: dict[str, object] | None = None,
    ) -> httpx.Response:
        try:
            return await self._http_client.request(
                method,
                url,
                headers=self._headers(request_id),
                json=json,
            )

        except httpx.TimeoutException as exc:
            logger.warning(
                "Media Service request timed out.",
                extra={
                    "method": method,
                    "url": url,
                    "request_id": request_id,
                },
            )

            raise MediaServiceUnavailableError(
                "Media Service request timed out."
            ) from exc

        except httpx.RequestError as exc:
            logger.warning(
                "Media Service request failed.",
                extra={
                    "method": method,
                    "url": url,
                    "request_id": request_id,
                    "error_type": type(exc).__name__,
                },
            )

            raise MediaServiceUnavailableError() from exc

    def _headers(
        self,
        request_id: str | None,
    ) -> dict[str, str]:
        headers = {
            "X-Service-Name": self._service_name,
            "X-Internal-Service-Token": self._service_token,
            "Accept": "application/json",
        }

        if request_id:
            headers["X-Request-ID"] = request_id

        return headers

    @staticmethod
    def _raise_for_status(
        response: httpx.Response,
    ) -> None:
        if response.is_success:
            return

        if response.status_code == 404:
            raise MediaNotFoundError()

        if response.status_code in {401, 403}:
            raise MediaServiceUnavailableError(
                "Media Service rejected internal authentication."
            )

        if response.status_code >= 500:
            raise MediaServiceUnavailableError()

        raise MediaServiceUnavailableError(
            "Media Service could not complete the request."
        )
