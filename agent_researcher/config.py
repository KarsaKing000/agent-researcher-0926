import os
from dotenv import load_dotenv

load_dotenv()

TEST_URL = os.getenv(
    "TEST_URL",
    "https://books.toscrape.com/",
)
REQUEST_TIMEOUT = int(
    os.getenv("REQUEST_TIMEOUT", "10")
)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()