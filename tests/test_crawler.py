from unittest.mock import patch, MagicMock

import pytest

from agent_researcher.crawler import fetch_webpage
from agent_researcher.exceptions import FetchError


@patch("agent_researcher.crawler.requests.get")
def test_fetch_webpage_success(mock_get):
    # Arrange: 构造一个"假的 response"
    fake_response = MagicMock()
    fake_response.url = "https://example.com/page"
    fake_response.status_code = 200
    fake_response.headers = {"Content-type": "text/html; charset=UTF-8"}
    fake_response.text = "<html><body>hello</body></html>"
    mock_get.return_value = fake_response

    # Act
    result = fetch_webpage("https://example.com/page")

    # Assert
    assert result["success"] is True
    assert result["text"] == "<html><body>hello</body></html>"
    assert result["status_code"] == 200
    assert result["error"] is None
    mock_get.assert_called_once()


@patch("agent_researcher.crawler.requests.get")
def test_fetch_webpage_network_error(mock_get):
    # Arrange: 让 requests.get 抛出网络异常
    import requests
    mock_get.side_effect = requests.RequestException("boom")
    # Act + Assert: 应转换为 FetchError 抛出
    with pytest.raises(FetchError):
        fetch_webpage("https://example.com/page")


@patch("agent_researcher.crawler.requests.get")
def test_fetch_webpage_rejects_non_html(mock_get):
    # Arrange: 返回 JSON 而不是 HTML
    fake_response = MagicMock()
    fake_response.url = "https://example.com/api"
    fake_response.status_code = 200
    fake_response.headers = {"Content-type": "application/json"}
    fake_response.text = '{"key": "value"}'
    mock_get.return_value = fake_response
    # Act + Assert: Content-Type 不是 text/html，应抛 FetchError
    with pytest.raises(FetchError):
        fetch_webpage("https://example.com/api")