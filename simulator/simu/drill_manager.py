"""教员端多学员分组演练与自动打分引擎。

核心职责：
1. 维护故障考题库（内置极地微电网典型故障/极端气象考题，支持教员自定义增删改）；
2. 维护多学员分组与独立模型子服务绑定关系（支持直接选用已有模型或从基线一键克隆）；
3. 管理多组并发演练场次：开考时自动启动参演模型子服务、注入考题气象/设备故障、启动仿真时钟，
   由后台守护线程按真实仿真步增量采集各小组 `/api/snapshot`；
4. 基于真实物理量测自动统计四项核心指标并执行百分制自动打分与排名：
   - 恢复供电耗时（仿真分钟 / 现实秒）
   - 越限次数（运行告警 + 潮流/量测越限去重累计）
   - 弃风弃光率（基于风光最大可发功率与实际出力按步长积分）
   - 耗油量（基于柴发实时出力与在运台数按极地柴发比油耗特性积分）
5. 生成结构化成绩单，支持持久化存档、CSV 汇总导出与可打印 HTML 成绩单导出。
"""

from __future__ import annotations

import copy
import csv
import html
import io
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

try:
    from .http_common import local_urlopen
except ImportError:  # pragma: no cover
    try:
        from simu.http_common import local_urlopen
    except ImportError:
        _FALLBACK_OPENER = build_opener(ProxyHandler({}))

        def local_urlopen(request: Any, *, timeout: float = 10.0) -> Any:
            return _FALLBACK_OPENER.open(request, timeout=timeout)


logger = logging.getLogger("simu.drills")

STORE_VERSION = 1
DEFAULT_POLL_INTERVAL_SECONDS = 1.0

# 默认极地柴油发电机比油耗参数（L/kWh）与空载基础油耗（L/h·台）
DEFAULT_DIESEL_FUEL_RATE_L_PER_KWH = 0.28
DEFAULT_DIESEL_NO_LOAD_L_PER_H = 1.2

# 默认评分规则（满分 100 分）
DEFAULT_SCORING_RULES: dict[str, float] = {
    "restore_max_score": 30.0,        # 供电恢复满分
    "restore_grace_minutes": 5.0,     # 5 仿真分钟内恢复不扣分
    "restore_penalty_per_min": 1.2,   # 每超 1 仿真分钟扣 1.2 分
    "violation_max_score": 25.0,      # 防越限满分
    "violation_penalty_each": 2.5,    # 每发生 1 次越限扣 2.5 分
    "curtailment_max_score": 25.0,    # 新能源消纳满分
    "curtailment_free_pct": 5.0,      # 弃风弃光率 <= 5% 满分
    "curtailment_penalty_pct": 0.8,   # 超出后每 1% 扣 0.8 分
    "fuel_max_score": 20.0,           # 节油经济性满分
    "fuel_target_l_per_kwh": 0.12,    # 单位负荷耗油基准（L/kWh负荷）
    "fuel_penalty_per_001": 1.0,      # 单位负荷耗油每超 0.01 L/kWh 扣 1 分
    "diesel_fuel_rate_l_per_kwh": DEFAULT_DIESEL_FUEL_RATE_L_PER_KWH,
    "diesel_no_load_l_per_h": DEFAULT_DIESEL_NO_LOAD_L_PER_H,
}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or isinstance(value, bool):
            return default
        num = float(value)
        if num != num or num in (float("inf"), float("-inf")):
            return default
        return num
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or isinstance(value, bool):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", "", "none", "null"}:
        return False
    return default


def _sanitize_scoring_rules(rules_in: Optional[Mapping[str, Any]] = None) -> dict[str, float]:
    """合并并钳制评分规则参数为非负合法数值，防止负罚分导致反向加分。"""
    merged: dict[str, float] = {}
    for k, default_v in DEFAULT_SCORING_RULES.items():
        raw = (rules_in or {}).get(k, default_v)
        merged[k] = max(0.0, _to_float(raw, default_v))
    return merged


def default_builtin_scenarios() -> list[dict[str, Any]]:
    """返回内置的 5 道极地微电网典型故障考核题目。"""
    return [
        {
            "id": "scn-blizzard-cutout",
            "name": "暴风雪风机切出保供演练",
            "category": "极端气象",
            "difficulty": "中级",
            "description": "注入 27 m/s 高风速暴风雪与 -36℃ 极寒，触发风电高风切出；考核学员快速稳住负荷供电、控制电池越限并减少柴发耗油。",
            "simulation_mode": "day",
            "clock_speed": 60,
            "duration_minutes": 30,
            "weather_preset": {
                "enabled": True,
                "label": "暴风雪切出",
                "wind_speed_mps": 27.0,
                "solar_irradiance_w_m2": 0.0,
                "air_temp_c": -36.0,
                "duration_minutes": 40,
            },
            "device_faults": [
                {"mode": "auto_wind", "dev_name": "", "duration_minutes": 20, "label": "首台交流/直流风机故障跳闸"}
            ],
            "scoring_rules": dict(DEFAULT_SCORING_RULES),
            "builtin": True,
        },
        {
            "id": "scn-polar-night-calm",
            "name": "极夜极寒静风长时保供演练",
            "category": "极端气象",
            "difficulty": "高级",
            "description": "模拟南极极夜无光（0 W/m²）、静风（0.8 m/s）与 -42℃ 严寒，新能源出力归零；考核储能、燃料电池与柴发协同保供与节油能力。",
            "simulation_mode": "day",
            "clock_speed": 60,
            "duration_minutes": 45,
            "weather_preset": {
                "enabled": True,
                "label": "极夜极寒静风",
                "wind_speed_mps": 0.8,
                "solar_irradiance_w_m2": 0.0,
                "air_temp_c": -42.0,
                "duration_minutes": 50,
            },
            "device_faults": [],
            "scoring_rules": dict(DEFAULT_SCORING_RULES),
            "builtin": True,
        },
        {
            "id": "scn-wind-trip-recovery",
            "name": "主风电机组突发跳闸恢复演练",
            "category": "设备故障",
            "difficulty": "初级",
            "description": "常规大风发电工况下主风机突发跳闸停机；考核学员监测告警、恢复母线供电、消除越限并维持新能源高消纳的综合处置速度。",
            "simulation_mode": "day",
            "clock_speed": 60,
            "duration_minutes": 25,
            "weather_preset": {
                "enabled": True,
                "label": "常规大风",
                "wind_speed_mps": 11.5,
                "solar_irradiance_w_m2": 260.0,
                "air_temp_c": -18.0,
                "duration_minutes": 30,
            },
            "device_faults": [
                {"mode": "auto_wind", "dev_name": "", "duration_minutes": 15, "label": "首台风机跳闸"}
            ],
            "scoring_rules": dict(DEFAULT_SCORING_RULES),
            "builtin": True,
        },
        {
            "id": "scn-high-renewable-guard",
            "name": "强风光高消纳与防过充越限演练",
            "category": "消纳优化",
            "difficulty": "中级",
            "description": "极昼强风高照工况下新能源出力远超负荷；考核学员降低弃风弃光率、善用电制氢消纳富余绿电，并防止电化学储能持续过充越限。",
            "simulation_mode": "day",
            "clock_speed": 60,
            "duration_minutes": 30,
            "weather_preset": {
                "enabled": True,
                "label": "强风强照",
                "wind_speed_mps": 13.5,
                "solar_irradiance_w_m2": 680.0,
                "air_temp_c": -10.0,
                "duration_minutes": 35,
            },
            "device_faults": [],
            "scoring_rules": dict(DEFAULT_SCORING_RULES),
            "builtin": True,
        },
        {
            "id": "scn-custom-current",
            "name": "沿用各模型当前故障与工况直接开考",
            "category": "自由出题",
            "difficulty": "自定义",
            "description": "不覆盖教员在「控制指令」或大屏手工设定的任意组合故障与天气，直接启动各组仿真并全程自动采集打分。",
            "simulation_mode": "keep",
            "clock_speed": 60,
            "duration_minutes": 30,
            "weather_preset": {"enabled": False},
            "device_faults": [],
            "scoring_rules": dict(DEFAULT_SCORING_RULES),
            "builtin": True,
        },
    ]


