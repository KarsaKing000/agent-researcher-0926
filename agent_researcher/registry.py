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
        if not getattr(tool, "name", None):
            raise ValueError("A tool must define a non-empty name")
        if not callable(getattr(tool, "run", None)):
            raise TypeError("A tool must provide a callable run() method")
        if tool.name in self.tools:
            raise ValueError(f"Tool is already registered: {tool.name}")
        self.tools[tool.name] = tool
        return tool

    def register_many(self, tools):
        """Register a group of tools and return the registered names."""
        return [self.register(tool).name for tool in tools]

    def unregister(self, name):
        """Remove a tool and return it, or return None when it is absent."""
        return self.tools.pop(name, None)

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

    def describe(self):
        """Return model- and protocol-friendly tool metadata."""
        return [
            {
                "name": tool.name,
                "description": getattr(tool, "description", ""),
                "inputSchema": getattr(tool, "input_schema", {
                    "type": "object",
                    "properties": {},
                }),
            }
            for tool in self.list_tools()
        ]

    def discover(self, query: str = "", tags=None):
        """Find tools by name/description text and optional declared tags."""
        needle = query.strip().lower()
        wanted_tags = set(tags or [])
        matches = []
        for tool in self.list_tools():
            haystack = " ".join(
                [tool.name, getattr(tool, "description", ""), *getattr(tool, "tags", [])]
            ).lower()
            tool_tags = set(getattr(tool, "tags", []))
            if (not needle or needle in haystack) and wanted_tags.issubset(tool_tags):
                matches.append(tool)
        return matches

    def call(self, name, arguments=None):
        """Validate a small JSON-Schema subset before invoking a tool."""
        tool = self.get(name)
        if tool is None:
            raise KeyError(f"Unknown tool: {name}")
        arguments = {} if arguments is None else dict(arguments)
        schema = getattr(tool, "input_schema", {}) or {}
        required = schema.get("required", [])
        missing = [key for key in required if key not in arguments]
        if missing:
            raise ValueError(f"Missing required arguments for {name}: {missing}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            unexpected = set(arguments) - set(properties)
            if unexpected:
                raise ValueError(
                    f"Unexpected arguments for {name}: {sorted(unexpected)}"
                )
        for key, value in arguments.items():
            definition = properties.get(key, {})
            expected = definition.get("type")
            if expected and not _matches_json_type(value, expected):
                raise TypeError(
                    f"Argument {key!r} for {name} must be {expected}"
                )
            if isinstance(value, str):
                if len(value) < definition.get("minLength", 0):
                    raise ValueError(f"Argument {key!r} for {name} is too short")
                if len(value) > definition.get("maxLength", float("inf")):
                    raise ValueError(f"Argument {key!r} for {name} is too long")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if value < definition.get("minimum", float("-inf")):
                    raise ValueError(f"Argument {key!r} for {name} is below minimum")
                if value > definition.get("maximum", float("inf")):
                    raise ValueError(f"Argument {key!r} for {name} exceeds maximum")
            if "enum" in definition and value not in definition["enum"]:
                raise ValueError(f"Argument {key!r} for {name} is not an allowed value")
        return tool.run(**arguments)


def _matches_json_type(value, expected):
    checks = {
        "string": lambda item: isinstance(item, str),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "null": lambda item: item is None,
    }
    checker = checks.get(expected)
    return checker(value) if checker else True
