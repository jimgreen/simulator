"""极地微电网仿真与智能调控系统 MCP 服务端核心实现。

架构规范：
1. 传输协议：默认采用标准 MCP Streamable HTTP（`POST /mcp`，并兼容 `/api/mcp` 别名路由），
   同时保留 `stdio` 与 `sse` 传输可选；
2. 标准能力：完整支持 `initialize`、`tools/list`、`tools/call`、`resources/list`、
   `resources/read`、`prompts/list`、`prompts/get`；
3. 命名与安全：
   - 统一按模块加前缀：`polar_sim_*`、`polar_drill_*`、`polar_trainee_*`、`polar_scada104_*`；
   - 严格读写分离，全部工具均附带标准 MCP `ToolAnnotations`（`readOnlyHint` / `destructiveHint`
     / `idempotentHint`）与 `meta` 风险元数据，并在标题与描述前清晰标注
     `[只读]`、`[写操作]`、`[高危写操作]`、`[高危控机]`、`[高危删除]`。
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any, Literal, Optional

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import config as _app_config

from .client import (
    ANTARCTIC_WEATHER_PRESETS,
    PolarBackendClient,
    PolarClientError,
    summarize_snapshot,
)

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_ALLOWED_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}
_RUNTIME_LOG_MOD: Any = None


def _load_runtime_log_module() -> Any:
    """按文件直接加载零依赖的 shared/simu/runtime_log.py，避免触发 shared.simu 重型引擎导入。"""
    global _RUNTIME_LOG_MOD
    for key in ("shared.simu.runtime_log", "simu.runtime_log"):
        existing = sys.modules.get(key)
        if existing is not None:
            _RUNTIME_LOG_MOD = existing
            return existing
    if _RUNTIME_LOG_MOD is not None:
        return _RUNTIME_LOG_MOD
    mod_path = _REPO_ROOT / "shared" / "simu" / "runtime_log.py"
    spec = importlib.util.spec_from_file_location("_polar_runtime_log", mod_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载运行日志模块: {mod_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_polar_runtime_log"] = mod
    spec.loader.exec_module(mod)
    _RUNTIME_LOG_MOD = mod
    return mod


def _get_local_runtime_logger() -> Any:
    """获取本机运行日志器；若尚未显式配置且 simulator/log 存在，则指向教员端日志目录。"""
    mod = _load_runtime_log_module()
    if getattr(mod, "_GLOBAL_LOGGER", None) is not None:
        return mod.get_runtime_logger()
    sim_log_dir = _REPO_ROOT / "simulator" / "log"
    if sim_log_dir.is_dir():
        return mod.configure_runtime_logger(sim_log_dir, module="simulator", env_prefix="SIMULATOR")
    return mod.get_runtime_logger()


def _parse_retention_days(value: Any) -> int:
    return _load_runtime_log_module()._parse_retention_days(value)


def _normalize_query_level(level: Optional[str]) -> str:
    """校验并规整运行日志级别过滤参数（支持 INFO / WARNING / ERROR 或留空）。"""
    raw = str(level or "").strip().upper()
    if raw in {"", "ALL"}:
        return ""
    if raw == "WARN":
        return "WARNING"
    if raw in {"CRITICAL", "FATAL"}:
        return "ERROR"
    if raw in _ALLOWED_LOG_LEVELS:
        return raw
    raise ValueError("level 仅支持 INFO / WARNING / ERROR（或留空表示全部）")


def _split_filename_filter(filename: Optional[str]) -> tuple[str, str]:
    """区分精确 .log 文件名与模糊名称子串，并拦截路径穿越字符。"""
    clean = str(filename or "").strip()
    if not clean:
        return "", ""
    if "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError("无效的日志文件名")
    if clean.lower().endswith(".log"):
        return clean, ""
    return "", clean


def _ann(
    title: str,
    *,
    read_only: bool = False,
    destructive: bool = False,
    idempotent: bool = False,
) -> ToolAnnotations:
    """构造标准 MCP ToolAnnotations 标注。"""
    return ToolAnnotations(
        title=title,
        readOnlyHint=read_only,
        destructiveHint=destructive,
        idempotentHint=idempotent,
        openWorldHint=False,
    )


def _meta(module: str, risk_level: Literal["read_only", "write", "high_risk_control", "high_risk_delete"]) -> dict[str, Any]:
    """构造工具级安全与模块分类元数据，供 AI 网关与审批层读取。"""
    return {
        "module": module,
        "risk_level": risk_level,
        "requires_confirmation": risk_level in {"high_risk_control", "high_risk_delete"},
    }


def create_mcp_server(
    client: Optional[PolarBackendClient] = None,
    *,
    name: str = "polar-microgrid-mcp",
    host: Optional[str] = None,
    port: Optional[int] = None,
    streamable_http_path: Optional[str] = None,
    stateless_http: bool = False,
    json_response: bool = False,
) -> FastMCP:
    """构建并注册极地微电网仿真与智能调控系统 FastMCP 服务实例。"""
    resolved_host = str(host).strip() if (host is not None and str(host).strip()) else _app_config.get_host()
    resolved_port = int(port) if port is not None else _app_config.get_port("mcp")
    resolved_path = (
        str(streamable_http_path).strip()
        if (streamable_http_path is not None and str(streamable_http_path).strip())
        else str(_app_config.SERVICES.get("mcp", {}).get("path") or "/mcp")
    )
    backend = client or PolarBackendClient()
    mcp = FastMCP(
        name=name,
        instructions=(
            "这是「极地微电网仿真与智能调控系统」的统一 MCP 服务，采用 Streamable HTTP（/mcp 或 /api/mcp）。\n"
            "工具按模块统一命名：\n"
            "- polar_sim_*：教员端模型集群、实时快照、量测日志、时钟、天气工况、故障注入与遥控遥调\n"
            "- polar_drill_*：多学员分组演练、自动打分与成绩单导出\n"
            "- polar_trainee_*：学员端联调、手动指令、新能源闭环控制与演练接入\n"
            "- polar_scada104_*：IEC 104 外部主站通道与四遥联动\n"
            "安全约定：标注 [只读] 的工具无副作用可直接调用；标注 [高危控机] / [高危写操作] / [高危删除] "
            "且 destructiveHint=true 的工具会改变物理仿真运行态、下发真实控制指令或覆盖/删除数据，调用前请确认意图。"
        ),
        host=resolved_host,
        port=resolved_port,
        streamable_http_path=resolved_path,
        stateless_http=stateless_http,
        json_response=json_response,
    )

    # =========================================================================
    # 模块一：教员端模型集群、仿真诊断与控机（polar_sim_*）
    # =========================================================================

    @mcp.tool(
        name="polar_sim_health_overview",
        title="[只读] 双端健康巡检与运行总览",
        annotations=_ann("[只读] 双端健康巡检与运行总览", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_health_overview() -> dict[str, Any]:
        """[只读] 一键巡检教员端(:18710)与学员端(:18720)健康状态、全部电网模型子服务端口及当前活跃演练摘要。"""
        # 并发拉取教员健康(已含 models 目录)、演练摘要与学员健康，彻底消除 4 路串行叠加延迟
        res_map = backend.run_parallel(
            {
                "sim_health": lambda: backend.sim_get("/api/health", timeout=4.0),
                "drills": lambda: backend.sim_get("/api/drills/overview", query={"session_limit": 3}, timeout=5.0),
                "trainee_health": lambda: backend.trainee_get("/api/health", timeout=4.0),
            }
        )

        sim_health, sim_exc = res_map["sim_health"]
        sim_error: Optional[str] = str(sim_exc) if sim_exc is not None else None
        models_brief: list[dict[str, Any]] = []
        active_drill: Any = None

        if sim_exc is None:
            raw_models = sim_health.get("models") if isinstance(sim_health, dict) else None
            if not isinstance(raw_models, list):
                try:
                    cat = backend.get_models_catalog(use_cache=True)
                    raw_models = cat.get("models") if isinstance(cat, dict) else []
                except PolarClientError:
                    raw_models = []
            for item in raw_models or []:
                if not isinstance(item, dict):
                    continue
                svc = item.get("service") if isinstance(item.get("service"), dict) else {}
                models_brief.append(
                    {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "state": svc.get("state"),
                        "port": svc.get("port"),
                        "base_url": svc.get("base_url"),
                        "access_link": svc.get("access_link"),
                    }
                )
            # 精简 sim_health，避免把 models 在 health 里再重复输出一遍
            if isinstance(sim_health, dict) and "models" in sim_health:
                sim_health = {k: v for k, v in sim_health.items() if k != "models"}

            ov, drills_exc = res_map["drills"]
            if drills_exc is None and isinstance(ov, dict):
                active = ov.get("active_session") if isinstance(ov.get("active_session"), dict) else None
                active_drill = {
                    "summary": ov.get("summary"),
                    "active_session_id": active.get("id") if active else None,
                    "active_session_title": active.get("title") if active else None,
                }

        trainee_health, trainee_exc = res_map["trainee_health"]
        trainee_error: Optional[str] = str(trainee_exc) if trainee_exc is not None else None

        return {
            "simulator": {
                "url": backend.simulator_url,
                "online": sim_error is None,
                "health": sim_health,
                "error": sim_error,
                "models": models_brief,
                "drills": active_drill,
            },
            "trainee": {
                "url": backend.trainee_url,
                "online": trainee_error is None,
                "health": trainee_health,
                "error": trainee_error,
            },
        }

    @mcp.tool(
        name="polar_sim_list_models",
        title="[只读] 查询教员端模型列表",
        annotations=_ann("[只读] 查询教员端模型列表", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_list_models() -> dict[str, Any]:
        """[只读] 列出教员端所有电网模型、对应仿真子服务运行态、端口、访问地址与 PID。"""
        cat = backend.get_models_catalog(use_cache=True)
        if not isinstance(cat, dict):
            return {"raw": cat}
        compact_models: list[dict[str, Any]] = []
        for item in cat.get("models") or []:
            if not isinstance(item, dict):
                continue
            svc = item.get("service") if isinstance(item.get("service"), dict) else {}
            compact_models.append(
                {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "state": svc.get("state"),
                    "port": svc.get("port"),
                    "base_url": svc.get("base_url"),
                    "access_link": svc.get("access_link"),
                    "pid": svc.get("pid"),
                }
            )
        return {
            "default_model": cat.get("default_model") or cat.get("active_model"),
            "count": len(compact_models),
            "models": compact_models,
        }

    @mcp.tool(
        name="polar_sim_get_snapshot",
        title="[只读] 获取模型实时快照摘要",
        annotations=_ann("[只读] 获取模型实时快照摘要", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_get_snapshot(
        model_id: Optional[str] = None,
        include_raw_summary: bool = False,
        max_logs: int = 10,
    ) -> dict[str, Any]:
        """[只读] 读取指定电网模型的实时仿真快照摘要（时钟、潮流收敛与告警、风光柴储氢功率、天气边界与近期日志）。

        Args:
            model_id: 目标模型 ID；省略时自动选用首个运行中的模型。
            include_raw_summary: 是否附带原始 power_summary 完整结构。
            max_logs: 返回最近运行日志条数（0~50，默认 10）。
        """
        log_lim = max(0, min(50, int(max_logs)))
        resolved_id, snap = backend.model_get(
            model_id,
            "/api/snapshot",
            query={
                "lite": 1,
                "measurements": 0,
                "devices": 0,
                "device_states": 0,
                "commands": 0,
                "static_meta": 0,
                "log_limit": max(10, log_lim),
            },
            auto_start=False,
        )
        summary = summarize_snapshot(resolved_id, snap if isinstance(snap, dict) else {}, max_logs=log_lim)
        if include_raw_summary and isinstance(snap, dict):
            summary["raw_power_summary"] = snap.get("power_summary")
        return summary

    @mcp.tool(
        name="polar_sim_query_measurements",
        title="[只读] 检索实时量测点与越限告警",
        annotations=_ann("[只读] 检索实时量测点与越限告警", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_query_measurements(
        model_id: Optional[str] = None,
        keyword: str = "",
        meas_type: Literal["all", "yc", "yx"] = "all",
        only_alarms: bool = False,
        limit: int = 40,
    ) -> dict[str, Any]:
        """[只读] 检索指定模型实时量测点（遥测 YC / 遥信 YX），支持按名称关键字与告警状态过滤。"""
        resolved_id, data = backend.model_get(model_id, "/api/measurements")
        raw_items: list[dict[str, Any]] = []
        if isinstance(data, dict):
            for key in ("measurements", "scada", "items"):
                val = data.get(key)
                if isinstance(val, list):
                    raw_items = [x for x in val if isinstance(x, dict)]
                    break
            if not raw_items and isinstance(data.get("measurements"), dict):
                sc = data["measurements"].get("scada")
                if isinstance(sc, list):
                    raw_items = [x for x in sc if isinstance(x, dict)]
        elif isinstance(data, list):
            raw_items = [x for x in data if isinstance(x, dict)]

        kw = str(keyword or "").strip().lower()
        want_type = meas_type.lower()
        max_n = max(1, min(200, int(limit)))
        matched: list[dict[str, Any]] = []

        for item in raw_items:
            kind = str(item.get("kind") or item.get("meas_type") or item.get("type") or "").lower()
            if want_type == "yc" and kind not in {"yc", "analog", "telemetry"} and "yc" not in kind:
                continue
            if want_type == "yx" and kind not in {"yx", "status", "signal", "binary"} and "yx" not in kind:
                continue
            is_alarm = bool(
                item.get("alarm")
                or item.get("is_alarm")
                or item.get("out_of_limit")
                or str(item.get("alarm_level") or "").lower() in {"warn", "alarm", "error", "critical"}
                or item.get("valid") is False
                or item.get("valid") == 0
            )
            if only_alarms and not is_alarm:
                continue
            hay = " ".join(
                str(item.get(k) or "")
                for k in ("name", "meas_name", "dev_name", "device", "label", "description", "code")
            ).lower()
            if kw and kw not in hay:
                continue
            matched.append(
                {
                    "name": item.get("name") or item.get("meas_name") or item.get("code"),
                    "device": item.get("dev_name") or item.get("device"),
                    "kind": item.get("kind") or item.get("meas_type") or item.get("type"),
                    "value": item.get("value", item.get("scada_value")),
                    "unit": item.get("unit"),
                    "valid": item.get("valid", True),
                    "alarm": is_alarm,
                    "alarm_reason": item.get("alarm_reason") or item.get("status_text"),
                }
            )
            if len(matched) >= max_n:
                break

        return {
            "model_id": resolved_id,
            "total_scanned": len(raw_items),
            "returned": len(matched),
            "items": matched,
        }

    @mcp.tool(
        name="polar_sim_list_devices",
        title="[只读] 查询电网设备台账",
        annotations=_ann("[只读] 查询电网设备台账", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_list_devices(
        model_id: Optional[str] = None,
        keyword: str = "",
        limit: int = 50,
    ) -> dict[str, Any]:
        """[只读] 查询指定模型的电网设备清单（风电、光伏、柴发、储能、变流器、氢能、开关与负荷）。"""
        kw = str(keyword or "").strip().lower()
        max_n = max(1, min(200, int(limit)))
        resolved_id, res = backend.model_get(model_id, "/api/devices")
        items = res.get("devices") if isinstance(res, dict) and isinstance(res.get("devices"), list) else (res if isinstance(res, list) else [])
        out: list[dict[str, Any]] = []
        for d in items:
            if not isinstance(d, dict):
                continue
            hay = f"{d.get('dev_type','')} {d.get('dev_name','')} {d.get('name','')} {d.get('bus','')}".lower()
            if kw and kw not in hay:
                continue
            out.append(
                {
                    "dev_type": d.get("dev_type"),
                    "dev_name": d.get("dev_name") or d.get("name"),
                    "run_stat": d.get("run_stat"),
                    "status": d.get("status"),
                    "p_nom": d.get("p_nom") or d.get("rated_power"),
                }
            )
            if len(out) >= max_n:
                break
        return {"model_id": resolved_id, "total_devices": len(items), "returned": len(out), "devices": out}

    @mcp.tool(
        name="polar_sim_get_logs",
        title="[只读] 查询仿真运行日志与告警",
        annotations=_ann("[只读] 查询仿真运行日志与告警", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_get_logs(
        model_id: Optional[str] = None,
        keyword: str = "",
        only_alarms: bool = False,
        limit: int = 40,
    ) -> dict[str, Any]:
        """[只读] 查询指定模型的运行日志，支持按关键字筛选或仅查看越限/故障告警。"""
        kw = str(keyword or "").strip().lower()
        max_n = max(1, min(200, int(limit)))
        resolved_id, res = backend.model_get(model_id, "/api/runtime-logs", query={"limit": max(max_n, 100)})
        logs = res.get("logs") if isinstance(res, dict) and isinstance(res.get("logs"), list) else (res if isinstance(res, list) else [])
        out_logs: list[dict[str, Any]] = []
        for item in reversed(logs):
            if not isinstance(item, dict):
                continue
            level = str(item.get("level") or "").lower()
            if only_alarms and level not in {"warn", "warning", "error", "alarm"} and "告警" not in str(item.get("type") or ""):
                continue
            hay = " ".join(str(item.get(k) or "") for k in ("type", "target", "result", "message")).lower()
            if kw and kw not in hay:
                continue
            out_logs.append(item)
            if len(out_logs) >= max_n:
                break
        return {"model_id": resolved_id, "returned": len(out_logs), "logs": out_logs}

    @mcp.tool(
        name="polar_sim_list_runtime_logs",
        title="[只读] 列出按天运行日志文件",
        annotations=_ann("[只读] 列出按天运行日志文件", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_list_runtime_logs(
        date: str = "",
        filename: str = "",
    ) -> dict[str, Any]:
        """[只读] 列出按天滚动存储的运行日志文件清单，支持按日期（YYYY-MM-DD）和文件名子串过滤。

        Args:
            date: 可选日期过滤（如 2026-04-01），留空返回全部日期。
            filename: 可选文件名过滤关键字（不区分大小写），留空返回全部文件。
        """
        date_str = str(date or "").strip()
        name_filter = str(filename or "").strip()
        try:
            res = backend.sim_get(
                "/api/system-logs/files",
                query={"date": date_str, "name": name_filter},
                timeout=8.0,
            )
            if isinstance(res, dict) and "files" in res:
                return res
        except PolarClientError:
            pass
        return _get_local_runtime_logger().list_files(date_str=date_str, name_filter=name_filter)

    @mcp.tool(
        name="polar_sim_query_runtime_logs",
        title="[只读] 查询按天运行日志内容",
        annotations=_ann("[只读] 查询按天运行日志内容", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_query_runtime_logs(
        date: str = "",
        filename: str = "",
        keyword: str = "",
        level: str = "",
        limit: int = 200,
    ) -> dict[str, Any]:
        """[只读] 查询指定日期或日志文件中的按天运行日志内容，支持关键字、日志级别（INFO/WARNING/ERROR）与条数上限过滤。

        Args:
            date: 可选日期过滤（YYYY-MM-DD），未指定 filename 时自动定位该日最新文件。
            filename: 可选精确 .log 文件名或文件名子串过滤。
            keyword: 可选正文关键字过滤（不区分大小写）。
            level: 可选级别过滤（INFO / WARNING / ERROR），留空返回全部级别。
            limit: 返回日志条数上限（1~5000，默认 200）。
        """
        date_str = str(date or "").strip()
        file_name_arg, name_filter_arg = _split_filename_filter(filename)
        norm_level = _normalize_query_level(level)
        kw = str(keyword or "").strip()
        max_n = max(1, min(5000, int(limit)))
        try:
            res = backend.sim_get(
                "/api/system-logs/read",
                query={
                    "file": file_name_arg,
                    "date": date_str,
                    "name": name_filter_arg,
                    "level": norm_level,
                    "keyword": kw,
                    "limit": max_n,
                },
                timeout=10.0,
            )
            if isinstance(res, dict) and "items" in res:
                return res
        except PolarClientError as exc:
            if exc.status == 404:
                raise FileNotFoundError(str(exc)) from exc
            if exc.status == 400:
                raise ValueError(str(exc)) from exc
        return _get_local_runtime_logger().read_logs(
            file_name=file_name_arg,
            date_str=date_str,
            name_filter=name_filter_arg,
            level=norm_level,
            keyword=kw,
            limit=max_n,
        )

    @mcp.tool(
        name="polar_sim_get_runtime_log_retention",
        title="[只读] 获取运行日志保留策略",
        annotations=_ann("[只读] 获取运行日志保留策略", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_get_runtime_log_retention() -> dict[str, Any]:
        """[只读] 获取按天运行日志的当前保留天数策略、日志目录与默认保留天数。"""
        try:
            res = backend.sim_get("/api/system-logs/config", timeout=8.0)
            if isinstance(res, dict) and "retention_days" in res:
                return res
        except PolarClientError:
            pass
        return _get_local_runtime_logger().get_config()

    @mcp.tool(
        name="polar_sim_set_runtime_log_retention",
        title="[高危写操作] 设置运行日志保留天数并清理过期日志",
        annotations=_ann("[高危写操作] 设置运行日志保留天数并清理过期日志", read_only=False, destructive=True),
        meta=_meta("polar_sim", "high_risk_control"),
    )
    def polar_sim_set_runtime_log_retention(retention_days: int) -> dict[str, Any]:
        """[高危写操作] 设置按天运行日志保留天数（1..3650）并立即扫描删除已过期的 .log 文件。

        Args:
            retention_days: 日志保留天数，必须为 1 到 3650 之间的整数。
        """
        days = _parse_retention_days(retention_days)
        try:
            cfg = backend.request_json(
                backend.simulator_url,
                "/api/system-logs/config",
                method="PUT",
                payload={"retention_days": days},
                timeout=8.0,
            )
            if isinstance(cfg, dict) and "retention_days" in cfg:
                cleanup = backend.sim_post("/api/system-logs/cleanup", {}, timeout=12.0)
                return {
                    **cfg,
                    "cleanup": cleanup,
                    "removed_files": cleanup.get("removed_files", 0) if isinstance(cleanup, dict) else 0,
                    "freed_bytes": cleanup.get("freed_bytes", 0) if isinstance(cleanup, dict) else 0,
                }
        except PolarClientError as exc:
            if exc.status == 400:
                raise ValueError(str(exc)) from exc
        rlog = _get_local_runtime_logger()
        cfg = rlog.set_retention_days(days)
        cleanup = rlog.cleanup_expired(force=True)
        return {
            **cfg,
            "cleanup": cleanup,
            "removed_files": cleanup.get("removed_files", 0),
            "freed_bytes": cleanup.get("freed_bytes", 0),
        }

    @mcp.tool(
        name="polar_sim_list_controls",
        title="[只读] 查询可控遥控(YK)/遥调(YT)点名",
        annotations=_ann("[只读] 查询可控遥控(YK)/遥调(YT)点名", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_list_controls(
        model_id: Optional[str] = None,
        keyword: str = "",
    ) -> dict[str, Any]:
        """[只读] 查询指定电网模型对外开放的可控遥控(YK)与遥调(YT)点名称清单。"""
        resolved_id, res = backend.model_get(model_id, "/api/external/controls/names")
        kw = str(keyword or "").strip().lower()
        yk_all = list(res.get("yk_names") or []) if isinstance(res, dict) else []
        yt_all = list(res.get("yt_names") or []) if isinstance(res, dict) else []
        if kw:
            yk_all = [n for n in yk_all if kw in str(n).lower()]
            yt_all = [n for n in yt_all if kw in str(n).lower()]
        return {
            "model_id": resolved_id,
            "yk_count": len(yk_all),
            "yt_count": len(yt_all),
            "yk_names": yk_all[:100],
            "yt_names": yt_all[:100],
        }

    @mcp.tool(
        name="polar_sim_list_faults",
        title="[只读] 查看当前已注入设备与量测故障",
        annotations=_ann("[只读] 查看当前已注入设备与量测故障", read_only=True, idempotent=True),
        meta=_meta("polar_sim", "read_only"),
    )
    def polar_sim_list_faults(
        model_id: Optional[str] = None,
        fault_kind: Literal["all", "device", "measurement"] = "all",
    ) -> dict[str, Any]:
        """[只读] 查看指定模型当前已配置的设备故障与量测坏点故障列表。"""
        resolved_id, base_url, _ = backend.resolve_model_service(model_id, auto_start=False)
        settings = backend.request_json(base_url, "/api/settings", method="GET")
        dev_faults = settings.get("device_faults") if isinstance(settings, dict) and isinstance(settings.get("device_faults"), list) else []
        meas_faults = settings.get("measurement_faults") if isinstance(settings, dict) and isinstance(settings.get("measurement_faults"), list) else []
        result: dict[str, Any] = {"model_id": resolved_id}
        if fault_kind in {"all", "device"}:
            result["device_faults"] = dev_faults
        if fault_kind in {"all", "measurement"}:
            result["measurement_faults"] = meas_faults
        return result

    @mcp.tool(
        name="polar_sim_control_service",
        title="[高危控机] 启停电网模型仿真子服务进程",
        annotations=_ann("[高危控机] 启停电网模型仿真子服务进程", read_only=False, destructive=True),
        meta=_meta("polar_sim", "high_risk_control"),
    )
    def polar_sim_control_service(
        model_id: str,
        action: Literal["start", "stop"],
    ) -> dict[str, Any]:
        """[高危控机] 启动或停止教员端指定电网模型的独立仿真子服务进程（停止将中断该模型实时计算与学员接收）。"""
        mid = str(model_id or "").strip()
        if not mid:
            raise ValueError("model_id 不能为空。")
        path = "/api/simulator-services/start" if action == "start" else "/api/simulator-services/stop"
        res = backend.sim_post(path, {"model": mid}, timeout=25.0)
        backend.invalidate_catalog_cache()
        return res

    @mcp.tool(
        name="polar_sim_clone_model",
        title="[写操作] 克隆独立隔离演练模型",
        annotations=_ann("[写操作] 克隆独立隔离演练模型", read_only=False, destructive=False),
        meta=_meta("polar_sim", "write"),
    )
    def polar_sim_clone_model(
        source_model_id: str,
        new_name: str,
    ) -> dict[str, Any]:
        """[写操作] 基于现有源模型克隆一份独立隔离的电网模型副本，供多学员演练或改参实验使用。"""
        src = str(source_model_id or "").strip()
        dst = str(new_name or "").strip()
        if not src or not dst:
            raise ValueError("source_model_id 与 new_name 均不能为空。")
        res = backend.sim_post("/api/models/clone", {"model": src, "name": dst}, timeout=25.0)
        backend.invalidate_catalog_cache()
        return {
            "source_model": src,
            "new_model": res.get("model") if isinstance(res, dict) else res,
        }

    @mcp.tool(
        name="polar_sim_delete_model",
        title="[高危删除] 永久删除教员端电网模型",
        annotations=_ann("[高危删除] 永久删除教员端电网模型", read_only=False, destructive=True),
        meta=_meta("polar_sim", "high_risk_delete"),
    )
    def polar_sim_delete_model(model_id: str) -> dict[str, Any]:
        """[高危删除] 永久删除教员端指定电网模型目录与配置（不可恢复；正在参与演练的模型会被后端自动拦截）。"""
        mid = str(model_id or "").strip()
        if not mid:
            raise ValueError("model_id 不能为空。")
        res = backend.sim_post("/api/models/delete", {"model": mid}, timeout=20.0)
        backend.invalidate_catalog_cache()
        return {"deleted_model": mid, "result": res.get("deleted") if isinstance(res, dict) else res}

    @mcp.tool(
        name="polar_sim_control_clock",
        title="[高危控机] 控制仿真时钟启停/重置/变速/单步",
        annotations=_ann("[高危控机] 控制仿真时钟启停/重置/变速/单步", read_only=False, destructive=True),
        meta=_meta("polar_sim", "high_risk_control"),
    )
    def polar_sim_control_clock(
        action: Literal["start", "pause", "reset", "set_speed", "step"],
        model_id: Optional[str] = None,
        speed: Optional[float] = None,
        step_minutes: Optional[float] = None,
        minute: Optional[float] = None,
        auto_start: bool = True,
    ) -> dict[str, Any]:
        """[高危控机] 控制指定模型仿真时钟：start 启动、pause 暂停、reset 重置清空状态、set_speed 调倍率、step 单步推进。"""
        if action == "step":
            resolved_id, res = backend.model_post(model_id, "/api/step", {}, auto_start=auto_start)
            return {
                "model_id": resolved_id,
                "action": "step",
                "clock": res.get("clock") if isinstance(res, dict) else res,
                "compute": res.get("compute") if isinstance(res, dict) else None,
            }

        payload: dict[str, Any] = {"action": action}
        if speed is not None:
            payload["speed"] = float(speed)
        if step_minutes is not None:
            payload["step_minutes"] = float(step_minutes)
        if minute is not None:
            payload["minute"] = float(minute)
        resolved_id, res = backend.model_post(model_id, "/api/clock", payload, auto_start=auto_start)
        return {"model_id": resolved_id, "action": action, "result": res}

    @mcp.tool(
        name="polar_sim_inject_weather",
        title="[写操作] 注入南极预设或自定义天气工况",
        annotations=_ann("[写操作] 注入南极预设或自定义天气工况", read_only=False, destructive=False),
        meta=_meta("polar_sim", "write"),
    )
    def polar_sim_inject_weather(
        model_id: Optional[str] = None,
        preset: Optional[
            Literal[
                "blizzard_low_solar",
                "polar_night_calm",
                "normal_wind",
                "polar_day_high_renewable",
                "cold_clear",
            ]
        ] = None,
        wind_speed_mps: Optional[float] = None,
        solar_irradiance_w_m2: Optional[float] = None,
        air_temp_c: Optional[float] = None,
        duration_minutes: int = 30,
        auto_start: bool = True,
    ) -> dict[str, Any]:
        """[写操作] 向指定模型安全注入极端天气或自定义气象工况（自动对齐权威曲线采样步长并截断尾界防 400 越界）。"""
        resolved_id, base_url, _ = backend.resolve_model_service(model_id, auto_start=auto_start)
        base_cfg = (
            dict(ANTARCTIC_WEATHER_PRESETS[preset])
            if preset
            else {
                "label": "自定义气象",
                "wind_speed_mps": 10.0,
                "solar_irradiance_w_m2": 200.0,
                "air_temp_c": -20.0,
            }
        )
        w_point = {
            "wind_speed_mps": float(wind_speed_mps) if wind_speed_mps is not None else float(base_cfg["wind_speed_mps"]),
            "solar_irradiance_w_m2": float(solar_irradiance_w_m2) if solar_irradiance_w_m2 is not None else float(base_cfg["solar_irradiance_w_m2"]),
            "air_temp_c": float(air_temp_c) if air_temp_c is not None else float(base_cfg["air_temp_c"]),
        }
        dur_min = max(1, int(duration_minutes))

        schema = backend.request_json(base_url, "/api/external/realtime-inputs", method="GET", timeout=5.0)
        target_pt = schema.get("target_point") if isinstance(schema, dict) and isinstance(schema.get("target_point"), dict) else {}
        contract = schema.get("curve_contract") if isinstance(schema, dict) and isinstance(schema.get("curve_contract"), dict) else {}

        interval_s = max(1, int(contract.get("point_interval_seconds") or target_pt.get("point_interval_seconds") or 60))
        total_pts = int(contract.get("point_count") or 0)
        start_idx = int(target_pt.get("index")) if target_pt.get("index") is not None else -1
        start_time = str(target_pt.get("time") or "00:00:00")

        req_pts = max(1, int(round((dur_min * 60.0) / interval_s)))
        if total_pts > 0 and start_idx >= 0:
            req_pts = min(req_pts, max(1, total_pts - start_idx))
        req_pts = min(req_pts, 3600)

        payload: dict[str, Any] = {
            "start_time": start_time,
            "point_count": req_pts,
            "point_interval_seconds": interval_s,
            "points": [{"weather": w_point} for _ in range(req_pts)],
        }
        if start_idx >= 0 and target_pt.get("day"):
            payload["start_day"] = int(target_pt["day"])

        res = backend.request_json(base_url, "/api/external/realtime-inputs", method="POST", payload=payload)
        return {
            "model_id": resolved_id,
            "preset": preset or "custom",
            "label": base_cfg["label"],
            "weather": w_point,
            "point_count": req_pts,
            "point_interval_seconds": interval_s,
            "start_time": start_time,
            "response": res,
        }

    @mcp.tool(
        name="polar_sim_set_faults",
        title="[高危控机] 注入/替换/清空设备与量测故障",
        annotations=_ann("[高危控机] 注入/替换/清空设备与量测故障", read_only=False, destructive=True),
        meta=_meta("polar_sim", "high_risk_control"),
    )
    def polar_sim_set_faults(
        fault_kind: Literal["device", "measurement"],
        action: Literal["append", "replace", "clear"],
        model_id: Optional[str] = None,
        items: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        """[高危控机] 向指定模型追加、全量替换或清空设备故障(device)与量测坏点故障(measurement)，会直接改变仿真拓扑与失电状态。"""
        resolved_id, base_url, _ = backend.resolve_model_service(model_id, auto_start=False)
        field_key = "device_faults" if fault_kind == "device" else "measurement_faults"
        endpoint = "/api/device-faults" if fault_kind == "device" else "/api/measurement-faults"

        if action == "clear":
            next_items: list[dict[str, Any]] = []
        elif action == "replace":
            next_items = [dict(x) for x in (items or []) if isinstance(x, dict)]
        else:
            settings = backend.request_json(base_url, "/api/settings", method="GET")
            current = settings.get(field_key) if isinstance(settings, dict) and isinstance(settings.get(field_key), list) else []
            next_items = [dict(x) for x in current if isinstance(x, dict)] + [
                dict(x) for x in (items or []) if isinstance(x, dict)
            ]

        res = backend.request_json(base_url, endpoint, method="POST", payload={"items": next_items})
        return {
            "model_id": resolved_id,
            "fault_kind": fault_kind,
            "action": action,
            "count": len(next_items),
            "result": res,
        }

    @mcp.tool(
        name="polar_sim_execute_controls",
        title="[高危控机] 直接下发教员端遥控(YK)/遥调(YT)指令",
        annotations=_ann("[高危控机] 直接下发教员端遥控(YK)/遥调(YT)指令", read_only=False, destructive=True),
        meta=_meta("polar_sim", "high_risk_control"),
    )
    def polar_sim_execute_controls(
        model_id: Optional[str] = None,
        yk_names: Optional[list[str]] = None,
        yk_values: Optional[list[float]] = None,
        yt_names: Optional[list[str]] = None,
        yt_values: Optional[list[float]] = None,
    ) -> dict[str, Any]:
        """[高危控机] 直接向教员模型子服务下发遥控(开关分合/设备启停)与遥调(功率设点)指令，调用前建议先用 polar_sim_list_controls 核对点名。"""
        yk_n = list(yk_names or [])
        yk_v = list(yk_values or [])
        yt_n = list(yt_names or [])
        yt_v = list(yt_values or [])
        if len(yk_n) != len(yk_v):
            raise ValueError("yk_names 与 yk_values 长度必须一致。")
        if len(yt_n) != len(yt_v):
            raise ValueError("yt_names 与 yt_values 长度必须一致。")
        if not yk_n and not yt_n:
            raise ValueError("请至少提供一组遥控 (yk_names/yk_values) 或遥调 (yt_names/yt_values) 指令。")

        resolved_id, res = backend.model_post(
            model_id,
            "/api/external/controls/execute",
            {
                "yk_names": yk_n,
                "yk_values": yk_v,
                "yt_names": yt_n,
                "yt_values": yt_v,
            },
        )
        return {"model_id": resolved_id, "result": res}

    # =========================================================================
    # 模块二：多学员分组演练与自动打分（polar_drill_*）
    # =========================================================================

    @mcp.tool(
        name="polar_drill_get_overview",
        title="[只读] 查询分组演练总览与实时排名",
        annotations=_ann("[只读] 查询分组演练总览与实时排名", read_only=True, idempotent=True),
        meta=_meta("polar_drill", "read_only"),
    )
    def polar_drill_get_overview(
        session_limit: int = 5,
        include_raw_samples: bool = False,
    ) -> dict[str, Any]:
        """[只读] 获取演练考题库、学员小组与在线闭环联调态、活跃场次及精简历史成绩单列表（默认裁剪逐帧采样点以提速 95%+）。"""
        lim = max(1, min(50, int(session_limit)))
        ov = backend.sim_get("/api/drills/overview", query={"session_limit": lim})
        if include_raw_samples or not isinstance(ov, dict):
            return ov

        def _compact_session(sess: Any) -> Any:
            if not isinstance(sess, dict):
                return sess
            groups_raw = sess.get("groups") if isinstance(sess.get("groups"), list) else []
            compact_groups = []
            for g in groups_raw:
                if not isinstance(g, dict):
                    continue
                sc = g.get("score") if isinstance(g.get("score"), dict) else {}
                mt = g.get("metrics") if isinstance(g.get("metrics"), dict) else {}
                compact_groups.append(
                    {
                        "group_id": g.get("group_id") or g.get("id"),
                        "group_name": g.get("group_name") or g.get("name"),
                        "model_id": g.get("model_id"),
                        "rank": g.get("rank"),
                        "status": g.get("status"),
                        "total_score": sc.get("total", g.get("total_score")),
                        "grade": sc.get("grade", g.get("score_grade")),
                        "breakdown": sc.get("breakdown") if isinstance(sc.get("breakdown"), dict) else None,
                        "metrics": {
                            k: mt.get(k)
                            for k in (
                                "sample_count",
                                "recovery_seconds",
                                "alarm_samples",
                                "curtailment_pct",
                                "diesel_fuel_l",
                                "trainee_online",
                                "trainee_loop_mode",
                                "command_count",
                            )
                            if k in mt
                        }
                        if mt
                        else None,
                    }
                )
            return {
                "id": sess.get("id"),
                "title": sess.get("title"),
                "status": sess.get("status"),
                "scenario_id": sess.get("scenario_id"),
                "scenario_name": sess.get("scenario_name"),
                "started_at": sess.get("started_at"),
                "finished_at": sess.get("finished_at"),
                "duration_minutes": sess.get("duration_minutes"),
                "groups": compact_groups,
            }

        out = dict(ov)
        if isinstance(out.get("sessions"), list):
            out["sessions"] = [_compact_session(s) for s in out["sessions"]]
        if isinstance(out.get("active_session"), dict):
            out["active_session"] = _compact_session(out["active_session"])
        if isinstance(out.get("active_sessions"), list):
            out["active_sessions"] = [_compact_session(s) for s in out["active_sessions"]]
        return out

    @mcp.tool(
        name="polar_drill_sample_session",
        title="[只读] 即时采样刷新在考演练得分",
        annotations=_ann("[只读] 即时采样刷新在考演练得分", read_only=True, idempotent=True),
        meta=_meta("polar_drill", "read_only"),
    )
    def polar_drill_sample_session() -> dict[str, Any]:
        """[只读] 立即对当前进行中的演练场次执行一次快照采样并刷新各小组四项得分与排名。"""
        res = backend.sim_post("/api/drills/sessions/sample", {}, timeout=15.0)
        return {"session": res.get("session") if isinstance(res, dict) else res}

    @mcp.tool(
        name="polar_drill_export_report",
        title="[只读] 导出演练 CSV/HTML 成绩单",
        annotations=_ann("[只读] 导出演练 CSV/HTML 成绩单", read_only=True, idempotent=True),
        meta=_meta("polar_drill", "read_only"),
    )
    def polar_drill_export_report(
        session_id: str,
        fmt: Literal["csv", "html"] = "csv",
        save_path: Optional[str] = None,
    ) -> dict[str, Any]:
        """[只读] 导出指定演练场次的 CSV 或 A4 可打印 HTML 成绩单（可选传入 save_path 落盘保存）。"""
        sid = str(session_id or "").strip()
        if not sid or not _SESSION_ID_RE.match(sid):
            raise ValueError("session_id 格式非法。")
        text = backend.request_text(
            backend.simulator_url,
            f"/api/drills/sessions/{backend.quote_path_segment(sid)}/report",
            query={"format": fmt},
            timeout=15.0,
        )
        saved_to: Optional[str] = None
        if save_path and str(save_path).strip():
            out_path = Path(str(save_path).strip())
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
            saved_to = str(out_path.resolve())
        preview_limit = 6000 if fmt == "csv" else 2000
        return {
            "session_id": sid,
            "format": fmt,
            "length": len(text),
            "saved_path": saved_to,
            "preview": text[:preview_limit],
            "truncated": len(text) > preview_limit,
        }

    @mcp.tool(
        name="polar_drill_save_group",
        title="[写操作] 新建或更新演练学员小组",
        annotations=_ann("[写操作] 新建或更新演练学员小组", read_only=False, destructive=False),
        meta=_meta("polar_drill", "write"),
    )
    def polar_drill_save_group(
        name: str,
        members: str = "",
        model_id: str = "",
        group_id: Optional[str] = None,
        clone_from_model: Optional[str] = None,
        new_model_name: Optional[str] = None,
        remark: str = "",
    ) -> dict[str, Any]:
        """[写操作] 新建或编辑学员演练小组，支持指定绑定模型或基于源模型一键克隆隔离模型。"""
        body: dict[str, Any] = {
            "name": str(name or "").strip(),
            "members": members,
            "model_id": str(model_id or "").strip(),
            "remark": remark,
        }
        if group_id:
            body["id"] = str(group_id).strip()
        if clone_from_model:
            body["clone_from_model"] = str(clone_from_model).strip()
        if new_model_name:
            body["new_model_name"] = str(new_model_name).strip()
        return backend.sim_post("/api/drills/groups/save", body, timeout=25.0)

    @mcp.tool(
        name="polar_drill_save_scenario",
        title="[写操作] 新建或更新演练故障考题",
        annotations=_ann("[写操作] 新建或更新演练故障考题", read_only=False, destructive=False),
        meta=_meta("polar_drill", "write"),
    )
    def polar_drill_save_scenario(payload: dict[str, Any]) -> dict[str, Any]:
        """[写操作] 新建或更新演练故障考题（包含名称、考核时长、气象预设、设备故障模板与四项计分规则）。"""
        if not isinstance(payload, dict) or not payload.get("name"):
            raise ValueError("payload 必须包含考题名称 'name'。")
        return backend.sim_post("/api/drills/scenarios/save", payload, timeout=15.0)

    @mcp.tool(
        name="polar_drill_delete_entity",
        title="[高危删除] 删除演练小组/考题/历史场次",
        annotations=_ann("[高危删除] 删除演练小组/考题/历史场次", read_only=False, destructive=True),
        meta=_meta("polar_drill", "high_risk_delete"),
    )
    def polar_drill_delete_entity(
        entity: Literal["group", "scenario", "session"],
        entity_id: str,
    ) -> dict[str, Any]:
        """[高危删除] 永久删除指定的演练学员小组、故障考题或历史成绩单场次（不可恢复）。"""
        eid = str(entity_id or "").strip()
        if not eid:
            raise ValueError("entity_id 不能为空。")
        route = {
            "group": ("/api/drills/groups/delete", {"id": eid}),
            "scenario": ("/api/drills/scenarios/delete", {"id": eid}),
            "session": ("/api/drills/sessions/delete", {"session_id": eid}),
        }[entity]
        return backend.sim_post(route[0], route[1])

    @mcp.tool(
        name="polar_drill_start_session",
        title="[高危控机] 一键并发开考多学员分组演练",
        annotations=_ann("[高危控机] 一键并发开考多学员分组演练", read_only=False, destructive=True),
        meta=_meta("polar_drill", "high_risk_control"),
    )
    def polar_drill_start_session(
        scenario_id: str,
        group_ids: list[str],
        duration_minutes: Optional[int] = None,
        title: Optional[str] = None,
        auto_start_clock: bool = True,
    ) -> dict[str, Any]:
        """[高危控机] 按指定考题与小组并发拉起模型、注入极端气象与设备故障并启动演练自动打分（若已有进行中场次会先自动收尾）。"""
        if not scenario_id or not str(scenario_id).strip():
            raise ValueError("scenario_id 不能为空。")
        if not group_ids:
            raise ValueError("请至少提供一个参演小组 ID。")
        body: dict[str, Any] = {
            "scenario_id": str(scenario_id).strip(),
            "group_ids": [str(g).strip() for g in group_ids if str(g).strip()],
            "auto_start_clock": bool(auto_start_clock),
        }
        if duration_minutes is not None:
            body["duration_minutes"] = max(1, int(duration_minutes))
        if title and str(title).strip():
            body["title"] = str(title).strip()
        res = backend.sim_post("/api/drills/sessions/start", body, timeout=30.0)
        return {
            "session": res.get("session") if isinstance(res, dict) else res,
            "summary": res.get("summary") if isinstance(res, dict) else None,
        }

    @mcp.tool(
        name="polar_drill_finish_session",
        title="[高危控机] 演练收卷评分并清理考题故障",
        annotations=_ann("[高危控机] 演练收卷评分并清理考题故障", read_only=False, destructive=True),
        meta=_meta("polar_drill", "high_risk_control"),
    )
    def polar_drill_finish_session(
        session_id: Optional[str] = None,
        pause_clock: bool = True,
    ) -> dict[str, Any]:
        """[高危控机] 结束当前或指定演练场次、锁定百分制排名成绩单，并在 pause_clock=True 时暂停时钟并清理考题注入故障。"""
        body: dict[str, Any] = {"pause_clock": bool(pause_clock)}
        if session_id:
            body["session_id"] = str(session_id).strip()
        res = backend.sim_post("/api/drills/sessions/finish", body, timeout=20.0)
        return {
            "session": res.get("session") if isinstance(res, dict) else res,
            "summary": res.get("summary") if isinstance(res, dict) else None,
        }

    # =========================================================================
    # 模块三：学员端联调、手动调控、新能源闭环与演练接入（polar_trainee_*）
    # =========================================================================

    @mcp.tool(
        name="polar_trainee_get_status",
        title="[只读] 查询学员端接收态与联调诊断",
        annotations=_ann("[只读] 查询学员端接收态与联调诊断", read_only=True, idempotent=True),
        meta=_meta("polar_trainee", "read_only"),
    )
    def polar_trainee_get_status(model_id: Optional[str] = None) -> dict[str, Any]:
        """[只读] 查询学员端(:18720)模型清单、实时数据接收状态、绑定教员地址及通信延迟联调诊断。"""
        query = {"model": model_id} if model_id else None
        res_map = backend.run_parallel(
            {
                "models": lambda: backend.trainee_get("/api/models"),
                "recv": lambda: backend.trainee_get("/api/trainee/receive-state", query=query),
                "diag": lambda: backend.trainee_get("/api/trainee/diagnostics", query=query),
            }
        )
        for key in ("models", "recv", "diag"):
            if res_map[key][1] is not None:
                raise res_map[key][1]
        return {
            "trainee_url": backend.trainee_url,
            "models": res_map["models"][0],
            "receive_state": res_map["recv"][0],
            "diagnostics": res_map["diag"][0],
        }

    @mcp.tool(
        name="polar_trainee_get_renewable_state",
        title="[只读] 查询学员端新能源控制状态与优化方案",
        annotations=_ann("[只读] 查询学员端新能源控制状态与优化方案", read_only=True, idempotent=True),
        meta=_meta("polar_trainee", "read_only"),
    )
    def polar_trainee_get_renewable_state(trainee_model_id: Optional[str] = None) -> dict[str, Any]:
        """[只读] 读取学员端新能源控制模块的开/闭环模式、实时运行态、策略目标表与关键统计指标（自动去除超长趋势点阵）。"""
        q: dict[str, Any] = {"trend": 0}
        if trainee_model_id:
            q["model"] = str(trainee_model_id).strip()
        res = backend.trainee_get("/api/trainee/renewable-control", query=q)
        if isinstance(res, dict):
            return {k: v for k, v in res.items() if not str(k).startswith("trend")}
        return {"result": res}

    @mcp.tool(
        name="polar_trainee_get_drill_status",
        title="[只读] 学员端自动发现演练与本组四项得分",
        annotations=_ann("[只读] 学员端自动发现演练与本组四项得分", read_only=True, idempotent=True),
        meta=_meta("polar_trainee", "read_only"),
    )
    def polar_trainee_get_drill_status(
        teacher_hub: Optional[str] = None,
        trainee_model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[只读] 查询学员端自动发现的教员演练场次、考题内容、本组四维考核得分与同场排名。"""
        q: dict[str, Any] = {}
        if teacher_hub:
            q["teacher_hub"] = str(teacher_hub).strip()
        if trainee_model_id:
            q["model"] = str(trainee_model_id).strip()
        return backend.trainee_get("/api/trainee/drills/status", query=q, timeout=10.0)

    @mcp.tool(
        name="polar_trainee_initialize_model",
        title="[高危写操作] 初始化学员本地模型（覆盖本地定义）",
        annotations=_ann("[高危写操作] 初始化学员本地模型（覆盖本地定义）", read_only=False, destructive=True),
        meta=_meta("polar_trainee", "high_risk_control"),
    )
    def polar_trainee_initialize_model(
        teacher_model_url: str,
        trainee_model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[高危写操作] 从指定教员模型子服务地址拉取电网定义与接线图并覆盖当前学员本地模型。"""
        link = str(teacher_model_url or "").strip()
        if not link:
            raise ValueError("必须提供 teacher_model_url（如 http://127.0.0.1:18716）。")
        body: dict[str, Any] = {"link": link}
        if trainee_model_id:
            body["model"] = str(trainee_model_id).strip()
        return backend.trainee_post("/api/trainee/model-initialize", body, timeout=25.0)

    @mcp.tool(
        name="polar_trainee_set_receive",
        title="[高危控机] 启停学员端实时数据接收",
        annotations=_ann("[高危控机] 启停学员端实时数据接收", read_only=False, destructive=True),
        meta=_meta("polar_trainee", "high_risk_control"),
    )
    def polar_trainee_set_receive(
        active: bool,
        teacher_model_url: Optional[str] = None,
        trainee_model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[高危控机] 启动或停止学员端与教员模型子服务的实时量测数据同步接收链路。"""
        body: dict[str, Any] = {"active": bool(active)}
        if teacher_model_url:
            body["link"] = str(teacher_model_url).strip()
        if trainee_model_id:
            body["model"] = str(trainee_model_id).strip()
        return backend.trainee_post("/api/trainee/receive", body, timeout=15.0)

    @mcp.tool(
        name="polar_trainee_send_commands",
        title="[高危控机] 学员端向教员端下发遥控(YK)/遥调(YT)指令",
        annotations=_ann("[高危控机] 学员端向教员端下发遥控(YK)/遥调(YT)指令", read_only=False, destructive=True),
        meta=_meta("polar_trainee", "high_risk_control"),
    )
    def polar_trainee_send_commands(
        yk_names: Optional[list[str]] = None,
        yk_values: Optional[list[float]] = None,
        yt_names: Optional[list[str]] = None,
        yt_values: Optional[list[float]] = None,
        trainee_model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[高危控机] 通过学员端通道向已连接的教员端模型下发遥控(YK)与遥调(YT)控制指令并返回回执。"""
        yk_n = list(yk_names or [])
        yk_v = list(yk_values or [])
        yt_n = list(yt_names or [])
        yt_v = list(yt_values or [])
        if len(yk_n) != len(yk_v) or len(yt_n) != len(yt_v):
            raise ValueError("遥控或遥调的名称列表与数值列表长度必须一致。")
        if not yk_n and not yt_n:
            raise ValueError("请至少提供一条遥控或遥调指令。")
        body: dict[str, Any] = {
            "yk_names": yk_n,
            "yk_values": yk_v,
            "yt_names": yt_n,
            "yt_values": yt_v,
        }
        if trainee_model_id:
            body["model"] = str(trainee_model_id).strip()
        return backend.trainee_post("/api/trainee/commands", body, timeout=15.0)

    @mcp.tool(
        name="polar_trainee_control_renewable",
        title="[高危控机] 操控学员端新能源开/闭环控制与调参",
        annotations=_ann("[高危控机] 操控学员端新能源开/闭环控制与调参", read_only=False, destructive=True),
        meta=_meta("polar_trainee", "high_risk_control"),
    )
    def polar_trainee_control_renewable(
        action: Literal["set_loop_mode", "run_once", "start", "stop", "update_settings"],
        loop_mode: Optional[Literal["open_loop", "closed_loop"]] = None,
        settings: Optional[dict[str, Any]] = None,
        trainee_model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[高危控机] 操控学员端新能源智能优化控制器：切开/闭环(closed_loop 会自动周期向教员端发真实控机指令)、单次计算、启停实时控制或修改策略参数。"""
        body: dict[str, Any] = {"action": action}
        if trainee_model_id:
            body["model"] = str(trainee_model_id).strip()
        if action == "set_loop_mode":
            if loop_mode not in {"open_loop", "closed_loop"}:
                raise ValueError("set_loop_mode 时必须指定 loop_mode 为 'open_loop' 或 'closed_loop'。")
            body["loop_mode"] = loop_mode
        elif action == "update_settings":
            if not isinstance(settings, dict) or not settings:
                raise ValueError("update_settings 时必须提供非空 settings 字典。")
            body["settings"] = settings

        res = backend.trainee_post("/api/trainee/renewable-control", body, query={"trend": 0}, timeout=20.0)
        if isinstance(res, dict):
            return {k: v for k, v in res.items() if not str(k).startswith("trend")}
        return {"result": res}

    @mcp.tool(
        name="polar_trainee_join_drill",
        title="[高危控机] 学员端一键接入指定分组演练",
        annotations=_ann("[高危控机] 学员端一键接入指定分组演练", read_only=False, destructive=True),
        meta=_meta("polar_trainee", "high_risk_control"),
    )
    def polar_trainee_join_drill(
        group_id: str,
        teacher_hub: Optional[str] = None,
        trainee_model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[高危控机] 按指定演练小组 ID 一键拉取覆盖模型定义、切换接收目标并进入演练联调态（失败自动回滚）。"""
        gid = str(group_id or "").strip()
        if not gid:
            raise ValueError("一键接入演练时必须提供 group_id。")
        body: dict[str, Any] = {"group_id": gid}
        if teacher_hub:
            body["teacher_hub"] = str(teacher_hub).strip()
        if trainee_model_id:
            body["model"] = str(trainee_model_id).strip()
        return backend.trainee_post("/api/trainee/drills/join", body, timeout=25.0)

    # =========================================================================
    # 模块四：IEC 104 外部主站联动（polar_scada104_*）
    # =========================================================================

    @mcp.tool(
        name="polar_scada104_get_status",
        title="[只读] 查询 IEC 104 通道状态、点表与通信报文",
        annotations=_ann("[只读] 查询 IEC 104 通道状态、点表与通信报文", read_only=True, idempotent=True),
        meta=_meta("polar_scada104", "read_only"),
    )
    def polar_scada104_get_status(
        view: Literal["status", "points", "logs"] = "status",
        model_id: Optional[str] = None,
        kind: Literal["yc", "yx", "yk", "yt"] = "yc",
        limit: int = 50,
    ) -> dict[str, Any]:
        """[只读] 查询指定电网模型专属 IEC 104 联动服务进程状态、RTU/通道配置、四遥点表或通信报文日志。"""
        q: dict[str, Any] = {}
        if model_id:
            q["model"] = str(model_id).strip()
        max_n = max(1, min(200, int(limit)))

        if view == "status":
            res_map = backend.run_parallel(
                {
                    "service": lambda: backend.sim_get("/api/simulator104/service", query=q),
                    "status": lambda: backend.sim_get("/api/simulator104/status", query=q),
                }
            )
            for key in ("service", "status"):
                if res_map[key][1] is not None:
                    raise res_map[key][1]
            return {"model_id": model_id, "service": res_map["service"][0], "status": res_map["status"][0]}

        # points / logs 需要传入 rtu_id：先从 service 摘要解析出目标模型绑定的 rtu_id
        svc = backend.sim_get("/api/simulator104/service", query=q)
        rtu_id = svc.get("rtu_id") if isinstance(svc, dict) else None
        if rtu_id is None and isinstance(svc, dict):
            rtus = svc.get("rtus") if isinstance(svc.get("rtus"), list) else []
            if rtus and isinstance(rtus[0], dict):
                rtu_id = rtus[0].get("rtu_id")
        if rtu_id is None:
            return {"model_id": model_id, "rtu_id": None, "items": [], "note": "该模型尚未绑定 IEC 104 RTU 通道"}

        if view == "points":
            pts = backend.sim_get("/api/simulator104/points", query={"rtu_id": int(rtu_id), "kind": kind})
            if isinstance(pts, dict):
                out = dict(pts)
                for k in ("points", "items"):
                    if isinstance(out.get(k), list):
                        out["total"] = len(out[k])
                        out[k] = out[k][:max_n]
                return out
            return {"rtu_id": int(rtu_id), "points": pts}
        return backend.sim_get("/api/simulator104/logs", query={"rtu_id": int(rtu_id), "limit": max_n})

    @mcp.tool(
        name="polar_scada104_control_process",
        title="[高危控机] 启停或重启 IEC 104 通道进程",
        annotations=_ann("[高危控机] 启停或重启 IEC 104 通道进程", read_only=False, destructive=True),
        meta=_meta("polar_scada104", "high_risk_control"),
    )
    def polar_scada104_control_process(
        action: Literal["start", "stop", "restart"],
        model_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """[高危控机] 启动、停止或重启指定电网模型绑定的 IEC 104 通信进程（停止/重启会短暂断开外部 SCADA 主站连接）。"""
        body: dict[str, Any] = {"action": action, "scope": "single"}
        if model_id:
            body["model"] = str(model_id).strip()
        return backend.sim_post("/api/simulator104/service/process", body, timeout=20.0)

    # =========================================================================
    # 标准 MCP Resources（resources/list & resources/read）
    # =========================================================================

    @mcp.resource("polar://status/overview")
    def resource_status_overview() -> str:
        """极地微电网教员端与学员端实时状态总览（JSON）。"""
        return json.dumps(polar_sim_health_overview(), ensure_ascii=False, indent=2)

    @mcp.resource("polar://models")
    def resource_models() -> str:
        """教员端全部电网模型目录与子服务端口（JSON）。"""
        return json.dumps(polar_sim_list_models(), ensure_ascii=False, indent=2)

    @mcp.resource("polar://drills/overview")
    def resource_drills_overview() -> str:
        """多学员分组演练考题库、分组在线联调态与成绩单总览（JSON）。"""
        return json.dumps(polar_drill_get_overview(session_limit=10), ensure_ascii=False, indent=2)

    @mcp.resource("polar://manual/guide")
    def resource_manual_guide() -> str:
        """极地微电网仿真与智能调控系统 MCP 工具分级与操作指南（Markdown）。"""
        return (
            "# 极地微电网仿真与智能调控系统 · MCP 操作指南\n\n"
            f"- 教员端控制面：`{backend.simulator_url}`（说明书：`{backend.simulator_url}/manual`）\n"
            f"- 学员端调控台：`{backend.trainee_url}`（说明书：`{backend.trainee_url}/manual`）\n\n"
            "## 模块前缀与安全分级\n"
            "- `polar_sim_*`：教员端模型集群、实时快照、量测日志、时钟、天气工况、故障注入与遥控遥调\n"
            "- `polar_drill_*`：多学员分组演练、自动打分与成绩单导出\n"
            "- `polar_trainee_*`：学员端联调、人工控机、新能源闭环优化与演练接入\n"
            "- `polar_scada104_*`：IEC 104 外部主站通道与四遥联动\n\n"
            "凡标注 `[高危控机]`、`[高危写操作]`、`[高危删除]` 且 `destructiveHint=true` 的工具，"
            "执行前应确认目标模型与业务意图。\n"
        )

    # =========================================================================
    # 标准 MCP Prompts（prompts/list & prompts/get）
    # =========================================================================

    @mcp.prompt()
    def diagnose_microgrid(model_id: str = "秦岭站") -> str:
        """系统化巡检指定极地微电网模型的潮流收敛、供电安全、储能 SOC 与越限告警。"""
        return (
            f"请你作为极地微电网运行值班专家，对模型「{model_id}」执行全面只读诊断：\n"
            f"1. 调用 `polar_sim_get_snapshot(model_id='{model_id}')` 获取时钟、潮流收敛、风光柴储氢功率与近期日志；\n"
            f"2. 调用 `polar_sim_query_measurements(model_id='{model_id}', only_alarms=True)` 与 "
            f"`polar_sim_get_logs(model_id='{model_id}', only_alarms=True)` 排查越限告警；\n"
            f"3. 汇总供电连续性、弃电、储能 SOC 与氢罐压力，并给出可执行的调度建议（涉及高危控机先向值班员确认）。"
        )

    @mcp.prompt()
    def run_polar_drill(scenario_keyword: str = "暴风雪", duration_minutes: int = 30) -> str:
        """作为教员组织一场极地微电网多学员分组演练与自动打分。"""
        return (
            f"请你作为极地微电网教员，组织一场持续 {duration_minutes} 分钟的「{scenario_keyword}」多学员分组演练：\n"
            "1. 先调用 `polar_drill_get_overview()` 获取考题库和学员分组列表；\n"
            f"2. 匹配包含「{scenario_keyword}」的考题，经确认后调用高危控机工具 `polar_drill_start_session` 开考；\n"
            "3. 演练过程中用 `polar_drill_sample_session` 跟踪各组在线闭环态、恢复供电耗时、越限次数、弃风弃光率与耗油量；\n"
            "4. 结束后经确认调用 `polar_drill_finish_session` 收卷并结合 `polar_drill_export_report` 输出讲评报告。"
        )

    @mcp.prompt()
    def trainee_emergency_response(group_id: str = "") -> str:
        """作为学员调度员接入教员演练，启动新能源闭环控制或手动应急保供降油。"""
        target_hint = f"目标小组 `{group_id}`" if group_id else "当前活跃演练的对应小组"
        return (
            f"请你作为学员端调控员，接入{target_hint}并完成极地故障应急保供：\n"
            "1. 调用 `polar_trainee_get_drill_status()` 发现教员开考场次与考题天气/故障；\n"
            "2. 确认后调用 `polar_trainee_join_drill(group_id=...)` 一键完成模型初始化与实时接收；\n"
            "3. 调用 `polar_trainee_get_renewable_state()` 评估设备可调裕度，先 `run_once` 试算，确认后切 `closed_loop` 并 `start` 实时闭环控制；\n"
            "4. 持续关注本组四维得分，必要时通过 `polar_trainee_send_commands` 辅助人工调控。"
        )

    return mcp
