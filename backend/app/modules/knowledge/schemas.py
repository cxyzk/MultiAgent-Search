from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class DocumentFilter(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    document_id: str | None = Field(None, min_length=1, max_length=64, description="仅在已知文档 ID 时指定")
    title: str | None = Field(None, min_length=1, max_length=256, description="指定文档完整标题，不含书名号")


class SearchRequest(DocumentFilter):
    query: str = Field(min_length=1)
    top_k: int = Field(5, ge=1)


class DocumentUploadResponse(BaseModel):
    id: str
    title: str
    chunks: int


class DocumentItem(BaseModel):
    id: str
    title: str
    source: str | None
    created_at: AwareDatetime
    chunk_count: int


class DocumentChunk(BaseModel):
    seq: int
    content: str


class DocumentDetail(BaseModel):
    id: str
    title: str
    source: str | None
    created_at: AwareDatetime
    chunks: list[DocumentChunk]


class SearchHit(BaseModel):
    chunk_id: int
    document_id: str
    title: str
    content: str
    score: float


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]
