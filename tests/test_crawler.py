from unittest.mock import patch, MagicMock
import socket

import pytest

import agent_researcher.crawler as crawler
from agent_researcher.crawler import fetch_webpage
from agent_researcher.exceptions import FetchError


def allow_public_dns(monkeypatch, address="8.8.8.8"):
    monkeypatch.setattr(
        crawler.socket,
        "getaddrinfo",
        lambda hostname, port, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))
        ],
    )


@patch("agent_researcher.crawler.requests.get")
def test_fetch_webpage_success(mock_get, monkeypatch):
    allow_public_dns(monkeypatch)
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
def test_fetch_webpage_network_error(mock_get, monkeypatch):
    allow_public_dns(monkeypatch)
    # Arrange: 让 requests.get 抛出网络异常
    import requests
    mock_get.side_effect = requests.RequestException("boom")
    # Act + Assert: 应转换为 FetchError 抛出
    with pytest.raises(FetchError):
        fetch_webpage("https://example.com/page")


@patch("agent_researcher.crawler.requests.get")
def test_fetch_webpage_rejects_non_html(mock_get, monkeypatch):
    allow_public_dns(monkeypatch)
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


def test_fetch_webpage_rejects_private_resolved_host(monkeypatch):
    allow_public_dns(monkeypatch, "10.0.0.8")
    with patch("agent_researcher.crawler.requests.get") as mock_get:
        with pytest.raises(FetchError, match="Private and non-public"):
            fetch_webpage("https://internal.example/page")
    mock_get.assert_not_called()


def test_fetch_webpage_revalidates_redirect_targets(monkeypatch):
    allow_public_dns(monkeypatch)
    redirect = MagicMock()
    redirect.status_code = 302
    redirect.headers = {"Location": "http://127.0.0.1/admin"}
    with patch("agent_researcher.crawler.requests.get", return_value=redirect) as mock_get:
        with pytest.raises(FetchError, match="Private and non-public"):
            fetch_webpage("https://example.com/redirect")
    mock_get.assert_called_once()


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "http://user:pass@example.com/", "https://example.com:8443/"],
)
def test_fetch_webpage_rejects_unsafe_url_shapes(url):
    with patch("agent_researcher.crawler.requests.get") as mock_get:
        with pytest.raises(FetchError):
            fetch_webpage(url)
    mock_get.assert_not_called()
