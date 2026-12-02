"""多学员分组演练与自动打分模块单元测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping, Optional

from simulator.simu.drill_manager import (
    DrillAssessmentManager,
    compute_group_score,
    extract_snapshot_metrics,
)


class _FakeCluster:
    """用于单元测试的轻量模拟集群管理器。"""

    def __init__(self, models: list[dict[str, Any]]) -> None:
        self._models = models

    def catalog(self) -> dict[str, Any]:
        return {"models": list(self._models)}

    def start_model(self, model_id: str) -> dict[str, Any]:
        for item in self._models:
            if item["id"] == model_id:
                item["service"]["state"] = "running"
                return item
        raise KeyError(model_id)

    def clone_model(self, source_id: str, new_name: str) -> dict[str, Any]:
        entry = {
            "id": new_name,
            "name": new_name,
            "service": {
                "state": "running",
                "base_url": "http://127.0.0.1:19999",
                "access_link": "127.0.0.1:19999",
                "port": 19999,
            },
        }
        self._models.append(entry)
        return entry


def _make_snapshot(
    *,
    step: int,
    minute: float,
    wind_actual: float = 100.0,
    wind_avail: float = 100.0,
    solar_actual: float = 0.0,
    solar_avail: float = 0.0,
    diesel_kw: float = 0.0,
    load_actual: float = 100.0,
    load_required: float = 100.0,
    dead_islands: int = 0,
    alert_seqs: Optional[list[int]] = None,
) -> dict[str, Any]:
    logs = [
        {"seq": s, "simu_time": f"00:{int(minute):02d}:00", "type": "运行告警", "target": "储能-1", "result": "过充越界", "level": "warn"}
        for s in (alert_seqs or [])
    ]
    return {
        "clock": {
            "state": "running",
            "step_count": step,
            "minute": int(minute),
            "absolute_minute": float(minute),
            "effective_step_minutes": 1.0,
            "time": f"00:{int(minute):02d}:00",
        },
        "summary": {
            "alarm_count": len(logs),
            "power_flow_alarm_count": 0,
            "measurement_alarm_count": len(logs),
        },
        "curve_boundary": {"load_kw": load_required},
        "result": {"converged": True},
        "power_summary": {
            "load": load_actual,
            "diesel": diesel_kw,
            "soc": 55.0,
            "flowGroups": {
                "dcWind": {"power": wind_actual, "maxAvailablePower": wind_avail, "deadIslandCount": 0},
                "acWind": {"power": 0.0, "maxAvailablePower": 0.0, "deadIslandCount": 0},
                "dcSolar": {"power": solar_actual, "maxAvailablePower": solar_avail, "deadIslandCount": 0},
                "acSolar": {"power": 0.0, "maxAvailablePower": 0.0, "deadIslandCount": 0},
                "diesel": {"power": diesel_kw, "onlineCount": 1 if diesel_kw > 0 else 0, "deadIslandCount": 0},
                "acLoad": {"power": load_actual, "targetPower": load_required, "deadIslandCount": dead_islands},
                "dcLoad": {"power": 0.0, "targetPower": 0.0, "deadIslandCount": 0},
            },
        },
        "devices": [{"dev_type": "ACGenerator", "dev_name": "交流风力发电机-1"}],
        "runtime_logs": logs,
    }


class DrillAssessmentTests(unittest.TestCase):
    """验证演练指标提取、四项打分规则、多组排名与成绩单导出。"""

    def test_extract_metrics_and_scoring_rules(self) -> None:
        snap = _make_snapshot(
            step=2,
            minute=2.0,
            wind_actual=80.0,
            wind_avail=100.0,
            diesel_kw=50.0,
            load_actual=80.0,
            load_required=100.0,
            dead_islands=1,
            alert_seqs=[10, 11],
        )
        m = extract_snapshot_metrics(snap)
        self.assertTrue(m["supply_outage"])
        self.assertEqual(m["dead_island_count"], 1)
        self.assertEqual(len(m["alert_logs"]), 2)

        # 全程未失电 + 0 越限 + 0 弃电 + 0 耗油应获满分 100
        perfect = compute_group_score(
            {
                "outage_detected": False,
                "restored": False,
                "violation_count": 0,
                "renewable_avail_kwh": 50.0,
                "curtailment_rate_pct": 0.0,
                "fuel_liters": 0.0,
                "load_kwh": 50.0,
            }
        )
        self.assertEqual(perfect["total_score"], 100.0)
        self.assertIn("A", perfect["grade"])

        # 未恢复供电 + 多次越限 + 30% 弃电 + 高耗油应明显扣分
        poor = compute_group_score(
            {
                "outage_detected": True,
                "restored": False,
                "violation_count": 6,
                "renewable_avail_kwh": 100.0,
                "curtailment_rate_pct": 30.0,
                "fuel_liters": 30.0,
                "load_kwh": 100.0,
            }
        )
        self.assertEqual(poor["breakdown"]["restore"]["score"], 0.0)
        self.assertLess(poor["total_score"], 60.0)

    def test_multi_group_drill_lifecycle_and_report_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cluster = _FakeCluster(
                [
                    {
                        "id": "M1",
                        "name": "M1",
                        "service": {"state": "running", "base_url": "http://127.0.0.1:19001", "access_link": "127.0.0.1:19001", "port": 19001},
                    },
                    {
                        "id": "M2",
                        "name": "M2",
                        "service": {"state": "running", "base_url": "http://127.0.0.1:19002", "access_link": "127.0.0.1:19002", "port": 19002},
                    },
                ]
            )

            # A 组：无失电、无越限、0% 弃风、0 耗油
            # B 组：第 1~7 分钟失电（恢复耗时 6 分钟）、2 次越限、20% 弃风、100 kW 柴发耗油
            seq_a = [
                _make_snapshot(step=0, minute=0.0, wind_actual=100, wind_avail=100, diesel_kw=0, load_actual=100, load_required=100),
                _make_snapshot(step=1, minute=1.0, wind_actual=100, wind_avail=100, diesel_kw=0, load_actual=100, load_required=100),
                _make_snapshot(step=7, minute=7.0, wind_actual=100, wind_avail=100, diesel_kw=0, load_actual=100, load_required=100),
                _make_snapshot(step=13, minute=13.0, wind_actual=100, wind_avail=100, diesel_kw=0, load_actual=100, load_required=100),
            ]
            seq_b = [
                _make_snapshot(step=0, minute=0.0, wind_actual=80, wind_avail=100, diesel_kw=100, load_actual=100, load_required=100),
                _make_snapshot(step=1, minute=1.0, wind_actual=80, wind_avail=100, diesel_kw=100, load_actual=50, load_required=100, dead_islands=1, alert_seqs=[101]),
                _make_snapshot(step=7, minute=7.0, wind_actual=80, wind_avail=100, diesel_kw=100, load_actual=100, load_required=100, dead_islands=0, alert_seqs=[101, 102]),
                _make_snapshot(step=13, minute=13.0, wind_actual=80, wind_avail=100, diesel_kw=100, load_actual=100, load_required=100, dead_islands=0, alert_seqs=[101, 102]),
            ]
            idx_map = {"19001": 0, "19002": 0}

            def fake_http(url: str, *, method: str = "GET", payload: Optional[Mapping[str, Any]] = None, timeout: float = 8.0) -> dict[str, Any]:
                if method == "GET" and "/api/snapshot" in url:
                    key = "19001" if "19001" in url else "19002"
                    arr = seq_a if key == "19001" else seq_b
                    pos = min(idx_map[key], len(arr) - 1)
                    idx_map[key] += 1
                    return arr[pos]
                return {"ok": True}

            mgr = DrillAssessmentManager(
                cluster_manager=cluster,
                runtime_root=Path(tmp),
                http_client=fake_http,
                enable_background_poller=False,
            )
            try:
                ov = mgr.overview()
                self.assertGreaterEqual(len(ov["scenarios"]), 5)
                self.assertEqual(len(ov["groups"]), 2)
                g_ids = [g["id"] for g in ov["groups"]]

                session = mgr.start_session(
                    {
                        "scenario_id": "scn-custom-current",
                        "group_ids": g_ids,
                        "duration_minutes": 30,
                        "auto_start_clock": False,
                    }
                )
                # 连续采样 3 次推进时间步
                mgr.sample_active_sessions()
                mgr.sample_active_sessions()
                mgr.sample_active_sessions()
                finished = mgr.finish_session(session["id"], pause_clock=False)

                groups = sorted(finished["groups"], key=lambda g: g["rank"])
                self.assertEqual(groups[0]["model_id"], "M1")
                self.assertEqual(groups[1]["model_id"], "M2")
                self.assertEqual(groups[0]["score"]["total_score"], 100.0)
                self.assertLess(groups[1]["score"]["total_score"], groups[0]["score"]["total_score"])

                # 校验 B 组四项核心指标精度
                mb = groups[1]["metrics"]
                self.assertTrue(mb["outage_detected"])
                self.assertTrue(mb["restored"])
                self.assertAlmostEqual(mb["restore_sim_minutes"], 6.0, places=2)
                self.assertEqual(mb["violation_count"], 2)
                self.assertAlmostEqual(mb["curtailment_rate_pct"], 20.0, places=1)
                self.assertGreater(mb["fuel_liters"], 5.0)

                # 校验 CSV 与 HTML 成绩单导出
                csv_bytes = mgr.export_session_csv(session["id"])
                html_bytes = mgr.export_session_html(session["id"])
                self.assertIn("恢复供电耗时", csv_bytes.decode("utf-8"))
                self.assertIn("极地微电网多学员分组演练成绩单", html_bytes.decode("utf-8"))
            finally:
                mgr.close()

    def test_trainee_checkin_and_online_status_in_overview(self) -> None:
        """验证学员台报到心跳能够按 group_id 或 service_url 精准关联并在 overview 中实时点亮在线状态。"""
        with tempfile.TemporaryDirectory() as tmp:
            cluster = _FakeCluster(
                [
                    {"id": "M1", "name": "M1", "service": {"state": "running", "base_url": "http://127.0.0.1:19101", "access_link": "http://127.0.0.1:19101"}},
                    {"id": "M2", "name": "M2", "service": {"state": "running", "base_url": "http://127.0.0.1:19102", "access_link": "http://127.0.0.1:19102"}},
                ]
            )
            mgr = DrillAssessmentManager(
                cluster_manager=cluster,
                runtime_root=Path(tmp),
                http_client=lambda *_args, **_kw: {"ok": True},
                enable_background_poller=False,
            )
            try:
                ov0 = mgr.overview()
                self.assertEqual(ov0["summary"]["online_trainee_count"], 0)
                first_gid = ov0["groups"][0]["id"]

                # 通过 service_url 自动匹配并上报闭环控制状态
                res = mgr.checkin_trainee(
                    {
                        "service_url": "http://127.0.0.1:19101",
                        "trainee_model_id": "本地模型",
                        "receive_active": True,
                        "renewable_running": True,
                        "renewable_mode": "closed_loop",
                        "command_count": 4,
                    }
                )
                self.assertTrue(res["matched"])
                self.assertEqual(res["group_id"], first_gid)

                ov1 = mgr.overview()
                self.assertEqual(ov1["summary"]["online_trainee_count"], 1)
                g0 = next(g for g in ov1["groups"] if g["id"] == first_gid)
                self.assertTrue(g0["trainee_link"]["online"])
                self.assertTrue(g0["trainee_link"]["receive_active"])
                self.assertEqual(g0["trainee_link"]["renewable_mode"], "closed_loop")
                self.assertEqual(g0["trainee_link"]["command_count"], 4)
            finally:
                mgr.close()

    def test_power_flow_compute_failed_and_operating_warnings(self) -> None:
        """验证潮流 compute.status=failed 触发失电判定，且仅记录真正越限告警不误算指令拒绝。"""
        snap = _make_snapshot(step=3, minute=3.0, load_actual=100.0, load_required=100.0)
        snap["compute"] = {"status": "failed"}
        snap["runtime_logs"] = [
            {"seq": 20, "simu_time": "00:03:00", "type": "遥控执行", "target": "开关-1", "result": "指令拒绝", "level": "warn"},
            {"seq": 21, "simu_time": "00:03:00", "type": "电压越限", "target": "母线-1", "result": "低电压告警", "level": "alarm"},
        ]
        snap["result"] = {"converged": False, "operating_warnings": ["母线频率越低限"]}
        m = extract_snapshot_metrics(snap)
        self.assertTrue(m["supply_outage"])
        # seq=20 是普通遥控拒绝，应被过滤；seq=21 告警日志与 operating_warnings 应保留
        seqs = [item["seq"] for item in m["alert_logs"]]
        self.assertIn(21, seqs)
        self.assertNotIn(20, seqs)
        self.assertIn("母线频率越低限", m["operating_warnings"])
        self.assertGreaterEqual(m["alarm_count"], 1)

    def test_negative_penalty_sanitization_and_note_keys(self) -> None:
        """验证异常负罚分参数会被钳制，单项分不会溢出且附带三语 note_key。"""
        score = compute_group_score(
            {
                "outage_detected": True,
                "restored": True,
                "restore_sim_minutes": 10.0,
                "violation_count": 5,
                "renewable_avail_kwh": 100.0,
                "curtailment_rate_pct": 25.0,
                "fuel_liters": 20.0,
                "load_kwh": 100.0,
            },
            rules_in={
                "restore_penalty_per_min": -10.0,
                "violation_penalty_each": -5.0,
                "curtailment_penalty_per_pct": -2.0,
                "fuel_penalty_per_liter_per_100kwh": -3.0,
            },
        )
        self.assertLessEqual(score["total_score"], 100.0)
        for key in ("restore", "violation", "curtailment", "fuel"):
            bd = score["breakdown"][key]
            self.assertGreaterEqual(bd["score"], 0.0)
            self.assertLessEqual(bd["score"], bd["max"])
            self.assertTrue(bd.get("note_key"))
            self.assertIsInstance(bd.get("note_params"), dict)

    def test_multiple_outages_and_has_running_model_and_delete_cleanup(self) -> None:
        """验证多次失电累加恢复耗时、演练中模型删除拦截以及删除分组清理心跳记录。"""
        with tempfile.TemporaryDirectory() as tmp:
            cluster = _FakeCluster(
                [
                    {"id": "M1", "name": "M1", "service": {"state": "running", "base_url": "http://127.0.0.1:19201", "access_link": "http://127.0.0.1:19201"}},
                    {"id": "M2", "name": "M2", "service": {"state": "running", "base_url": "http://127.0.0.1:19202", "access_link": "http://127.0.0.1:19202"}},
                ]
            )
            snaps = [
                _make_snapshot(step=0, minute=0.0, load_actual=100, load_required=100, dead_islands=0),
                _make_snapshot(step=1, minute=1.0, load_actual=40, load_required=100, dead_islands=1),
                _make_snapshot(step=4, minute=4.0, load_actual=100, load_required=100, dead_islands=0),
                _make_snapshot(step=5, minute=5.0, load_actual=40, load_required=100, dead_islands=1),
                _make_snapshot(step=7, minute=7.0, load_actual=100, load_required=100, dead_islands=0),
            ]
            pos = {"i": 0}

            def fake_http(url: str, *, method: str = "GET", payload: Optional[Mapping[str, Any]] = None, timeout: float = 8.0) -> dict[str, Any]:
                if method == "GET" and "/api/snapshot" in url:
                    idx = min(pos["i"], len(snaps) - 1)
                    pos["i"] += 1
                    return snaps[idx]
                return {"ok": True}

            mgr = DrillAssessmentManager(
                cluster_manager=cluster,
                runtime_root=Path(tmp),
                http_client=fake_http,
                enable_background_poller=False,
            )
            try:
                ov = mgr.overview()
                g1_id = ov["groups"][0]["id"]
                g2_id = ov["groups"][1]["id"]
                mgr.checkin_trainee({"group_id": g2_id, "service_url": "http://127.0.0.1:19202", "receive_active": True})
                self.assertEqual(mgr.overview()["summary"]["online_trainee_count"], 1)
                mgr.delete_group(g2_id)
                self.assertEqual(mgr.overview()["summary"]["online_trainee_count"], 0)

                session = mgr.start_session(
                    {
                        "scenario_id": "scn-custom-current",
                        "group_ids": [g1_id],
                        "duration_minutes": 30,
                        "auto_start_clock": False,
                    }
                )
                self.assertTrue(mgr.has_running_model("M1"))
                self.assertFalse(mgr.has_running_model("M2"))
                for _ in range(4):
                    mgr.sample_active_sessions()
                finished = mgr.finish_session(session["id"], pause_clock=False)
                self.assertFalse(mgr.has_running_model("M1"))
                m1 = finished["groups"][0]["metrics"]
                # 第 1~4 分(3min) + 第 5~7 分(2min) = 5.0 分钟累计失电恢复耗时
                self.assertAlmostEqual(m1["restore_sim_minutes"], 5.0, places=2)
                self.assertTrue(m1["restored"])
            finally:
                mgr.close()

    def test_fault_injection_preserves_teacher_manual_faults_and_cleans_only_drill(self) -> None:
        """验证开考保留教员原有手工故障，收卷仅清除本场考题注入故障。"""
        with tempfile.TemporaryDirectory() as tmp:
            cluster = _FakeCluster(
                [
                    {"id": "M1", "name": "M1", "service": {"state": "running", "base_url": "http://127.0.0.1:19301", "access_link": "http://127.0.0.1:19301"}},
                ]
            )
            posted_fault_updates: list[list[dict[str, Any]]] = []
            existing_manual = {
                "dev_type": "ACLine",
                "dev_name": "线路-手工保留",
                "start_day": 1,
                "start_minute": 10,
                "end_day": 1,
                "end_minute": 20,
                "action_type": "trip",
            }

            def fake_http(url: str, *, method: str = "GET", payload: Optional[Mapping[str, Any]] = None, timeout: float = 8.0) -> dict[str, Any]:
                if method == "GET" and "/api/snapshot" in url:
                    snap = _make_snapshot(step=1, minute=5.0)
                    snap["devices"] = [
                        {"dev_type": "ACGenerator", "dev_name": "交流风力发电机-1"},
                        {"dev_type": "Breaker", "dev_name": "主母联开关-1"},
                    ]
                    return snap
                if method == "GET" and "/api/settings" in url:
                    return {"device_faults": [dict(existing_manual)] if not posted_fault_updates else list(posted_fault_updates[-1])}
                if method == "POST" and "/api/device-faults" in url:
                    posted_fault_updates.append(list((payload or {}).get("items") or []))
                    return {"ok": True}
                if method == "GET" and "/api/external/realtime-inputs" in url:
                    return {
                        "target_point": {"index": 2, "day": 1, "time": "00:30:00", "point_interval_seconds": 60},
                        "curve_contract": {"point_interval_seconds": 60, "point_count": 60},
                    }
                return {"ok": True}

            mgr = DrillAssessmentManager(
                cluster_manager=cluster,
                runtime_root=Path(tmp),
                http_client=fake_http,
                enable_background_poller=False,
            )
            try:
                scn = mgr.save_scenario(
                    {
                        "name": "测试考题-故障与气象",
                        "duration_minutes": 60,
                        "weather_preset": {"enabled": True, "wind_speed_mps": 2.0, "solar_irradiance_w_m2": 100.0, "duration_minutes": 40},
                        "device_faults": [
                            {"mode": "named", "dev_name": "主母联开关-1", "duration_minutes": 20},
                        ],
                    }
                )
                g1_id = mgr.overview()["groups"][0]["id"]
                session = mgr.start_session(
                    {"scenario_id": scn["id"], "group_ids": [g1_id], "duration_minutes": 60, "auto_start_clock": True}
                )
                # 开考写入：应同时包含原有手工故障 + 新注入开关故障（且仅开关类写入 status=0）
                self.assertEqual(len(posted_fault_updates), 1)
                injected_names = [e["dev_name"] for e in posted_fault_updates[0]]
                self.assertIn("线路-手工保留", injected_names)
                self.assertIn("主母联开关-1", injected_names)
                breaker_entry = next(e for e in posted_fault_updates[0] if e["dev_name"] == "主母联开关-1")
                self.assertEqual(breaker_entry.get("status"), 0)

                mgr.finish_session(session["id"], pause_clock=True)
                # 收卷清理后：保留原手工故障，考题注入故障已移除
                self.assertEqual(len(posted_fault_updates), 2)
                remaining_names = [e["dev_name"] for e in posted_fault_updates[-1]]
                self.assertEqual(remaining_names, ["线路-手工保留"])
            finally:
                mgr.close()

    def test_trainee_teacher_host_ssrf_guard(self) -> None:
        """验证学员端教员地址安全守卫拦截公网/含凭据 URL 并放行本机与内网主机。"""
        import sys

        repo_root = Path(__file__).resolve().parents[2]
        shared_dir = str(repo_root / "shared")
        if shared_dir not in sys.path:
            sys.path.insert(0, shared_dir)
        from shared.simu.http_common import JsonApiError
        from shared.simu.http_routes import PolarMicrogridHandler

        dummy = PolarMicrogridHandler.__new__(PolarMicrogridHandler)
        dummy.server = type("_Srv", (), {"_ctx": type("_Ctx", (), {"exchange": None, "sim_url": "http://127.0.0.1:18710"})()})()
        self.assertTrue(dummy._is_trusted_teacher_host("127.0.0.1"))
        self.assertTrue(dummy._is_trusted_teacher_host("localhost"))
        self.assertTrue(dummy._is_trusted_teacher_host("192.168.1.20"))
        self.assertFalse(dummy._is_trusted_teacher_host("169.254.169.254"))
        self.assertFalse(dummy._is_trusted_teacher_host("8.8.8.8"))
        self.assertFalse(dummy._is_trusted_teacher_host("evil.example.com"))
        # 验证 _resolve_teacher_hub_url 拦截凭据与非 http 协议并返回 400 JsonApiError
        self.assertEqual(dummy._resolve_teacher_hub_url("http://127.0.0.1:18710/"), "http://127.0.0.1:18710")
        for bad_url in (
            "http://user:pass@127.0.0.1:18710",
            "file:///etc/passwd",
            "http://8.8.8.8:18710",
        ):
            with self.assertRaises(JsonApiError) as ctx:
                dummy._resolve_teacher_hub_url(bad_url)
            self.assertEqual(ctx.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
