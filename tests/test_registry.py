from agent_researcher.registry import ToolRegistry
from agent_researcher.tools import FetchWebpageTool

def test_register_tool():
    registry = ToolRegistry()

    tool = FetchWebpageTool()

    registry.register(tool)

    assert registry.get("fetch_webpage") == tool


def test_get_unknown_tool():

    registry = ToolRegistry()

    assert registry.get("unknown") is None


def test_list_tools():

    registry = ToolRegistry()

    tool = FetchWebpageTool()

    registry.register(tool)

    tools = registry.list_tools()

    assert len(tools) == 1
    assert tools[0] == tool