from dataclasses import dataclass

@dataclass
class Book:
    title: str
    price: float
    url: str
    details: str | None
    upc: str | None
    stock: str | None
    category: str | None
    description: str | None
    rating: str | None
    detail_html: str | None