"""FastMCP comparator for disposable Codex tests only. No network beyond loopback."""

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from fastmcp.client.transports.http import StreamableHttpTransport
from fastmcp.server import create_proxy
from fastmcp.server.transforms.search import BM25SearchTransform


def main(profile):
    endpoint = (profile / "endpoint").read_text().strip()
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or url.username:
        raise ValueError("expected disposable demo gateway")
    for name in list(os.environ):
        if name.lower() in ("http_proxy", "https_proxy", "all_proxy"):
            del os.environ[name]
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    transport = StreamableHttpTransport(
        endpoint, auth=(profile / "developer.token").read_text().strip()
    )
    proxy = create_proxy(transport, name="bench")
    if "--inventory" in sys.argv:
        print("\n".join(sorted(t.name for t in asyncio.run(proxy.list_tools()))))
        return
    proxy.add_transform(BM25SearchTransform(max_results=5))
    proxy.run(transport="stdio", show_banner=False, log_level="ERROR")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
