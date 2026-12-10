"""Phase 5: clip library (all moments of all projects, searchable)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LibraryQuery(BaseModel):
    q: str | None = Field(default=None, max_length=200, description="Words said in the clip or in its title")
    streamer: str | None = None
    category: str | None = None
    date_from: float | None = Field(default=None, description="Epoch seconds, VOD publish date (else project date)")
    date_to: float | None = None
    selected: bool = Field(default=False, description="Only clips selected for export")
    exported: bool = Field(default=False, description="Only clips with an exported file")
    project_id: str | None = None
    sort: Literal["relevance", "score", "date"] = "relevance"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=40, ge=1, le=200)


class LibraryClip(BaseModel):
    project_id: str
    moment_id: str
    title: str
    category: str
    score: float
    start: float
    end: float
    selected: bool
    exported_file: str | None = None
    streamer: str | None = None
    platform: str | None = None
    project_name: str
    game: str | None = None
    published_at: float | None = None
    created_at: float
    language: str | None = None
    snippet: str | None = Field(default=None, description="Matching words, the hits wrapped in [[ ]]")


class LibraryFacet(BaseModel):
    value: str
    count: int


class LibraryPage(BaseModel):
    items: list[LibraryClip]
    total: int
    streamers: list[LibraryFacet]
    categories: list[LibraryFacet]
