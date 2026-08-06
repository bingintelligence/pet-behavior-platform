from __future__ import annotations

import logging
from enum import StrEnum
from uuid import UUID

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    ValidationError,
)

from app.core.exceptions import (
    UserNotFoundError,
    UserServiceUnavailableError,
)
from app.core.settings import Settings


logger = logging.getLogger(__name__)


class UserStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    ACTIVE = "active"
    DISABLED = "disabled"
    LOCKED = "locked"
    DELETION_PENDING = "deletion_pending"
    DELETED = "deleted"


class InternalUserProfile(BaseModel):
    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
    )

    id: UUID
    email: EmailStr | None = None
    display_name: str | None = None
    status: UserStatus
    email_verified: bool = False

    @property
    def can_create_pets(self) -> bool:
        return self.status == UserStatus.ACTIVE


class UserExistsResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: UUID
    exists: bool
    status: UserStatus | None = None


class UserClient:
    """
    Internal asynchronous client for User Service.
    """

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient,
        settings: Settings,
    ) -> None:
        self._http_client = http_client
        self._base_url = str(
            settings.user_service_url
        ).rstrip("/")
        self._service_name = settings.service_name
        self._service_token = (
            settings.internal_service_token_value
        )

    async def get_user(
        self,
        *,
        user_id: UUID,
        request_id: str | None = None,
    ) -> InternalUserProfile:
        url = (
            f"{self._base_url}/internal/v1/users/"
            f"{user_id}"
        )

        response = await self._request(
            "GET",
            url,
            request_id=request_id,
        )

        if response.status_code == 404:
            raise UserNotFoundError()

        self._raise_for_status(response)

        try:
            return InternalUserProfile.model_validate(
                response.json()
            )
        except (ValueError, ValidationError) as exc:
            raise UserServiceUnavailableError(
                "User Service returned an invalid user response."
            ) from exc

    async def user_exists(
        self,
        *,
        user_id: UUID,
        request_id: str | None = None,
    ) -> bool:
        url = (
            f"{self._base_url}/internal/v1/users/"
            f"{user_id}/exists"
        )

        response = await self._request(
            "GET",
            url,
            request_id=request_id,
        )

        if response.status_code == 404:
            return False

        self._raise_for_status(response)

        try:
            payload = UserExistsResponse.model_validate(
                response.json()
            )
        except (ValueError, ValidationError) as exc:
            raise UserServiceUnavailableError(
                "User Service returned an invalid existence response."
            ) from exc

        return payload.exists

    async def validate_pet_creation_access(
        self,
        *,
        user_id: UUID,
        request_id: str | None = None,
    ) -> InternalUserProfile:
        """
        Ensure the user exists and is eligible to create pet profiles.
        """

        user = await self.get_user(
            user_id=user_id,
            request_id=request_id,
        )

        if not user.can_create_pets:
            raise UserNotFoundError(
                "The user account is not active."
            )

        return user

    async def _request(
        self,
        method: str,
        url: str,
        *,
        request_id: str | None = None,
    ) -> httpx.Response:
        try:
            return await self._http_client.request(
                method,
                url,
                headers=self._headers(request_id),
            )

        except httpx.TimeoutException as exc:
            logger.warning(
                "User Service request timed out.",
                extra={
                    "method": method,
                    "url": url,
                    "request_id": request_id,
                },
            )

            raise UserServiceUnavailableError(
                "User Service request timed out."
            ) from exc

        except httpx.RequestError as exc:
            logger.warning(
                "User Service request failed.",
                extra={
                    "method": method,
                    "url": url,
                    "request_id": request_id,
                    "error_type": type(exc).__name__,
                },
            )

            raise UserServiceUnavailableError() from exc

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
            raise UserNotFoundError()

        if response.status_code in {401, 403}:
            raise UserServiceUnavailableError(
                "User Service rejected internal authentication."
            )

        raise UserServiceUnavailableError()
