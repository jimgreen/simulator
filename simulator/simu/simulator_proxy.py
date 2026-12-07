"""Control-plane HTTP service for discovering and managing simulator services."""

from __future__ import annotations

import base64
import json
import logging
import shutil
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request

try:
    from .http_common import (
        CLIENT_DISCONNECT_ERRORS,
        DEFAULT_MAX_JSON_BYTES,
        UPLOAD_MAX_JSON_BYTES,
        PayloadTooLargeError,
        StaticAssetCache,
        apply_cors_headers,
        local_urlopen,
        read_json_body,
        safe_write_bytes,
        send_json_response,
        should_demote_access_log,
    )
    from .ai_harness import PolarAiHarness
    from .drill_manager import DrillAssessmentManager
    from . import runtime_config as _runtime_config
    from .simulator_cluster import SimulatorClusterManager
except ImportError:  # pragma: no cover - legacy direct-module compatibility.
    from ai_harness import PolarAiHarness
    from drill_manager import DrillAssessmentManager
    from http_common import (
        CLIENT_DISCONNECT_ERRORS,
        DEFAULT_MAX_JSON_BYTES,
        UPLOAD_MAX_JSON_BYTES,
        PayloadTooLargeError,
        StaticAssetCache,
        apply_cors_headers,
        local_urlopen,
        read_json_body,
        safe_write_bytes,
        send_json_response,
        should_demote_access_log,
    )
    from simu import runtime_config as _runtime_config
    from simulator_cluster import SimulatorClusterManager


_UPLOAD_ROUTES = frozenset(
    {
        "/api/models/create",
        "/api/models/update-definitions",
        "/api/models/import-definitions",
    }
)


