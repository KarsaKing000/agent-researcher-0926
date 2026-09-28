from abc import ABC, abstractmethod
from agent_researcher.crawler import fetch_webpage
from agent_researcher.exceptions import FetchError


class Tool(ABC):
    """所有 Agent Tool 的抽象基类。"""

    name: str
    description: str
    input_schema: dict

    @abstractmethod
    def run(self, **kwargs) -> dict:
        """执行 Tool，返回结构化 dict。子类必须实现。"""
        raise NotImplementedError


class FetchWebpageTool(Tool):
    name = "fetch_webpage"
    description = (
        "Fetch a webpage by URL and return its HTML content. "
        "Returns a dict with keys: success, url, status_code, "
        "content_type, text, error."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The absolute URL of the page to fetch.",
            }
        },
        "required": ["url"],
    }

    def run(self, url: str) -> dict:
        try:
            return fetch_webpage(url)
        except FetchError as error:
            return {
                "success": False,
                "url": url,
                "status_code": None,
                "content_type": None,
                "text": None,
                "error": str(error),
            }