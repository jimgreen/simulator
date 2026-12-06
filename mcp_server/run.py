"""极地微电网 MCP 服务统一启动入口。

默认采用标准 MCP Streamable HTTP 传输协议（`POST /mcp`，并兼容 `/api/mcp` 别名路由），
同时支持 `stdio` 与 `sse` 传输协议。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import config as _app_config
from mcp_server.client import DEFAULT_SIMULATOR_URL, DEFAULT_TRAINEE_URL, PolarBackendClient


def _load_create_mcp_server():
    """按需导入 MCP 服务工厂，确保 --help 与参数解析不强依赖可选第三方 mcp 包。"""
    try:
        from mcp_server.server import create_mcp_server
    except ImportError as exc:
        req_file = Path(__file__).resolve().parent / "requirements.txt"
        raise SystemExit(
            f"缺少 MCP 依赖：{exc}。请先执行："
            f'"{sys.executable}" -m pip install -r "{req_file}"'
        ) from exc
    return create_mcp_server


def build_streamable_http_app(
    client: Optional[PolarBackendClient] = None,
    *,
    host: str = "127.0.0.1",
    port: int = 18730,
    primary_path: str = "/mcp",
    alias_path: str = "/api/mcp",
    stateless_http: bool = False,
    json_response: bool = False,
) -> Any:
    """构建同时兼容 `/mcp` 与 `/api/mcp` 及 `GET /health` 的 Streamable HTTP ASGI 应用。"""
    backend = client or PolarBackendClient()
    create_mcp_server = _load_create_mcp_server()
    mcp = create_mcp_server(
        backend,
        host=host,
        port=port,
        streamable_http_path=primary_path,
        stateless_http=stateless_http,
        json_response=json_response,
    )
    inner_app = mcp.streamable_http_app()

    norm_primary = "/" + primary_path.strip("/")
    norm_alias = "/" + alias_path.strip("/") if alias_path else ""

    async def asgi_wrapper(scope: dict[str, Any], receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        if scope.get("type") == "http":
            req_path = str(scope.get("path") or "")
            # 提供轻量健康检查端点供运维与网关探活
            if req_path in {"/health", "/api/health"} and str(scope.get("method") or "GET").upper() == "GET":
                body = json.dumps(
                    {
                        "ok": True,
                        "service": "polar-microgrid-mcp",
                        "transport": "streamable-http",
                        "endpoints": [norm_primary] + ([norm_alias] if norm_alias and norm_alias != norm_primary else []),
                        "workspace": str(_app_config.get_workspace_dir()),
                        "scene": _app_config.get_scene(),
                        "scene_dir": str(_app_config.get_scene_dir()),
                        "simulator_url": backend.simulator_url,
                        "trainee_url": backend.trainee_url,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

            # 将 /api/mcp 别名路径无缝重写至标准 Streamable HTTP 路径 /mcp
            if norm_alias and norm_alias != norm_primary and (
                req_path == norm_alias or req_path == f"{norm_alias}/"
            ):
                rewritten = dict(scope)
                rewritten["path"] = norm_primary
                if "raw_path" in rewritten:
                    rewritten["raw_path"] = norm_primary.encode("ascii")
                await inner_app(rewritten, receive, send)
                return

        await inner_app(scope, receive, send)

    return asgi_wrapper


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    mcp_defaults = _app_config.SERVICES.get("mcp", {})
    default_host = str(mcp_defaults.get("host") or "127.0.0.1")
    default_port = int(mcp_defaults.get("port") or 18730)
    default_path = str(mcp_defaults.get("path") or "/mcp")
    parser = argparse.ArgumentParser(
        description="极地微电网仿真与智能调控系统 MCP 服务端（默认 Streamable HTTP: /mcp 与 /api/mcp）"
    )
    _app_config.add_workspace_scene_args(parser)
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "stdio", "sse"),
        default=os.environ.get("POLAR_MCP_TRANSPORT", "streamable-http"),
        help="传输协议，默认 streamable-http（可选 stdio / sse）",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("POLAR_MCP_HOST", default_host),
        help=f"HTTP 监听主机，默认 {default_host}",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("POLAR_MCP_PORT", str(default_port))),
        help=f"HTTP 监听端口，默认 {default_port}",
    )
    parser.add_argument(
        "--path",
        default=os.environ.get("POLAR_MCP_PATH", default_path),
        help=f"Streamable HTTP 主端点路径，默认 {default_path}（同时自动兼容 /api/mcp）",
    )
    parser.add_argument(
        "--simulator-url",
        default=os.environ.get("POLAR_SIMULATOR_URL", DEFAULT_SIMULATOR_URL),
        help=f"教员端控制面地址，默认 {DEFAULT_SIMULATOR_URL}",
    )
    parser.add_argument(
        "--trainee-url",
        default=os.environ.get("POLAR_TRAINEE_URL", DEFAULT_TRAINEE_URL),
        help=f"学员端调控台地址，默认 {DEFAULT_TRAINEE_URL}",
    )
    parser.add_argument(
        "--stateless",
        action="store_true",
        help="启用 Streamable HTTP 无状态模式（免 Mcp-Session-Id，适合网关无状态负载均衡）",
    )
    parser.add_argument(
        "--json-response",
        action="store_true",
        help="Streamable HTTP 返回纯 application/json 响应而非 SSE 事件流",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 or newer is required.")
    args = parse_args(argv)
    eff = _app_config.apply_workspace_scene_args(args)
    client = PolarBackendClient(
        simulator_url=args.simulator_url,
        trainee_url=args.trainee_url,
    )

    if args.transport == "streamable-http":
        try:
            import uvicorn
        except ImportError as exc:
            req_file = Path(__file__).resolve().parent / "requirements.txt"
            raise SystemExit(
                f"缺少 MCP 依赖：{exc}。请先执行："
                f'"{sys.executable}" -m pip install -r "{req_file}"'
            ) from exc

        primary = "/" + str(args.path or "/mcp").strip("/")
        app = build_streamable_http_app(
            client,
            host=args.host,
            port=args.port,
            primary_path=primary,
            alias_path="/api/mcp",
            stateless_http=bool(args.stateless),
            json_response=bool(args.json_response),
        )
        print(
            f"polar-microgrid MCP (Streamable HTTP): http://{args.host}:{args.port}{primary}"
            f"  (alias: http://{args.host}:{args.port}/api/mcp, health: http://{args.host}:{args.port}/health)",
            flush=True,
        )
        print(
            f"backends -> simulator: {client.simulator_url} | trainee: {client.trainee_url} "
            f"| workspace: {eff['workspace']} | scene: {eff['scene']}",
            flush=True,
        )
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return

    create_mcp_server = _load_create_mcp_server()
    mcp = create_mcp_server(client, host=args.host, port=args.port)
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
