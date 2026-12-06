"""极地微电网教员端、模型子服务与学员端统一 HTTP 适配客户端。

设计要点：
1. 绕过系统 HTTP/HTTPS 代理，避免本机回环地址 127.0.0.1 被系统代理劫持；
2. 根据 `model_id` 自动从教员端 `/api/models` 解析对应模型子服务的真实 `base_url`（支持按需自动启动）；
3. 为 AI 调用提供结构化精简摘要，防止超大实时快照直接撑爆模型上下文窗口。
"""

from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import ProxyHandler, Request, build_opener

try:
    import httpx as _httpx
except ImportError:  # pragma: no cover - 兼容未安装 httpx 的精简环境
    _httpx = None  # type: ignore[assignment]

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import config as _app_config

DEFAULT_SIMULATOR_URL = _app_config.DEFAULT_SIMULATOR_URL
DEFAULT_TRAINEE_URL = _app_config.DEFAULT_TRAINEE_URL

# 与教员端演练考核一致的 5 档南极典型气象工况预设
ANTARCTIC_WEATHER_PRESETS: dict[str, dict[str, Any]] = {
    "blizzard_low_solar": {
        "label": "暴风雪低照",
        "wind_speed_mps": 27.0,
        "solar_irradiance_w_m2": 0.0,
        "air_temp_c": -36.0,
    },
    "polar_night_calm": {
        "label": "极夜无风",
        "wind_speed_mps": 1.2,
        "solar_irradiance_w_m2": 0.0,
        "air_temp_c": -32.0,
    },
    "normal_wind": {
        "label": "常规大风",
        "wind_speed_mps": 11.5,
        "solar_irradiance_w_m2": 260.0,
        "air_temp_c": -18.0,
    },
    "polar_day_high_renewable": {
        "label": "极昼强风高照",
        "wind_speed_mps": 13.5,
        "solar_irradiance_w_m2": 680.0,
        "air_temp_c": -10.0,
    },
    "cold_clear": {
        "label": "低温晴朗",
        "wind_speed_mps": 6.0,
        "solar_irradiance_w_m2": 480.0,
        "air_temp_c": -24.0,
    },
}


class PolarClientError(RuntimeError):
    """封装与极地微电网后端 HTTP 通信失败的清晰异常。"""

    def __init__(self, message: str, *, status: int = 0, url: str = "", details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.url = url
        self.details = details


def _normalize_base_url(url: str, fallback: str) -> str:
    """规范化基础地址，并将 localhost 统一转为 127.0.0.1 避免 Windows IPv6 2.2s 回退超时。"""
    raw = str(url or "").strip() or fallback
    raw = raw.rstrip("/")
    try:
        parts = urlsplit(raw)
        if parts.hostname and parts.hostname.lower() == "localhost":
            netloc = f"127.0.0.1:{parts.port}" if parts.port else "127.0.0.1"
            if parts.username:
                auth = f"{parts.username}:{parts.password}@" if parts.password else f"{parts.username}@"
                netloc = auth + netloc
            raw = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment)).rstrip("/")
    except Exception:
        pass
    return raw


