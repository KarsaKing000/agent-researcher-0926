import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import requests
from lxml import html
from agent_researcher.config import REQUEST_TIMEOUT
from agent_researcher.exceptions import FetchError
import logging
logger = logging.getLogger(__name__)

def get_first_value(values:list,default = 0):
    if values:
        return values[0]
    return default

def fetch_webpage(url:str) -> dict:
    headers = {
        "User-Agent": "AgentResearcher/0.2"
    }
    try:
        current_url = url
        response = None
        for redirect_count in range(6):
            _validate_public_http_url(current_url)
            response = requests.get(
                current_url,
                timeout=REQUEST_TIMEOUT,
                headers=headers,
                allow_redirects=False,
            )
            if response.status_code not in {301, 302, 303, 307, 308}:
                break
            location = response.headers.get("Location")
            if not location or redirect_count == 5:
                raise FetchError("Redirect target is missing or redirect limit was reached")
            current_url = urljoin(current_url, location)

        if response is None:
            raise FetchError("No response received")
        response.raise_for_status()

        content_type = response.headers.get("Content-type","")
        if "text/html" not in content_type.lower():
            raise FetchError(
                f"Unsupported Content-Type: {content_type}"
            )

        return {
            "success": True,
            "url": response.url,
            "status_code": response.status_code,
            "content_type": content_type,
            "text": response.text,
            "error": None,
        }
    except requests.RequestException as error:
        raise FetchError(
            f"Failed to fetch host {urlsplit(url).hostname}: {type(error).__name__}"
        ) from error


def _validate_public_http_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise FetchError("Invalid URL") from error

    if parsed.scheme.lower() not in {"http", "https"} or not hostname:
        raise FetchError("Only absolute HTTP(S) URLs are supported")
    if parsed.username is not None or parsed.password is not None:
        raise FetchError("URLs with embedded credentials are not allowed")
    if port is not None and port not in {80, 443}:
        raise FetchError("Only standard HTTP(S) ports are allowed")

    try:
        addresses = [ipaddress.ip_address(hostname)]
    except ValueError:
        try:
            resolved = socket.getaddrinfo(
                hostname,
                port or (443 if parsed.scheme.lower() == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            addresses = [ipaddress.ip_address(item[4][0]) for item in resolved]
        except (OSError, ValueError) as error:
            raise FetchError("URL host could not be resolved safely") from error

    if not addresses or any(not address.is_global for address in addresses):
        raise FetchError("Private and non-public network destinations are not allowed")

def parse_books(html_text:str,base_url:str) -> list[dict]:
    tree = html.fromstring(html_text)
    book_nodes = tree.xpath("//article[contains(@class,'product_pod')]")

    books = []
    for book_node in book_nodes:
        title_values = book_node.xpath(".//h3/a/@title")
        price_values = book_node.xpath(".//p[contains(@class, 'price_color')]/text()")
        url_values = book_node.xpath(".//h3/a/@href")

        title = get_first_value(title_values)
        price = get_first_value(price_values)
        relative_url = get_first_value(url_values)

        if title is None:
            continue

        full_url = None
        if relative_url:
            full_url = urljoin(base_url, relative_url)

        book = {
            "title": title,
            "price": price,
            "url": full_url,
        }
        books.append(book)

    return books

def crawl_book_pages(start_url: str, max_pages: int) -> list[dict]:
    all_books = []
    current_url = start_url

    for page_number in range(1, max_pages + 1):
        logger.info("Crawling page %s: %s",page_number,current_url)

        try:
            web_result = fetch_webpage(current_url)
        except FetchError as error:
            logger.warning(
                "Crawling stopped at page %s: %s",
                page_number,
                error,
            )
            break

        html_text = web_result["text"]
        final_url = web_result["url"]

        books = parse_books(
            html_text = html_text,
            base_url = final_url,
        )
        all_books.extend(books)

        tree = html.fromstring(html_text)
        next_values = tree.xpath("//li[@class='next']/a/@href")
        if not next_values:
            break

        next_url = next_values[0]
        current_url = urljoin(final_url, next_url)

    return all_books

def fetch_book_details(books: list[dict]) -> list[dict]:
    for index, book in enumerate(books, start=1):
        book_url = book["url"]

        logger.info(
            "Fetching detail %s/%s: %s",
            index,
            len(books),
            book["title"],
        )
        try:
            web_result = fetch_webpage(book_url)
        except FetchError as error:
            logger.warning(
                "Failed to fetch detail for %s: %s",
                book_url,
                error,
            )
            book["detail_html"] = None
            continue

        book["detail_html"] = web_result["text"]

    return books

def parse_book_details(books: list[dict]) -> list[dict]:
    for book in books:
        detail_html = book.get("detail_html")
        if not detail_html:
            continue

        tree = html.fromstring(detail_html)
        upc_values = tree.xpath(
            "//tr[th[text()='UPC']]/td/text()"
        )
        stock_values = tree.xpath(
            "//tr[th[text()='Availability']]/td/text()"
        )
        category_values = tree.xpath(
            "//ul[contains(@class, 'breadcrumb')]/li/a/text()"
        )
        description_values = tree.xpath(
            "//div[@id='product_description']/following-sibling::p[1]/text()"
        )
        rating_values = tree.xpath(
            "//p[contains(@class, 'star-rating')]/@class"
        )
        book["upc"] = get_first_value(upc_values, None)
        book["stock"] = get_first_value(stock_values, None)
        book["description"] = get_first_value(
            description_values,
            None,
        )

        if category_values:
            book["category"] = category_values[-1]
        else:
            book["category"] = None

        rating_class = get_first_value(rating_values, None)
        if rating_class:
            book["rating"] = rating_class.split()[-1]
        else:
            book["rating"] = None

    return books