def parse_bool_flag(value: Any, default: bool = False) -> bool:
    """安全解析 JSON/表单布尔参数，防止字符串 'false'/'0' 被 Python bool() 误判为 True。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().casefold()
    if text in {"", "0", "false", "no", "off", "null", "none"}:
        return False
    if text in {"1", "true", "yes", "on"}:
        return True
    return bool(value)


def make_simulator_proxy_server(
    server_address: tuple[str | None, int | None] | None,
    manager: SimulatorClusterManager,
    *,
    static_root: str | Path,
    iec104_host: Any = None,
    drill_manager: Any = None,
) -> ThreadingHTTPServer:
    root = Path(static_root).resolve()
    static_cache = StaticAssetCache()
    default_port = _runtime_config.get_port("simulator")
    raw_host = server_address[0] if server_address else None
    raw_port = server_address[1] if server_address else None
    bound_host = str(raw_host).strip() if (raw_host is not None and str(raw_host).strip()) else _runtime_config.get_host()
    bound_port = int(raw_port) if raw_port is not None else default_port
    resolved_address = (bound_host, bound_port)
    loopback_host = "127.0.0.1" if bound_host in {"0.0.0.0", "::", ""} else bound_host
    drills = (
        drill_manager
        if drill_manager is not None
        else DrillAssessmentManager(
            cluster_manager=manager,
            runtime_root=manager.runtime_root,
        )
    )
    ai_harness = PolarAiHarness(
        role="simulator",
        self_base_url=f"http://{loopback_host}:{bound_port or default_port}",
        runtime_root=manager.runtime_root,
    )

    def _require_iec104_host() -> Any:
        if iec104_host is None or not getattr(iec104_host, "available", False):
            reason = getattr(iec104_host, "reason", "") or "IEC104 联动后台服务未启用"
            raise RuntimeError(reason)
        return iec104_host

    class SimulatorProxyHandler(BaseHTTPRequestHandler):
        server_version = "PolarMicrogridProxy/0.2"
        protocol_version = "HTTP/1.1"
        control_plane_post_routes = {
            "/api/simulator-services/start",
            "/api/simulator-services/stop",
            "/api/models/create",
            "/api/models/update-definitions",
            "/api/models/clone",
            "/api/models/delete",
            "/api/models/import-definitions",
            "/api/simulator104/commands",
            "/api/simulator104/channel",
            "/api/simulator104/points/disable",
            "/api/simulator104/service/config",
            "/api/simulator104/service/process",
            "/api/simulator104/rtu/update",
            "/api/simulator104/channel-define/update",
            "/api/simulator104/reinit-db",
            "/api/drills/scenarios/save",
            "/api/drills/scenarios/delete",
            "/api/drills/groups/save",
            "/api/drills/groups/delete",
            "/api/drills/sessions/start",
            "/api/drills/sessions/finish",
            "/api/drills/sessions/sample",
            "/api/drills/sessions/delete",
            "/api/drills/trainee/checkin",
            "/api/ai/config",
            "/api/ai/chat",
            "/api/ai/approve",
            "/api/ai/steer",
            "/api/ai/cancel",
            "/api/ai/sessions/reset",
        }

        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            logger = logging.getLogger("simu.web")
            method = getattr(self, "command", "")
            request_path = getattr(self, "path", "")
            if should_demote_access_log(method, request_path, code):
                if logger.isEnabledFor(logging.DEBUG):
                    logger.debug('%s "%s" %s %s', self.client_address[0], self.requestline, code, size)
                return
            logger.info('%s "%s" %s %s', self.client_address[0], self.requestline, code, size)

        def log_message(self, fmt: str, *args: Any) -> None:
            logging.getLogger("simu.web").info("%s %s", self.client_address[0], fmt % args)

        def do_OPTIONS(self) -> None:
            try:
                self.send_response(204)
                self._cors()
                self.send_header("Content-Length", "0")
                safe_write_bytes(self, b"")
            except CLIENT_DISCONNECT_ERRORS:
                return

        def do_GET(self) -> None:
            try:
                path = urlparse(self.path).path
                if path == "/api/health":
                    self._send_json({"ok": True, "role": "simulator-proxy", **manager.catalog()})
                elif path in {"/api/models", "/api/simulator-services"}:
                    self._send_json(manager.catalog())
                elif path == "/api/simulator-services/suggestion":
                    self._send_json({"service_suggestion": manager.suggest_service_address()})
                elif path == "/api/trainee-link":
                    self._send_trainee_link()
                elif path == "/api/drills/overview":
                    query = parse_qs(urlparse(self.path).query)
                    raw_limit = str((query.get("session_limit") or [""])[0]).strip()
                    session_limit = int(raw_limit) if raw_limit.isdigit() else None
                    self._send_json(drills.overview(session_limit=session_limit))
                elif path.startswith("/api/drills/sessions/") and path.endswith("/report"):
                    parts = [seg for seg in path.split("/") if seg]
                    if len(parts) != 5:
                        raise ValueError("无效的成绩单导出路径")
                    from urllib.parse import unquote
                    import re as _re
                    session_id = unquote(parts[3]).strip()
                    if not session_id or not _re.fullmatch(r"[A-Za-z0-9._-]+", session_id):
                        raise ValueError("无效的演练场次标识")
                    query = parse_qs(urlparse(self.path).query)
                    fmt = str((query.get("format") or ["html"])[0]).strip().lower()
                    if fmt not in {"html", "csv"}:
                        raise ValueError("不支持的成绩单格式，仅支持 html 或 csv")
                    is_csv = fmt == "csv"
                    data = drills.export_session_csv(session_id) if is_csv else drills.export_session_html(session_id)
                    ext = "csv" if is_csv else "html"
                    ctype = "text/csv; charset=utf-8" if is_csv else "text/html; charset=utf-8"
                    dl_flag = str((query.get("download") or ["1" if is_csv else "0"])[0]).strip().lower() in {"1", "true", "yes"}
                    self.send_response(200)
                    self._cors(cache_control="no-store")
                    self.send_header("Content-Type", ctype)
                    if dl_flag:
                        safe_ascii = _re.sub(r"[^A-Za-z0-9._-]+", "_", session_id)
                        raw_name = f"极地微电网演练成绩单-{safe_ascii}.{ext}"
                        self.send_header(
                            "Content-Disposition",
                            f'attachment; filename="drill-report-{safe_ascii}.{ext}"; filename*=UTF-8\'\'{quote(raw_name)}',
                        )
                    self.send_header("Content-Length", str(len(data)))
                    safe_write_bytes(self, data)
                elif path == "/api/simulator104/status":
                    query = parse_qs(urlparse(self.path).query)
                    model_filter = str((query.get("model") or query.get("model_id") or [""])[0]).strip() or None
                    if iec104_host is None:
                        self._send_json(
                            {
                                "available": False,
                                "hosted_by": "simulator",
                                "database": "",
                                "scada_web_url": "",
                                "models": [],
                                "errors": {"iec104": "IEC104 联动后台服务未启用"},
                                **({"active_model": model_filter, "bound_rtu_id": None} if model_filter else {}),
                            }
                        )
                    else:
                        payload = (
                            iec104_host.status(model=model_filter)
                            if model_filter
                            else iec104_host.status()
                        )
                        self._send_json(payload)
                elif path == "/api/simulator104/points":
                    host = _require_iec104_host()
                    query = parse_qs(urlparse(self.path).query)
                    raw_rtu = str((query.get("rtu_id") or [""])[0]).strip()
                    raw_kind = str((query.get("kind") or ["yk"])[0]).strip().lower()
                    if not raw_rtu.isdigit():
                        raise ValueError("请指定有效的 rtu_id")
                    items = host.list_points(int(raw_rtu), raw_kind)
                    self._send_json({"rtu_id": int(raw_rtu), "kind": raw_kind, "items": items})
                elif path in {"/runtime-logs", "/runtime-logs.html"}:
                    from shared.simu.runtime_log import render_runtime_log_viewer_html
                    html_bytes = render_runtime_log_viewer_html(
                        module_title="Simulator 运行日志文件 (.log)",
                        api_prefix="/api/system-logs",
                        back_url="/",
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(html_bytes)))
                    self.end_headers()
                    self.wfile.write(html_bytes)
                elif path == "/api/system-logs/files":
                    from shared.simu.runtime_log import get_runtime_logger
                    query = parse_qs(urlparse(self.path).query)
                    self._send_json(get_runtime_logger().list_files(
                        date_str=(query.get("date") or [""])[0],
                        name_filter=(query.get("name") or [""])[0],
                    ))
                elif path == "/api/system-logs/read":
                    from shared.simu.runtime_log import get_runtime_logger
                    query = parse_qs(urlparse(self.path).query)
                    raw_lim = (query.get("limit") or ["500"])[0]
                    lim = int(raw_lim) if str(raw_lim).isdigit() else 500
                    try:
                        self._send_json(get_runtime_logger().read_logs(
                            file_name=(query.get("file") or [""])[0],
                            date_str=(query.get("date") or [""])[0],
                            name_filter=(query.get("name") or [""])[0],
                            level=(query.get("level") or [""])[0],
                            log_type=(query.get("type") or [""])[0],
                            keyword=(query.get("keyword") or [""])[0],
                            limit=lim,
                            order=(query.get("order") or ["desc"])[0],
                        ))
                    except FileNotFoundError as exc:
                        self._send_json({"error": str(exc)}, status=404)
                elif path == "/api/system-logs/download":
                    from shared.simu.runtime_log import get_runtime_logger
                    query = parse_qs(urlparse(self.path).query)
                    try:
                        fpath = get_runtime_logger().resolve_file_path((query.get("file") or [""])[0])
                        data = fpath.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.send_header("Content-Disposition", f'attachment; filename="{fpath.name}"')
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    except FileNotFoundError as exc:
                        self._send_json({"error": str(exc)}, status=404)
                elif path == "/api/system-logs/config":
                    from shared.simu.runtime_log import get_runtime_logger
                    self._send_json(get_runtime_logger().get_config())
                elif path == "/api/simulator104/logs":
                    host = _require_iec104_host()
                    query = parse_qs(urlparse(self.path).query)
                    raw_rtu = str((query.get("rtu_id") or [""])[0]).strip()
                    raw_limit = str((query.get("limit") or ["120"])[0]).strip()
                    if not raw_rtu.isdigit():
                        raise ValueError("请指定有效的 rtu_id")
                    limit = int(raw_limit) if raw_limit.isdigit() else 120
                    items = host.channel_logs(int(raw_rtu), limit=limit)
                    self._send_json({"rtu_id": int(raw_rtu), "items": items})
                elif path == "/api/simulator104/service":
                    query = parse_qs(urlparse(self.path).query)
                    model_filter = str((query.get("model") or query.get("model_id") or [""])[0]).strip() or None
                    if iec104_host is None or not callable(getattr(iec104_host, "service_overview", None)):
                        self._send_json(
                            {
                                "available": False,
                                "hosted_by": "simulator",
                                "reason": "IEC104 联动后台服务未启用",
                                "active_model": model_filter or "",
                                "rtu_id": None,
                                "channel_id": None,
                                "host": {"pid": 0, "running": False, "running_channels": 0, "total_channels": 0},
                                "services": [],
                                "rtus": [],
                                "channels": [],
                            }
                        )
                    else:
                        raw_rtu = str((query.get("rtu_id") or [""])[0]).strip()
                        rtu_filter = int(raw_rtu) if raw_rtu.isdigit() else None
                        overview = (
                            iec104_host.service_overview(rtu_id=rtu_filter, model=model_filter)
                            if model_filter
                            else iec104_host.service_overview(rtu_id=rtu_filter)
                        )
                        self._send_json(overview)
                elif path == "/api/simulator104/point-definitions":
                    host = _require_iec104_host()
                    query = parse_qs(urlparse(self.path).query)
                    raw_rtu = str((query.get("rtu_id") or [""])[0]).strip()
                    raw_kind = str((query.get("kind") or ["yc"])[0]).strip().lower()
                    if not raw_rtu.isdigit():
                        raise ValueError("请指定有效的 rtu_id")
                    items = host.list_point_definitions(int(raw_rtu), raw_kind)
                    self._send_json({"rtu_id": int(raw_rtu), "kind": raw_kind, "items": items})
                elif path == "/api/simulator104/export-efile":
                    host = _require_iec104_host()
                    query = parse_qs(urlparse(self.path).query)
                    raw_rtu = str((query.get("rtu_id") or [""])[0]).strip()
                    if not raw_rtu.isdigit():
                        raise ValueError("请指定有效的 rtu_id")
                    self._send_json(host.export_channel_efile(int(raw_rtu)))
                elif path == "/api/ai/config":
                    self._send_json(ai_harness.get_public_config())
                elif path in {"/manual", "/manual/", "/manual/download/html", "/manual/download/pdf"}:
                    is_pdf = path == "/manual/download/pdf"
                    is_download = path in {"/manual/download/html", "/manual/download/pdf"}
                    rel_doc = "/docs/software-manual.pdf" if is_pdf else "/docs/software-manual.html"
                    dl_name = (
                        "极地微电网仿真与智能调控系统-软件说明书.pdf"
                        if is_pdf
                        else "极地微电网仿真与智能调控系统-软件说明书.html"
                    )
                    served = static_cache.serve(
                        self,
                        root,
                        rel_doc,
                        cors_fn=lambda cc: self._cors(cache_control=cc),
                        cache_control="no-cache",
                        download=True if is_download else None,
                        download_filename=dl_name,
                    )
                    if not served:
                        self._send_json({"error": f"Manual document not found: {rel_doc}"}, status=404)
                elif path in {"/simulator104", "/simulator104/"}:
                    served = static_cache.serve(
                        self,
                        root,
                        "/scada104.html",
                        cors_fn=lambda cc: self._cors(cache_control=cc),
                        cache_control="no-cache",
                    )
                    if not served:
                        self._send_json({"error": "Static file not found: scada104.html"}, status=404)
                elif path in self.control_plane_post_routes:
                    self._send_json(
                        {"error": f"Control-plane API {path} only accepts POST requests."},
                        status=405,
                    )
                elif path.startswith("/api/"):
                    self._send_json(
                        {
                            "error": (
                                "Runtime APIs are not forwarded by the simulator proxy; "
                                "connect directly to the selected simulator service."
                            )
                        },
                        status=404,
                    )
                else:
                    self._serve_static()
            except CLIENT_DISCONNECT_ERRORS:
                return
            except KeyError as exc:
                msg = str(exc.args[0]) if exc.args else str(exc)
                self._send_json({"error": msg}, status=404)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=403)
            except PayloadTooLargeError as exc:
                self._send_json({"error": str(exc)}, status=413)
            except (OSError, RuntimeError, ValueError) as exc:
                error_payload: dict[str, Any] = {"error": str(exc)}
                validation = getattr(exc, "validation", None)
                if isinstance(validation, Mapping):
                    error_payload["validation"] = dict(validation)
                self._send_json(error_payload, status=400)
            except Exception as exc:
                logging.getLogger("simu.web").exception("Simulator proxy GET error")
                try:
                    from shared.simu.runtime_log import get_runtime_logger
                    get_runtime_logger().log_throttled(f"proxy:get:{self.path}", "ERROR", "http", "proxy_get_500", f"Simulator Proxy GET 异常 {self.path}", cooldown_sec=15.0, exc=exc)
                except Exception:
                    pass
                self._send_json({"error": f"服务器内部异常：{exc}"}, status=500)

        def do_PUT(self) -> None:
            try:
                path = urlparse(self.path).path
                if path == "/api/system-logs/config":
                    from shared.simu.runtime_log import get_runtime_logger
                    payload = self._read_json(max_bytes=65536)
                    if "retention_days" not in payload:
                        raise ValueError("缺少 retention_days 参数")
                    self._send_json(get_runtime_logger().set_retention_days(payload["retention_days"]))
                    return
                self._send_json({"error": f"Unknown proxy PUT route: {path}"}, status=404)
            except CLIENT_DISCONNECT_ERRORS:
                return
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            except Exception as exc:
                logging.getLogger("simu.web").exception("Simulator proxy PUT error")
                self._send_json({"error": f"服务器内部异常：{exc}"}, status=500)

        def _send_trainee_link(self) -> None:
            values = parse_qs(urlparse(self.path).query)
            model_id = str((values.get("model_id") or values.get("model") or [""])[0]).strip()
            if not model_id:
                raise ValueError("model_id is required")
            model = manager.model_info(model_id)
            service = model.get("service", {}) if isinstance(model, Mapping) else {}
            service_base = str(service.get("base_url") or "").rstrip("/")
            if service.get("state") != "running" or service.get("healthy") is not True or not service_base:
                raise RuntimeError(f"模型 {model_id} 的模拟服务尚未启动或健康检查未通过")
            request = Request(
                f"{service_base}/api/trainee-link",
                headers={"Accept": "application/json"},
            )
            try:
                with local_urlopen(request, timeout=10, allow_redirects=False) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
                raise RuntimeError(f"模型 {model_id} 的模拟服务交互链接读取失败：{exc}") from exc
            if not isinstance(payload, Mapping):
                raise RuntimeError(f"模型 {model_id} 的模拟服务返回了无效交互链接")
            actual_model_id = str(payload.get("model_id") or "").strip()
            if actual_model_id != model_id:
                raise RuntimeError(
                    f"模型服务标识不一致：请求 {model_id}，实际 {actual_model_id or '空'}"
                )
            result = dict(payload)
            result["link"] = service_base
            result["teacher_api_base"] = service_base
            result["discovery_via_proxy"] = True
            self._send_json(result)

        def do_POST(self) -> None:
            try:
                path = urlparse(self.path).path
                max_bytes = UPLOAD_MAX_JSON_BYTES if path in _UPLOAD_ROUTES else DEFAULT_MAX_JSON_BYTES
                payload = self._read_json(max_bytes=max_bytes)
                model_id = payload.get("model_id", payload.get("model"))
                if path == "/api/simulator-services/start":
                    service = manager.start(model_id)
                elif path == "/api/simulator-services/stop":
                    service = manager.stop(model_id)
                elif path == "/api/models/create":
                    self._create_model(payload)
                    return
                elif path == "/api/models/update-definitions":
                    self._update_model(payload)
                    return
                elif path == "/api/models/clone":
                    name = payload.get("name", payload.get("model_name", payload.get("new_model_id")))
                    model = manager.clone_model(model_id, name)
                    self._send_json({"model": model, **manager.catalog()})
                    return
                elif path == "/api/models/delete":
                    target_del = str(model_id or "").strip()
                    if target_del and callable(getattr(drills, "has_running_model", None)) and drills.has_running_model(target_del):
                        raise ValueError(f"模型 {target_del} 正在参与进行中的分组演练，请先收卷后再删除。")
                    deleted = manager.delete_model(model_id)
                    if iec104_host is not None and callable(getattr(iec104_host, "remove_model", None)):
                        deleted_id = str(deleted.get("id") or model_id or "").strip()
                        if deleted_id:
                            try:
                                iec104_host.remove_model(deleted_id)
                            except Exception:
                                pass
                    self._send_json({"deleted": deleted, **manager.catalog()})
                    return
                elif path == "/api/models/import-definitions":
                    self._import_definitions(payload)
                    return
                elif path == "/api/simulator104/commands":
                    host = _require_iec104_host()
                    rtu_raw = payload.get("rtu_id")
                    kind = str(payload.get("kind") or "").strip().lower()
                    pnt_raw = payload.get("pnt_no", payload.get("point_no"))
                    if rtu_raw is None or pnt_raw is None or "value" not in payload:
                        raise ValueError("请提供 rtu_id、kind、pnt_no 与 value")
                    result = host.execute_command(int(rtu_raw), kind, int(pnt_raw), payload["value"])
                    self._send_json({"item": result, "command_status": "applied"})
                    return
                elif path == "/api/simulator104/channel":
                    host = _require_iec104_host()
                    rtu_raw = payload.get("rtu_id")
                    action = str(payload.get("action") or "").strip().lower()
                    if rtu_raw is None or not action:
                        raise ValueError("请提供 rtu_id 与 action（start/stop/restart）")
                    result = host.control_channel(int(rtu_raw), action)
                    self._send_json({"channel": result})
                    return
                elif path == "/api/simulator104/points/disable":
                    host = _require_iec104_host()
                    rtu_raw = payload.get("rtu_id")
                    kind = str(payload.get("kind") or "").strip().lower()
                    pnt_raw = payload.get("pnt_no", payload.get("point_no"))
                    if rtu_raw is None or pnt_raw is None or "disabled" not in payload:
                        raise ValueError("请提供 rtu_id、kind、pnt_no 与 disabled")
                    result = host.set_point_disabled(
                        int(rtu_raw),
                        kind,
                        int(pnt_raw),
                        self._parse_bool_flag(payload["disabled"]),
                    )
                    self._send_json({"point": result})
                    return
                elif path == "/api/simulator104/service/process":
                    host = _require_iec104_host()
                    action = str(payload.get("action") or "").strip().lower()
                    scope = str(payload.get("scope") or "single").strip().lower()
                    rtu_raw = payload.get("rtu_id")
                    model_filter = str(payload.get("model") or payload.get("model_id") or "").strip() or None
                    if not action:
                        raise ValueError("请提供 action（start/stop/restart）")
                    rtu_val = int(rtu_raw) if rtu_raw is not None and str(rtu_raw).strip() != "" else None
                    result = (
                        host.control_service_process(action, rtu_id=rtu_val, scope=scope, model=model_filter)
                        if model_filter
                        else host.control_service_process(action, rtu_id=rtu_val, scope=scope)
                    )
                    self._send_json(result)
                    return
                elif path == "/api/simulator104/service/config":
                    host = _require_iec104_host()
                    rtu_raw = payload.get("rtu_id")
                    if rtu_raw is None or str(rtu_raw).strip() == "":
                        raise ValueError("请指定有效的 rtu_id")
                    config_patch = payload.get("config") if isinstance(payload.get("config"), dict) else payload
                    apply_restart = self._parse_bool_flag(payload.get("apply_restart", True))
                    result = host.update_service_config(int(rtu_raw), config_patch, apply_restart=apply_restart)
                    self._send_json(result)
                    return
                elif path == "/api/simulator104/rtu/update":
                    host = _require_iec104_host()
                    rtu_raw = payload.get("rtu_id")
                    if rtu_raw is None or str(rtu_raw).strip() == "":
                        raise ValueError("请指定有效的 rtu_id")
                    result = host.update_rtu_definition(int(rtu_raw), payload)
                    self._send_json({"rtu": result})
                    return
                elif path == "/api/simulator104/channel-define/update":
                    host = _require_iec104_host()
                    cid_raw = payload.get("channel_id")
                    if cid_raw is None or str(cid_raw).strip() == "":
                        raise ValueError("请指定有效的 channel_id")
                    apply_restart = self._parse_bool_flag(payload.get("apply_restart", True))
                    result = host.update_channel_definition(
                        int(cid_raw),
                        payload,
                        apply_restart=apply_restart,
                    )
                    self._send_json(result)
                    return
                elif path == "/api/simulator104/reinit-db":
                    if iec104_host is None or not callable(getattr(iec104_host, "reinit_database", None)):
                        raise RuntimeError("当前托管环境不支持在线重建 IEC104 数据库")
                    result = iec104_host.reinit_database()
                    self._send_json(result)
                    return
                elif path == "/api/drills/scenarios/save":
                    item = drills.save_scenario(payload)
                    self._send_json({"scenario": item, **drills.overview()})
                    return
                elif path == "/api/drills/scenarios/delete":
                    res = drills.delete_scenario(str(payload.get("id") or payload.get("scenario_id") or ""))
                    self._send_json({**res, **drills.overview()})
                    return
                elif path == "/api/drills/groups/save":
                    item = drills.save_group(payload)
                    self._send_json({"group": item, **drills.overview()})
                    return
                elif path == "/api/drills/groups/delete":
                    res = drills.delete_group(str(payload.get("id") or payload.get("group_id") or ""))
                    self._send_json({**res, **drills.overview()})
                    return
                elif path == "/api/drills/sessions/start":
                    session = drills.start_session(payload)
                    self._send_json({"session": session, **drills.overview()})
                    return
                elif path == "/api/drills/sessions/finish":
                    session = drills.finish_session(
                        str(payload.get("session_id") or "").strip() or None,
                        pause_clock=self._parse_bool_flag(payload.get("pause_clock", True), default=True),
                    )
                    self._send_json({"session": session, **drills.overview()})
                    return
                elif path == "/api/drills/sessions/sample":
                    session = drills.sample_active_sessions()
                    self._send_json({"session": session, **drills.overview()})
                    return
                elif path == "/api/drills/sessions/delete":
                    res = drills.delete_session(str(payload.get("session_id") or payload.get("id") or ""))
                    self._send_json({**res, **drills.overview()})
                    return
                elif path == "/api/drills/trainee/checkin":
                    res = drills.checkin_trainee(payload)
                    self._send_json(res)
                    return
                elif path == "/api/ai/config":
                    self._send_json(ai_harness.update_config(payload))
                    return
                elif path == "/api/ai/chat":
                    cid = str(payload.get("client_id") or self.headers.get("X-AI-Client-Id") or "").strip() or None
                    res = ai_harness.chat(
                        message=str(payload.get("message") or ""),
                        session_id=str(payload.get("session_id") or "") or None,
                        client_id=cid,
                        req_id=str(payload.get("req_id") or "") or None,
                        output_format=str(payload.get("output_format") or "markdown"),
                        context=payload.get("context") if isinstance(payload.get("context"), Mapping) else {},
                    )
                    self._send_json(res)
                    return
                elif path == "/api/ai/approve":
                    cid = str(payload.get("client_id") or self.headers.get("X-AI-Client-Id") or "").strip() or None
                    res = ai_harness.approve(
                        approval_id=str(payload.get("approval_id") or ""),
                        decision=str(payload.get("decision") or ""),
                        client_id=cid,
                        req_id=str(payload.get("req_id") or "") or None,
                    )
                    self._send_json(res)
                    return
                elif path == "/api/ai/steer":
                    cid = str(payload.get("client_id") or self.headers.get("X-AI-Client-Id") or "").strip() or None
                    res = ai_harness.steer(
                        text=str(payload.get("text") or ""),
                        req_id=str(payload.get("req_id") or "") or None,
                        session_id=str(payload.get("session_id") or "") or None,
                        client_id=cid,
                    )
                    self._send_json(res)
                    return
                elif path == "/api/ai/cancel":
                    cid = str(payload.get("client_id") or self.headers.get("X-AI-Client-Id") or "").strip() or None
                    res = ai_harness.cancel(
                        req_id=str(payload.get("req_id") or "") or None,
                        session_id=str(payload.get("session_id") or "") or None,
                        client_id=cid,
                    )
                    self._send_json(res)
                    return
                elif path == "/api/ai/sessions/reset":
                    cid = str(payload.get("client_id") or self.headers.get("X-AI-Client-Id") or "").strip() or None
                    res = ai_harness.reset_session(
                        session_id=str(payload.get("session_id") or "") or None,
                        client_id=cid,
                    )
                    self._send_json(res)
                    return
                elif path.startswith("/api/rtus/"):
                    parts = [seg for seg in path.split("/") if seg]
                    if (
                        len(parts) == 6
                        and parts[:2] == ["api", "rtus"]
                        and parts[3] == "commands"
                        and parts[2].isdigit()
                        and parts[5].isdigit()
                    ):
                        host = _require_iec104_host()
                        if "value" not in payload:
                            raise ValueError("请填写指令值 value")
                        result = host.execute_command(
                            int(parts[2]), str(parts[4]).lower(), int(parts[5]), payload["value"]
                        )
                        self._send_json({"item": result, "command_status": "applied"})
                        return
                    self._send_json({"error": f"Unknown proxy API route: {path}"}, status=404)
                    return
                elif path == "/api/system-logs/cleanup":
                    from shared.simu.runtime_log import get_runtime_logger
                    self._send_json(get_runtime_logger().cleanup_expired(force=True))
                    return
                else:
                    self._send_json({"error": f"Unknown proxy API route: {path}"}, status=404)
                    return
                self._send_json({"model_id": str(model_id or ""), "service": service, **manager.catalog()})
            except CLIENT_DISCONNECT_ERRORS:
                return
            except KeyError as exc:
                msg = str(exc.args[0]) if exc.args else str(exc)
                self._send_json({"error": msg}, status=404)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=403)
            except PayloadTooLargeError as exc:
                self._send_json({"error": str(exc)}, status=413)
            except (OSError, RuntimeError, ValueError) as exc:
                body: dict[str, Any] = {"error": str(exc)}
                validation = getattr(exc, "validation", None)
                if isinstance(validation, Mapping):
                    body["validation"] = dict(validation)
                self._send_json(body, status=400)
            except Exception as exc:
                logging.getLogger("simu.web").exception("Simulator proxy POST error")
                try:
                    from shared.simu.runtime_log import get_runtime_logger
                    get_runtime_logger().log_throttled(f"proxy:post:{self.path}", "ERROR", "http", "proxy_post_500", f"Simulator Proxy POST 异常 {self.path}", cooldown_sec=15.0, exc=exc)
                except Exception:
                    pass
                self._send_json({"error": f"服务器内部异常：{exc}"}, status=500)

        @staticmethod
        def _server_helpers():
            try:
                from . import server as server_module
            except ImportError:  # pragma: no cover - legacy direct-module compatibility.
                import server as server_module

            return server_module

        @staticmethod
        def _parse_bool_flag(value: Any, default: bool = False) -> bool:
            return parse_bool_flag(value, default=default)

        @staticmethod
        def _decode_base64(payload: Mapping[str, Any], field: str, description: str) -> bytes:
            raw = str(payload.get(field, ""))
            if not raw:
                raise ValueError(f"{description} is required")
            try:
                return base64.b64decode(raw, validate=True)
            except ValueError as exc:
                raise ValueError(f"Invalid {description}") from exc

        def _create_model(self, payload: Mapping[str, Any]) -> None:
            helpers = self._server_helpers()
            name = payload.get("name", payload.get("model_name"))
            model_text = helpers._decode_uploaded_definition_text(
                self._decode_base64(payload, "data_base64", "model.e data")
            )
            diagram_svg_text = helpers._decode_optional_svg_payload(payload)
            preflight = helpers._preflight_model_import(
                model_text,
                diagram_svg_text=diagram_svg_text,
                source_label=str(payload.get("filename") or "model.e"),
            )
            artifacts = preflight["artifacts"]
            with manager.model_operation_lock(name):
                address = manager.validate_service_address(
                    payload.get("service_host"),
                    payload.get("service_port"),
                )
                recovered_dir = helpers._recover_incomplete_model_directory(manager, name)
                target_id = manager.validate_new_model_name(name)
                target_dir = manager.models_root / target_id
                try:
                    written = helpers._write_generated_model_artifacts(
                        target_dir,
                        artifacts,
                        diagram_svg_text=diagram_svg_text,
                    )
                    model = manager.register_model(
                        target_id,
                        service_host=address["host"],
                        service_port=address["port"],
                    )
                except Exception:
                    if target_dir.exists():
                        shutil.rmtree(target_dir)
                    raise
            self._send_json(
                {
                    "model": {
                        **model,
                        "created": {
                            "files": written,
                            "measurement_count": len(artifacts["meas_book"].data["Measurement"].data),
                            "curve_points": artifacts["curves_payload"]["point_count"],
                            "recovered_incomplete_directory": str(recovered_dir) if recovered_dir else "",
                        },
                    },
                    "validation": preflight["validation"],
                    **manager.catalog(),
                }
            )

        def _update_model(self, payload: Mapping[str, Any]) -> None:
            requested_model_id = payload.get("model_id", payload.get("model"))
            model_data = str(payload.get("data_base64") or "")
            diagram_data = str(payload.get("diagram_svg_base64") or "")
            helpers = self._server_helpers()
            with manager.model_operation_lock(requested_model_id):
                current_model = manager.model_info(requested_model_id, force_probe=True)
                target_id = str(current_model.get("id") or requested_model_id or "")
                current_service = current_model.get("service", {})
                service_was_running = (
                    str(current_service.get("state") or "") == "running"
                    and current_service.get("healthy") is True
                )
                requested_host = payload.get("service_host", current_service.get("host"))
                requested_port = payload.get("service_port", current_service.get("port"))
                if service_was_running:
                    if str(requested_host or "") != str(current_service.get("host") or ""):
                        raise ValueError("模拟服务运行时不能修改访问地址，请先停止模拟服务")
                    try:
                        requested_port_number = int(requested_port)
                    except (TypeError, ValueError) as exc:
                        raise ValueError("访问端口必须是 1-65535 的整数") from exc
                    if requested_port_number != int(current_service.get("port", 0) or 0):
                        raise ValueError("模拟服务运行时不能修改访问端口，请先停止模拟服务")
                    address = {
                        "host": str(current_service.get("host") or ""),
                        "port": requested_port_number,
                        "access_link": str(current_service.get("access_link") or ""),
                        "base_url": str(current_service.get("base_url") or ""),
                    }
                else:
                    address = manager.validate_service_address(
                        requested_host,
                        requested_port,
                        exclude_model_id=target_id,
                    )
                service_changed = (
                    address["host"] != str(current_service.get("host") or "")
                    or address["port"] != int(current_service.get("port", 0) or 0)
                )
                definitions_changed = bool(model_data or diagram_data)
                if service_was_running and definitions_changed:
                    if not self._parse_bool_flag(payload.get("restart_service"), False):
                        raise ValueError(f"模型模拟服务运行中，无法修改: {target_id}")
                    clock_state = manager.simulation_clock_state(target_id)
                    if clock_state != "stopped":
                        raise ValueError(f"模型仿真时钟为 {clock_state}，请先停止仿真后再修改: {target_id}")
                model_text = None
                artifacts = None
                diagram_svg_text = None
                if model_data:
                    model_text = helpers._decode_uploaded_definition_text(
                        self._decode_base64(payload, "data_base64", "model.e data")
                    )
                    diagram_svg_text = helpers._decode_optional_svg_payload(payload)
                elif diagram_data:
                    diagram_svg_text = helpers._decode_optional_svg_payload(payload)

                preflight = None
                if model_data or diagram_data:
                    target_dir_for_preflight = (manager.models_root / target_id).resolve()
                    candidate_model_text = model_text
                    if candidate_model_text is None:
                        candidate_model_text = helpers._decode_uploaded_definition_text(
                            (target_dir_for_preflight / "model.e").read_bytes()
                        )
                    candidate_diagram_text = diagram_svg_text
                    if candidate_diagram_text is None:
                        current_diagram_path = target_dir_for_preflight / "diagram.svg"
                        if current_diagram_path.exists() and current_diagram_path.is_file():
                            candidate_diagram_text = helpers._decode_uploaded_definition_text(
                                current_diagram_path.read_bytes(),
                                "SVG图形",
                            )
                    preflight = helpers._preflight_model_import(
                        candidate_model_text,
                        diagram_svg_text=candidate_diagram_text,
                        source_label=str(payload.get("filename") or "model.e"),
                    )
                    if model_text is not None:
                        artifacts = preflight["artifacts"]

                service_stopped_for_update = False
                restart_attempted = False
                if service_was_running and definitions_changed:
                    manager.stop(target_id)
                    service_stopped_for_update = True

                updated: dict[str, Any] = {
                    "service": address,
                }
                try:
                    _target_id, target_dir, _runtime_dir = manager.require_stopped(target_id)
                    if model_data and artifacts is not None:
                        written = helpers._write_generated_model_artifacts(
                            target_dir,
                            artifacts,
                            diagram_svg_text=diagram_svg_text,
                            remove_diagram_when_absent=self._parse_bool_flag(
                                payload.get("replace_diagram"),
                                False,
                            ),
                            preserve_existing_curves=True,
                        )
                        manager.clear_model_runtime(target_id)
                        updated.update(
                            {
                                "files": written,
                                "measurement_count": len(artifacts["meas_book"].data["Measurement"].data),
                                "curve_points": artifacts["curves_payload"]["point_count"],
                            }
                        )
                    elif diagram_data:
                        diagram_written = helpers._write_model_diagram(target_dir, diagram_svg_text)
                        updated["diagram"] = {
                            "updated": bool(diagram_written),
                            "filename": "diagram.svg" if diagram_written else "",
                        }
                    if service_changed:
                        model = manager.configure_model_service(target_id, address["host"], address["port"])
                    else:
                        model = manager.model_info(target_id)
                    if service_was_running:
                        restart_attempted = True
                        service = manager.start(target_id)
                        model = manager.model_info(target_id)
                        updated["service_restart"] = {
                            "was_running": True,
                            "restarted": str(service.get("state") or "") == "running",
                        }
                except Exception as exc:
                    if service_stopped_for_update and not restart_attempted:
                        try:
                            manager.start(target_id)
                        except Exception as restart_exc:
                            raise RuntimeError(
                                f"模型修改失败，且原模拟服务恢复失败: {exc}; {restart_exc}"
                            ) from exc
                    elif service_stopped_for_update and restart_attempted:
                        raise RuntimeError(f"模型文件已保存，但模拟服务恢复失败: {exc}") from exc
                    raise
            response = {"model": {**model, "updated": updated}, "updated": updated}
            if preflight is not None:
                response["validation"] = preflight["validation"]
            if model_data or diagram_data:
                response.update(manager.catalog())
            self._send_json(response)

        def _write_parsed_archive(self, target_dir: Path, parsed: Mapping[str, Any]) -> Mapping[str, Any]:
            """先写入同级临时目录，全部落盘成功后再原子替换目标目录，失败自动回滚。"""
            helpers = self._server_helpers()
            parent = target_dir.parent
            parent.mkdir(parents=True, exist_ok=True)
            staging_dir = parent / f".{target_dir.name}.staging-{uuid.uuid4().hex[:8]}"
            backup_dir = parent / f".{target_dir.name}.backup-{uuid.uuid4().hex[:8]}"
            try:
                staging_dir.mkdir(parents=True, exist_ok=True)
                if target_dir.exists():
                    for item in target_dir.iterdir():
                        dest = staging_dir / item.name
                        if item.is_dir():
                            shutil.copytree(item, dest)
                        else:
                            shutil.copy2(item, dest)
                (staging_dir / "model.e").write_text(str(parsed["model_text"]), encoding="utf-8", newline="")
                (staging_dir / "meas.e").write_text(str(parsed["meas_text"]), encoding="utf-8", newline="")
                (staging_dir / "control.e").write_text(str(parsed["control_text"]), encoding="utf-8", newline="")
                (staging_dir / "curves.e").write_text(str(parsed["curves_text"]), encoding="utf-8", newline="")
                helpers._merge_control_definition(
                    staging_dir / "stat.e",
                    str(parsed["control_text"]),
                    str(parsed["model_text"]),
                )
                helpers._write_json_file(staging_dir / "curves.json", parsed["curves_payload"])
                definition_defaults = parsed.get("definition_defaults")
                definition_defaults_path = staging_dir / helpers.DEFINITION_DEFAULTS_FILE
                if isinstance(definition_defaults, Mapping):
                    helpers._write_json_file(definition_defaults_path, definition_defaults)
                else:
                    definition_defaults_path.unlink(missing_ok=True)
                diagram = helpers._write_model_diagram(
                    staging_dir,
                    parsed.get("diagram_text"),
                    remove_when_absent=True,
                )
                # 原子切换目录，若切换失败则回滚旧目录
                had_existing = target_dir.exists()
                if had_existing:
                    target_dir.rename(backup_dir)
                try:
                    staging_dir.rename(target_dir)
                except Exception:
                    if had_existing and backup_dir.exists() and not target_dir.exists():
                        backup_dir.rename(target_dir)
                    raise
                if backup_dir.exists():
                    shutil.rmtree(backup_dir, ignore_errors=True)
                helpers.simu_loop.clear_model_book_cache(target_dir / "model.e")
            except Exception:
                if staging_dir.exists():
                    shutil.rmtree(staging_dir, ignore_errors=True)
                raise
            return {
                "written": 7 + (1 if diagram else 0),
                "curve_mode": parsed["curves_payload"].get("mode"),
                "curve_points": parsed["curves_payload"].get("point_count"),
                "load_count": len(parsed["curves_payload"].get("loads", {})),
                "diagram": diagram,
            }

        def _import_definitions(self, payload: Mapping[str, Any]) -> None:
            helpers = self._server_helpers()
            archive_data = self._decode_base64(payload, "data_base64", "definition archive data")
            parsed = helpers._parse_definition_archive(archive_data)
            source_label = str(payload.get("filename") or "definitions.zip/model.e")
            if payload.get("create_model"):
                name = payload.get("name", payload.get("model_name"))
                with manager.model_operation_lock(name):
                    target_id = manager.validate_new_model_name(name)
                    preflight = helpers._preflight_parsed_definition_archive(
                        parsed,
                        source_label=source_label,
                    )
                    target_dir = manager.models_root / target_id
                    try:
                        imported = self._write_parsed_archive(target_dir, parsed)
                        model = manager.register_model(target_id)
                    except Exception:
                        if target_dir.exists():
                            shutil.rmtree(target_dir)
                        raise
                self._send_json(
                    {
                        "model": {**model, "imported": imported},
                        "imported": imported,
                        "validation": preflight["validation"],
                        **manager.catalog(),
                    }
                )
                return
            requested_id = payload.get("model_id", payload.get("model"))
            with manager.model_operation_lock(requested_id):
                target_id, target_dir, _runtime_dir = manager.require_stopped(requested_id)
                preflight = helpers._preflight_parsed_definition_archive(
                    parsed,
                    source_label=source_label,
                )
                imported = self._write_parsed_archive(target_dir, parsed)
                manager.clear_model_runtime(target_id)
            self._send_json(
                {
                    "imported": imported,
                    "validation": preflight["validation"],
                    **manager.catalog(),
                }
            )

        def _read_json(self, *, max_bytes: int = DEFAULT_MAX_JSON_BYTES) -> Mapping[str, Any]:
            return read_json_body(self.headers, self.rfile, max_bytes=max_bytes)

        def _serve_static(self) -> None:
            served = static_cache.serve(
                self,
                root,
                self.path,
                cors_fn=lambda cc: self._cors(cache_control=cc),
                cache_control="no-cache",
            )
            if not served:
                path = urlparse(self.path).path
                relative = "index.html" if path in {"", "/"} else path.lstrip("/")
                self._send_json({"error": f"Static file not found: {relative}"}, status=404)

        def _send_json(self, payload: Any, status: int = 200) -> None:
            send_json_response(
                self,
                payload,
                status=status,
                compress=True,
                cors_fn=self._cors,
            )

        def _cors(self, *, cache_control: str = "no-store") -> None:
            apply_cors_headers(
                self,
                methods="GET, POST, OPTIONS",
                cache_control=cache_control,
            )

    class ManagedSimulatorProxyServer(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 256
        _manager_closed = False
        _iec104_closed = False
        _drills_closed = False

        def server_close(self) -> None:
            if drills is not None and not self._drills_closed:
                self._drills_closed = True
                try:
                    drills.close()
                except Exception:
                    logging.getLogger("simu.web").exception("Failed to close drill assessment manager")
            if iec104_host is not None and not self._iec104_closed:
                self._iec104_closed = True
                close_fn = getattr(iec104_host, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        logging.getLogger("simu.web").exception("Failed to close embedded IEC104 host")
            if not self._manager_closed:
                self._manager_closed = True
                manager.close()
            super().server_close()

    server = ManagedSimulatorProxyServer(resolved_address, SimulatorProxyHandler)
    ai_harness.self_base_url = f"http://{loopback_host}:{server.server_port}"
    server.cluster_manager = manager  # type: ignore[attr-defined]
    server.iec104_host = iec104_host  # type: ignore[attr-defined]
    server.drill_manager = drills  # type: ignore[attr-defined]
    server.ai_harness = ai_harness  # type: ignore[attr-defined]
    return server
