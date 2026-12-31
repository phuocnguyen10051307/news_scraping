"""CLI presentation only; application services return data instead of printing."""

from typing import Any


def print_answer(result: dict[str, Any]) -> bool:
    if result["answer"]:
        print(result["answer"])
    for url in result["source_urls"]:
        print(f"Article URL: {url}")
    return result["grounding_verified"]
