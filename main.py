import logging
import shutil
import requests
from agent_researcher.crawler import (
    crawl_book_pages,
    fetch_book_details,
    parse_book_details,
)
from agent_researcher.processing import (
    clean_book_prices,
    deduplicate_books,
    validate_books,
)
from agent_researcher.storage import (
    save_books_to_csv,
    save_books_to_json,
)
from agent_researcher.config import TEST_URL
from agent_researcher.logging_config import setup_logging
logger = logging.getLogger(__name__)
RESET = "\033[0m"
BOLD = "\033[1m"

RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"

def show_banner() -> None:
    """Display the Agent Researcher startup banner."""

    try:
        terminal_width = shutil.get_terminal_size().columns
    except OSError:
        terminal_width = 80

    banner_text = f"""
{CYAN}{BOLD}
     _                    _     ____                               _
    / \\   __ _  ___ _ __ | |_  |  _ \\ ___  ___  ___  __ _ _ __ ___| |__
   / _ \\ / _` |/ _ \\ '_ \\| __| | |_) / _ \\/ __|/ _ \\/ _` | '__/ __| '_ \\
  / ___ \\ (_| |  __/ | | | |_  |  _ <  __/\\__ \\  __/ (_| | | | (__| | | |
 /_/   \\_\\__, |\\___|_| |_|\\__| |_| \\_\\___||___/\\___|\\__,_|_|  \\___|_| |_|
         |___/
{RESET}
"""

    subtitle = f"{YELLOW}Agent Researcher v0.1{RESET}"
    line = f"{MAGENTA}{'─' * max(20, terminal_width - 4)}{RESET}"

    print(banner_text)
    print(line)
    print(subtitle)
    print(line)
    print()


def create_research_task(topic:str) -> dict:
    task = {
        "topic": topic,
        "status": "pending",
        "max_pages": 5,
        "save_result": True,
    }
    return task

def start_research(task:dict) -> None:
    if task["status"] != "pending":
        print("Task status is abnormal")
        return
    task["status"] = "running"
    print("\nResearch Task")
    print("-" * 40)
    print(f"Topic: {task['topic']}")
    print(f"Status: {task['status']}")
    print(f"Max pages: {task['max_pages']}")
    print(f"Save result: {task['save_result']}")

def get_research_topic() -> str:
    while True:
        topic = input("Enter research topic: ").strip()
        if not topic:
            print("The input content cannot be empty.Please re-center.\n")
            continue
        return topic

def create_research_plan(topic:str) -> list[str]:
    plan = [
        f"The basic concept of {topic}",
        f"The basic technology of {topic}",
        f"Application scenarios of {topic}",
        f"{topic}'s open source project",
        f"The development trend of {topic}",
    ]
    return plan

def show_plan(plan:list[str]) -> None:
    print("\nReasearch Plan")
    print("-" * 40)
    for index, item in enumerate(plan, start=1):
        print(f"[{index}] {item}")
    print()

def show_web_result(web_result: dict) -> None:
    print("\nWeb Tool Result")
    print("-" * 50)

    print(f"Success: {web_result['success']}")
    print(f"URL: {web_result['url']}")
    print(f"Status code: {web_result['status_code']}")
    print(f"Content-Type: {web_result['content_type']}")

    if web_result["success"]:
        html_text = web_result["text"]
        print(f"HTML length: {len(html_text)} characters")

        print("\nHTML Preview")
        print("-" * 50)
        print(html_text[:300])
        print("...")
    else:
        print(f"{RED}Error: {web_result['error']}{RESET}")

def show_books(books: list[dict]) -> None:
    print("\nParsed Books")
    print("-" * 50)

    print(f"Found {len(books)} books.\n")
    for index, book in enumerate(books, start=1):
        print(f"[{index}] {book['title']}")
        print(f"    Price: {book['price']}")
        print(f"    URL:   {book['url']}")
        print()

def show_response_summary(response: requests.Response) -> None:
    print("\nWeb Tool Result")
    print("-" * 40)
    print(f"URL: {response.url}")
    print(f"Status code: {response.status_code}")
    print(f"Content-Type: {response.headers.get('Content-Type')}")
    print(f"Encoding: {response.encoding}")
    print(f"HTML length: {len(response.text)} characters")

def main() -> None:

    setup_logging()
    logger.info("Agent Researcher started")

    show_banner()

    topic = get_research_topic()
    logger.info("Research Topic: %s", topic)

    research_task = create_research_task(topic)

    start_research(research_task)

    research_plan = create_research_plan(topic)

    show_plan(research_plan)

    print("Testing Web Tool...")
    logger.info("Web Tool Test started...: GET %s",TEST_URL)
    print(f"GET {TEST_URL}")

    books = crawl_book_pages(
        start_url = TEST_URL,
        max_pages = research_task["max_pages"],
    )
    books = fetch_book_details(books)
    books = parse_book_details(books)
    books = clean_book_prices(books)
    books = deduplicate_books(books)
    books = validate_books(books)
    save_books_to_json(books, "books.json")
    save_books_to_csv(books, "books.csv")
    logger.info("Saved books to books.json and books.csv")
    show_books(books)

    print(f"{GREEN}Web Tool test completed successfully.{RESET}")
    logger.info("Web Tool test completed successfully")


if __name__ == "__main__":
    main()
