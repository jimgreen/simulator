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
    host: Optional[str] = None,
    port: Optional[int] = None,
    primary_path: Optional[str] = None,
    alias_path: str = "/api/mcp",
    stateless_http: bool = False,
    json_response: bool = False,
) -> Any:
    """构建同时兼容 `/mcp` 与 `/api/mcp` 及 `GET /health` 的 Streamable HTTP ASGI 应用。"""
    resolved_host = str(host).strip() if (host is not None and str(host).strip()) else _app_config.get_host()
    resolved_port = int(port) if port is not None else _app_config.get_port("mcp")
    resolved_primary = (
        str(primary_path).strip()
        if (primary_path is not None and str(primary_path).strip())
        else str(_app_config.SERVICES.get("mcp", {}).get("path") or "/mcp")
    )
    backend = client or PolarBackendClient()
    create_mcp_server = _load_create_mcp_server()
    from mcp.server.transport_security import TransportSecuritySettings

    norm_primary = "/" + resolved_primary.strip("/")
    norm_alias = "/" + alias_path.strip("/") if alias_path else ""

    mcp = create_mcp_server(backend)
    inner_app = mcp.streamable_http_app(
        streamable_http_path=norm_primary,
        json_response=json_response,
        stateless_http=stateless_http,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host=resolved_host,
    )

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


def _maybe_daemonize(
    service_name: str,
    *,
    script: Path,
    argv: list[str],
    cwd: Path,
    log_dir: Path,
    url_hint: str = "",
) -> tuple[bool, list[str]]:
    """优先调用上级公共 web_daemon.py，缺失时平滑回退到前台运行。"""
    import importlib.util

    for candidate in (REPO_ROOT.parent / "web_daemon.py", REPO_ROOT / "web_daemon.py"):
        if candidate.is_file():
            mod_key = "_codex_web_daemon"
            mod = sys.modules.get(mod_key)
            cached = getattr(mod, "__file__", None) if mod is not None else None
            if mod is None or not cached or Path(cached).resolve() != candidate.resolve():
                spec = importlib.util.spec_from_file_location(mod_key, candidate)
                if spec is not None and spec.loader is not None:
                    loaded = importlib.util.module_from_spec(spec)
                    sys.modules[mod_key] = loaded
                    spec.loader.exec_module(loaded)
                    mod = loaded
            fn = getattr(mod, "maybe_daemonize", None)
            if callable(fn):
                return fn(
                    service_name,
                    script=script,
                    argv=argv,
                    cwd=cwd,
                    log_dir=log_dir,
                    url_hint=url_hint,
                )
    cleaned = [tok for tok in argv if tok not in {"--daemon", "--background", "--foreground"}]
    return False, cleaned


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    mcp_defaults = _app_config.SERVICES.get("mcp", {})
    default_host = _app_config.get_host()
    default_port = _app_config.get_port("mcp")
    default_path = str(mcp_defaults.get("path") or "/mcp")
    default_sim_url = _app_config.get_service_url("simulator")
    default_trainee_url = _app_config.get_service_url("trainee")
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
        default=None,
        help=f"HTTP 监听主机（未指定时依次回退 POLAR_MCP_HOST / config.HOST，当前默认 {default_host}）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"HTTP 监听端口（未指定时依次回退 POLAR_MCP_PORT / config.PORTS['mcp']，当前默认 {default_port}）",
    )
    parser.add_argument(
        "--path",
        default=None,
        help=f"Streamable HTTP 主端点路径（默认 {default_path}，同时自动兼容 /api/mcp）",
    )
    parser.add_argument(
        "--simulator-url",
        default=None,
        help=f"教员端控制面地址（未指定时回退 POLAR_SIMULATOR_URL / config.py，当前默认 {default_sim_url}）",
    )
    parser.add_argument(
        "--trainee-url",
        default=None,
        help=f"学员端调控台地址（未指定时回退 POLAR_TRAINEE_URL / config.py，当前默认 {default_trainee_url}）",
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
    parser.add_argument(
        "--daemon",
        "--background",
        dest="daemon",
        action="store_true",
        help="仅 HTTP/SSE 网络传输模式有效：强制转入后台脱离终端运行",
    )
    parser.add_argument(
        "--foreground",
        dest="foreground",
        action="store_true",
        help="强制留在前台运行（便于控制台调试）",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 or newer is required.")
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(raw_argv)
    eff = _app_config.apply_workspace_scene_args(args)
    host = (
        str(args.host).strip()
        if (args.host is not None and str(args.host).strip())
        else (str(os.environ.get("POLAR_MCP_HOST", "") or "").strip() or _app_config.get_host())
    )
    raw_env_port = str(os.environ.get("POLAR_MCP_PORT", "") or "").strip()
    if args.port is not None:
        port = int(args.port)
    elif raw_env_port:
        port = int(raw_env_port)
    else:
        port = _app_config.get_port("mcp")
    path = (
        str(args.path).strip()
        if (args.path is not None and str(args.path).strip())
        else (
            str(os.environ.get("POLAR_MCP_PATH", "") or "").strip()
            or str(_app_config.SERVICES.get("mcp", {}).get("path") or "/mcp")
        )
    )
    # 仅 HTTP/SSE 网络传输模式允许转后台，stdio 模式严禁脱离控制台
    if args.transport != "stdio":
        primary = "/" + str(path or "/mcp").strip("/")
        url_hint = f"http://{host}:{port}{primary}" if port else f"http://{host}{primary}"
        daemonized, _ = _maybe_daemonize(
            "simulator_mcp",
            script=Path(__file__).resolve(),
            argv=raw_argv,
            cwd=REPO_ROOT,
            log_dir=REPO_ROOT / "log",
            url_hint=url_hint,
        )
        if daemonized:
            return
    simulator_url = (
        str(args.simulator_url).strip()
        if (args.simulator_url is not None and str(args.simulator_url).strip())
        else (
            str(os.environ.get("POLAR_SIMULATOR_URL", "") or "").strip()
            or _app_config.get_service_url("simulator")
        )
    )
    trainee_url = (
        str(args.trainee_url).strip()
        if (args.trainee_url is not None and str(args.trainee_url).strip())
        else (
            str(os.environ.get("POLAR_TRAINEE_URL", "") or "").strip()
            or _app_config.get_service_url("trainee")
        )
    )
    client = PolarBackendClient(
        simulator_url=simulator_url,
        trainee_url=trainee_url,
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

        primary = "/" + str(path or "/mcp").strip("/")
        app = build_streamable_http_app(
            client,
            host=host,
            port=port,
            primary_path=primary,
            alias_path="/api/mcp",
            stateless_http=bool(args.stateless),
            json_response=bool(args.json_response),
        )
        print(
            f"polar-microgrid MCP (Streamable HTTP): http://{host}:{port}{primary}"
            f"  (alias: http://{host}:{port}/api/mcp, health: http://{host}:{port}/health)",
            flush=True,
        )
        print(
            f"backends -> simulator: {client.simulator_url} | trainee: {client.trainee_url} "
            f"| workspace: {eff['workspace']} | scene: {eff['scene']}",
            flush=True,
        )
        uvicorn.run(app, host=host, port=port, log_level="info")
        return

    create_mcp_server = _load_create_mcp_server()
    mcp = create_mcp_server(client)
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        from mcp.server.transport_security import TransportSecuritySettings

        mcp.run(
            transport=args.transport,
            host=host,
            port=port,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )


if __name__ == "__main__":
    main()
