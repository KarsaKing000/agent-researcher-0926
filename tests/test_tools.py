import pytest

from agent_researcher.tools import Tool, FetchWebpageTool


def test_tool_is_abstract():
    # Tool 是抽象类，不能直接实例化
    with pytest.raises(TypeError):
        Tool()


def test_fetch_tool_has_required_metadata():
    tool = FetchWebpageTool()
    assert tool.name == "fetch_webpage"
    assert isinstance(tool.description, str)
    assert tool.description  # 非空
    assert tool.input_schema["type"] == "object"
    assert "url" in tool.input_schema["properties"]
    assert "url" in tool.input_schema["required"]


def test_fetch_tool_run_returns_dict_on_success(mocker=None):
    # 用 mock 让底层 fetch_webpage 返回成功结构
    from unittest.mock import patch

    fake_result = {
        "success": True,
        "url": "https://example.com",
        "status_code": 200,
        "content_type": "text/html",
        "text": "<html></html>",
        "error": None,
    }

    with patch("agent_researcher.tools.fetch_webpage", return_value=fake_result):
        tool = FetchWebpageTool()
        result = tool.run(url="https://example.com")

    assert result == fake_result


def test_fetch_tool_run_swallows_fetch_error():
    from unittest.mock import patch
    from agent_researcher.exceptions import FetchError

    with patch(
        "agent_researcher.tools.fetch_webpage",
        side_effect=FetchError("network down"),
    ):
        tool = FetchWebpageTool()
        result = tool.run(url="https://example.com")

    assert result["success"] is False
    assert result["error"] == "network down"
    assert result["url"] == "https://example.com"
