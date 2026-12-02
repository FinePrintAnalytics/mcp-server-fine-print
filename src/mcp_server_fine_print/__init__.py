import asyncio

from .server import serve


def main() -> None:
    """Entry point for the mcp-server-fine-print command."""
    asyncio.run(serve())


if __name__ == "__main__":
    main()