class PolarBackendClient:
    """面向 MCP Tool 的极地微电网双端与子服务统一客户端（持久 Keep-Alive 连接池 + 目录缓存）。"""

    _parallel_pool = concurrent.futures.ThreadPoolExecutor(
        max_workers=12,
        thread_name_prefix="polar-mcp-io",
    )

    def __init__(
        self,
        simulator_url: Optional[str] = None,
        trainee_url: Optional[str] = None,
        timeout: float = 12.0,
        http_fn: Any = None,
        catalog_cache_ttl: float = 2.0,
    ) -> None:
        self.simulator_url = _normalize_base_url(
            simulator_url or os.environ.get("POLAR_SIMULATOR_URL", ""),
            _app_config.get_service_url("simulator"),
        )
        self.trainee_url = _normalize_base_url(
            trainee_url or os.environ.get("POLAR_TRAINEE_URL", ""),
            _app_config.get_service_url("trainee"),
        )
        self.timeout = max(1.0, float(timeout))
        self._http_fn = http_fn
        self._tls = threading.local()
        self._cache_lock = threading.RLock()
        self._catalog_cache_ttl = max(0.0, float(catalog_cache_ttl))
        self._catalog_cache: Optional[tuple[float, dict[str, Any]]] = None

        self._httpx_client: Any = None
        if self._http_fn is None and _httpx is not None:
            self._httpx_client = _httpx.Client(
                trust_env=False,
                timeout=self.timeout,
                limits=_httpx.Limits(
                    max_connections=64,
                    max_keepalive_connections=32,
                    keepalive_expiry=60.0,
                ),
            )

    def close(self) -> None:
        if self._httpx_client is not None:
            try:
                self._httpx_client.close()
            except Exception:
                pass
            self._httpx_client = None

    def invalidate_catalog_cache(self) -> None:
        with self._cache_lock:
            self._catalog_cache = None

    def _get_urllib_opener(self) -> Any:
        opener = getattr(self._tls, "opener", None)
        if opener is None:
            opener = build_opener(ProxyHandler({}))
            self._tls.opener = opener
        return opener

    def run_parallel(self, tasks: Mapping[str, Callable[[], Any]]) -> dict[str, tuple[Any, Optional[Exception]]]:
        """并发执行多路独立后端请求，返回 {key: (value, exc)}，消除串行往返叠加延迟。"""
        if not tasks:
            return {}
        if len(tasks) == 1:
            k, fn = next(iter(tasks.items()))
            try:
                return {k: (fn(), None)}
            except Exception as exc:
                return {k: (None, exc)}
        futs = {self._parallel_pool.submit(fn): k for k, fn in tasks.items()}
        out: dict[str, tuple[Any, Optional[Exception]]] = {}
        for fut, key in futs.items():
            try:
                out[key] = (fut.result(), None)
            except Exception as exc:
                out[key] = (None, exc)
        return out

    def request_json(
        self,
        base_url: str,
        path: str,
        *,
        method: str = "GET",
        query: Optional[Mapping[str, Any]] = None,
        payload: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        """发送 JSON HTTP 请求并解析响应（Keep-Alive 复用连接池 + 绕过系统代理）。"""
        norm_base = _normalize_base_url(base_url, base_url)
        url = f"{norm_base}{path}"
        if query:
            clean_q = {k: v for k, v in query.items() if v is not None and str(v) != ""}
            if clean_q:
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}{urlencode(clean_q)}"
        req_timeout = self.timeout if timeout is None else max(1.0, float(timeout))

        if self._http_fn is not None:
            return self._http_fn(url, method=method, payload=payload, timeout=req_timeout)

        if self._httpx_client is not None:
            headers = {"Accept": "application/json"}
            content: Optional[bytes] = None
            if payload is not None:
                content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                headers["Content-Type"] = "application/json; charset=utf-8"
            try:
                resp = self._httpx_client.request(
                    method.upper(),
                    url,
                    content=content,
                    headers=headers,
                    timeout=req_timeout,
                )
            except _httpx.TimeoutException as exc:
                raise PolarClientError(
                    f"请求后端服务超时（{req_timeout:.1f}s）：{url}",
                    status=504,
                    url=url,
                ) from exc
            except _httpx.HTTPError as exc:
                raise PolarClientError(
                    f"无法连接到后端服务 {url}（请确认教员端 :18710 或学员端 :18720 已启动）：{exc}",
                    status=0,
                    url=url,
                ) from exc

            raw = resp.text
            if resp.status_code >= 400:
                err_obj: Any = None
                err_msg = raw.strip() or resp.reason_phrase
                if raw.strip():
                    try:
                        err_obj = json.loads(raw)
                        if isinstance(err_obj, Mapping):
                            err_msg = str(err_obj.get("error") or err_obj.get("message") or err_msg)
                    except json.JSONDecodeError:
                        pass
                raise PolarClientError(
                    f"后端接口返回 HTTP {resp.status_code}（{url}）：{err_msg}",
                    status=int(resp.status_code),
                    url=url,
                    details=err_obj,
                )
            if not raw.strip():
                return {}
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {"text": raw}

        body: Optional[bytes] = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        req = Request(url, data=body, headers=headers, method=method.upper())
        try:
            with self._get_urllib_opener().open(req, timeout=req_timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                if not raw.strip():
                    return {}
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    return {"text": raw}
        except HTTPError as exc:
            err_raw = exc.read().decode("utf-8", errors="replace") if exc.fp is not None else ""
            err_obj = None
            err_msg = err_raw.strip() or exc.reason
            if err_raw.strip():
                try:
                    err_obj = json.loads(err_raw)
                    if isinstance(err_obj, Mapping):
                        err_msg = str(err_obj.get("error") or err_obj.get("message") or err_msg)
                except json.JSONDecodeError:
                    pass
            raise PolarClientError(
                f"后端接口返回 HTTP {exc.code}（{url}）：{err_msg}",
                status=int(exc.code),
                url=url,
                details=err_obj,
            ) from exc
        except URLError as exc:
            raise PolarClientError(
                f"无法连接到后端服务 {url}（请确认教员端 :18710 或学员端 :18720 已启动）：{exc.reason}",
                status=0,
                url=url,
            ) from exc
        except TimeoutError as exc:
            raise PolarClientError(
                f"请求后端服务超时（{req_timeout:.1f}s）：{url}",
                status=504,
                url=url,
            ) from exc

    def request_text(
        self,
        base_url: str,
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """发送 GET 请求并返回纯文本（用于 CSV / HTML 成绩单导出）。"""
        norm_base = _normalize_base_url(base_url, base_url)
        url = f"{norm_base}{path}"
        if query:
            clean_q = {k: v for k, v in query.items() if v is not None and str(v) != ""}
            if clean_q:
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}{urlencode(clean_q)}"
        req_timeout = self.timeout if timeout is None else max(1.0, float(timeout))
        if self._http_fn is not None:
            res = self._http_fn(url, method="GET", payload=None, timeout=req_timeout)
            return res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
        if self._httpx_client is not None:
            try:
                resp = self._httpx_client.get(url, headers={"Accept": "*/*"}, timeout=req_timeout)
            except _httpx.HTTPError as exc:
                raise PolarClientError(f"无法连接到后端服务 {url}：{exc}", status=0, url=url) from exc
            if resp.status_code >= 400:
                raise PolarClientError(
                    f"下载文本失败 HTTP {resp.status_code}（{url}）：{resp.text.strip() or resp.reason_phrase}",
                    status=int(resp.status_code),
                    url=url,
                )
            return resp.text
        req = Request(url, headers={"Accept": "*/*"}, method="GET")
        try:
            with self._get_urllib_opener().open(req, timeout=req_timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            err_raw = exc.read().decode("utf-8", errors="replace") if exc.fp is not None else ""
            raise PolarClientError(
                f"下载文本失败 HTTP {exc.code}（{url}）：{err_raw.strip() or exc.reason}",
                status=int(exc.code),
                url=url,
            ) from exc
        except URLError as exc:
            raise PolarClientError(
                f"无法连接到后端服务 {url}：{exc.reason}",
                status=0,
                url=url,
            ) from exc

    # ==================== 教员端与模型子服务路由解析 ====================

    def sim_get(self, path: str, *, query: Optional[Mapping[str, Any]] = None, timeout: Optional[float] = None) -> Any:
        return self.request_json(self.simulator_url, path, method="GET", query=query, timeout=timeout)

    def sim_post(
        self,
        path: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        query: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        return self.request_json(self.simulator_url, path, method="POST", query=query, payload=payload or {}, timeout=timeout)

    def trainee_get(self, path: str, *, query: Optional[Mapping[str, Any]] = None, timeout: Optional[float] = None) -> Any:
        return self.request_json(self.trainee_url, path, method="GET", query=query, timeout=timeout)

    def trainee_post(
        self,
        path: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        query: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        return self.request_json(self.trainee_url, path, method="POST", query=query, payload=payload or {}, timeout=timeout)

    def get_models_catalog(self, *, use_cache: bool = True) -> dict[str, Any]:
        """获取教员端模型目录，支持短 TTL 缓存消除每次模型工具重复查 /api/models。"""
        if use_cache and self._http_fn is None and self._catalog_cache_ttl > 0.0:
            now = time.monotonic()
            with self._cache_lock:
                if self._catalog_cache is not None and (now - self._catalog_cache[0]) < self._catalog_cache_ttl:
                    return self._catalog_cache[1]
        cat = self.sim_get("/api/models")
        if isinstance(cat, Mapping):
            out = dict(cat)
            if self._http_fn is None and self._catalog_cache_ttl > 0.0:
                with self._cache_lock:
                    self._catalog_cache = (time.monotonic(), out)
            return out
        return {}

    def resolve_model_service(
        self,
        model_id: Optional[str] = None,
        *,
        auto_start: bool = False,
    ) -> tuple[str, str, dict[str, Any]]:
        """解析指定模型的真实数据面子服务 URL。

        若未指定 `model_id`，优先返回首个正在运行的模型（否则返回目录首个模型）。
        若目标模型尚未运行且 `auto_start=True`，自动调用 `/api/simulator-services/start` 拉起并等待就绪。
        """
        catalog = self.get_models_catalog(use_cache=True)
        models = catalog.get("models") if isinstance(catalog, Mapping) else []
        if not isinstance(models, list) or not models:
            # 缓存空或过期时强制刷新一次
            catalog = self.get_models_catalog(use_cache=False)
            models = catalog.get("models") if isinstance(catalog, Mapping) else []
        if not isinstance(models, list) or not models:
            raise PolarClientError("教员端当前没有任何可用电网模型，请检查教员端模型目录。")

        def _pick(items: list[Any]) -> Optional[dict[str, Any]]:
            wanted_id = str(model_id or "").strip()
            if wanted_id:
                for item in items:
                    if isinstance(item, Mapping) and (
                        str(item.get("id") or "") == wanted_id or str(item.get("name") or "") == wanted_id
                    ):
                        return dict(item)
                return None
            running = next(
                (
                    dict(m)
                    for m in items
                    if isinstance(m, Mapping)
                    and isinstance(m.get("service"), Mapping)
                    and str(m["service"].get("state") or "") == "running"
                ),
                None,
            )
            return running or dict(items[0])

        wanted = str(model_id or "").strip()
        selected = _pick(models)
        # 若缓存命中但目标未找到或未运行，强制直连刷新一次确认最新运行态
        if selected is None or str((selected.get("service") or {}).get("state") or "stopped") != "running":
            fresh_cat = self.get_models_catalog(use_cache=False)
            fresh_models = fresh_cat.get("models") if isinstance(fresh_cat, Mapping) else []
            if isinstance(fresh_models, list) and fresh_models:
                models = fresh_models
                selected = _pick(models)

        if selected is None:
            avail = [str(m.get("id") or m.get("name") or "") for m in models if isinstance(m, Mapping)]
            raise PolarClientError(f"未找到电网模型 '{wanted}'。当前可用模型：{', '.join(avail)}")

        resolved_id = str(selected.get("id") or selected.get("name") or wanted)
        svc = selected.get("service") if isinstance(selected.get("service"), Mapping) else {}
        state = str(svc.get("state") or "stopped")
        base_url = str(svc.get("base_url") or "").strip()

        if state != "running" or not base_url:
            if not auto_start:
                raise PolarClientError(
                    f"模型 '{resolved_id}' 的仿真子服务当前状态为 '{state}'（未运行）。"
                    f"可先调用 polar_sim_control_service(model_id='{resolved_id}', action='start') 启动，"
                    f"或在调用时传 auto_start=True。"
                )
            start_res = self.sim_post("/api/simulator-services/start", {"model": resolved_id}, timeout=20.0)
            self.invalidate_catalog_cache()
            svc_after = start_res.get("service") if isinstance(start_res, Mapping) else {}
            if isinstance(svc_after, Mapping) and str(svc_after.get("state") or "") == "running" and svc_after.get("base_url"):
                base_url = str(svc_after["base_url"]).strip()
                selected["service"] = dict(svc_after)
            else:
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    cat2 = self.get_models_catalog(use_cache=False)
                    for m in (cat2.get("models") if isinstance(cat2, Mapping) else []) or []:
                        if isinstance(m, Mapping) and str(m.get("id") or "") == resolved_id:
                            s2 = m.get("service") if isinstance(m.get("service"), Mapping) else {}
                            if str(s2.get("state") or "") == "running" and s2.get("base_url"):
                                base_url = str(s2["base_url"]).strip()
                                selected["service"] = dict(s2)
                                break
                    if base_url:
                        break
                    time.sleep(0.3)
                if not base_url:
                    raise PolarClientError(f"自动启动模型 '{resolved_id}' 子服务超时，请检查教员端日志。")

        return resolved_id, _normalize_base_url(base_url, base_url), selected

    def model_get(
        self,
        model_id: Optional[str],
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        auto_start: bool = False,
        timeout: Optional[float] = None,
    ) -> tuple[str, Any]:
        resolved_id, base_url, _ = self.resolve_model_service(model_id, auto_start=auto_start)
        return resolved_id, self.request_json(base_url, path, method="GET", query=query, timeout=timeout)

    def model_post(
        self,
        model_id: Optional[str],
        path: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        query: Optional[Mapping[str, Any]] = None,
        auto_start: bool = False,
        timeout: Optional[float] = None,
    ) -> tuple[str, Any]:
        resolved_id, base_url, _ = self.resolve_model_service(model_id, auto_start=auto_start)
        return resolved_id, self.request_json(base_url, path, method="POST", query=query, payload=payload or {}, timeout=timeout)

    @staticmethod
    def quote_path_segment(value: str) -> str:
        return quote(str(value or "").strip(), safe="")


def summarize_snapshot(model_id: str, snap: Mapping[str, Any], *, max_logs: int = 10) -> dict[str, Any]:
    """将模型子服务原始快照压缩为适合 AI 快速研判的结构化摘要。"""
    clock = snap.get("clock") if isinstance(snap.get("clock"), Mapping) else {}
    summary = snap.get("summary") if isinstance(snap.get("summary"), Mapping) else {}
    power = snap.get("power_summary") if isinstance(snap.get("power_summary"), Mapping) else {}
    flow = power.get("flowGroups") if isinstance(power.get("flowGroups"), Mapping) else {}
    curve = snap.get("curve_boundary") if isinstance(snap.get("curve_boundary"), Mapping) else {}
    compute = snap.get("compute") if isinstance(snap.get("compute"), Mapping) else {}
    result = snap.get("result") if isinstance(snap.get("result"), Mapping) else {}
    logs = snap.get("runtime_logs") if isinstance(snap.get("runtime_logs"), list) else []

    dead_islands = 0
    flow_compact: dict[str, Any] = {}
    for k, grp in flow.items():
        if isinstance(grp, Mapping):
            di = int(grp.get("deadIslandCount") or 0)
            dead_islands += max(0, di)
            entry: dict[str, Any] = {}
            for fk in ("power", "maxAvailablePower", "targetPower", "onlineCount", "deadIslandCount", "soc"):
                if fk in grp and grp[fk] is not None:
                    entry[fk] = grp[fk]
            if entry:
                flow_compact[k] = entry

    recent_logs = logs[-max(0, int(max_logs)):] if max_logs > 0 else []
    op_warnings = result.get("operating_warnings") if isinstance(result.get("operating_warnings"), list) else []

    return {
        "model_id": model_id,
        "clock": {
            "state": clock.get("state"),
            "time": clock.get("time"),
            "day": clock.get("day"),
            "minute": clock.get("minute"),
            "absolute_minute": clock.get("absolute_minute"),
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
            "operating_warnings": op_warnings[:10],
        },
        "power_summary": {
            "load_kw": power.get("load"),
            "wind_kw": power.get("wind"),
            "solar_kw": power.get("solar"),
            "diesel_kw": power.get("diesel"),
            "storage_kw": power.get("storage"),
            "soc_pct": power.get("soc"),
            "hydrogen_pressure_mpa": power.get("hydrogen_pressure"),
            "flow_groups": flow_compact,
        },
        "weather_and_load_boundary": {
            "wind_speed_mps": curve.get("wind_speed_mps", curve.get("wind_speed")),
            "solar_irradiance_w_m2": curve.get("solar_irradiance_w_m2", curve.get("irradiance")),
            "air_temp_c": curve.get("air_temp_c", curve.get("temperature")),
            "load_kw": curve.get("load_kw"),
        },
        "recent_logs": recent_logs,
    }
