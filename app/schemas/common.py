from pydantic import BaseModel


class Envelope[T](BaseModel):
    data: T
