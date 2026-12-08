def clean_book_prices(books: list[dict]) -> list[dict]:
    for book in books:
        price = book.get("price")

        if price is None:
            continue

        price = price.replace("£", "")
        price = price.replace("Â", "")
        price = price.strip()
        book["price"] = float(price)

    return books

def deduplicate_books(books: list[dict]) -> list[dict]:
    unique_books = []
    seen_urls = set()

    for book in books:
        url = book["url"]

        if url in seen_urls:
            continue

        seen_urls.add(url)
        unique_books.append(book)

    return unique_books

def validate_books(books: list[dict]) -> list[dict]:

    valid_books = []

    for book in books:
        title = book.get("title")
        price = book.get("price")
        url = book.get("url")
        upc = book.get("upc")
        stock = book.get("stock")
        category = book.get("category")
        rating = book.get("rating")

        if not title:
            continue
        if not isinstance(price, float):
            continue
        if price <0:
            continue
        if not url:
            continue
        if not upc:
            continue
        if not stock:
            continue
        if not category:
            continue
        if not rating:
            continue

        valid_books.append(book)

    return valid_books



