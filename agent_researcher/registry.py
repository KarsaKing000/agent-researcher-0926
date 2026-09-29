class ToolRegistry:
    """
    Manage all available tools.
    """

    def __init__(self):
        self.tools = {}

    def register(self, tool):
        """
        Add a tool into registry.
        """
        self.tools[tool.name] = tool

    def get(self, name):
        """
        Get tool by name.
        """
        return self.tools.get(name)

    def list_tools(self):
        """
        Return all registered tools.
        """
        return list(self.tools.values())