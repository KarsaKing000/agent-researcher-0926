from agent_researcher.processing import (
    clean_book_prices,
    deduplicate_books,
    validate_books,
)

def test_clean_book_prices_strips_pound_sign():

    books = [{"title": "A", "price": "£51.77"}]

    result = clean_book_prices(books)

    assert result[0]["price"] == 51.77


def test_clean_book_prices_handles_mojibake_prefix():
    # 有些页面编码问题会导致 "£" 变成 "Â£"
    books = [{"title": "A", "price": "Â£51.77"}]

    result = clean_book_prices(books)

    assert result[0]["price"] == 51.77


def test_clean_book_prices_skips_book_without_price():

    books = [{"title": "A"}]

    result = clean_book_prices(books)

    # 该函数应该跳过没有 price 的 book，而不是崩溃
    assert "price" not in result[0]


# ============================================================
# deduplicate_books
# ============================================================

def test_deduplicate_keeps_unique_urls():
    books = [
        {"url": "http://a"},
        {"url": "http://b"},
    ]

    result = deduplicate_books(books)

    assert len(result) == 2

def test_deduplicate_keeps_first_occurrence():
    books = [
        {"url": "http://a", "marker": "first"},
        {"url": "http://b", "marker": "other"},
        {"url": "http://a", "marker": "second"},
    ]

    result = deduplicate_books(books)

    assert len(result) == 2
    assert result[0]["marker"] == "first"

# ============================================================
# validate_books
# ============================================================

def _make_valid_book():
    """构造一条完全合法的 book，供各测试复用。"""
    return {
        "title": "A",
        "price": 51.77,
        "url": "http://a",
        "upc": "abc",
        "stock": "In stock",
        "category": "Poetry",
        "rating": "Three",
    }


def test_validate_keeps_valid_book():
    result = validate_books([_make_valid_book()])
    assert len(result) == 1


def test_validate_rejects_empty_title():
    book = _make_valid_book()
    book["title"] = ""
    assert validate_books([book]) == []


def test_validate_rejects_non_float_price():
    book = _make_valid_book()
    book["price"] = "51.77"      # 字符串，不是 float
    assert validate_books([book]) == []


def test_validate_rejects_negative_price():
    book = _make_valid_book()
    book["price"] = -1.0
    assert validate_books([book]) == []


def test_validate_rejects_missing_rating():
    book = _make_valid_book()
    book["rating"] = None
    assert validate_books([book]) == []


