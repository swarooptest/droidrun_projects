#!/usr/bin/env python3
import asyncio
from droidrun import AdbTools, DroidAgent
from llama_index.llms.groq import Groq


async def main():
    # Load tools
    tools = AdbTools()

    # Set up Groq LLM (disable tool calls)
    llm = Groq(
        api_key="-------",  # Replace with your Groq API key
        model="openai/gpt-oss-20b",
        additional_kwargs={"tool_choice": "none"}  # 👈 disables tool use
    )

    # Create agent
    agent = DroidAgent(
        goal="If Blinkit is not open, open it, then navigate to categories in the bottom navigation bar.",
        llm=llm,
        tools=tools
    )

    # Run agent
    result = await agent.run()
    print(f"Success: {result['success']}")
    if result.get('output'):
        print(f"Output: {result['output']}")


if __name__ == "__main__":
    asyncio.run(main())
