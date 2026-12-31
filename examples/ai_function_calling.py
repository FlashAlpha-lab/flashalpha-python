from flashalpha.ai import FlashAlphaToolRunner, get_tool_schemas

# The six Free-plan tools as OpenAI Chat Completions tool definitions (no API key inside).
tools = get_tool_schemas("openai")
print([t["function"]["name"] for t in tools])

# Run a tool call the way a model sends it: a name and a JSON arguments string.
runner = FlashAlphaToolRunner()  # reads FLASHALPHA_API_KEY
print(runner.run("flashalpha_key_levels", '{"symbol": "AAPL"}'))
