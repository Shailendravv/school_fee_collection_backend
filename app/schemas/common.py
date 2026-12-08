from pydantic import BaseModel


class Envelope[T](BaseModel):
    data: T


class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int


class PagedEnvelope[T](BaseModel):
    data: list[T]
    meta: PageMeta
