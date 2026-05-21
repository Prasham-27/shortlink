from datetime import datetime

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field


class ShortenRequest(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    original_url: AnyHttpUrl = Field(..., description="The HTTP or HTTPS URL to shorten.")


class ShortenResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    short_code: str
    short_url: str
    original_url: str


class ShortURLListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    short_code: str
    short_url: str
    original_url: str
    total_clicks: int
    created_at: datetime


class URLListResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[ShortURLListItem]
    page: int
    limit: int
    total: int