def _default_http_json(url: str, *, method: str = "GET", payload: Optional[Mapping[str, Any]] = None, timeout: float = 8.0) -> dict[str, Any]:
    """向本机模型子服务发起绕过系统代理的 JSON HTTP 请求。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    with local_urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def extract_snapshot_metrics(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """从教员模型子服务的真实 `/api/snapshot` 中提取考核所需的全部物理量。"""
    clock = snapshot.get("clock") if isinstance(snapshot.get("clock"), Mapping) else {}
    summary = snapshot.get("summary") if isinstance(snapshot.get("summary"), Mapping) else {}
    power = snapshot.get("power_summary") if isinstance(snapshot.get("power_summary"), Mapping) else {}
    flow = power.get("flowGroups") if isinstance(power.get("flowGroups"), Mapping) else {}
    curve = snapshot.get("curve_boundary") if isinstance(snapshot.get("curve_boundary"), Mapping) else {}
    result = snapshot.get("result") if isinstance(snapshot.get("result"), Mapping) else {}
    compute = snapshot.get("compute") if isinstance(snapshot.get("compute"), Mapping) else {}
    logs = snapshot.get("runtime_logs") if isinstance(snapshot.get("runtime_logs"), list) else []

    def _fg(name: str) -> Mapping[str, Any]:
        val = flow.get(name)
        return val if isinstance(val, Mapping) else {}

    dc_wind = _fg("dcWind")
    ac_wind = _fg("acWind")
    dc_solar = _fg("dcSolar")
    ac_solar = _fg("acSolar")
    diesel = _fg("diesel")
    ac_load = _fg("acLoad")
    dc_load = _fg("dcLoad")

    wind_actual_kw = max(0.0, _to_float(dc_wind.get("power"))) + max(0.0, _to_float(ac_wind.get("power")))
    if wind_actual_kw <= 0.0 and _to_float(power.get("wind")) > 0.0:
        wind_actual_kw = max(0.0, _to_float(power.get("wind")))

    solar_actual_kw = max(0.0, _to_float(dc_solar.get("power"))) + max(0.0, _to_float(ac_solar.get("power")))
    if solar_actual_kw <= 0.0 and _to_float(power.get("solar")) > 0.0:
        solar_actual_kw = max(0.0, _to_float(power.get("solar")))

    wind_avail_kw = max(0.0, _to_float(dc_wind.get("maxAvailablePower"))) + max(0.0, _to_float(ac_wind.get("maxAvailablePower")))
    solar_avail_kw = max(0.0, _to_float(dc_solar.get("maxAvailablePower"))) + max(0.0, _to_float(ac_solar.get("maxAvailablePower")))

    # 若快照未显式返回 maxAvailablePower，则以实际出力兜底，防止出现无意义的负弃电
    if wind_avail_kw <= 0.0 and wind_actual_kw > 0.0:
        wind_avail_kw = wind_actual_kw
    if solar_avail_kw <= 0.0 and solar_actual_kw > 0.0:
        solar_avail_kw = solar_actual_kw

    diesel_kw = max(0.0, _to_float(diesel.get("power"), _to_float(power.get("diesel"))))
    diesel_online = max(0, _to_int(diesel.get("onlineCount"), 1 if diesel_kw > 0.5 else 0))

    load_actual_kw = max(0.0, _to_float(power.get("load")))
    if load_actual_kw <= 0.0:
        load_actual_kw = abs(_to_float(ac_load.get("power"))) + abs(_to_float(dc_load.get("power")))

    load_required_kw = max(
        0.0,
        _to_float(curve.get("load_kw")),
        abs(_to_float(ac_load.get("targetPower"))) + abs(_to_float(dc_load.get("targetPower"))),
    )
    if load_required_kw <= 0.0:
        load_required_kw = load_actual_kw

    dead_island_count = 0
    for grp in flow.values():
        if isinstance(grp, Mapping):
            dead_island_count += max(0, _to_int(grp.get("deadIslandCount")))

    compute_status = str(compute.get("status") or "").strip().lower()
    pf_alarm_count = max(0, _to_int(summary.get("power_flow_alarm_count")))
    pf_failed = bool(
        compute_status in {"failed", "timeout"}
        or pf_alarm_count > 0
        or result.get("power_flow_failed")
        or result.get("failed")
        or (result.get("converged") is False)
        or (result.get("ok") is False)
    )
    supply_ratio = 1.0 if load_required_kw <= 0.1 else min(1.0, load_actual_kw / load_required_kw)
    supply_outage = bool(pf_failed or dead_island_count > 0 or (load_required_kw > 1.0 and supply_ratio < 0.95))
    supply_restored = bool((not pf_failed) and dead_island_count == 0 and (load_required_kw <= 1.0 or supply_ratio >= 0.98))

    alarm_count = max(
        0,
        _to_int(summary.get("alarm_count")),
        pf_alarm_count + _to_int(summary.get("measurement_alarm_count")),
    )

    alert_logs: list[dict[str, Any]] = []
    max_seq = 0
    _ALERT_KEYWORDS = ("告警", "越限", "越界", "过载", "失电", "潮流", "死岛", "过充", "过放")
    for item in logs:
        if not isinstance(item, Mapping):
            continue
        seq = _to_int(item.get("seq"))
        if seq > max_seq:
            max_seq = seq
        level = str(item.get("level") or "").lower()
        log_type = str(item.get("type") or "")
        result_txt = str(item.get("result") or "")
        is_cmd_noise = any(k in log_type or k in result_txt for k in ("指令", "遥控", "下发"))
        is_explicit_alert = (
            "告警" in log_type
            or ("潮流" in log_type and ("失败" in result_txt or level in {"warn", "error"}))
            or any(kw in result_txt for kw in _ALERT_KEYWORDS)
            or (level in {"warn", "error"} and not is_cmd_noise)
        )
        if is_explicit_alert:
            alert_logs.append(
                {
                    "seq": seq,
                    "simu_time": str(item.get("simu_time") or clock.get("time") or ""),
                    "type": log_type or "运行告警",
                    "target": str(item.get("target") or ""),
                    "result": result_txt,
                }
            )

    op_warnings = result.get("operating_warnings") if isinstance(result.get("operating_warnings"), list) else []

    step_minutes = _to_float(clock.get("effective_step_minutes"), _to_float(clock.get("step_minutes"), 1.0))
    if step_minutes <= 0.0:
        step_minutes = 1.0

    return {
        "run_id": _to_int(clock.get("run_id")),
        "step_count": _to_int(clock.get("step_count")),
        "absolute_minute": _to_float(clock.get("absolute_minute"), _to_float(clock.get("minute"))),
        "step_minutes": step_minutes,
        "clock_state": str(clock.get("state") or "stopped"),
        "simu_time": str(clock.get("time") or "00:00:00"),
        "wind_actual_kw": wind_actual_kw,
        "solar_actual_kw": solar_actual_kw,
        "wind_avail_kw": wind_avail_kw,
        "solar_avail_kw": solar_avail_kw,
        "diesel_kw": diesel_kw,
        "diesel_online": diesel_online,
        "load_actual_kw": load_actual_kw,
        "load_required_kw": load_required_kw,
        "soc_pct": _to_float(power.get("soc")),
        "dead_island_count": dead_island_count,
        "pf_failed": pf_failed,
        "supply_ratio": supply_ratio,
        "supply_outage": supply_outage,
        "supply_restored": supply_restored,
        "alarm_count": max(alarm_count, len(op_warnings)),
        "operating_warnings": [str(w) for w in op_warnings[:10]],
        "alert_logs": alert_logs,
        "max_log_seq": max_seq,
    }


def compute_group_score(metrics: Mapping[str, Any], rules_in: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """根据四项核心演练指标执行透明可解释的百分制自动打分与评语生成。"""
    rules = _sanitize_scoring_rules(rules_in)

    outage_detected = bool(metrics.get("outage_detected"))
    restored = bool(metrics.get("restored"))
    restore_sim_min = metrics.get("restore_sim_minutes")
    restore_wall_sec = metrics.get("restore_wall_seconds")

    # 1. 供电恢复得分（默认 30 分）
    restore_max = rules["restore_max_score"]
    if not outage_detected:
        restore_score = restore_max
        restore_note = "全程未发生失电，供电连续性优异"
        restore_key, restore_params = "no_outage", {}
    elif not restored or restore_sim_min is None:
        restore_score = 0.0
        restore_note = "演练结束时仍存在失电或供电缺口，未完成恢复"
        restore_key, restore_params = "unrestored", {}
    else:
        rmin = max(0.0, _to_float(restore_sim_min))
        over = max(0.0, rmin - rules["restore_grace_minutes"])
        restore_score = max(0.0, min(restore_max, round(restore_max - over * rules["restore_penalty_per_min"], 2)))
        if over <= 0:
            restore_note = f"{rmin:.1f} 仿真分钟内快速恢复供电（达标满分）"
            restore_key, restore_params = "restored_fast", {"min": round(rmin, 1)}
        else:
            restore_note = f"恢复供电耗时 {rmin:.1f} 仿真分钟，超出基准 {over:.1f} 分钟"
            restore_key, restore_params = "restored_over", {"min": round(rmin, 1), "over": round(over, 1)}

    # 2. 安全防越限得分（默认 25 分）
    viol_max = rules["violation_max_score"]
    violations = max(0, _to_int(metrics.get("violation_count")))
    violation_score = max(0.0, min(viol_max, round(viol_max - violations * rules["violation_penalty_each"], 2)))
    if violations == 0:
        violation_note = "全程 0 次电压/过载/SOC 越限告警"
        viol_key, viol_params = "no_violation", {}
    else:
        violation_note = f"累计触发 {violations} 次运行越限告警，需注意储能与母线边界防护"
        viol_key, viol_params = "has_violation", {"count": violations}

    # 3. 新能源消纳得分（默认 25 分）
    curt_max = rules["curtailment_max_score"]
    avail_kwh = max(0.0, _to_float(metrics.get("renewable_avail_kwh")))
    curt_pct = max(0.0, min(100.0, _to_float(metrics.get("curtailment_rate_pct"))))
    if avail_kwh <= 1e-4:
        curtailment_score = curt_max
        curtailment_note = "本场次无可用风光出力（如极夜静风），消纳项按满分计"
        curt_key, curt_params = "no_renewable", {}
    else:
        over_pct = max(0.0, curt_pct - rules["curtailment_free_pct"])
        curtailment_score = max(0.0, min(curt_max, round(curt_max - over_pct * rules["curtailment_penalty_pct"], 2)))
        if over_pct <= 0:
            curtailment_note = f"弃风弃光率 {curt_pct:.2f}%，绿电消纳充分"
            curt_key, curt_params = "curt_good", {"pct": round(curt_pct, 2)}
        else:
            curtailment_note = f"弃风弃光率 {curt_pct:.2f}%，存在可进一步消纳的富余风光"
            curt_key, curt_params = "curt_high", {"pct": round(curt_pct, 2)}

    # 4. 节油经济性得分（默认 20 分）
    fuel_max = rules["fuel_max_score"]
    fuel_liters = max(0.0, _to_float(metrics.get("fuel_liters")))
    load_kwh = max(0.0, _to_float(metrics.get("load_kwh")))
    if load_kwh <= 1e-4:
        fuel_intensity = 0.0
        fuel_score = fuel_max if fuel_liters <= 0.1 else max(0.0, min(fuel_max, round(fuel_max - fuel_liters * 0.5, 2)))
    else:
        fuel_intensity = fuel_liters / load_kwh
        over_intensity = max(0.0, fuel_intensity - rules["fuel_target_l_per_kwh"])
        fuel_score = max(0.0, min(fuel_max, round(fuel_max - (over_intensity / 0.01) * rules["fuel_penalty_per_001"], 2)))
    if fuel_liters <= 0.05:
        fuel_note = "全程几乎零耗油，纯绿电与储能保供表现优秀"
        fuel_key, fuel_params = "fuel_zero", {}
    elif fuel_score >= fuel_max - 1.0:
        fuel_note = f"累计耗油 {fuel_liters:.2f} L（单耗 {fuel_intensity:.3f} L/kWh），燃油经济性良好"
        fuel_key, fuel_params = "fuel_good", {"liters": round(fuel_liters, 2), "intensity": round(fuel_intensity, 3)}
    else:
        fuel_note = f"累计耗油 {fuel_liters:.2f} L（单耗 {fuel_intensity:.3f} L/kWh），可优先调用储能/氢能降油"
        fuel_key, fuel_params = "fuel_high", {"liters": round(fuel_liters, 2), "intensity": round(fuel_intensity, 3)}

    total_score = round(min(100.0, max(0.0, restore_score + violation_score + curtailment_score + fuel_score)), 1)
    if total_score >= 90.0:
        grade = "A（优秀）"
    elif total_score >= 80.0:
        grade = "B（良好）"
    elif total_score >= 60.0:
        grade = "C（合格）"
    else:
        grade = "D（待提升）"

    comments = [restore_note, violation_note, curtailment_note, fuel_note]
    return {
        "total_score": total_score,
        "grade": grade,
        "breakdown": {
            "restore": {"score": restore_score, "max": restore_max, "note": restore_note, "note_key": restore_key, "note_params": restore_params},
            "violation": {"score": violation_score, "max": viol_max, "note": violation_note, "note_key": viol_key, "note_params": viol_params},
            "curtailment": {"score": curtailment_score, "max": curt_max, "note": curtailment_note, "note_key": curt_key, "note_params": curt_params},
            "fuel": {"score": fuel_score, "max": fuel_max, "note": fuel_note, "note_key": fuel_key, "note_params": fuel_params},
        },
        "fuel_intensity_l_per_kwh": round(fuel_intensity, 4),
        "restore_wall_seconds": restore_wall_sec,
        "summary_comment": "；".join(comments) + "。",
    }


class DrillAssessmentManager:
    """多学员分组演练与自动打分管理器（线程安全 + JSON 持久化）。"""

    def __init__(
        self,
        *,
        cluster_manager: Any,
        runtime_root: str | Path,
        http_client: Callable[..., dict[str, Any]] = _default_http_json,
        poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        enable_background_poller: bool = True,
    ) -> None:
        self._cluster = cluster_manager
        self._runtime_root = Path(runtime_root).resolve()
        self._store_path = self._runtime_root / "drill_assessment.json"
        self._http = http_client
        self._poll_interval = max(0.2, float(poll_interval_seconds))
        self._lock = threading.RLock()
        self._start_lock = threading.Lock()
        self._sample_lock = threading.Lock()
        self._disk_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="drill-io")
        self._stop_event = threading.Event()
        self._poller_thread: Optional[threading.Thread] = None
        self._last_disk_save_mono = 0.0
        self._dirty = False

        self._scenarios: list[dict[str, Any]] = []
        self._groups: list[dict[str, Any]] = []
        self._sessions: list[dict[str, Any]] = []
        # 学员台实时联调报到状态（按 group_id 索引，内存态，18s 内视作在线）
        self._trainee_checkins: dict[str, dict[str, Any]] = {}

        self._load_store()
        self._ensure_defaults()

        if enable_background_poller:
            self._poller_thread = threading.Thread(
                target=self._poll_loop,
                name="drill-assessment-poller",
                daemon=True,
            )
            self._poller_thread.start()

    def close(self) -> None:
        """停止后台采集线程、关闭线程池并强制落盘。"""
        self._stop_event.set()
        if self._poller_thread is not None and self._poller_thread.is_alive():
            self._poller_thread.join(timeout=2.0)
        self._executor.shutdown(wait=False, cancel_futures=True)
        raw_text = None
        with self._lock:
            raw_text = self._serialize_store_locked()
            self._dirty = False
            self._last_disk_save_mono = time.monotonic()
        if raw_text is not None:
            self._write_store_text(raw_text)

    def _load_store(self) -> None:
        if not self._store_path.is_file():
            return
        try:
            raw = json.loads(self._store_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._scenarios = list(raw.get("scenarios") or [])
                self._groups = list(raw.get("groups") or [])
                self._sessions = list(raw.get("sessions") or [])
        except Exception as exc:
            logger.warning("读取演练考核数据失败，将使用默认初始化：%s", exc)

    def _serialize_store_locked(self) -> str:
        payload = {
            "version": STORE_VERSION,
            "updated_at": _now_iso(),
            "scenarios": self._scenarios,
            "groups": self._groups,
            "sessions": self._sessions[:60],
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    def _write_store_text(self, text: str) -> None:
        with self._disk_lock:
            try:
                self._store_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path = self._store_path.with_suffix(".tmp")
                tmp_path.write_text(text, encoding="utf-8")
                tmp_path.replace(self._store_path)
            except Exception as exc:
                logger.warning("持久化演练考核数据失败：%s", exc)

    def _save_store_locked(self, *, force: bool = True) -> None:
        """在锁内序列化数据并在释放磁盘锁下安全落盘；非强制模式下按 6s 节流。"""
        now_mono = time.monotonic()
        self._dirty = True
        if not force and (now_mono - self._last_disk_save_mono) < 6.0:
            return
        text = self._serialize_store_locked()
        self._dirty = False
        self._last_disk_save_mono = now_mono
        self._write_store_text(text)

    def _catalog_snapshot(self) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, str]]:
        """在锁外单次读取集群目录，构造 model_id 与 base_url 索引避免持锁跨锁探测。"""
        model_ids: list[str] = []
        model_map: dict[str, dict[str, Any]] = {}
        url_to_model: dict[str, str] = {}
        if self._cluster is None:
            return model_ids, model_map, url_to_model
        try:
            cat = self._cluster.catalog()
        except Exception:
            return model_ids, model_map, url_to_model
        for item in (cat.get("models") if isinstance(cat, Mapping) else None) or []:
            if not isinstance(item, Mapping):
                continue
            mid = str(item.get("id") or "")
            if not mid:
                continue
            model_ids.append(mid)
            svc = item.get("service") if isinstance(item.get("service"), Mapping) else {}
            base_url = self._normalize_url(svc.get("base_url"))
            model_map[mid] = {
                "id": mid,
                "name": str(item.get("name") or mid),
                "service_state": str(svc.get("state") or "stopped"),
                "base_url": base_url,
                "access_link": str(svc.get("access_link") or ""),
                "port": svc.get("port"),
            }
            if base_url:
                url_to_model[base_url] = mid
        return model_ids, model_map, url_to_model

    def has_running_model(self, model_id: str) -> bool:
        """检查指定模型是否正被进行中的演练场次占用。"""
        target = str(model_id or "").strip()
        if not target:
            return False
        with self._lock:
            for sess in self._sessions:
                if sess.get("status") == "running":
                    if any(str(g.get("model_id") or "") == target for g in (sess.get("groups") or [])):
                        return True
        return False

    def _available_model_ids(self) -> list[str]:
        try:
            cat = self._cluster.catalog() if self._cluster is not None else {}
            models = cat.get("models") if isinstance(cat, Mapping) else []
            return [str(m.get("id") or "") for m in models if isinstance(m, Mapping) and m.get("id")]
        except Exception:
            return []

    def _ensure_defaults(self) -> None:
        with self._lock:
            changed = False
            existing_ids = {str(s.get("id") or "") for s in self._scenarios}
            for builtin in default_builtin_scenarios():
                if builtin["id"] not in existing_ids:
                    self._scenarios.append(builtin)
                    changed = True

            # 如果首次运行尚无分组，基于现有模型自动预置 2 个默认演练小组，开箱即可直接开考
            if not self._groups:
                model_ids = self._available_model_ids()
                first_model = next((m for m in model_ids if m == "秦岭站"), model_ids[0] if model_ids else "IEEE118")
                second_model = next((m for m in model_ids if m != first_model), first_model)
                self._groups = [
                    {
                        "id": "grp-alpha",
                        "name": "第一组（极地保供 A 组）",
                        "members": ["张明", "李华"],
                        "model_id": first_model,
                        "remark": "主站演练小组",
                        "created_at": _now_iso(),
                    },
                    {
                        "id": "grp-beta",
                        "name": "第二组（新能源调控 B 组）",
                        "members": ["王强", "赵敏"],
                        "model_id": second_model,
                        "remark": "对照演练小组",
                        "created_at": _now_iso(),
                    },
                ]
                changed = True

            if changed:
                self._save_store_locked()

    def _model_service_info(self, model_id: str) -> dict[str, Any]:
        if self._cluster is None:
            return {}
        cat = self._cluster.catalog()
        for item in cat.get("models") or []:
            if str(item.get("id") or "") == str(model_id):
                svc = item.get("service") if isinstance(item.get("service"), Mapping) else {}
                return {
                    "model_id": model_id,
                    "state": str(svc.get("state") or "stopped"),
                    "base_url": str(svc.get("base_url") or "").rstrip("/"),
                    "access_link": str(svc.get("access_link") or ""),
                    "port": svc.get("port"),
                }
        return {}

    def _normalize_url(self, value: Any) -> str:
        return str(value or "").strip().rstrip("/")

    def checkin_trainee(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """登记学员台联调报到与实时调控状态，供教员台实时监控显示。"""
        group_id = str(payload.get("group_id") or "").strip()
        model_id = str(payload.get("model_id") or payload.get("teacher_model_id") or "").strip()
        service_url = self._normalize_url(payload.get("service_url") or payload.get("teacher_api_base"))
        now_mono = time.monotonic()

        # 锁外单次读取集群目录，避免持 self._lock 逐组跨锁探测
        url_matched_model = ""
        if not group_id and service_url:
            _, _, url_to_model = self._catalog_snapshot()
            url_matched_model = url_to_model.get(service_url, "")

        with self._lock:
            matched_group: Optional[dict[str, Any]] = None
            if group_id:
                matched_group = next((g for g in self._groups if str(g.get("id") or "") == group_id), None)
            if matched_group is None and url_matched_model:
                matched_group = next((g for g in self._groups if str(g.get("model_id") or "") == url_matched_model), None)
            if matched_group is None and model_id:
                matched_group = next((g for g in self._groups if str(g.get("model_id") or "") == model_id), None)

            if matched_group is None:
                return {"ok": True, "matched": False, "group_id": ""}

            gid = str(matched_group.get("id") or "")
            receive_active = _parse_bool(payload.get("receive_active"), False)
            renewable_running = _parse_bool(payload.get("renewable_running"), False)
            mode_raw = str(payload.get("renewable_mode") or "").strip().lower()
            if mode_raw not in {"closed_loop", "open_loop", "manual"}:
                mode_raw = "closed_loop" if renewable_running else "manual"
            record = {
                "group_id": gid,
                "model_id": str(matched_group.get("model_id") or model_id),
                "trainee_model_id": str(payload.get("trainee_model_id") or ""),
                "trainee_origin": str(payload.get("trainee_origin") or ""),
                "receive_active": receive_active,
                "renewable_running": renewable_running or mode_raw == "closed_loop",
                "renewable_mode": mode_raw,
                "command_count": max(0, _to_int(payload.get("command_count"))),
                "last_seen_mono": now_mono,
                "updated_at": _now_iso(),
            }
            self._trainee_checkins[gid] = record
            return {"ok": True, "matched": True, "group_id": gid, "trainee_link": self._build_trainee_link_locked(gid, now_mono)}

    def _build_trainee_link_locked(self, group_id: str, now_mono: Optional[float] = None) -> dict[str, Any]:
        now = time.monotonic() if now_mono is None else now_mono
        rec = self._trainee_checkins.get(str(group_id or ""))
        if not rec:
            return {
                "online": False,
                "receive_active": False,
                "renewable_running": False,
                "renewable_mode": "manual",
                "command_count": 0,
                "trainee_model_id": "",
                "last_seen_seconds": None,
                "updated_at": "",
            }
        age = max(0.0, now - _to_float(rec.get("last_seen_mono"), now))
        online = age <= 18.0
        return {
            "online": online,
            "receive_active": bool(rec.get("receive_active")) if online else False,
            "renewable_running": bool(rec.get("renewable_running")) if online else False,
            "renewable_mode": str(rec.get("renewable_mode") or "manual") if online else "manual",
            "command_count": _to_int(rec.get("command_count")),
            "trainee_model_id": str(rec.get("trainee_model_id") or ""),
            "last_seen_seconds": round(age, 1),
            "updated_at": str(rec.get("updated_at") or ""),
        }

    def overview(self, *, session_limit: Optional[int] = None) -> dict[str, Any]:
        """返回前端演练考核页所需的全量状态：锁外读取集群目录、锁内深拷贝防迭代撕裂。"""
        model_ids, model_map, _ = self._catalog_snapshot()
        with self._lock:
            now_mono = time.monotonic()
            enriched_groups = []
            online_count = 0
            for grp in self._groups:
                mid = str(grp.get("model_id") or "")
                minfo = model_map.get(mid, {})
                tlink = self._build_trainee_link_locked(str(grp.get("id") or ""), now_mono)
                if tlink["online"]:
                    online_count += 1
                enriched_groups.append(
                    {
                        **copy.deepcopy(grp),
                        "service_state": minfo.get("service_state", "unknown"),
                        "service_url": minfo.get("base_url", ""),
                        "access_link": minfo.get("access_link", ""),
                        "trainee_link": tlink,
                    }
                )

            def _clone_session(session_item: Mapping[str, Any], attach_live_link: bool) -> dict[str, Any]:
                cloned = copy.deepcopy(dict(session_item))
                if attach_live_link:
                    for g in cloned.get("groups") or []:
                        gid = str(g.get("group_id") or "")
                        g["trainee_link"] = self._build_trainee_link_locked(gid, now_mono)
                return cloned

            active_sessions = [_clone_session(s, True) for s in self._sessions if s.get("status") == "running"]
            finished_count = sum(1 for s in self._sessions if s.get("status") != "running")
            source_sessions = self._sessions[: max(1, session_limit)] if session_limit else self._sessions
            all_sessions = [_clone_session(s, s.get("status") == "running") for s in source_sessions]
            return {
                "available_models": [dict(model_map[m]) for m in model_ids if m in model_map],
                "scenarios": copy.deepcopy(self._scenarios),
                "groups": enriched_groups,
                "active_session": active_sessions[0] if active_sessions else None,
                "active_sessions": active_sessions,
                "sessions": all_sessions,
                "summary": {
                    "group_count": len(self._groups),
                    "scenario_count": len(self._scenarios),
                    "running_session_count": len(active_sessions),
                    "finished_session_count": finished_count,
                    "online_trainee_count": online_count,
                },
            }

    # ==================== 考题库 CRUD ====================
    def save_scenario(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("考题名称不能为空")
        scn_id = str(payload.get("id") or "").strip() or f"scn-{uuid.uuid4().hex[:8]}"
        weather_in = payload.get("weather_preset") if isinstance(payload.get("weather_preset"), Mapping) else {}
        faults_in = payload.get("device_faults") if isinstance(payload.get("device_faults"), list) else []
        rules_in = payload.get("scoring_rules") if isinstance(payload.get("scoring_rules"), Mapping) else {}

        entry = {
            "id": scn_id,
            "name": name,
            "category": str(payload.get("category") or "自定义").strip() or "自定义",
            "difficulty": str(payload.get("difficulty") or "中级").strip() or "中级",
            "description": str(payload.get("description") or "").strip(),
            "simulation_mode": str(payload.get("simulation_mode") or "day").strip() or "day",
            "clock_speed": max(1, _to_int(payload.get("clock_speed"), 60)),
            "duration_minutes": max(1, _to_int(payload.get("duration_minutes"), 30)),
            "weather_preset": {
                "enabled": _parse_bool(weather_in.get("enabled"), False),
                "label": str(weather_in.get("label") or name),
                "wind_speed_mps": _to_float(weather_in.get("wind_speed_mps"), 10.0),
                "solar_irradiance_w_m2": _to_float(weather_in.get("solar_irradiance_w_m2"), 0.0),
                "air_temp_c": _to_float(weather_in.get("air_temp_c"), -20.0),
                "duration_minutes": max(1, _to_int(weather_in.get("duration_minutes"), 30)),
            },
            "device_faults": [
                {
                    "mode": str(f.get("mode") or "named"),
                    "dev_name": str(f.get("dev_name") or "").strip(),
                    "duration_minutes": max(1, _to_int(f.get("duration_minutes"), 15)),
                    "label": str(f.get("label") or f.get("dev_name") or "设备故障"),
                }
                for f in faults_in
                if isinstance(f, Mapping)
            ],
            "scoring_rules": _sanitize_scoring_rules(rules_in),
            "builtin": _parse_bool(payload.get("builtin"), False),
            "updated_at": _now_iso(),
        }

        with self._lock:
            idx = next((i for i, item in enumerate(self._scenarios) if item.get("id") == scn_id), -1)
            if idx >= 0:
                entry["builtin"] = bool(self._scenarios[idx].get("builtin", False))
                self._scenarios[idx] = entry
            else:
                self._scenarios.append(entry)
            self._save_store_locked()
        return entry

    def delete_scenario(self, scenario_id: str) -> dict[str, Any]:
        sid = str(scenario_id or "").strip()
        if not sid:
            raise ValueError("请指定要删除的考题 ID")
        with self._lock:
            before = len(self._scenarios)
            self._scenarios = [s for s in self._scenarios if s.get("id") != sid]
            if len(self._scenarios) == before:
                raise KeyError(f"未找到考题：{sid}")
            self._save_store_locked()
        return {"deleted": sid}

    # ==================== 学员分组 CRUD ====================
    def save_group(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("小组名称不能为空")
        raw_members = payload.get("members")
        if isinstance(raw_members, str):
            members = [m.strip() for m in raw_members.replace("，", ",").replace("、", ",").split(",") if m.strip()]
        elif isinstance(raw_members, list):
            members = [str(m).strip() for m in raw_members if str(m).strip()]
        else:
            members = []

        model_id = str(payload.get("model_id") or "").strip()
        clone_from = str(payload.get("clone_from_model") or "").strip()
        if clone_from and self._cluster is not None:
            new_model_name = str(payload.get("new_model_name") or f"演练_{name}").strip()
            cloned = self._cluster.clone_model(clone_from, new_model_name)
            model_id = str(cloned.get("id") or new_model_name)

        if not model_id:
            avail = self._available_model_ids()
            if not avail:
                raise ValueError("当前没有可绑定的仿真模型，请先准备至少一个电网模型")
            model_id = avail[0]

        grp_id = str(payload.get("id") or "").strip() or f"grp-{uuid.uuid4().hex[:8]}"
        entry = {
            "id": grp_id,
            "name": name,
            "members": members,
            "model_id": model_id,
            "remark": str(payload.get("remark") or "").strip(),
            "updated_at": _now_iso(),
        }

        with self._lock:
            idx = next((i for i, item in enumerate(self._groups) if item.get("id") == grp_id), -1)
            if idx >= 0:
                entry["created_at"] = self._groups[idx].get("created_at", _now_iso())
                self._groups[idx] = entry
            else:
                entry["created_at"] = _now_iso()
                self._groups.append(entry)
            self._save_store_locked()
        return entry

    def delete_group(self, group_id: str) -> dict[str, Any]:
        gid = str(group_id or "").strip()
        if not gid:
            raise ValueError("请指定要删除的小组 ID")
        with self._lock:
            before = len(self._groups)
            self._groups = [g for g in self._groups if g.get("id") != gid]
            if len(self._groups) == before:
                raise KeyError(f"未找到学员小组：{gid}")
            self._trainee_checkins.pop(gid, None)
            self._save_store_locked()
        return {"deleted": gid}

    # ==================== 演练开考、采样与自动打分 ====================
    def _ensure_model_running(self, model_id: str) -> str:
        info = self._model_service_info(model_id)
        if info.get("state") == "running" and info.get("base_url"):
            return info["base_url"]
        if self._cluster is None:
            raise RuntimeError(f"无法启动模型子服务：{model_id}")
        starter = getattr(self._cluster, "start", None) or getattr(self._cluster, "start_model", None)
        if not callable(starter):
            raise RuntimeError(f"当前集群管理器不支持自动启动模型子服务：{model_id}")
        starter(model_id)
        for _ in range(30):
            info = self._model_service_info(model_id)
            if info.get("state") == "running" and info.get("base_url"):
                return info["base_url"]
            time.sleep(0.25)
        raise RuntimeError(f"模型子服务启动超时：{model_id}")

    def _apply_scenario_to_service(self, base_url: str, scenario: Mapping[str, Any]) -> dict[str, Any]:
        """将考题的极端气象与设备故障按当前曲线契约安全下发到目标模型子服务并启动仿真时钟。"""
        applied: dict[str, Any] = {"weather_applied": False, "fault_count": 0, "fault_keys": [], "warnings": []}

        # 读取精简快照获取时钟；如需注入设备故障再按需查设备列表
        try:
            snap = self._http(
                f"{base_url}/api/snapshot?lite=1&measurements=0&devices=0&device_states=0&commands=0&static_meta=0&log_limit=20",
                method="GET",
            )
        except Exception as exc:
            applied["warnings"].append(f"读取初始快照失败: {exc}")
            snap = {}

        clock = snap.get("clock") if isinstance(snap.get("clock"), Mapping) else {}
        abs_min = _to_float(clock.get("absolute_minute"), _to_float(clock.get("minute"), 0.0))
        start_day = max(1, int(abs_min // 1440.0) + 1)
        start_min = int(abs_min % 1440.0)

        # 注入极端气象：优先查询 /api/external/realtime-inputs 获取权威采样网格与剩余点数，防止 400 越界
        weather_cfg = scenario.get("weather_preset") if isinstance(scenario.get("weather_preset"), Mapping) else {}
        if _parse_bool(weather_cfg.get("enabled"), False):
            try:
                dur_min = max(1, _to_int(weather_cfg.get("duration_minutes"), 30))
                w_point = {
                    "wind_speed_mps": _to_float(weather_cfg.get("wind_speed_mps"), 10.0),
                    "solar_irradiance_w_m2": _to_float(weather_cfg.get("solar_irradiance_w_m2"), 0.0),
                    "air_temp_c": _to_float(weather_cfg.get("air_temp_c"), -20.0),
                }
                schema: Mapping[str, Any] = {}
                try:
                    raw_schema = self._http(f"{base_url}/api/external/realtime-inputs", method="GET", timeout=4.0)
                    if isinstance(raw_schema, Mapping):
                        schema = raw_schema
                except Exception:
                    schema = {}

                target_pt = schema.get("target_point") if isinstance(schema.get("target_point"), Mapping) else {}
                contract = schema.get("curve_contract") if isinstance(schema.get("curve_contract"), Mapping) else {}
                interval_s = max(1, _to_int(contract.get("point_interval_seconds") or target_pt.get("point_interval_seconds"), 60))
                total_pts = _to_int(contract.get("point_count"), 0)
                start_idx = _to_int(target_pt.get("index"), -1)
                start_time_str = str(target_pt.get("time") or clock.get("time") or "00:00:00")

                req_pts = max(1, int(round((dur_min * 60.0) / interval_s)))
                if total_pts > 0 and start_idx >= 0:
                    remain_pts = max(1, total_pts - start_idx)
                    req_pts = min(req_pts, remain_pts)
                # 限制单次 points 长度上限，避免 hour 模式 1s 步长下构造超大数组
                if req_pts > 3600:
                    req_pts = 3600

                payload_weather: dict[str, Any] = {
                    "start_time": start_time_str,
                    "point_count": req_pts,
                    "point_interval_seconds": interval_s,
                    "points": [{"weather": w_point} for _ in range(req_pts)],
                }
                if start_idx >= 0 and target_pt.get("day"):
                    payload_weather["start_day"] = _to_int(target_pt.get("day"), start_day)
                self._http(
                    f"{base_url}/api/external/realtime-inputs",
                    method="POST",
                    payload=payload_weather,
                )
                applied["weather_applied"] = True
            except Exception as exc:
                applied["warnings"].append(f"注入气象工况失败: {exc}")

        # 注入设备故障（按需拉取设备清单，不覆盖教员已有手工故障，仅叠加并记录 fault_keys 供收卷精确清理）
        fault_specs = scenario.get("device_faults") if isinstance(scenario.get("device_faults"), list) else []
        if fault_specs:
            devices = snap.get("devices") if isinstance(snap.get("devices"), list) else []
            if not devices:
                try:
                    dev_res = self._http(f"{base_url}/api/devices", method="GET", timeout=4.0)
                    if isinstance(dev_res, Mapping) and isinstance(dev_res.get("devices"), list):
                        devices = dev_res["devices"]
                    elif isinstance(dev_res, list):
                        devices = dev_res
                except Exception:
                    devices = []
            fault_items: list[dict[str, Any]] = []
            injected_keys: list[str] = []
            for spec in fault_specs:
                if not isinstance(spec, Mapping):
                    continue
                mode = str(spec.get("mode") or "named")
                dur_min = max(1, _to_int(spec.get("duration_minutes"), 15))
                target_dev = None
                if mode == "auto_wind":
                    target_dev = next(
                        (
                            d
                            for d in devices
                            if isinstance(d, Mapping)
                            and ("风" in str(d.get("dev_name") or d.get("name") or "") or "wind" in str(d.get("dev_type") or "").lower())
                        ),
                        None,
                    )
                elif mode == "auto_pv":
                    target_dev = next(
                        (
                            d
                            for d in devices
                            if isinstance(d, Mapping)
                            and ("光伏" in str(d.get("dev_name") or d.get("name") or "") or "pv" in str(d.get("dev_type") or "").lower())
                        ),
                        None,
                    )
                else:
                    want = str(spec.get("dev_name") or "").strip()
                    target_dev = next(
                        (d for d in devices if isinstance(d, Mapping) and str(d.get("dev_name") or d.get("name") or "") == want),
                        None,
                    )
                if target_dev:
                    dev_type = str(target_dev.get("dev_type") or "")
                    dev_name = str(target_dev.get("dev_name") or target_dev.get("name") or "")
                    end_abs = abs_min + dur_min
                    clear_day = max(start_day, int(end_abs // 1440.0) + 1)
                    clear_min = int(end_abs % 1440.0)
                    if clear_day == start_day and clear_min <= start_min:
                        clear_min = min(1439, start_min + dur_min)
                    item: dict[str, Any] = {
                        "dev_type": dev_type,
                        "dev_name": dev_name,
                        "start_minute": start_min,
                        "clear_minute": clear_min,
                        "start_day": start_day,
                        "clear_day": clear_day,
                        "run_stat": 0,
                    }
                    if any(k in dev_type.lower() for k in ("cb", "breaker", "switch", "开关", "断路器")):
                        item["status"] = 0
                    fault_items.append(item)
                    injected_keys.append(f"{dev_type}|{dev_name}")
            if fault_items:
                try:
                    existing_items: list[dict[str, Any]] = []
                    try:
                        settings_res = self._http(f"{base_url}/api/settings", method="GET", timeout=3.0)
                        if isinstance(settings_res, Mapping) and isinstance(settings_res.get("device_faults"), list):
                            existing_items = [
                                dict(x) for x in settings_res["device_faults"]
                                if isinstance(x, Mapping) and f"{x.get('dev_type','')}|{x.get('dev_name','')}" not in injected_keys
                            ]
                    except Exception:
                        existing_items = []
                    self._http(f"{base_url}/api/device-faults", method="POST", payload={"items": existing_items + fault_items})
                    applied["fault_count"] = len(fault_items)
                    applied["fault_keys"] = injected_keys
                except Exception as exc:
                    applied["warnings"].append(f"注入设备故障失败: {exc}")

        # 调整倍率并启动时钟
        try:
            target_speed = max(1, _to_int(scenario.get("clock_speed"), 60))
            self._http(f"{base_url}/api/clock", method="POST", payload={"action": "set_speed", "speed": target_speed})
        except Exception:
            pass
        try:
            self._http(f"{base_url}/api/clock", method="POST", payload={"action": "start"})
        except Exception as exc:
            applied["warnings"].append(f"启动仿真时钟失败: {exc}")
        return applied

    def _notify_finalized_targets(self, notify_targets: list[tuple[str, list[str]]]) -> None:
        """在锁外并发通知已结束演练的小组模型暂停时钟并仅清理考题注入故障。"""
        if not notify_targets:
            return

        def _cleanup_one(item: tuple[str, list[str]]) -> None:
            url, fault_keys = item
            try:
                self._http(f"{url}/api/clock", method="POST", payload={"action": "pause"}, timeout=3.0)
            except Exception:
                pass
            if fault_keys:
                try:
                    remaining: list[dict[str, Any]] = []
                    try:
                        settings_res = self._http(f"{url}/api/settings", method="GET", timeout=2.5)
                        if isinstance(settings_res, Mapping) and isinstance(settings_res.get("device_faults"), list):
                            key_set = set(fault_keys)
                            remaining = [
                                dict(x) for x in settings_res["device_faults"]
                                if isinstance(x, Mapping) and f"{x.get('dev_type','')}|{x.get('dev_name','')}" not in key_set
                            ]
                    except Exception:
                        remaining = []
                    self._http(f"{url}/api/device-faults", method="POST", payload={"items": remaining}, timeout=3.0)
                except Exception:
                    pass

        try:
            futures = [self._executor.submit(_cleanup_one, target) for target in notify_targets]
            for fut in futures:
                try:
                    fut.result(timeout=6.0)
                except Exception:
                    pass
        except RuntimeError:
            for target in notify_targets:
                _cleanup_one(target)

    def start_session(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """按指定考题与参演小组列表一键开考（并发启动与注入，串行防双开考竞态）。"""
        scenario_id = str(payload.get("scenario_id") or "").strip()
        raw_group_ids = payload.get("group_ids")
        if not isinstance(raw_group_ids, list) or not raw_group_ids:
            raise ValueError("请至少选择一个参演学员小组")
        group_ids = [str(g).strip() for g in raw_group_ids if str(g).strip()]
        auto_start_clock = _parse_bool(payload.get("auto_start_clock", True), True)

        with self._start_lock:
            with self._lock:
                scenario_ref = next((s for s in self._scenarios if s.get("id") == scenario_id), None)
                if scenario_ref is None:
                    raise KeyError(f"未找到指定考题：{scenario_id}")
                selected_refs = [g for g in self._groups if g.get("id") in group_ids]
                if not selected_refs:
                    raise ValueError("所选学员小组不存在")
                scenario = copy.deepcopy(scenario_ref)
                selected_groups = copy.deepcopy(selected_refs)

            duration_min = max(1, _to_int(payload.get("duration_minutes"), _to_int(scenario.get("duration_minutes"), 30)))
            session_name = str(payload.get("title") or "").strip() or f"{scenario['name']} · {datetime.now().strftime('%m-%d %H:%M')}"

            now_mono = time.monotonic()
            # 同一模型仅启动和下发考题一次，避免多组共模时重复重置或重复下发故障
            unique_models: list[str] = []
            for grp in selected_groups:
                mid = str(grp.get("model_id") or "")
                if mid and mid not in unique_models:
                    unique_models.append(mid)

            def _prepare_model(mid: str) -> tuple[str, str, dict[str, Any], dict[str, Any]]:
                base_url = self._ensure_model_running(mid)
                applied = (
                    self._apply_scenario_to_service(base_url, scenario)
                    if auto_start_clock
                    else {"weather_applied": False, "fault_count": 0, "fault_keys": [], "warnings": []}
                )
                init_snap: dict[str, Any] = {}
                try:
                    init_snap = self._http(
                        f"{base_url}/api/snapshot?lite=1&measurements=0&devices=0&device_states=0&commands=0&static_meta=0&log_limit=50",
                        method="GET",
                    )
                except Exception as exc:
                    applied.setdefault("warnings", []).append(f"初始采样失败: {exc}")
                return mid, base_url, applied, init_snap

            prepared_by_model: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}
            if len(unique_models) <= 1:
                for mid in unique_models:
                    m_key, b_url, app_info, snap_info = _prepare_model(mid)
                    prepared_by_model[m_key] = (b_url, app_info, snap_info)
            else:
                futures = [self._executor.submit(_prepare_model, mid) for mid in unique_models]
                for fut in futures:
                    m_key, b_url, app_info, snap_info = fut.result()
                    prepared_by_model[m_key] = (b_url, app_info, snap_info)

            group_runs: list[dict[str, Any]] = []
            for grp in selected_groups:
                model_id = str(grp.get("model_id") or "")
                base_url, applied, init_snap = prepared_by_model[model_id]
                init_m = extract_snapshot_metrics(init_snap)
                initial_metrics = {
                    "samples": 0,
                    "sim_elapsed_minutes": 0.0,
                    "wall_elapsed_seconds": 0.0,
                    "outage_detected": bool(init_m["supply_outage"]),
                    "outage_active": bool(init_m["supply_outage"]),
                    "outage_start_sim_min": init_m["absolute_minute"] if init_m["supply_outage"] else None,
                    "outage_start_wall_mono": now_mono if init_m["supply_outage"] else None,
                    "restored": False,
                    "restore_sim_minutes": None,
                    "restore_wall_seconds": None,
                    "violation_count": 0,
                    "violation_events": [],
                    "last_alarm_count": init_m["alarm_count"],
                    "renewable_avail_kwh": 0.0,
                    "renewable_actual_kwh": 0.0,
                    "curtailed_kwh": 0.0,
                    "curtailment_rate_pct": 0.0,
                    "diesel_kwh": 0.0,
                    "fuel_liters": 0.0,
                    "load_kwh": 0.0,
                    "last_soc_pct": round(init_m["soc_pct"], 2),
                    "last_simu_time": init_m["simu_time"],
                    "last_run_id": init_m["run_id"],
                    "last_step_count": init_m["step_count"],
                    "last_abs_minute": init_m["absolute_minute"],
                    "last_log_seq": init_m["max_log_seq"],
                    "last_supply_ratio_pct": round(init_m["supply_ratio"] * 100.0, 1),
                    "last_wind_kw": round(init_m["wind_actual_kw"], 2),
                    "last_solar_kw": round(init_m["solar_actual_kw"], 2),
                    "last_diesel_kw": round(init_m["diesel_kw"], 2),
                    "last_load_kw": round(init_m["load_actual_kw"], 2),
                }
                score = compute_group_score(initial_metrics, scenario.get("scoring_rules"))
                group_runs.append(
                    {
                        "group_id": grp["id"],
                        "group_name": grp["name"],
                        "members": list(grp.get("members") or []),
                        "model_id": model_id,
                        "service_url": base_url,
                        "applied": copy.deepcopy(applied),
                        "started_mono": now_mono,
                        "started_abs_minute": init_m["absolute_minute"],
                        "status": "running",
                        "metrics": initial_metrics,
                        "score": score,
                        "rank": 1,
                    }
                )

            session = {
                "id": f"drill-{uuid.uuid4().hex[:8]}",
                "title": session_name,
                "scenario_id": scenario["id"],
                "scenario_name": scenario["name"],
                "scenario_snapshot": scenario,
                "duration_minutes": duration_min,
                "status": "running",
                "started_at": _now_iso(),
                "finished_at": "",
                "finish_reason": "",
                "groups": group_runs,
            }
            self._rerank_session_groups(session)

            with self._lock:
                # 二次收尾已有 running 场次，彻底防止并发双开考产生僵尸场次
                for existing in self._sessions:
                    if existing.get("status") == "running":
                        self._finalize_session_locked(existing, reason="新演练开考自动收卷", pause_clock=False)
                self._sessions.insert(0, session)
                self._sessions = self._sessions[:60]
                self._save_store_locked(force=True)
                return copy.deepcopy(session)

    def _update_group_from_snapshot(
        self,
        run: dict[str, Any],
        snapshot: Mapping[str, Any],
        rules: Mapping[str, Any],
        now_mono: float,
    ) -> bool:
        """按真实仿真快照增量更新单个小组的四项核心指标并重算得分（写时复制 + 完整浮点精度）。"""
        m_cur = extract_snapshot_metrics(snapshot)
        st = dict(run.get("metrics") or {})
        started_mono = _to_float(run.get("started_mono"), now_mono)
        st["wall_elapsed_seconds"] = round(max(0.0, now_mono - started_mono), 1)

        prev_run_id = _to_int(st.get("last_run_id"))
        cur_run_id = m_cur["run_id"]
        prev_step = _to_int(st.get("last_step_count"))
        prev_abs = _to_float(st.get("last_abs_minute"))
        cur_step = m_cur["step_count"]
        cur_abs = m_cur["absolute_minute"]

        # 若仿真时钟被重置（run_id 变化或步号明显倒退），刷新游标防采样卡死
        clock_reset = (cur_run_id != prev_run_id and prev_run_id != 0) or (cur_step < prev_step and cur_abs + 1e-6 < prev_abs)
        if clock_reset:
            st["last_run_id"] = cur_run_id
            st["last_step_count"] = cur_step
            st["last_abs_minute"] = cur_abs
            if m_cur["max_log_seq"] < _to_int(st.get("last_log_seq")):
                st["last_log_seq"] = m_cur["max_log_seq"]
            prev_step = cur_step
            prev_abs = cur_abs

        step_advanced = (cur_step > prev_step) or (cur_abs > prev_abs + 1e-6)
        # 若旧快照倒退则忽略观测量覆盖，避免并发旧帧回退显示
        if (not clock_reset) and (cur_step < prev_step or cur_abs + 1e-6 < prev_abs):
            return False

        dt_min = 0.0
        if step_advanced:
            if cur_abs > prev_abs + 1e-6:
                dt_min = min(60.0, cur_abs - prev_abs)
            else:
                dt_min = max(1.0 / 60.0, m_cur["step_minutes"] * max(1, cur_step - prev_step))
        dt_h = dt_min / 60.0

        if step_advanced:
            st["samples"] = _to_int(st.get("samples")) + 1
            st["sim_elapsed_minutes"] = _to_float(st.get("sim_elapsed_minutes")) + dt_min

            # 1. 恢复供电耗时跟踪（支持多次失电累加耗时；结束仍失电则 restored=False）
            outage_active = bool(st.get("outage_active", st.get("outage_detected") and not st.get("restored")))
            if m_cur["supply_outage"] and not outage_active:
                st["outage_detected"] = True
                st["outage_active"] = True
                st["outage_start_sim_min"] = cur_abs
                st["outage_start_wall_mono"] = now_mono
                st["restored"] = False
            elif outage_active and m_cur["supply_restored"]:
                st["outage_active"] = False
                st["restored"] = True
                o_sim = _to_float(st.get("outage_start_sim_min"), cur_abs)
                o_wall = _to_float(st.get("outage_start_wall_mono"), now_mono)
                prev_r_sim = _to_float(st.get("restore_sim_minutes"), 0.0)
                prev_r_wall = _to_float(st.get("restore_wall_seconds"), 0.0)
                st["restore_sim_minutes"] = round(prev_r_sim + max(0.0, cur_abs - o_sim), 2)
                st["restore_wall_seconds"] = round(prev_r_wall + max(0.0, now_mono - o_wall), 1)

            # 2. 越限次数统计（按日志自增 seq 精确去重；无日志时按边沿触发兜底防每步重复累加）
            last_seq = _to_int(st.get("last_log_seq"))
            new_alerts = [a for a in m_cur["alert_logs"] if _to_int(a.get("seq")) > last_seq]
            prev_alarm_cnt = _to_int(st.get("last_alarm_count"))
            if new_alerts:
                st["violation_count"] = _to_int(st.get("violation_count")) + len(new_alerts)
                events = list(st.get("violation_events") or [])
                events.extend(new_alerts)
                st["violation_events"] = events[-25:]
            elif m_cur["alarm_count"] > 0 and prev_alarm_cnt == 0 and not m_cur["alert_logs"]:
                st["violation_count"] = _to_int(st.get("violation_count")) + 1
            st["last_alarm_count"] = m_cur["alarm_count"]

            # 3. 弃风弃光率积分（保留完整浮点精度防小步长舍入漂移）
            avail_kw = m_cur["wind_avail_kw"] + m_cur["solar_avail_kw"]
            actual_kw = m_cur["wind_actual_kw"] + m_cur["solar_actual_kw"]
            curt_kw = max(0.0, avail_kw - actual_kw)
            avail_kwh = _to_float(st.get("renewable_avail_kwh")) + avail_kw * dt_h
            actual_kwh = _to_float(st.get("renewable_actual_kwh")) + actual_kw * dt_h
            curt_kwh = _to_float(st.get("curtailed_kwh")) + curt_kw * dt_h
            st["renewable_avail_kwh"] = avail_kwh
            st["renewable_actual_kwh"] = actual_kwh
            st["curtailed_kwh"] = curt_kwh
            if avail_kwh > 1e-6:
                st["curtailment_rate_pct"] = round(min(100.0, curt_kwh / avail_kwh * 100.0), 2)
            else:
                st["curtailment_rate_pct"] = 0.0

            # 4. 柴发耗油量积分（L）与负荷电量（kWh）
            fuel_rate = _to_float(rules.get("diesel_fuel_rate_l_per_kwh"), DEFAULT_DIESEL_FUEL_RATE_L_PER_KWH)
            no_load_rate = _to_float(rules.get("diesel_no_load_l_per_h"), DEFAULT_DIESEL_NO_LOAD_L_PER_H)
            diesel_kw = m_cur["diesel_kw"]
            step_fuel = (fuel_rate * diesel_kw + (no_load_rate * m_cur["diesel_online"] if diesel_kw > 0.5 else 0.0)) * dt_h
            st["diesel_kwh"] = _to_float(st.get("diesel_kwh")) + diesel_kw * dt_h
            st["fuel_liters"] = _to_float(st.get("fuel_liters")) + max(0.0, step_fuel)
            st["load_kwh"] = _to_float(st.get("load_kwh")) + m_cur["load_actual_kw"] * dt_h

            st["last_run_id"] = cur_run_id
            st["last_step_count"] = cur_step
            st["last_abs_minute"] = cur_abs
            if m_cur["max_log_seq"] > last_seq:
                st["last_log_seq"] = m_cur["max_log_seq"]

        # 刷新实时观测量
        st["last_soc_pct"] = round(m_cur["soc_pct"], 2)
        st["last_simu_time"] = m_cur["simu_time"]
        st["last_supply_ratio_pct"] = round(m_cur["supply_ratio"] * 100.0, 1)
        st["last_wind_kw"] = round(m_cur["wind_actual_kw"], 2)
        st["last_solar_kw"] = round(m_cur["solar_actual_kw"], 2)
        st["last_diesel_kw"] = round(m_cur["diesel_kw"], 2)
        st["last_load_kw"] = round(m_cur["load_actual_kw"], 2)

        run["metrics"] = st
        run["score"] = compute_group_score(st, rules)
        return step_advanced

    @staticmethod
    def _rerank_session_groups(session: dict[str, Any]) -> None:
        groups = session.get("groups") or []
        ranked = sorted(
            groups,
            key=lambda g: (
                -_to_float((g.get("score") or {}).get("total_score")),
                _to_int((g.get("metrics") or {}).get("violation_count")),
                _to_float((g.get("metrics") or {}).get("fuel_liters")),
            ),
        )
        for idx, item in enumerate(ranked, start=1):
            item["rank"] = idx

    def sample_active_sessions(self, *, blocking: bool = True) -> Optional[dict[str, Any]]:
        """对当前正在进行的演练场次并发执行精简快照采样与自动计分。"""
        if not self._sample_lock.acquire(blocking=blocking):
            return None
        notify_targets: list[tuple[str, list[str]]] = []
        result_snapshot: Optional[dict[str, Any]] = None
        try:
            with self._lock:
                active = next((s for s in self._sessions if s.get("status") == "running"), None)
                if active is None:
                    return None
                targets = [
                    (g["group_id"], g["service_url"])
                    for g in active.get("groups") or []
                    if g.get("service_url")
                ]
                session_id = active["id"]

            # 并发拉取精简快照，同 URL 去重避免多组共模重复 HTTP 请求
            unique_urls = list(dict.fromkeys(url for _, url in targets))
            url_snaps: dict[str, Mapping[str, Any]] = {}

            def _fetch_one(u: str) -> tuple[str, Optional[Mapping[str, Any]]]:
                try:
                    snap = self._http(
                        f"{u}/api/snapshot?lite=1&measurements=0&devices=0&device_states=0&commands=0&static_meta=0&log_limit=50",
                        method="GET",
                        timeout=4.0,
                    )
                    return u, snap
                except Exception as exc:
                    logger.warning("采样模型服务 (%s) 失败：%s", u, exc)
                    try:
                        from shared.simu.runtime_log import get_runtime_logger
                        get_runtime_logger().log_throttled(f"drill:fetch:{u}", "WARNING", "drill", "sample_service_failed", f"演练考核采样模型服务失败：{u}", cooldown_sec=60.0, exc=exc)
                    except Exception:
                        pass
                    return u, None

            if len(unique_urls) <= 1:
                for u in unique_urls:
                    _, snap = _fetch_one(u)
                    if snap is not None:
                        url_snaps[u] = snap
            else:
                futs = [self._executor.submit(_fetch_one, u) for u in unique_urls]
                for fut in futs:
                    u, snap = fut.result()
                    if snap is not None:
                        url_snaps[u] = snap

            snapshots: dict[str, Mapping[str, Any]] = {
                gid: url_snaps[url] for gid, url in targets if url in url_snaps
            }

            now_mono = time.monotonic()
            with self._lock:
                session = next((s for s in self._sessions if s.get("id") == session_id), None)
                if session is None or session.get("status") != "running":
                    return copy.deepcopy(session) if session else None
                rules = (session.get("scenario_snapshot") or {}).get("scoring_rules") or DEFAULT_SCORING_RULES
                duration_limit = max(1, _to_int(session.get("duration_minutes"), 30))
                any_changed = False
                all_reached = bool(session.get("groups"))

                for grp in session.get("groups") or []:
                    snap = snapshots.get(grp["group_id"])
                    if snap is not None:
                        if self._update_group_from_snapshot(grp, snap, rules, now_mono):
                            any_changed = True
                    elapsed = _to_float((grp.get("metrics") or {}).get("sim_elapsed_minutes"))
                    if elapsed < duration_limit:
                        all_reached = False

                self._rerank_session_groups(session)
                auto_finished = False
                if all_reached and duration_limit > 0:
                    notify_targets = self._finalize_session_locked(
                        session, reason="达到设定考核时长自动收卷", pause_clock=True
                    )
                    any_changed = True
                    auto_finished = True

                if any_changed:
                    self._save_store_locked(force=auto_finished)
                result_snapshot = copy.deepcopy(session)
        finally:
            self._sample_lock.release()

        if notify_targets:
            self._notify_finalized_targets(notify_targets)
        return result_snapshot

    def _poll_loop(self) -> None:
        while not self._stop_event.wait(self._poll_interval):
            try:
                self.sample_active_sessions(blocking=False)
            except Exception as exc:
                logger.warning("演练后台采样轮询异常：%s", exc)
                try:
                    from shared.simu.runtime_log import get_runtime_logger
                    get_runtime_logger().log_throttled("drill:poll_loop", "ERROR", "drill", "poll_loop_error", "演练考核后台采样轮询异常", cooldown_sec=60.0, exc=exc)
                except Exception:
                    pass

    def _finalize_session_locked(
        self,
        session: dict[str, Any],
        *,
        reason: str,
        pause_clock: bool,
    ) -> list[tuple[str, list[str]]]:
        """仅在锁内更新内存状态并收集待锁外通知的目标子服务列表，彻底消除持锁网络阻塞。"""
        session["status"] = "finished"
        session["finished_at"] = _now_iso()
        session["finish_reason"] = reason
        rules = (session.get("scenario_snapshot") or {}).get("scoring_rules") or DEFAULT_SCORING_RULES
        notify_targets: list[tuple[str, list[str]]] = []
        seen_urls: set[str] = set()
        for grp in session.get("groups") or []:
            grp["status"] = "finished"
            m = grp.get("metrics") or {}
            # 格式化最终落盘展示精度
            if isinstance(m, dict):
                m["sim_elapsed_minutes"] = round(_to_float(m.get("sim_elapsed_minutes")), 2)
                m["renewable_avail_kwh"] = round(_to_float(m.get("renewable_avail_kwh")), 4)
                m["renewable_actual_kwh"] = round(_to_float(m.get("renewable_actual_kwh")), 4)
                m["curtailed_kwh"] = round(_to_float(m.get("curtailed_kwh")), 4)
                m["diesel_kwh"] = round(_to_float(m.get("diesel_kwh")), 4)
                m["fuel_liters"] = round(_to_float(m.get("fuel_liters")), 3)
                m["load_kwh"] = round(_to_float(m.get("load_kwh")), 4)
            grp["score"] = compute_group_score(m, rules)
            url = str(grp.get("service_url") or "").strip()
            if pause_clock and url and url not in seen_urls:
                seen_urls.add(url)
                applied = grp.get("applied") or {}
                fkeys = list(applied.get("fault_keys") or [])
                if not fkeys and _to_int(applied.get("fault_count")) > 0:
                    fkeys = ["__all__"]
                notify_targets.append((url, fkeys))
        self._rerank_session_groups(session)
        return notify_targets

    def finish_session(self, session_id: Optional[str] = None, *, pause_clock: bool = True) -> dict[str, Any]:
        """手动结束演练并生成最终成绩单（锁外并发通知暂停时钟与清理故障）。"""
        try:
            self.sample_active_sessions(blocking=True)
        except Exception:
            pass
        notify_targets: list[tuple[str, list[str]]] = []
        with self._lock:
            if session_id:
                session = next((s for s in self._sessions if s.get("id") == session_id), None)
            else:
                session = next((s for s in self._sessions if s.get("status") == "running"), None)
            if session is None:
                raise KeyError("当前没有进行中的演练场次")
            if session.get("status") == "running":
                notify_targets = self._finalize_session_locked(
                    session, reason="教员手动收卷评分", pause_clock=pause_clock
                )
                self._save_store_locked(force=True)
            result = copy.deepcopy(session)
        if notify_targets:
            self._notify_finalized_targets(notify_targets)
        return result

    def delete_session(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        if not sid:
            raise ValueError("请指定要删除的演练场次 ID")
        with self._lock:
            before = len(self._sessions)
            self._sessions = [s for s in self._sessions if s.get("id") != sid]
            if len(self._sessions) == before:
                raise KeyError(f"未找到演练记录：{sid}")
            self._save_store_locked()
        return {"deleted": sid}

    def get_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = next((s for s in self._sessions if s.get("id") == session_id), None)
            if session is None:
                raise KeyError(f"未找到演练场次：{session_id}")
            return json.loads(json.dumps(session, ensure_ascii=False))

    # ==================== 成绩单导出（CSV / HTML） ====================
    def export_session_csv(self, session_id: str) -> bytes:
        session = self.get_session(session_id)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "排名",
                "小组名称",
                "成员",
                "绑定模型",
                "总分",
                "等级",
                "恢复供电耗时(仿真分钟)",
                "恢复供电耗时(现实秒)",
                "越限次数",
                "弃风弃光率(%)",
                "耗油量(L)",
                "供电恢复得分",
                "防越限得分",
                "消纳得分",
                "节油得分",
                "综合评语",
            ]
        )
        groups = sorted(session.get("groups") or [], key=lambda g: _to_int(g.get("rank"), 99))
        for g in groups:
            m = g.get("metrics") or {}
            s = g.get("score") or {}
            bd = s.get("breakdown") or {}
            if not m.get("outage_detected"):
                restore_sim = "0（未失电）"
                restore_wall = "0"
            elif m.get("restored"):
                restore_sim = str(m.get("restore_sim_minutes", 0))
                restore_wall = str(m.get("restore_wall_seconds", 0))
            else:
                restore_sim = "未恢复"
                restore_wall = "未恢复"
            writer.writerow(
                [
                    g.get("rank", ""),
                    g.get("group_name", ""),
                    "、".join(g.get("members") or []),
                    g.get("model_id", ""),
                    s.get("total_score", 0),
                    s.get("grade", ""),
                    restore_sim,
                    restore_wall,
                    m.get("violation_count", 0),
                    m.get("curtailment_rate_pct", 0),
                    m.get("fuel_liters", 0),
                    (bd.get("restore") or {}).get("score", 0),
                    (bd.get("violation") or {}).get("score", 0),
                    (bd.get("curtailment") or {}).get("score", 0),
                    (bd.get("fuel") or {}).get("score", 0),
                    s.get("summary_comment", ""),
                ]
            )
        return ("\ufeff" + buf.getvalue()).encode("utf-8")

    def export_session_html(self, session_id: str) -> bytes:
        session = self.get_session(session_id)
        groups = sorted(session.get("groups") or [], key=lambda g: _to_int(g.get("rank"), 99))
        rows_html = []
        detail_cards = []
        for g in groups:
            m = g.get("metrics") or {}
            s = g.get("score") or {}
            bd = s.get("breakdown") or {}
            if not m.get("outage_detected"):
                restore_txt = "0 分钟（未失电）"
            elif m.get("restored"):
                restore_txt = f"{m.get('restore_sim_minutes', 0)} 分钟 / {m.get('restore_wall_seconds', 0)} 秒"
            else:
                restore_txt = "未恢复"
            rows_html.append(
                f"<tr>"
                f"<td><strong>#{g.get('rank', '-')}</strong></td>"
                f"<td><strong>{html.escape(str(g.get('group_name') or ''))}</strong></td>"
                f"<td>{html.escape('、'.join(g.get('members') or []) or '—')}</td>"
                f"<td><code>{html.escape(str(g.get('model_id') or ''))}</code></td>"
                f"<td class='num'><strong>{s.get('total_score', 0)}</strong></td>"
                f"<td>{html.escape(str(s.get('grade') or ''))}</td>"
                f"<td class='num'>{html.escape(restore_txt)}</td>"
                f"<td class='num'>{m.get('violation_count', 0)} 次</td>"
                f"<td class='num'>{m.get('curtailment_rate_pct', 0)}%</td>"
                f"<td class='num'>{m.get('fuel_liters', 0)} L</td>"
                f"</tr>"
            )
            detail_cards.append(
                f"<div class='card'>"
                f"<h3>#{g.get('rank', '-')} {html.escape(str(g.get('group_name') or ''))} — {s.get('total_score', 0)} 分（{html.escape(str(s.get('grade') or ''))}）</h3>"
                f"<p class='meta'>成员：{html.escape('、'.join(g.get('members') or []) or '—')} ｜ 绑定模型：{html.escape(str(g.get('model_id') or ''))} ｜ 仿真推进：{m.get('sim_elapsed_minutes', 0)} 分钟（{m.get('samples', 0)} 步）</p>"
                f"<ul>"
                f"<li><strong>供电恢复（{(bd.get('restore') or {}).get('score', 0)} / {(bd.get('restore') or {}).get('max', 30)}）</strong>：{html.escape(str((bd.get('restore') or {}).get('note') or ''))}</li>"
                f"<li><strong>防越限（{(bd.get('violation') or {}).get('score', 0)} / {(bd.get('violation') or {}).get('max', 25)}）</strong>：{html.escape(str((bd.get('violation') or {}).get('note') or ''))}</li>"
                f"<li><strong>新能源消纳（{(bd.get('curtailment') or {}).get('score', 0)} / {(bd.get('curtailment') or {}).get('max', 25)}）</strong>：{html.escape(str((bd.get('curtailment') or {}).get('note') or ''))}</li>"
                f"<li><strong>节油经济性（{(bd.get('fuel') or {}).get('score', 0)} / {(bd.get('fuel') or {}).get('max', 20)}）</strong>：{html.escape(str((bd.get('fuel') or {}).get('note') or ''))}</li>"
                f"</ul>"
                f"</div>"
            )

        doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>演练成绩单 - {html.escape(str(session.get('title') or ''))}</title>
<style>
  body {{ font-family: "PingFang SC","Microsoft YaHei",system-ui,sans-serif; margin: 24px; color: #0f172a; background: #f8fafc; }}
  .sheet {{ max-width: 1080px; margin: 0 auto; background: #fff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 26px 30px; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; }}
  .sub {{ color: #475569; font-size: 13px; margin: 0 0 18px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 14px 0 22px; font-size: 13px; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; vertical-align: middle; }}
  th {{ background: #f1f5f9; font-weight: 700; }}
  td.num {{ text-align: right; font-family: Consolas, monospace; }}
  .card {{ border: 1px solid #e2e8f0; border-left: 4px solid #0284c7; border-radius: 8px; padding: 12px 16px; margin-bottom: 12px; background: #f8fafc; }}
  .card h3 {{ margin: 0 0 6px; font-size: 15px; }}
  .meta {{ margin: 0 0 8px; font-size: 12px; color: #64748b; }}
  ul {{ margin: 0; padding-left: 20px; font-size: 13px; line-height: 1.65; }}
  .print-btn {{ float: right; padding: 6px 14px; border-radius: 6px; border: 1px solid #0284c7; background: #0284c7; color: #fff; cursor: pointer; font-weight: 600; }}
  @media print {{ body {{ background: #fff; margin: 0; }} .sheet {{ border: 0; padding: 0; }} .print-btn {{ display: none; }} }}
</style>
</head>
<body>
  <div class="sheet">
    <button class="print-btn" onclick="window.print()">打印 / 另存 PDF</button>
    <h1>极地微电网多学员分组演练成绩单</h1>
    <p class="sub">演练场次：{html.escape(str(session.get('title') or ''))} ｜ 考题：{html.escape(str(session.get('scenario_name') or ''))} ｜ 开始：{html.escape(str(session.get('started_at') or ''))} ｜ 结束：{html.escape(str(session.get('finished_at') or '进行中'))}</p>
    <table>
      <thead>
        <tr><th>排名</th><th>学员小组</th><th>成员</th><th>模型</th><th>总分</th><th>等级</th><th>恢复供电耗时</th><th>越限次数</th><th>弃风弃光率</th><th>耗油量</th></tr>
      </thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>
    {''.join(detail_cards)}
  </div>
</body>
</html>"""
        return doc.encode("utf-8")
