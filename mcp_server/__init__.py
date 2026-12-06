"""极地微电网仿真与智能调控系统 MCP 服务端包。"""

from .client import PolarBackendClient, PolarClientError

__all__ = ["PolarBackendClient", "PolarClientError", "create_mcp_server"]


def __getattr__(name: str):
    if name == "create_mcp_server":
        from .server import create_mcp_server

        return create_mcp_server
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
