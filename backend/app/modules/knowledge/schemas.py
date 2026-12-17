from pydantic import AwareDatetime, BaseModel


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5


class DocumentUploadResponse(BaseModel):
    id: str
    title: str
    chunks: int


class Sharing(BaseModel):
    is_shared: bool


class DocumentItem(BaseModel):
    is_shared: bool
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
