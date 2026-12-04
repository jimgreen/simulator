"""基于 DeepSeek 与 Agent Harness 的极地微电网实用化 AI 助手后端引擎。

核心构件（Agent Harness）：
1. 上下文感知（Context Grounding）：融合当前端角色（教员/学员）、激活模型、所在页面与语言；
2. 分级工具注册表（Tool Registry）：复用与 mcp_server 一致的命名与安全分级（只读 / 写操作 / 高危控机）；
3. Human-in-the-Loop 高危门控（Approval Gate）：凡命中审批策略的高危写/控机工具自动挂起，
   等待前端用户显式点击「确认执行」或「拒绝」后再恢复 Harness 多轮推理循环；
4. 多轮执行护栏（Loop Guardrails）：步数上限、结果裁剪防上下文爆炸、同参防死循环与完整 Trace 轨迹；
5. 本地无密钥兜底诊断（Local Smart Fallback）：未配置 DeepSeek API Key 时仍支持一键调用真实工具输出实时运行简报；
6. 脱敏配置持久化：支持环境变量 DEEPSEEK_API_KEY 或运行时配置文件，绝不向前端回传明文密钥。
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
SUPPORTED_DEEPSEEK_MODELS = ("deepseek-chat", "deepseek-reasoner")

# 与教员端演练考核一致的 5 档南极气象预设
ANTARCTIC_WEATHER_PRESETS: dict[str, dict[str, Any]] = {
    "blizzard_low_solar": {"label": "暴风雪低照", "wind_speed_mps": 27.0, "solar_irradiance_w_m2": 0.0, "air_temp_c": -36.0},
    "polar_night_calm": {"label": "极夜无风", "wind_speed_mps": 1.2, "solar_irradiance_w_m2": 0.0, "air_temp_c": -32.0},
    "normal_wind": {"label": "常规大风", "wind_speed_mps": 11.5, "solar_irradiance_w_m2": 260.0, "air_temp_c": -18.0},
    "polar_day_high_renewable": {"label": "极昼强风高照", "wind_speed_mps": 13.5, "solar_irradiance_w_m2": 680.0, "air_temp_c": -10.0},
    "cold_clear": {"label": "低温晴朗", "wind_speed_mps": 6.0, "solar_irradiance_w_m2": 480.0, "air_temp_c": -24.0},
}


def _mask_secret(secret: str) -> str:
    raw = str(secret or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "*" * len(raw)
    return f"{raw[:4]}****{raw[-4:]}"


def _truncate_json(value: Any, max_chars: int = 3600) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"... [已截断，原长 {len(text)} 字符]"


def _summarize_snapshot(model_id: str, snap: Mapping[str, Any], max_logs: int = 8) -> dict[str, Any]:
    """将模型子服务原始快照提炼为高信息密度诊断摘要。"""
    clock = snap.get("clock") if isinstance(snap.get("clock"), Mapping) else {}
    summary = snap.get("summary") if isinstance(snap.get("summary"), Mapping) else {}
    power = snap.get("power_summary") if isinstance(snap.get("power_summary"), Mapping) else {}
    flow = power.get("flowGroups") if isinstance(power.get("flowGroups"), Mapping) else {}
    curve = snap.get("curve_boundary") if isinstance(snap.get("curve_boundary"), Mapping) else {}
    compute = snap.get("compute") if isinstance(snap.get("compute"), Mapping) else {}
    result = snap.get("result") if isinstance(snap.get("result"), Mapping) else {}
    logs = snap.get("runtime_logs") if isinstance(snap.get("runtime_logs"), list) else []

    dead_islands = 0
    groups_brief: dict[str, Any] = {}
    for k, grp in flow.items():
        if isinstance(grp, Mapping):
            di = max(0, int(grp.get("deadIslandCount") or 0))
            dead_islands += di
            entry = {fk: grp[fk] for fk in ("power", "maxAvailablePower", "targetPower", "onlineCount", "deadIslandCount", "soc") if fk in grp and grp[fk] is not None}
            if entry:
                groups_brief[k] = entry

    return {
        "model_id": model_id,
        "clock": {
            "state": clock.get("state"),
            "time": clock.get("time"),
            "day": clock.get("day"),
            "speed": clock.get("speed"),
            "step_count": clock.get("step_count"),
            "simulation_mode": clock.get("simulation_mode"),
        },
        "compute": {
            "status": compute.get("status"),
            "converged": result.get("converged"),
            "alarm_count": summary.get("alarm_count"),
            "power_flow_alarm_count": summary.get("power_flow_alarm_count"),
            "measurement_alarm_count": summary.get("measurement_alarm_count"),
            "dead_island_count": dead_islands,
            "operating_warnings": (result.get("operating_warnings") or [])[:8] if isinstance(result.get("operating_warnings"), list) else [],
        },
        "power_summary": {
            "load_kw": power.get("load"),
            "wind_kw": power.get("wind"),
            "solar_kw": power.get("solar"),
            "diesel_kw": power.get("diesel"),
            "storage_kw": power.get("storage"),
            "soc_pct": power.get("soc"),
            "hydrogen_pressure_mpa": power.get("hydrogen_pressure"),
            "flow_groups": groups_brief,
        },
        "weather_boundary": {
            "wind_speed_mps": curve.get("wind_speed_mps", curve.get("wind_speed")),
            "solar_irradiance_w_m2": curve.get("solar_irradiance_w_m2", curve.get("irradiance")),
            "air_temp_c": curve.get("air_temp_c", curve.get("temperature")),
            "load_kw": curve.get("load_kw"),
        },
        "recent_logs": logs[-max(0, int(max_logs)):] if max_logs > 0 else [],
    }


@dataclass(frozen=True)
class HarnessToolSpec:
    """单个 Agent Harness 工具定义与风险元数据。"""

    name: str
    title: str
    description: str
    risk_level: str  # "read_only" | "write" | "high_risk_control"
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], dict[str, Any]], Any]
    suggested_page: str = ""

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class DeepSeekChatClient:
    """轻量零依赖 DeepSeek OpenAI 兼容 Chat Completions 客户端。"""

    def __init__(self, *, timeout: float = 60.0) -> None:
        self.timeout = max(5.0, float(timeout))
        self._tls = threading.local()

    def chat_completions(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        key = str(api_key or "").strip()
        if not key:
            raise ValueError("尚未配置 DeepSeek API Key")
        endpoint = f"{str(base_url or DEFAULT_DEEPSEEK_BASE_URL).rstrip('/')}/chat/completions"
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("DeepSeek Base URL 必须以 http:// 或 https:// 开头")

        body: dict[str, Any] = {
            "model": str(model or DEFAULT_DEEPSEEK_MODEL).strip() or DEFAULT_DEEPSEEK_MODEL,
            "messages": messages,
            "stream": False,
        }
        # deepseek-reasoner 不接受 temperature 参数时的兼容处理
        if body["model"] != "deepseek-reasoner":
            body["temperature"] = float(temperature)
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = Request(
            endpoint,
            data=raw,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Accept": "application/json",
                "Authorization": f"Bearer {key}",
            },
            method="POST",
        )
        # 尊重系统代理以访问公网 api.deepseek.com，使用线程局部 opener 支持 50+ 并发零争用
        opener = getattr(self._tls, "opener", None)
        if opener is None:
            opener = build_opener()
            self._tls.opener = opener
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                text = resp.read().decode("utf-8", errors="replace")
                return json.loads(text) if text.strip() else {}
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace") if exc.fp is not None else ""
            detail = err_body.strip() or str(exc.reason)
            try:
                parsed = json.loads(err_body)
                if isinstance(parsed, Mapping):
                    err_obj = parsed.get("error")
                    if isinstance(err_obj, Mapping) and err_obj.get("message"):
                        detail = str(err_obj["message"])
                    elif err_obj:
                        detail = str(err_obj)
            except Exception:
                pass
            raise RuntimeError(f"DeepSeek API 返回 HTTP {exc.code}：{detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"无法连接 DeepSeek API（{endpoint}）：{exc.reason}") from exc
        except TimeoutError as exc:
            raise RuntimeError(f"DeepSeek API 响应超时（>{self.timeout:.0f}s）") from exc


class PolarAiHarness:
    """面向教员端（simulator）与学员端（trainee）的 DeepSeek + Harness 智能体运行时。"""

    def __init__(
        self,
        *,
        role: str,
        self_base_url: str,
        runtime_root: Path,
        peer_base_url: Optional[str] = None,
        llm_client: Optional[DeepSeekChatClient] = None,
        local_http_fn: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.role = "trainee" if str(role).strip().lower() == "trainee" else "simulator"
        self.self_base_url = str(self_base_url or "").rstrip("/")
        self.peer_base_url = str(peer_base_url or "").rstrip("/")
        self.runtime_root = Path(runtime_root)
        self._config_file = self.runtime_root / "ai_assistant_config.json"
        self._local_tls = threading.local()
        self._local_http_fn = local_http_fn
        self._llm = llm_client or DeepSeekChatClient(timeout=65.0)
        self._lock = threading.RLock()
        self._max_sessions = 512
        self._approval_ttl_seconds = 7200.0

        # 持久化配置（环境变量为默认回退）
        self._config: dict[str, Any] = {
            "api_key": "",
            "base_url": os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL).strip() or DEFAULT_DEEPSEEK_BASE_URL,
            "model": os.environ.get("DEEPSEEK_MODEL", DEFAULT_DEEPSEEK_MODEL).strip() or DEFAULT_DEEPSEEK_MODEL,
            "approval_mode": "high_risk",  # "high_risk" | "all_writes"
            "max_steps": 8,
            "temperature": 0.2,
        }
        self._load_config()

        # 多人独立隔离：按 client_id / session_id 隔离会话、审批单与在途任务
        self._sessions: dict[str, dict[str, Any]] = {}
        self._approvals: dict[str, dict[str, Any]] = {}
        self._active_runs: dict[str, dict[str, Any]] = {}
        self._tools: dict[str, HarnessToolSpec] = {}
        self._register_tools()

    # ==================== 配置读取、脱敏与持久化 ====================

    def _effective_api_key(self) -> str:
        saved = str(self._config.get("api_key") or "").strip()
        if saved:
            return saved
        return str(os.environ.get("DEEPSEEK_API_KEY") or "").strip()

    def _load_config(self) -> None:
        try:
            if self._config_file.is_file():
                raw = json.loads(self._config_file.read_text(encoding="utf-8"))
                if isinstance(raw, Mapping):
                    for k in ("api_key", "base_url", "model", "approval_mode"):
                        if raw.get(k) is not None and str(raw.get(k)).strip():
                            self._config[k] = str(raw[k]).strip()
                    if raw.get("max_steps") is not None:
                        self._config["max_steps"] = max(2, min(12, int(raw["max_steps"])))
                    if raw.get("temperature") is not None:
                        self._config["temperature"] = max(0.0, min(1.5, float(raw["temperature"])))
        except Exception:
            pass

    def _save_config_locked(self) -> None:
        try:
            self._config_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._config_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._config, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._config_file)
        except Exception:
            pass

    def get_public_config(self) -> dict[str, Any]:
        with self._lock:
            eff_key = self._effective_api_key()
            key_source = "saved" if str(self._config.get("api_key") or "").strip() else ("env" if eff_key else "none")
            tools_meta = [
                {
                    "name": t.name,
                    "title": t.title,
                    "risk_level": t.risk_level,
                }
                for t in self._tools.values()
            ]
            return {
                "role": self.role,
                "configured": bool(eff_key),
                "api_key_masked": _mask_secret(eff_key),
                "api_key_source": key_source,
                "base_url": self._config["base_url"],
                "model": self._config["model"],
                "supported_models": list(SUPPORTED_DEEPSEEK_MODELS),
                "approval_mode": self._config["approval_mode"],
                "max_steps": self._config["max_steps"],
                "temperature": self._config["temperature"],
                "tool_count": len(tools_meta),
                "tools": tools_meta,
                "quick_actions": self._quick_actions(),
                "concurrency": {
                    "max_sessions": self._max_sessions,
                    "active_sessions": len(self._sessions),
                    "active_runs": len(self._active_runs),
                    "active_clients": len({str(s.get("client_id") or "") for s in self._sessions.values() if s.get("client_id")}),
                },
            }

    def update_config(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action") or "save").strip().lower()
        with self._lock:
            if payload.get("clear_api_key"):
                self._config["api_key"] = ""
            elif "api_key" in payload:
                new_key = str(payload.get("api_key") or "").strip()
                # 忽略脱敏回显占位符，避免覆盖已有真实密钥
                if new_key and "****" not in new_key:
                    self._config["api_key"] = new_key
            if "base_url" in payload and str(payload.get("base_url") or "").strip():
                url = str(payload["base_url"]).strip().rstrip("/")
                if not url.startswith(("http://", "https://")):
                    raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
                self._config["base_url"] = url
            if "model" in payload and str(payload.get("model") or "").strip():
                self._config["model"] = str(payload["model"]).strip()
            if "approval_mode" in payload:
                mode = str(payload.get("approval_mode") or "").strip()
                if mode in {"high_risk", "all_writes"}:
                    self._config["approval_mode"] = mode
            if "max_steps" in payload and payload.get("max_steps") is not None:
                self._config["max_steps"] = max(2, min(12, int(payload["max_steps"])))
            if "temperature" in payload and payload.get("temperature") is not None:
                self._config["temperature"] = max(0.0, min(1.5, float(payload["temperature"])))
            self._save_config_locked()
            pub = self.get_public_config()

        if action == "test":
            t0 = time.monotonic()
            resp = self._llm.chat_completions(
                api_key=self._effective_api_key(),
                base_url=self._config["base_url"],
                model=self._config["model"],
                messages=[{"role": "user", "content": "请仅回复 OK"}],
                tools=None,
                temperature=0.0,
            )
            elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
            msg = ((resp.get("choices") or [{}])[0].get("message") or {}) if isinstance(resp, Mapping) else {}
            pub["test_result"] = {
                "ok": True,
                "elapsed_ms": elapsed_ms,
                "model": resp.get("model") if isinstance(resp, Mapping) else self._config["model"],
                "reply": str(msg.get("content") or "OK").strip()[:120],
            }
        return pub

    def _quick_actions(self) -> list[dict[str, str]]:
        if self.role == "simulator":
            return [
                {"id": "sim_diagnose", "label": "巡检当前模型", "prompt": "请巡检当前选中模型的实时快照、潮流收敛状态、风光柴储氢出力与近期告警，并给出简洁运行诊断。"},
                {"id": "sim_alarms", "label": "排查越限告警", "prompt": "请查询当前模型的告警测点、已注入故障与运行告警日志，定位问题原因并给出处置建议。"},
                {"id": "sim_drills", "label": "查看演练进度", "prompt": "请查看当前多学员分组演练的考题、在线学员联调状态与最新排名得分情况。"},
                {"id": "sim_blizzard", "label": "暴风雪工况演练", "prompt": "请帮我检查当前模型状态，并准备向当前模型注入 30 分钟暴风雪低照气象工况（如需改时钟请先征求我确认）。"},
                {"id": "sim_controls", "label": "查可控点表", "prompt": "请列出当前模型对外开放的主要遥控(YK)与遥调(YT)可控点名称并分类归纳。"},
            ]
        return [
            {"id": "trn_diag", "label": "联调诊断", "prompt": "请检查当前学员端的教员连接状态、通信延迟、实时快照与告警情况，给出简洁联调诊断。"},
            {"id": "trn_renewable", "label": "分析新能源控制", "prompt": "请读取当前新能源控制状态、开/闭环模式与策略目标，分析当前弃电、储能 SOC 与柴发负荷情况并给出优化建议。"},
            {"id": "trn_drill", "label": "查演练与得分", "prompt": "请查看当前演练任务、考题气象与故障以及本组四项考核得分，指出当前主要扣分点与改进措施。"},
            {"id": "trn_run_once", "label": "试算优化方案", "prompt": "请先读取当前新能源状态，然后为我执行一次新能源单次优化试算（先向我确认后再执行控机动作）。"},
        ]

    # ==================== 本机后端 HTTP 访问（绕过代理） ====================

    def _local_json(
        self,
        base_url: str,
        path: str,
        *,
        method: str = "GET",
        query: Optional[Mapping[str, Any]] = None,
        payload: Optional[Mapping[str, Any]] = None,
        timeout: float = 12.0,
    ) -> Any:
        url = f"{base_url.rstrip('/')}{path}"
        if query:
            clean = {k: v for k, v in query.items() if v is not None and str(v) != ""}
            if clean:
                url = f"{url}&{urlencode(clean)}" if "?" in url else f"{url}?{urlencode(clean)}"
        if self._local_http_fn is not None:
            return self._local_http_fn(url, method=method, payload=payload, timeout=timeout)

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = Request(url, data=data, headers=headers, method=method.upper())
        opener = getattr(self._local_tls, "opener", None)
        if opener is None:
            opener = build_opener(ProxyHandler({}))
            self._local_tls.opener = opener
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except HTTPError as exc:
            err_txt = exc.read().decode("utf-8", errors="replace") if exc.fp is not None else str(exc.reason)
            try:
                obj = json.loads(err_txt)
                if isinstance(obj, Mapping) and obj.get("error"):
                    err_txt = str(obj["error"])
            except Exception:
                pass
            raise RuntimeError(f"后端 HTTP {exc.code}（{path}）：{err_txt}") from exc
        except URLError as exc:
            raise RuntimeError(f"连接本机服务失败（{url}）：{exc.reason}") from exc

    def _resolve_sim_model_url(self, model_id: Optional[str], ctx: Mapping[str, Any]) -> tuple[str, str]:
        cat = self._local_json(self.self_base_url, "/api/models", timeout=5.0)
        models = cat.get("models") if isinstance(cat, Mapping) and isinstance(cat.get("models"), list) else []
        if not models:
            raise RuntimeError("教员端当前没有可用模型")
        wanted = str(model_id or ctx.get("active_model") or "").strip()
        picked = None
        if wanted:
            picked = next((m for m in models if isinstance(m, Mapping) and (str(m.get("id") or "") == wanted or str(m.get("name") or "") == wanted)), None)
        if picked is None:
            picked = next(
                (m for m in models if isinstance(m, Mapping) and isinstance(m.get("service"), Mapping) and m["service"].get("state") == "running"),
                models[0],
            )
        mid = str(picked.get("id") or picked.get("name") or wanted)
        svc = picked.get("service") if isinstance(picked.get("service"), Mapping) else {}
        base_url = str(svc.get("base_url") or "").strip()
        if str(svc.get("state") or "") != "running" or not base_url:
            raise RuntimeError(f"模型「{mid}」尚未启动（状态：{svc.get('state', 'stopped')}），可先审批启动该模型子服务。")
        return mid, base_url.rstrip("/")

    # ==================== 工具注册（严格按角色隔离 + 风险分级） ====================

    def _add_tool(self, spec: HarnessToolSpec) -> None:
        self._tools[spec.name] = spec

    def _register_tools(self) -> None:
        if self.role == "simulator":
            self._register_simulator_tools()
        else:
            self._register_trainee_tools()

    def _register_simulator_tools(self) -> None:
        self._add_tool(HarnessToolSpec(
            name="polar_sim_list_models",
            title="查询模型集群列表",
            description="[只读] 列出教员端所有电网模型、子服务运行状态、端口与访问链接。",
            risk_level="read_only",
            parameters={"type": "object", "properties": {}},
            suggested_page="model",
            handler=lambda _a, _c: self._tool_sim_list_models(),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_get_snapshot",
            title="读取模型实时快照",
            description="[只读] 读取指定模型实时快照摘要（时钟、潮流收敛、告警、风光柴储氢功率、天气边界与近期日志）。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称，省略默认使用当前界面选中模型"},
                    "max_logs": {"type": "integer", "description": "返回日志条数，默认 8"},
                },
            },
            suggested_page="overview",
            handler=self._tool_sim_get_snapshot,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_query_measurements",
            title="检索实时量测与告警",
            description="[只读] 检索指定模型实时遥测(YC)/遥信(YX)测点，支持关键字和仅看越限告警过滤。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称（可选）"},
                    "keyword": {"type": "string", "description": "测点或设备名关键字"},
                    "only_alarms": {"type": "boolean", "description": "True 时仅返回越限/坏点告警测点"},
                    "limit": {"type": "integer", "description": "最大返回条数，默认 25"},
                },
            },
            suggested_page="measurements",
            handler=self._tool_sim_query_measurements,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_get_logs",
            title="查询运行与告警日志",
            description="[只读] 查询指定模型近期运行日志，可按关键字或仅看告警过滤。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称（可选）"},
                    "keyword": {"type": "string", "description": "过滤关键字"},
                    "only_alarms": {"type": "boolean", "description": "是否仅返回告警/错误日志"},
                    "limit": {"type": "integer", "description": "最大返回条数，默认 25"},
                },
            },
            suggested_page="logs",
            handler=self._tool_sim_get_logs,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_list_controls",
            title="查询可控 YK/YT 点名",
            description="[只读] 查询指定模型开放的遥控(YK)与遥调(YT)可控点名列表。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称（可选）"},
                    "keyword": {"type": "string", "description": "过滤关键字"},
                },
            },
            suggested_page="runtime",
            handler=self._tool_sim_list_controls,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_list_faults",
            title="查看当前注入故障",
            description="[只读] 查看指定模型当前已配置的设备故障与量测坏点故障列表。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"model_id": {"type": "string", "description": "模型名称（可选）"}},
            },
            suggested_page="runtime",
            handler=self._tool_sim_list_faults,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_drill_get_overview",
            title="查看分组演练总览",
            description="[只读] 获取演练考题库、学员小组在线闭环态、活跃场次及历史成绩单排名。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"session_limit": {"type": "integer", "description": "历史场次条数，默认 8"}},
            },
            suggested_page="drills",
            handler=lambda a, _c: self._local_json(self.self_base_url, "/api/drills/overview", query={"session_limit": max(1, min(30, int(a.get("session_limit") or 8)))}),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_scada104_get_status",
            title="查看 IEC 104 通道状态",
            description="[只读] 查询指定模型的 IEC 104 进程与通道状态。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"model_id": {"type": "string", "description": "模型名称（可选）"}},
            },
            suggested_page="scada104",
            handler=self._tool_scada104_status,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_inject_weather",
            title="注入南极气象工况",
            description="[写操作] 向指定模型注入 5 档南极预设或自定义气象工况（自动对齐采样网格）。",
            risk_level="write",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称（可选）"},
                    "preset": {"type": "string", "enum": list(ANTARCTIC_WEATHER_PRESETS.keys()), "description": "南极预设名称"},
                    "wind_speed_mps": {"type": "number", "description": "风速 m/s"},
                    "solar_irradiance_w_m2": {"type": "number", "description": "辐照 W/m²"},
                    "air_temp_c": {"type": "number", "description": "气温 °C"},
                    "duration_minutes": {"type": "integer", "description": "持续仿真分钟数，默认 30"},
                },
            },
            suggested_page="screen",
            handler=self._tool_sim_inject_weather,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_control_service",
            title="启停模型子服务",
            description="[高危控机] 启动或停止指定电网模型子服务进程。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称"},
                    "action": {"type": "string", "enum": ["start", "stop"]},
                },
                "required": ["model_id", "action"],
            },
            suggested_page="model",
            handler=lambda a, _c: self._local_json(
                self.self_base_url,
                "/api/simulator-services/start" if a.get("action") == "start" else "/api/simulator-services/stop",
                method="POST",
                payload={"model": str(a.get("model_id") or "").strip()},
                timeout=25.0,
            ),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_control_clock",
            title="控制仿真时钟",
            description="[高危控机] 启动、暂停、重置、调倍率或单步推进指定模型仿真时钟。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "description": "模型名称（可选）"},
                    "action": {"type": "string", "enum": ["start", "pause", "reset", "set_speed", "step"]},
                    "speed": {"type": "number", "description": "倍率（如 1 / 10 / 60）"},
                },
                "required": ["action"],
            },
            suggested_page="screen",
            handler=self._tool_sim_control_clock,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_set_faults",
            title="设置/清空设备与量测故障",
            description="[高危控机] 追加、替换或清空指定模型的设备故障或量测故障。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string"},
                    "fault_kind": {"type": "string", "enum": ["device", "measurement"]},
                    "action": {"type": "string", "enum": ["append", "replace", "clear"]},
                    "items": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["fault_kind", "action"],
            },
            suggested_page="runtime",
            handler=self._tool_sim_set_faults,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_sim_execute_controls",
            title="下发教员端遥控/遥调",
            description="[高危控机] 向教员模型子服务直接下发遥控(YK)与遥调(YT)指令。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "model_id": {"type": "string"},
                    "yk_names": {"type": "array", "items": {"type": "string"}},
                    "yk_values": {"type": "array", "items": {"type": "number"}},
                    "yt_names": {"type": "array", "items": {"type": "string"}},
                    "yt_values": {"type": "array", "items": {"type": "number"}},
                },
            },
            suggested_page="diagram",
            handler=self._tool_sim_execute_controls,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_drill_start_session",
            title="一键开考分组演练",
            description="[高危控机] 按指定考题与小组并发拉起模型并开考分组演练。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "scenario_id": {"type": "string"},
                    "group_ids": {"type": "array", "items": {"type": "string"}},
                    "duration_minutes": {"type": "integer"},
                    "title": {"type": "string"},
                },
                "required": ["scenario_id", "group_ids"],
            },
            suggested_page="drills",
            handler=lambda a, _c: self._local_json(
                self.self_base_url,
                "/api/drills/sessions/start",
                method="POST",
                payload={
                    "scenario_id": a["scenario_id"],
                    "group_ids": a["group_ids"],
                    **({"duration_minutes": int(a["duration_minutes"])} if a.get("duration_minutes") else {}),
                    **({"title": str(a["title"])} if a.get("title") else {}),
                    "auto_start_clock": True,
                },
                timeout=30.0,
            ),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_drill_finish_session",
            title="收卷评分结束演练",
            description="[高危控机] 结束当前在考演练、锁定百分制成绩单并清理考题注入故障。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "可选，省略则收卷当前活跃场次"},
                    "pause_clock": {"type": "boolean", "description": "是否同步暂停时钟并清考题故障，默认 True"},
                },
            },
            suggested_page="drills",
            handler=lambda a, _c: self._local_json(
                self.self_base_url,
                "/api/drills/sessions/finish",
                method="POST",
                payload={
                    **({"session_id": str(a["session_id"])} if a.get("session_id") else {}),
                    "pause_clock": bool(a.get("pause_clock", True)),
                },
                timeout=20.0,
            ),
        ))

    def _register_trainee_tools(self) -> None:
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_get_status",
            title="学员端联调状态与诊断",
            description="[只读] 查询学员端本地模型、实时接收态、绑定教员地址与通信延迟诊断。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"model_id": {"type": "string", "description": "学员本地模型名（可选）"}},
            },
            suggested_page="screen",
            handler=self._tool_trainee_status,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_get_snapshot",
            title="读取学员端实时快照",
            description="[只读] 读取学员端同步到的实时仿真快照、风光柴储氢功率、告警与量测摘要。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"model_id": {"type": "string"}},
            },
            suggested_page="overview",
            handler=self._tool_trainee_snapshot,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_get_renewable_state",
            title="查看新能源控制策略态",
            description="[只读] 查询学员端新能源控制开/闭环状态、设备优化目标与运行汇总。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"model_id": {"type": "string"}},
            },
            suggested_page="renewable",
            handler=self._tool_trainee_renewable_state,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_get_drill_status",
            title="查看演练考题与本组得分",
            description="[只读] 自动发现教员端开考场次、考题天气与故障及本组四维考核实时得分。",
            risk_level="read_only",
            parameters={
                "type": "object",
                "properties": {"teacher_hub": {"type": "string", "description": "教员台地址（可选）"}},
            },
            suggested_page="drills",
            handler=lambda a, c: self._local_json(
                self.self_base_url,
                "/api/trainee/drills/status",
                query={
                    **({"teacher_hub": a["teacher_hub"]} if a.get("teacher_hub") else {}),
                    **({"model": c.get("active_model")} if c.get("active_model") else {}),
                },
                timeout=10.0,
            ),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_set_receive",
            title="启停学员端实时接收",
            description="[高危控机] 启动或停止学员端与教员模型子服务的实时量测接收。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "active": {"type": "boolean"},
                    "teacher_model_url": {"type": "string"},
                },
                "required": ["active"],
            },
            suggested_page="screen",
            handler=lambda a, c: self._local_json(
                self.self_base_url,
                "/api/trainee/receive",
                method="POST",
                payload={
                    "active": bool(a.get("active")),
                    **({"link": str(a["teacher_model_url"])} if a.get("teacher_model_url") else {}),
                    **({"model": c.get("active_model")} if c.get("active_model") else {}),
                },
            ),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_send_commands",
            title="学员端下发遥控/遥调",
            description="[高危控机] 从学员端向教员端下发遥控(YK)与遥调(YT)控制指令。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "yk_names": {"type": "array", "items": {"type": "string"}},
                    "yk_values": {"type": "array", "items": {"type": "number"}},
                    "yt_names": {"type": "array", "items": {"type": "string"}},
                    "yt_values": {"type": "array", "items": {"type": "number"}},
                },
            },
            suggested_page="commands",
            handler=lambda a, c: self._local_json(
                self.self_base_url,
                "/api/trainee/commands",
                method="POST",
                payload={
                    "yk_names": list(a.get("yk_names") or []),
                    "yk_values": list(a.get("yk_values") or []),
                    "yt_names": list(a.get("yt_names") or []),
                    "yt_values": list(a.get("yt_values") or []),
                    **({"model": c.get("active_model")} if c.get("active_model") else {}),
                },
            ),
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_control_renewable",
            title="操控新能源开/闭环控制",
            description="[高危控机] 执行新能源控制动作：set_loop_mode(open_loop/closed_loop)、run_once、start、stop 或 update_settings。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["set_loop_mode", "run_once", "start", "stop", "update_settings"]},
                    "loop_mode": {"type": "string", "enum": ["open_loop", "closed_loop"]},
                    "settings": {"type": "object"},
                },
                "required": ["action"],
            },
            suggested_page="renewable",
            handler=self._tool_trainee_control_renewable,
        ))
        self._add_tool(HarnessToolSpec(
            name="polar_trainee_join_drill",
            title="一键接入分组演练",
            description="[高危控机] 按小组 ID 一键拉取模型定义、对齐并接入指定分组演练。",
            risk_level="high_risk_control",
            parameters={
                "type": "object",
                "properties": {
                    "group_id": {"type": "string"},
                    "teacher_hub": {"type": "string"},
                },
                "required": ["group_id"],
            },
            suggested_page="drills",
            handler=lambda a, c: self._local_json(
                self.self_base_url,
                "/api/trainee/drills/join",
                method="POST",
                payload={
                    "group_id": str(a.get("group_id") or "").strip(),
                    **({"teacher_hub": str(a["teacher_hub"])} if a.get("teacher_hub") else {}),
                    **({"model": c.get("active_model")} if c.get("active_model") else {}),
                },
                timeout=25.0,
            ),
        ))

    # ==================== 工具执行实现 ====================

    def _tool_sim_list_models(self) -> dict[str, Any]:
        cat = self._local_json(self.self_base_url, "/api/models", timeout=5.0)
        models = []
        for m in (cat.get("models") if isinstance(cat, Mapping) else []) or []:
            if not isinstance(m, Mapping):
                continue
            svc = m.get("service") if isinstance(m.get("service"), Mapping) else {}
            models.append({
                "id": m.get("id"),
                "state": svc.get("state"),
                "port": svc.get("port"),
                "base_url": svc.get("base_url"),
            })
        return {"count": len(models), "models": models}

    def _tool_sim_get_snapshot(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        max_logs = max(0, min(30, int(args.get("max_logs") or 8)))
        snap = self._local_json(
            base_url,
            "/api/snapshot",
            query={"lite": 1, "measurements": 0, "devices": 0, "device_states": 0, "commands": 0, "static_meta": 0, "log_limit": max(8, max_logs)},
        )
        return _summarize_snapshot(mid, snap if isinstance(snap, Mapping) else {}, max_logs=max_logs)

    def _tool_sim_query_measurements(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        data = self._local_json(base_url, "/api/measurements")
        raw_items: list[dict[str, Any]] = []
        if isinstance(data, Mapping):
            for k in ("measurements", "scada", "items"):
                v = data.get(k)
                if isinstance(v, list):
                    raw_items = [x for x in v if isinstance(x, dict)]
                    break
            if not raw_items and isinstance(data.get("measurements"), Mapping):
                sc = data["measurements"].get("scada")
                if isinstance(sc, list):
                    raw_items = [x for x in sc if isinstance(x, dict)]
        kw = str(args.get("keyword") or "").strip().lower()
        only_alarms = bool(args.get("only_alarms", False))
        limit = max(1, min(60, int(args.get("limit") or 25)))
        matched = []
        for item in raw_items:
            is_alarm = bool(item.get("alarm") or item.get("is_alarm") or item.get("out_of_limit") or item.get("valid") in (False, 0))
            if only_alarms and not is_alarm:
                continue
            hay = " ".join(str(item.get(k) or "") for k in ("name", "meas_name", "dev_name", "device", "label", "code")).lower()
            if kw and kw not in hay:
                continue
            matched.append({
                "name": item.get("name") or item.get("meas_name") or item.get("code"),
                "device": item.get("dev_name") or item.get("device"),
                "value": item.get("value", item.get("scada_value")),
                "unit": item.get("unit"),
                "alarm": is_alarm,
                "valid": item.get("valid", True),
            })
            if len(matched) >= limit:
                break
        return {"model_id": mid, "scanned": len(raw_items), "returned": len(matched), "items": matched}

    def _tool_sim_get_logs(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        limit = max(1, min(60, int(args.get("limit") or 25)))
        res = self._local_json(base_url, "/api/runtime-logs", query={"limit": max(limit, 80)})
        logs = res.get("logs") if isinstance(res, Mapping) and isinstance(res.get("logs"), list) else []
        kw = str(args.get("keyword") or "").strip().lower()
        only_alarms = bool(args.get("only_alarms", False))
        out = []
        for item in reversed(logs):
            if not isinstance(item, Mapping):
                continue
            level = str(item.get("level") or "").lower()
            if only_alarms and level not in {"warn", "warning", "error", "alarm"} and "告警" not in str(item.get("type") or ""):
                continue
            hay = " ".join(str(item.get(k) or "") for k in ("type", "target", "result", "message")).lower()
            if kw and kw not in hay:
                continue
            out.append(dict(item))
            if len(out) >= limit:
                break
        return {"model_id": mid, "returned": len(out), "logs": out}

    def _tool_sim_list_controls(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        res = self._local_json(base_url, "/api/external/controls/names")
        kw = str(args.get("keyword") or "").strip().lower()
        yk = list(res.get("yk_names") or []) if isinstance(res, Mapping) else []
        yt = list(res.get("yt_names") or []) if isinstance(res, Mapping) else []
        if kw:
            yk = [n for n in yk if kw in str(n).lower()]
            yt = [n for n in yt if kw in str(n).lower()]
        return {"model_id": mid, "yk_count": len(yk), "yt_count": len(yt), "yk_names": yk[:60], "yt_names": yt[:60]}

    def _tool_sim_list_faults(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        st = self._local_json(base_url, "/api/settings")
        return {
            "model_id": mid,
            "device_faults": st.get("device_faults", []) if isinstance(st, Mapping) else [],
            "measurement_faults": st.get("measurement_faults", []) if isinstance(st, Mapping) else [],
        }

    def _tool_scada104_status(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid = str(args.get("model_id") or ctx.get("active_model") or "").strip()
        q = {"model": mid} if mid else None
        return {
            "model_id": mid or None,
            "service": self._local_json(self.self_base_url, "/api/simulator104/service", query=q),
            "status": self._local_json(self.self_base_url, "/api/simulator104/status", query=q),
        }

    def _tool_sim_inject_weather(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        preset = str(args.get("preset") or "").strip()
        base = dict(ANTARCTIC_WEATHER_PRESETS[preset]) if preset in ANTARCTIC_WEATHER_PRESETS else {
            "label": "自定义气象",
            "wind_speed_mps": 10.0,
            "solar_irradiance_w_m2": 200.0,
            "air_temp_c": -20.0,
        }
        w_point = {
            "wind_speed_mps": float(args["wind_speed_mps"]) if args.get("wind_speed_mps") is not None else float(base["wind_speed_mps"]),
            "solar_irradiance_w_m2": float(args["solar_irradiance_w_m2"]) if args.get("solar_irradiance_w_m2") is not None else float(base["solar_irradiance_w_m2"]),
            "air_temp_c": float(args["air_temp_c"]) if args.get("air_temp_c") is not None else float(base["air_temp_c"]),
        }
        dur_min = max(1, int(args.get("duration_minutes") or 30))
        schema = self._local_json(base_url, "/api/external/realtime-inputs", method="GET", timeout=5.0)
        tp = schema.get("target_point") if isinstance(schema, Mapping) and isinstance(schema.get("target_point"), Mapping) else {}
        cc = schema.get("curve_contract") if isinstance(schema, Mapping) and isinstance(schema.get("curve_contract"), Mapping) else {}
        interval_s = max(1, int(cc.get("point_interval_seconds") or tp.get("point_interval_seconds") or 60))
        total_pts = int(cc.get("point_count") or 0)
        start_idx = int(tp.get("index")) if tp.get("index") is not None else -1
        req_pts = max(1, int(round((dur_min * 60.0) / interval_s)))
        if total_pts > 0 and start_idx >= 0:
            req_pts = min(req_pts, max(1, total_pts - start_idx))
        req_pts = min(req_pts, 3600)
        payload: dict[str, Any] = {
            "start_time": str(tp.get("time") or "00:00:00"),
            "point_count": req_pts,
            "point_interval_seconds": interval_s,
            "points": [{"weather": w_point} for _ in range(req_pts)],
        }
        if start_idx >= 0 and tp.get("day"):
            payload["start_day"] = int(tp["day"])
        res = self._local_json(base_url, "/api/external/realtime-inputs", method="POST", payload=payload)
        return {"model_id": mid, "label": base["label"], "weather": w_point, "point_count": req_pts, "response": res}

    def _tool_sim_control_clock(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        action = str(args.get("action") or "").strip().lower()
        if action == "step":
            res = self._local_json(base_url, "/api/step", method="POST", payload={})
            return {"model_id": mid, "action": "step", "clock": res.get("clock") if isinstance(res, Mapping) else res}
        body: dict[str, Any] = {"action": action}
        if args.get("speed") is not None:
            body["speed"] = float(args["speed"])
        res = self._local_json(base_url, "/api/clock", method="POST", payload=body)
        return {"model_id": mid, "action": action, "result": res}

    def _tool_sim_set_faults(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        kind = str(args.get("fault_kind") or "device")
        action = str(args.get("action") or "append")
        key = "device_faults" if kind == "device" else "measurement_faults"
        endpoint = "/api/device-faults" if kind == "device" else "/api/measurement-faults"
        if action == "clear":
            items: list[dict[str, Any]] = []
        elif action == "replace":
            items = [dict(x) for x in (args.get("items") or []) if isinstance(x, Mapping)]
        else:
            st = self._local_json(base_url, "/api/settings")
            cur = st.get(key) if isinstance(st, Mapping) and isinstance(st.get(key), list) else []
            items = [dict(x) for x in cur if isinstance(x, Mapping)] + [dict(x) for x in (args.get("items") or []) if isinstance(x, Mapping)]
        res = self._local_json(base_url, endpoint, method="POST", payload={"items": items})
        return {"model_id": mid, "fault_kind": kind, "action": action, "count": len(items), "result": res}

    def _tool_sim_execute_controls(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid, base_url = self._resolve_sim_model_url(args.get("model_id"), ctx)
        yk_n, yk_v = list(args.get("yk_names") or []), list(args.get("yk_values") or [])
        yt_n, yt_v = list(args.get("yt_names") or []), list(args.get("yt_values") or [])
        if len(yk_n) != len(yk_v) or len(yt_n) != len(yt_v):
            raise ValueError("遥控/遥调名称与数值列表长度不一致")
        if not yk_n and not yt_n:
            raise ValueError("请至少提供一条遥控或遥调指令")
        res = self._local_json(
            base_url,
            "/api/external/controls/execute",
            method="POST",
            payload={"yk_names": yk_n, "yk_values": yk_v, "yt_names": yt_n, "yt_values": yt_v},
        )
        return {"model_id": mid, "result": res}

    def _tool_trainee_status(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid = str(args.get("model_id") or ctx.get("active_model") or "").strip()
        q = {"model": mid} if mid else None
        return {
            "models": self._local_json(self.self_base_url, "/api/models"),
            "receive_state": self._local_json(self.self_base_url, "/api/trainee/receive-state", query=q),
            "diagnostics": self._local_json(self.self_base_url, "/api/trainee/diagnostics", query=q),
        }

    def _tool_trainee_snapshot(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid = str(args.get("model_id") or ctx.get("active_model") or "").strip()
        q: dict[str, Any] = {"lite": 1, "measurements": 0, "devices": 0, "device_states": 0, "commands": 0, "static_meta": 0, "log_limit": 10}
        if mid:
            q["model"] = mid
        snap = self._local_json(self.self_base_url, "/api/trainee/snapshot", query=q)
        return _summarize_snapshot(mid or "本地模型", snap if isinstance(snap, Mapping) else {}, max_logs=8)

    def _tool_trainee_renewable_state(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid = str(args.get("model_id") or ctx.get("active_model") or "").strip()
        q: dict[str, Any] = {"trend": 0}
        if mid:
            q["model"] = mid
        res = self._local_json(self.self_base_url, "/api/trainee/renewable-control", query=q)
        return {k: v for k, v in res.items() if not str(k).startswith("trend")} if isinstance(res, Mapping) else {"result": res}

    def _tool_trainee_control_renewable(self, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        mid = str(ctx.get("active_model") or "").strip()
        body: dict[str, Any] = {"action": str(args.get("action") or "")}
        if mid:
            body["model"] = mid
        if args.get("loop_mode"):
            body["loop_mode"] = str(args["loop_mode"])
        if isinstance(args.get("settings"), Mapping):
            body["settings"] = dict(args["settings"])
        res = self._local_json(self.self_base_url, "/api/trainee/renewable-control", method="POST", query={"trend": 0}, payload=body, timeout=20.0)
        return {k: v for k, v in res.items() if not str(k).startswith("trend")} if isinstance(res, Mapping) else {"result": res}

    # ==================== Harness 会话与核心循环引擎 ====================

    def _needs_approval(self, tool: HarnessToolSpec) -> bool:
        mode = str(self._config.get("approval_mode") or "high_risk")
        if tool.risk_level == "read_only":
            return False
        if mode == "all_writes":
            return True
        return tool.risk_level in {"high_risk_control", "high_risk_delete"}

    def _build_system_prompt(self, ctx: Mapping[str, Any], output_format: str = "markdown") -> str:
        role_label = "教员端（极地微电网模拟台）" if self.role == "simulator" else "学员端（极地微电网智能调控台）"
        active_model = str(ctx.get("active_model") or "未指定")
        active_page = str(ctx.get("active_page") or "screen")
        lang = str(ctx.get("lang") or "zh-CN")
        lang_hint = {"en-US": "English", "ru-RU": "Russian (Русский)"}.get(lang, "简体中文")
        fmt_hint = ""
        if str(output_format or "").strip().lower() == "html":
            fmt_hint = (
                "\n4. 【HTML 报告模式】操作员要求输出可在独立「结果」页直接渲染的交互式 HTML 工程报告。"
                "请先用 2~4 行简明结论概述核心发现，紧接着输出一个完整的 ```html\\n<!doctype html>...</html>\\n``` 代码块；"
                "页面需自包含简洁 CSS（优先使用常规清晰配色与表格/指标卡片，适配嵌入预览与打印），严禁依赖外网 CDN 资源。"
            )
        return (
            f"你是「极地微电网仿真与智能调控系统」内置的工程值班 AI 助手，当前运行于【{role_label}】。\n"
            f"用户当前界面上下文：激活模型=`{active_model}`，所在页面=`{active_page}`。\n"
            f"请始终使用 {lang_hint} 回复，风格精炼、专业、直接给出数据结论与可执行建议（禁止空话套话）。\n"
            "工作原则：\n"
            "1. 遇到状态查询、故障排查、告警定位、指标分析类问题，先主动调用只读工具拿实时数据，再基于真实数值下结论，绝不编造任何功率、SOC、电压或告警数；\n"
            "2. 涉及启停时钟、下发遥控/遥调、设置故障、开考/收卷、切闭环控机等高危动作时，直接发起对应工具调用，系统 Harness 会自动弹出审批卡片请操作员一键确认；\n"
            "3. 若工具执行返回错误，请解释具体原因并给出下一步可操作方案；若中途收到 `[操作员实时补充/修正]`，必须立即采纳新要求并融合到当前分析结论中。"
            f"{fmt_hint}"
        )

    def _prune_stale_state_locked(self) -> None:
        now = time.time()
        # 清理超时未决审批单
        expired_aids = [
            aid for aid, rec in self._approvals.items()
            if (now - float(rec.get("created_at") or 0.0)) > self._approval_ttl_seconds
        ]
        for aid in expired_aids:
            self._approvals.pop(aid, None)

        # 会话上限淘汰：绝不淘汰正在执行或仍有待审批单的会话，保障 10+ 人并行不冲突
        if len(self._sessions) > self._max_sessions:
            busy_sids = {str(r.get("session_id") or "") for r in self._active_runs.values()}
            busy_sids.update(str(a.get("session_id") or "") for a in self._approvals.values())
            candidates = [
                (k, float(v.get("updated_at") or 0.0))
                for k, v in self._sessions.items()
                if k not in busy_sids
            ]
            candidates.sort(key=lambda kv: kv[1])
            need_drop = len(self._sessions) - self._max_sessions
            for old_k, _ in candidates[:max(0, need_drop)]:
                self._sessions.pop(old_k, None)

    def _get_or_create_session(
        self,
        session_id: Optional[str],
        client_id: Optional[str] = None,
    ) -> tuple[str, str, dict[str, Any]]:
        req_sid = str(session_id or "").strip()
        cid = str(client_id or "").strip()
        with self._lock:
            self._prune_stale_state_locked()
            sess = self._sessions.get(req_sid) if req_sid else None
            # 严格租户隔离：若两个不同 client_id 撞上同一 session_id，强制派生新会话绝不串线
            if sess is not None and cid and sess.get("client_id") and sess.get("client_id") != cid:
                sess = None
                req_sid = ""

            if sess is None:
                sid = req_sid or f"ai-{uuid.uuid4().hex[:10]}"
                eff_cid = cid or f"anon-{sid}"
                sess = {
                    "id": sid,
                    "client_id": eff_cid,
                    "lock": threading.RLock(),
                    "messages": [],
                    "context": {},
                    "updated_at": time.time(),
                }
                self._sessions[sid] = sess
                self._prune_stale_state_locked()
            else:
                sid = str(sess["id"])
                if not sess.get("client_id"):
                    sess["client_id"] = cid or f"anon-{sid}"
                eff_cid = str(sess["client_id"])
            sess["updated_at"] = time.time()
            return sid, eff_cid, sess

    def reset_session(
        self,
        session_id: Optional[str] = None,
        client_id: Optional[str] = None,
    ) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        cid = str(client_id or "").strip()
        cleared_sids: list[str] = []
        with self._lock:
            if sid:
                sess = self._sessions.get(sid)
                if sess is not None:
                    if cid and sess.get("client_id") and sess.get("client_id") != cid:
                        raise PermissionError("无权重置其他操作员的会话")
                    self._sessions.pop(sid, None)
                    cleared_sids.append(sid)
                for aid in [k for k, v in self._approvals.items() if v.get("session_id") == sid]:
                    self._approvals.pop(aid, None)
                # 同步中止该会话仍在运行的任务
                for run in self._active_runs.values():
                    if run.get("session_id") == sid:
                        run["cancel_event"].set()
            elif cid:
                # 仅清理该操作员自己的全部会话与审批单，绝不影响其他在线用户
                own_sids = [k for k, v in self._sessions.items() if v.get("client_id") == cid]
                for k in own_sids:
                    self._sessions.pop(k, None)
                    cleared_sids.append(k)
                for aid in [k for k, v in self._approvals.items() if v.get("client_id") == cid]:
                    self._approvals.pop(aid, None)
                for run in self._active_runs.values():
                    if run.get("client_id") == cid:
                        run["cancel_event"].set()
            else:
                cleared_sids = list(self._sessions.keys())
                self._sessions.clear()
                self._approvals.clear()
                for run in self._active_runs.values():
                    run["cancel_event"].set()
        return {"ok": True, "cleared": sid or (f"client:{cid}" if cid else "all"), "cleared_count": len(cleared_sids)}

    def steer(
        self,
        *,
        text: str,
        req_id: Optional[str] = None,
        session_id: Optional[str] = None,
        client_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """向本操作员正在运行的 Harness 任务实时注入补充/修正指令（不干扰其他用户）。"""
        note = str(text or "").strip()
        if not note:
            raise ValueError("补充指令内容不能为空")
        rid = str(req_id or "").strip()
        sid = str(session_id or "").strip()
        cid = str(client_id or "").strip()

        with self._lock:
            target: Optional[dict[str, Any]] = None
            if rid:
                cand = self._active_runs.get(rid)
                if cand is not None:
                    if cid and cand.get("client_id") and cand.get("client_id") != cid:
                        raise PermissionError("无权向其他操作员的运行任务插入指令")
                    target = cand
            else:
                matches = [
                    r for r in self._active_runs.values()
                    if (not cid or r.get("client_id") == cid)
                    and (not sid or r.get("session_id") == sid)
                ]
                if matches:
                    matches.sort(key=lambda r: float(r.get("started_at") or 0.0), reverse=True)
                    target = matches[0]

            if target is None or target["cancel_event"].is_set():
                return {"ok": True, "injected": False, "req_id": rid or None}

            target["pending_steers"].append(note)
            return {
                "ok": True,
                "injected": True,
                "req_id": target["req_id"],
                "session_id": target["session_id"],
                "text": note,
                "pending_count": len(target["pending_steers"]),
            }

    def cancel(
        self,
        *,
        req_id: Optional[str] = None,
        session_id: Optional[str] = None,
        client_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """中止本操作员指定的在途 Harness 任务（按 req_id / session_id / client_id 严格隔离）。"""
        rid = str(req_id or "").strip()
        sid = str(session_id or "").strip()
        cid = str(client_id or "").strip()
        if not rid and not sid and not cid:
            return {"ok": True, "cancelled_req_ids": []}

        cancelled: list[str] = []
        with self._lock:
            if rid:
                run = self._active_runs.get(rid)
                if run is not None:
                    if cid and run.get("client_id") and run.get("client_id") != cid:
                        raise PermissionError("无权中止其他操作员的运行任务")
                    run["cancel_event"].set()
                    cancelled.append(rid)
            else:
                for k, run in self._active_runs.items():
                    if cid and run.get("client_id") != cid:
                        continue
                    if sid and run.get("session_id") != sid:
                        continue
                    run["cancel_event"].set()
                    cancelled.append(k)
        return {"ok": True, "cancelled_req_ids": cancelled}

    def _build_local_fallback_html(
        self,
        question: str,
        summary_rows: list[tuple[str, str]],
        bullets: list[str],
        traces: list[dict[str, Any]],
    ) -> str:
        """无 DeepSeek Key 时，基于实时采集数据拼装自包含 HTML 诊断简报供独立结果页渲染。"""
        from html import escape as _esc

        role_title = "教员端 · 极地微电网实时诊断简报" if self.role == "simulator" else "学员端 · 极地微电网智能调控诊断简报"
        kpi_html = "".join(
            f'<div class="kpi"><div class="kpi-k">{_esc(k)}</div><div class="kpi-v">{_esc(v)}</div></div>'
            for k, v in summary_rows[:6]
        )
        bullet_html = "".join(f"<li>{_esc(b)}</li>" for b in bullets)
        trace_rows = "".join(
            f"<tr><td>{_esc(str(t.get('title') or t.get('tool') or ''))}</td>"
            f"<td><code>{_esc(str(t.get('tool') or ''))}</code></td>"
            f"<td>{_esc(str(t.get('status') or ''))}</td>"
            f"<td>{_esc(str(t.get('elapsed_ms', 0)))} ms</td></tr>"
            for t in traces
        )
        return (
            "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            f"<title>{_esc(role_title)}</title>"
            "<style>"
            "body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;margin:0;padding:18px;line-height:1.6;}"
            ".hdr{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid rgba(128,128,128,.28);padding-bottom:10px;margin-bottom:14px;}"
            ".hdr h1{font-size:17px;margin:0;} .hdr .tag{font-size:12px;opacity:.75;}"
            ".qbox{padding:8px 12px;border-radius:8px;border:1px solid rgba(128,128,128,.28);margin-bottom:14px;font-size:13px;}"
            ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px;margin-bottom:14px;}"
            ".kpi{padding:10px 12px;border-radius:8px;border:1px solid rgba(128,128,128,.26);}"
            ".kpi-k{font-size:11px;opacity:.75;} .kpi-v{font-size:16px;font-weight:700;margin-top:3px;font-variant-numeric:tabular-nums;}"
            "h2{font-size:14px;margin:14px 0 8px;} ul{margin:0;padding-left:18px;font-size:13px;} li{margin:4px 0;}"
            "table{width:100%;border-collapse:collapse;font-size:12px;margin-top:6px;}"
            "th,td{padding:6px 8px;border:1px solid rgba(128,128,128,.25);text-align:left;vertical-align:middle;}"
            "th{font-weight:600;}"
            "</style></head><body>"
            f"<div class=\"hdr\"><h1>{_esc(role_title)}</h1><span class=\"tag\">Local Harness Read-Only</span></div>"
            f"<div class=\"qbox\"><strong>分析指令：</strong>{_esc(question)}</div>"
            f"<div class=\"kpis\">{kpi_html}</div>"
            f"<h2>实时诊断要点</h2><ul>{bullet_html}</ul>"
            "<h2>Harness 采集链路</h2><table><thead><tr><th>动作</th><th>工具名</th><th>状态</th><th>耗时</th></tr></thead>"
            f"<tbody>{trace_rows}</tbody></table>"
            "</body></html>"
        )

    def _local_fallback_reply(
        self,
        message: str,
        ctx: dict[str, Any],
        *,
        output_format: str = "markdown",
    ) -> dict[str, Any]:
        """当尚未配置 DeepSeek API Key 时，通过本地 Harness 直接调用真实只读工具输出即时诊断简报。"""
        text = str(message or "").strip()
        traces: list[dict[str, Any]] = []
        nav_pages: list[str] = []
        kpi_rows: list[tuple[str, str]] = []
        plain_bullets: list[str] = []

        def run_ro(tool_name: str, args: dict[str, Any]) -> Any:
            tool = self._tools.get(tool_name)
            if not tool:
                return None
            t0 = time.monotonic()
            try:
                res = tool.handler(args, ctx)
                traces.append({
                    "tool": tool.name,
                    "title": tool.title,
                    "risk_level": tool.risk_level,
                    "status": "ok",
                    "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                    "arguments": args,
                    "result": res,
                })
                if tool.suggested_page and tool.suggested_page not in nav_pages:
                    nav_pages.append(tool.suggested_page)
                return res
            except Exception as exc:
                traces.append({
                    "tool": tool.name,
                    "title": tool.title,
                    "risk_level": tool.risk_level,
                    "status": "error",
                    "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                    "arguments": args,
                    "error": str(exc),
                })
                return {"error": str(exc)}

        lines: list[str] = ["当前处于**本地只读诊断模式**（尚未配置 DeepSeek API Key，已直接通过 Harness 采集真实运行数据）：\n"]
        if self.role == "simulator":
            if any(k in text for k in ("演练", "成绩", "小组", "drill")):
                ov = run_ro("polar_drill_get_overview", {"session_limit": 5}) or {}
                s = ov.get("summary") if isinstance(ov, Mapping) else {}
                item = f"演练状态：`{'进行中' if s.get('active') else '待命'}` | 小组数：`{s.get('group_count', 0)}` | 在线学员：`{s.get('online_trainee_count', 0)}` | 考题数：`{s.get('scenario_count', 0)}`"
                lines.append(f"- {item}")
                plain_bullets.append(item.replace("`", ""))
                kpi_rows.extend([
                    ("演练状态", "进行中" if s.get("active") else "待命"),
                    ("小组数", str(s.get("group_count", 0))),
                    ("在线学员", str(s.get("online_trainee_count", 0))),
                    ("考题数", str(s.get("scenario_count", 0))),
                ])
            elif any(k in text for k in ("可控", "点表", "YK", "YT", "control")):
                ctrl = run_ro("polar_sim_list_controls", {}) or {}
                item = f"模型 `{ctrl.get('model_id', '--')}`：遥控(YK) `{ctrl.get('yk_count', 0)}` 个，遥调(YT) `{ctrl.get('yt_count', 0)}` 个。"
                lines.append(f"- {item}")
                plain_bullets.append(item.replace("`", ""))
                kpi_rows.extend([
                    ("模型", str(ctrl.get("model_id", "--"))),
                    ("遥控 YK", str(ctrl.get("yk_count", 0))),
                    ("遥调 YT", str(ctrl.get("yt_count", 0))),
                ])
            else:
                models = run_ro("polar_sim_list_models", {}) or {}
                running = [m["id"] for m in (models.get("models") or []) if m.get("state") == "running"]
                item1 = f"教员端模型总数：`{models.get('count', 0)}`，运行中：`{', '.join(running) if running else '无'}`"
                lines.append(f"- {item1}")
                plain_bullets.append(item1.replace("`", ""))
                kpi_rows.append(("运行中模型", f"{len(running)} / {models.get('count', 0)}"))
                snap = run_ro("polar_sim_get_snapshot", {}) or {}
                if not snap.get("error"):
                    pw = snap.get("power_summary") or {}
                    cp = snap.get("compute") or {}
                    ck = snap.get("clock") or {}
                    item2 = (
                        f"模型 `{snap.get('model_id')}` 时钟：`{ck.get('time', '--')}` (`{ck.get('state', '--')}`, x{ck.get('speed', 1)}) | "
                        f"潮流收敛：`{cp.get('converged')}` | 告警数：`{cp.get('alarm_count', 0)}` | 死岛：`{cp.get('dead_island_count', 0)}`"
                    )
                    item3 = (
                        f"功率总览：负荷 `{pw.get('load_kw', '--')} kW`，风电 `{pw.get('wind_kw', '--')} kW`，光伏 `{pw.get('solar_kw', '--')} kW`，"
                        f"柴发 `{pw.get('diesel_kw', '--')} kW`，储能 SOC `{pw.get('soc_pct', '--')}%`"
                    )
                    lines.append(f"- {item2}")
                    lines.append(f"- {item3}")
                    plain_bullets.extend([item2.replace("`", ""), item3.replace("`", "")])
                    kpi_rows.extend([
                        ("当前模型", str(snap.get("model_id") or "--")),
                        ("仿真时钟", str(ck.get("time") or "--")),
                        ("总负荷", f"{pw.get('load_kw', '--')} kW"),
                        ("储能 SOC", f"{pw.get('soc_pct', '--')}%"),
                        ("告警数", str(cp.get("alarm_count", 0))),
                    ])
                if any(k in text for k in ("告警", "越限", "故障", "alarm", "fault")):
                    al = run_ro("polar_sim_query_measurements", {"only_alarms": True, "limit": 15}) or {}
                    item4 = f"越限/异常测点数：`{al.get('returned', 0)}`"
                    fl = run_ro("polar_sim_list_faults", {}) or {}
                    item5 = f"当前注入故障：设备故障 `{len(fl.get('device_faults') or [])}` 项，量测故障 `{len(fl.get('measurement_faults') or [])}` 项"
                    lines.append(f"- {item4}")
                    lines.append(f"- {item5}")
                    plain_bullets.extend([item4.replace("`", ""), item5.replace("`", "")])
        else:
            st = run_ro("polar_trainee_get_status", {}) or {}
            recv = st.get("receive_state") if isinstance(st, Mapping) else {}
            item1 = f"学员端接收态：`{'接收中' if (recv or {}).get('active') else '未接收'}` | 上游地址：`{(recv or {}).get('teacher_api_base') or '--'}`"
            lines.append(f"- {item1}")
            plain_bullets.append(item1.replace("`", ""))
            kpi_rows.append(("接收状态", "接收中" if (recv or {}).get("active") else "未接收"))
            ren = run_ro("polar_trainee_get_renewable_state", {}) or {}
            if isinstance(ren, Mapping) and not ren.get("error"):
                mode_v = str(ren.get("loopMode") or ren.get("loop_mode") or "--")
                state_v = str(ren.get("runState") or ren.get("run_state") or "--")
                item2 = f"新能源控制：模式 `{mode_v}` | 运行态 `{state_v}`"
                lines.append(f"- {item2}")
                plain_bullets.append(item2.replace("`", ""))
                kpi_rows.extend([("控制模式", mode_v), ("运行态", state_v)])
            if any(k in text for k in ("演练", "得分", "考题", "drill")):
                dr = run_ro("polar_trainee_get_drill_status", {}) or {}
                active = dr.get("active_session") if isinstance(dr, Mapping) else None
                item3 = f"演练发现：`{active.get('title') if isinstance(active, Mapping) else '当前无进行中场次'}`"
                lines.append(f"- {item3}")
                plain_bullets.append(item3.replace("`", ""))
                kpi_rows.append(("演练场次", str(active.get("title") if isinstance(active, Mapping) else "无")))

        if str(output_format or "").strip().lower() == "html":
            html_doc = self._build_local_fallback_html(
                text,
                kpi_rows or [("模式", "本地只读诊断"), ("采集步数", str(len(traces)))],
                plain_bullets or ["已完成本地只读诊断采集。"],
                traces,
            )
            lines.append("\n```html\n" + html_doc + "\n```")

        lines.append("\n> 点击右上角 **「配置」** 填入 DeepSeek API Key（或设置环境变量 `DEEPSEEK_API_KEY`），即可解锁 DeepSeek 自由自然语言推理、多轮深度诊断与带高危审批的智能代操作。")
        return {
            "reply": "\n".join(lines),
            "reasoning": "",
            "trace": traces,
            "pending_approvals": [],
            "suggested_pages": nav_pages,
            "applied_steers": [],
            "status": "completed",
            "cancelled": False,
            "output_format": "html" if str(output_format or "").strip().lower() == "html" else "markdown",
            "mode": "local_fallback",
            "refresh_ui": False,
        }

    def chat(
        self,
        *,
        message: str,
        session_id: Optional[str] = None,
        client_id: Optional[str] = None,
        req_id: Optional[str] = None,
        output_format: str = "markdown",
        context: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        """执行一轮 DeepSeek + Harness 智能对话与多步工具调用循环（多人独立会话零阻塞）。"""
        user_text = str(message or "").strip()
        if not user_text:
            raise ValueError("请输入您想让 AI 助手处理的问题或指令。")

        eff_fmt = "html" if str(output_format or "").strip().lower() == "html" else "markdown"
        sid, eff_cid, sess = self._get_or_create_session(session_id, client_id)
        eff_rid = str(req_id or "").strip() or f"req-{uuid.uuid4().hex[:10]}"
        ctx = dict(context or {})

        with sess["lock"]:
            sess["context"] = ctx
            sess["updated_at"] = time.time()

        if not self._effective_api_key():
            fallback = self._local_fallback_reply(user_text, ctx, output_format=eff_fmt)
            fallback["session_id"] = sid
            fallback["client_id"] = eff_cid
            fallback["req_id"] = eff_rid
            return fallback

        with sess["lock"]:
            messages: list[dict[str, Any]] = list(sess["messages"])
            messages.append({"role": "user", "content": user_text})
            # 限制历史窗口防上下文膨胀（保留最近 24 条消息）
            if len(messages) > 24:
                messages = messages[-24:]
            sess["messages"] = messages

        return self._run_harness_loop(
            sid,
            eff_cid,
            eff_rid,
            sess,
            ctx,
            output_format=eff_fmt,
        )

    def approve(
        self,
        *,
        approval_id: str,
        decision: str,
        client_id: Optional[str] = None,
        req_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """处理用户对高危工具调用的审批决策（approve / reject）并恢复 Harness 续跑。"""
        aid = str(approval_id or "").strip()
        dec = str(decision or "").strip().lower()
        cid = str(client_id or "").strip()
        if dec not in {"approve", "reject"}:
            raise ValueError("decision 必须为 'approve' 或 'reject'")

        with self._lock:
            rec = self._approvals.get(aid)
            if rec is None:
                raise KeyError(f"审批单不存在或已过期：{aid}")
            if cid and rec.get("client_id") and rec.get("client_id") != cid:
                raise PermissionError("无权审批其他操作员提交的高危控机申请")
            self._approvals.pop(aid, None)
            sid = str(rec["session_id"])
            eff_cid = str(rec.get("client_id") or cid or f"anon-{sid}")
            sess = self._sessions.get(sid)
            if sess is None:
                raise KeyError(f"关联会话已重置：{sid}")

        with sess["lock"]:
            ctx = dict(sess.get("context") or {})

        tool_name = rec["tool_name"]
        tool_call_id = rec["tool_call_id"]
        tool_args = rec["arguments"]
        eff_fmt = str(rec.get("output_format") or "markdown")
        eff_rid = str(req_id or "").strip() or f"appr-run-{uuid.uuid4().hex[:8]}"
        tool = self._tools.get(tool_name)
        trace_item: dict[str, Any]
        refresh_ui = False
        suggested_pages: list[str] = []

        if dec == "reject":
            tool_output: Any = {"rejected_by_operator": True, "message": "操作员拒绝执行该高危操作，请给出替代建议或等待新指示。"}
            trace_item = {
                "tool": tool_name,
                "title": tool.title if tool else tool_name,
                "risk_level": tool.risk_level if tool else "high_risk_control",
                "status": "rejected",
                "elapsed_ms": 0.0,
                "arguments": tool_args,
                "result": tool_output,
            }
        else:
            if tool is None:
                raise RuntimeError(f"未知工具：{tool_name}")
            t0 = time.monotonic()
            try:
                tool_output = tool.handler(tool_args, ctx)
                refresh_ui = True
                if tool.suggested_page:
                    suggested_pages.append(tool.suggested_page)
                trace_item = {
                    "tool": tool.name,
                    "title": tool.title,
                    "risk_level": tool.risk_level,
                    "status": "approved_ok",
                    "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                    "arguments": tool_args,
                    "result": tool_output,
                }
            except Exception as exc:
                tool_output = {"error": str(exc)}
                trace_item = {
                    "tool": tool.name,
                    "title": tool.title,
                    "risk_level": tool.risk_level,
                    "status": "error",
                    "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                    "arguments": tool_args,
                    "error": str(exc),
                }

        with sess["lock"]:
            sess["messages"].append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": _truncate_json(tool_output),
            })

        return self._run_harness_loop(
            sid,
            eff_cid,
            eff_rid,
            sess,
            ctx,
            output_format=eff_fmt,
            initial_traces=[trace_item],
            initial_pages=suggested_pages,
            initial_refresh=refresh_ui,
        )

    def _drain_pending_steers(self, run_state: dict[str, Any], sess: dict[str, Any]) -> list[str]:
        """线程安全地提取该在途任务收到的实时插队补充指令，并写入当前会话消息。"""
        with self._lock:
            if not run_state["pending_steers"]:
                return []
            pulled = list(run_state["pending_steers"])
            run_state["pending_steers"].clear()
            run_state["applied_steers"].extend(pulled)
        with sess["lock"]:
            for note in pulled:
                sess["messages"].append({"role": "user", "content": f"[操作员实时补充/修正] {note}"})
        return pulled

    def _run_harness_loop(
        self,
        sid: str,
        client_id: str,
        req_id: str,
        sess: dict[str, Any],
        ctx: dict[str, Any],
        *,
        output_format: str = "markdown",
        initial_traces: Optional[list[dict[str, Any]]] = None,
        initial_pages: Optional[list[str]] = None,
        initial_refresh: bool = False,
    ) -> dict[str, Any]:
        traces: list[dict[str, Any]] = list(initial_traces or [])
        suggested_pages: list[str] = list(initial_pages or [])
        refresh_ui = bool(initial_refresh)
        reasoning_parts: list[str] = []
        seen_signatures: set[str] = set()
        eff_fmt = "html" if str(output_format or "").strip().lower() == "html" else "markdown"

        run_state: dict[str, Any] = {
            "req_id": req_id,
            "client_id": client_id,
            "session_id": sid,
            "cancel_event": threading.Event(),
            "pending_steers": [],
            "applied_steers": [],
            "started_at": time.time(),
        }

        with self._lock:
            api_key = self._effective_api_key()
            base_url = self._config["base_url"]
            model = self._config["model"]
            max_steps = int(self._config.get("max_steps") or 8)
            temperature = float(self._config.get("temperature") or 0.2)
            self._active_runs[req_id] = run_state

        tool_schemas = [t.to_openai_schema() for t in self._tools.values()]
        system_msg = {"role": "system", "content": self._build_system_prompt(ctx, output_format=eff_fmt)}

        def make_cancelled_resp() -> dict[str, Any]:
            with self._lock:
                steers_done = list(run_state["applied_steers"])
            return {
                "session_id": sid,
                "client_id": client_id,
                "req_id": req_id,
                "reply": "任务已由操作员中止。",
                "reasoning": "\n\n".join(reasoning_parts),
                "trace": traces,
                "pending_approvals": [],
                "suggested_pages": suggested_pages,
                "applied_steers": steers_done,
                "status": "cancelled",
                "cancelled": True,
                "output_format": eff_fmt,
                "mode": "deepseek",
                "model": model,
                "refresh_ui": refresh_ui,
            }

        final_reply = ""
        try:
            for _step in range(max_steps):
                if run_state["cancel_event"].is_set():
                    return make_cancelled_resp()

                self._drain_pending_steers(run_state, sess)

                with sess["lock"]:
                    req_messages = [system_msg] + list(sess["messages"])

                resp = self._llm.chat_completions(
                    api_key=api_key,
                    base_url=base_url,
                    model=model,
                    messages=req_messages,
                    tools=tool_schemas,
                    temperature=temperature,
                )

                if run_state["cancel_event"].is_set():
                    return make_cancelled_resp()

                choices = resp.get("choices") if isinstance(resp, Mapping) else None
                if not isinstance(choices, list) or not choices:
                    raise RuntimeError("DeepSeek 返回空 choices")
                msg = choices[0].get("message") if isinstance(choices[0], Mapping) else {}
                if not isinstance(msg, Mapping):
                    msg = {}

                content = str(msg.get("content") or "").strip()
                reasoning = str(msg.get("reasoning_content") or "").strip()
                if reasoning:
                    reasoning_parts.append(reasoning)
                tool_calls = msg.get("tool_calls") if isinstance(msg.get("tool_calls"), list) else []

                assistant_entry: dict[str, Any] = {"role": "assistant", "content": content}
                if tool_calls:
                    assistant_entry["tool_calls"] = tool_calls
                with sess["lock"]:
                    sess["messages"].append(assistant_entry)
                    sess["updated_at"] = time.time()

                if not tool_calls:
                    # 若在 LLM 生成最终答案期间收到了实时插队指令，立即吸收并续跑一轮
                    if self._drain_pending_steers(run_state, sess):
                        continue
                    final_reply = content
                    break

                # 逐个校验工具调用：只读/无需审批的立即执行；高危工具挂起审批
                pending_approvals: list[dict[str, Any]] = []
                for tc in tool_calls:
                    if run_state["cancel_event"].is_set():
                        return make_cancelled_resp()

                    tc_id = str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}")
                    fn_obj = tc.get("function") if isinstance(tc.get("function"), Mapping) else {}
                    t_name = str(fn_obj.get("name") or "").strip()
                    raw_args = fn_obj.get("arguments")
                    try:
                        t_args = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (dict(raw_args) if isinstance(raw_args, Mapping) else {})
                    except Exception:
                        t_args = {}

                    tool = self._tools.get(t_name)
                    if tool is None:
                        err_out = {"error": f"工具不存在或当前端角色无权限调用：{t_name}"}
                        traces.append({"tool": t_name, "title": t_name, "risk_level": "unknown", "status": "error", "elapsed_ms": 0.0, "arguments": t_args, "error": err_out["error"]})
                        with sess["lock"]:
                            sess["messages"].append({"role": "tool", "tool_call_id": tc_id, "content": _truncate_json(err_out)})
                        continue

                    if self._needs_approval(tool):
                        aid = f"appr-{uuid.uuid4().hex[:8]}"
                        record = {
                            "approval_id": aid,
                            "session_id": sid,
                            "client_id": client_id,
                            "output_format": eff_fmt,
                            "tool_call_id": tc_id,
                            "tool_name": tool.name,
                            "title": tool.title,
                            "description": tool.description,
                            "risk_level": tool.risk_level,
                            "arguments": t_args,
                            "created_at": time.time(),
                        }
                        with self._lock:
                            self._approvals[aid] = record
                        pending_approvals.append({
                            "approval_id": aid,
                            "tool_name": tool.name,
                            "title": tool.title,
                            "description": tool.description,
                            "risk_level": tool.risk_level,
                            "arguments": t_args,
                        })
                        traces.append({
                            "tool": tool.name,
                            "title": tool.title,
                            "risk_level": tool.risk_level,
                            "status": "pending_approval",
                            "elapsed_ms": 0.0,
                            "arguments": t_args,
                        })
                        continue

                    # 防同参死循环护栏
                    sig = f"{tool.name}:{json.dumps(t_args, sort_keys=True, ensure_ascii=False)}"
                    if sig in seen_signatures:
                        dup_out = {"warning": "本轮已执行过相同参数的只读查询，请直接基于已有结果汇总答复。"}
                        with sess["lock"]:
                            sess["messages"].append({"role": "tool", "tool_call_id": tc_id, "content": _truncate_json(dup_out)})
                        continue
                    seen_signatures.add(sig)

                    t0 = time.monotonic()
                    try:
                        t_res = tool.handler(t_args, ctx)
                        if tool.risk_level != "read_only":
                            refresh_ui = True
                        if tool.suggested_page and tool.suggested_page not in suggested_pages:
                            suggested_pages.append(tool.suggested_page)
                        traces.append({
                            "tool": tool.name,
                            "title": tool.title,
                            "risk_level": tool.risk_level,
                            "status": "ok",
                            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                            "arguments": t_args,
                            "result": t_res,
                        })
                        with sess["lock"]:
                            sess["messages"].append({"role": "tool", "tool_call_id": tc_id, "content": _truncate_json(t_res)})
                    except Exception as exc:
                        err_payload = {"error": str(exc)}
                        traces.append({
                            "tool": tool.name,
                            "title": tool.title,
                            "risk_level": tool.risk_level,
                            "status": "error",
                            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                            "arguments": t_args,
                            "error": str(exc),
                        })
                        with sess["lock"]:
                            sess["messages"].append({"role": "tool", "tool_call_id": tc_id, "content": _truncate_json(err_payload)})

                if run_state["cancel_event"].is_set():
                    return make_cancelled_resp()

                if pending_approvals:
                    with self._lock:
                        steers_done = list(run_state["applied_steers"])
                    return {
                        "session_id": sid,
                        "client_id": client_id,
                        "req_id": req_id,
                        "reply": content or "已规划以下高危控机/写操作，请核对参数后点击「确认执行」或「拒绝」：",
                        "reasoning": "\n\n".join(reasoning_parts),
                        "trace": traces,
                        "pending_approvals": pending_approvals,
                        "suggested_pages": suggested_pages,
                        "applied_steers": steers_done,
                        "status": "pending_approval",
                        "cancelled": False,
                        "output_format": eff_fmt,
                        "mode": "deepseek",
                        "model": model,
                        "refresh_ui": refresh_ui,
                    }
            else:
                final_reply = final_reply or "已达到单轮最大工具执行步数上限，请查看上方执行轨迹或补充下一步指令。"

            with self._lock:
                steers_done = list(run_state["applied_steers"])
            return {
                "session_id": sid,
                "client_id": client_id,
                "req_id": req_id,
                "reply": final_reply,
                "reasoning": "\n\n".join(reasoning_parts),
                "trace": traces,
                "pending_approvals": [],
                "suggested_pages": suggested_pages,
                "applied_steers": steers_done,
                "status": "completed",
                "cancelled": False,
                "output_format": eff_fmt,
                "mode": "deepseek",
                "model": model,
                "refresh_ui": refresh_ui,
            }
        finally:
            with self._lock:
                if self._active_runs.get(req_id) is run_state:
                    self._active_runs.pop(req_id, None)
