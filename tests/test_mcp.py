import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from swarm import ROOT


def test_an_assistant_can_list_and_call_bear_over_the_real_protocol():
    async def talk():
        async with stdio_client(StdioServerParameters(command=sys.executable, args=["-m", "swarm", "mcp"], cwd=str(ROOT))) as (r, w), ClientSession(r, w) as c:
            await c.initialize()
            tools = {t.name for t in (await c.list_tools()).tools}
            empty = await c.call_tool("story_status", {"series": "never-made"})
            bad = await c.call_tool("story_status", {"series": "../../etc"})
            none = await c.call_tool("continue_story", {"series": "never-made"})
            return tools, empty, bad, none
    tools, empty, bad, none = asyncio.run(asyncio.wait_for(talk(), 40))
    assert tools == {"make_story", "continue_story", "story_status", "make_book"}
    assert "nothing yet" in empty.content[0].text and bad.isError and none.isError
