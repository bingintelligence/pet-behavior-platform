from __future__ import annotations

import logging
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.exceptions import DependencyUnavailableError
from app.core.settings import Settings


logger = logging.getLogger(__name__)


class PetAnalysisSummary(BaseModel):
    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
    )

    pet_id: UUID
    total_count: int = Field(ge=0)
    active_count: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)


class ArchiveAnalysesResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pet_id: UUID
    accepted: bool
    affected_count: int = Field(default=0, ge=0)


class AnalysisClient:
    """
    Internal asynchronous client for Analysis Service.

    Pet Service should avoid making Analysis Service availability a hard
    dependency for ordinary pet-profile reads.
    """

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient,
        settings: Settings,
    ) -> None:
        self._http_client = http_client
        self._base_url = str(
            settings.analysis_service_url
        ).rstrip("/")
        self._service_name = settings.service_name
        self._service_token = (
            settings.internal_service_token_value
        )

    async def get_pet_analysis_summary(
        self,
        *,
        pet_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> PetAnalysisSummary:
        url = (
            f"{self._base_url}/internal/v1/"
            f"pets/{pet_id}/analyses/summary"
        )

        response = await self._request(
            "GET",
            url,
            request_id=request_id,
            params={
                "user_id": str(user_id),
            },
        )

        self._raise_for_status(response)

        try:
            return PetAnalysisSummary.model_validate(
                response.json()
            )
        except (ValueError, ValidationError) as exc:
            raise DependencyUnavailableError(
                "analysis-service",
                message=(
                    "Analysis Service returned an invalid response."
                ),
            ) from exc

    async def archive_pet_analyses(
        self,
        *,
        pet_id: UUID,
        user_id: UUID,
        request_id: str | None = None,
    ) -> ArchiveAnalysesResponse:
        """
        Request asynchronous archival of analysis records for a deleted pet.
        """

        url = (
            f"{self._base_url}/internal/v1/"
            f"pets/{pet_id}/analyses/archive"
        )

        response = await self._request(
            "POST",
            url,
            request_id=request_id,
            json={
                "user_id": str(user_id),
            },
        )

        self._raise_for_status(response)

        try:
            return ArchiveAnalysesResponse.model_validate(
                response.json()
            )
        except (ValueError, ValidationError) as exc:
            raise DependencyUnavailableError(
                "analysis-service",
                message=(
                    "Analysis Service returned an invalid archive response."
                ),
            ) from exc

    async def _request(
        self,
        method: str,
        url: str,
        *,
        request_id: str | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, object] | None = None,
    ) -> httpx.Response:
        try:
            return await self._http_client.request(
                method,
                url,
                headers=self._headers(request_id),
                params=params,
                json=json,
            )

        except httpx.TimeoutException as exc:
            logger.warning(
                "Analysis Service request timed out.",
                extra={
                    "method": method,
                    "url": url,
                    "request_id": request_id,
                },
            )

            raise DependencyUnavailableError(
                "analysis-service",
                message="Analysis Service request timed out.",
            ) from exc

        except httpx.RequestError as exc:
            logger.warning(
                "Analysis Service request failed.",
                extra={
                    "method": method,
                    "url": url,
                    "request_id": request_id,
                    "error_type": type(exc).__name__,
                },
            )

            raise DependencyUnavailableError(
                "analysis-service"
            ) from exc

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
            raise DependencyUnavailableError(
                "analysis-service",
                message="The requested analysis resource was not found.",
            )

        if response.status_code in {401, 403}:
            raise DependencyUnavailableError(
                "analysis-service",
                message=(
                    "Analysis Service rejected internal authentication."
                ),
            )

        raise DependencyUnavailableError(
            "analysis-service"
        )
