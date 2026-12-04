"""DeepSeek + Agent Harness 实用化 AI 助手后端引擎单元测试。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping, Optional

_SHARED_DIR = str(Path(__file__).resolve().parents[2] / "shared")
if _SHARED_DIR not in sys.path:
    sys.path.insert(0, _SHARED_DIR)

from shared.simu.ai_harness import PolarAiHarness


class _FakeDeepSeekClient:
    """可编程模拟 DeepSeek Chat Completions 响应队列。"""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def chat_completions(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(dict(kwargs))
        if not self._responses:
            return {"choices": [{"message": {"role": "assistant", "content": "已完成"}}]}
        return self._responses.pop(0)


def _make_local_http(executed_controls: list[Any]):
    def fake_http(url: str, *, method: str = "GET", payload: Optional[Mapping[str, Any]] = None, timeout: float = 12.0) -> Any:
        if "18710/api/models" in url:
            return {
                "models": [
                    {
                        "id": "秦岭站",
                        "name": "秦岭站",
                        "service": {"state": "running", "port": 18716, "base_url": "http://127.0.0.1:18716"},
                    }
                ]
            }
        if "18716/api/snapshot" in url:
            return {
                "clock": {"state": "running", "time": "02:30:00", "day": 1, "speed": 60, "step_count": 150},
                "summary": {"alarm_count": 1, "power_flow_alarm_count": 0, "measurement_alarm_count": 1},
                "compute": {"status": "ok"},
                "result": {"converged": True, "operating_warnings": ["储能1 SOC 偏低"]},
                "power_summary": {"load": 210.0, "wind": 90.0, "solar": 20.0, "diesel": 100.0, "soc": 24.5},
                "curve_boundary": {"wind_speed_mps": 8.5, "solar_irradiance_w_m2": 120.0, "air_temp_c": -26.0, "load_kw": 210.0},
                "runtime_logs": [{"seq": 12, "type": "运行告警", "level": "warn", "result": "储能 SOC 偏低"}],
            }
        if "18716/api/measurements" in url:
            return {
                "measurements": [
                    {"name": "储能1.SOC", "dev_name": "储能1", "value": 24.5, "unit": "%", "alarm": True, "valid": True},
                    {"name": "风电1.P", "dev_name": "风电1", "value": 90.0, "unit": "kW", "alarm": False, "valid": True},
                ]
            }
        if "18716/api/external/controls/execute" in url:
            executed_controls.append(dict(payload or {}))
            return {"ok": True, "applied": True}
        if "18720/api/models" in url:
            return {"models": [{"id": "新模型", "name": "新模型"}]}
        if "18720/api/trainee/receive-state" in url:
            return {"active": True, "teacher_api_base": "http://127.0.0.1:18716"}
        if "18720/api/trainee/diagnostics" in url:
            return {"latency_ms": 9.2, "error_count": 0}
        if "18720/api/trainee/renewable-control" in url:
            return {"enabled": True, "loopMode": "closed_loop", "runState": "running", "trend": [1, 2, 3]}
        return {"ok": True}

    return fake_http


class AiHarnessTests(unittest.TestCase):
    """验证 DeepSeek + Harness 核心能力、安全脱敏、本地兜底与高危审批门控。"""

    def test_config_persistence_and_secret_masking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            h1 = PolarAiHarness(role="simulator", self_base_url="http://127.0.0.1:18710", runtime_root=Path(tmp))
            pub0 = h1.get_public_config()
            self.assertEqual(pub0["role"], "simulator")
            self.assertGreaterEqual(pub0["tool_count"], 12)

            pub1 = h1.update_config({"api_key": "sk-1234567890abcdef", "model": "deepseek-reasoner", "approval_mode": "all_writes"})
            self.assertTrue(pub1["configured"])
            self.assertEqual(pub1["api_key_masked"], "sk-1****cdef")
            self.assertNotIn("sk-1234567890abcdef", json.dumps(pub1))

            # 传入脱敏占位符不应覆盖已保存密钥
            h1.update_config({"api_key": "sk-1****cdef"})
            h2 = PolarAiHarness(role="simulator", self_base_url="http://127.0.0.1:18710", runtime_root=Path(tmp))
            self.assertTrue(h2.get_public_config()["configured"])
            self.assertEqual(h2.get_public_config()["api_key_masked"], "sk-1****cdef")
            self.assertEqual(h2.get_public_config()["model"], "deepseek-reasoner")

    def test_local_fallback_without_api_key_runs_real_readonly_tools(self) -> None:
        executed: list[Any] = []
        with tempfile.TemporaryDirectory() as tmp:
            sim_h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                local_http_fn=_make_local_http(executed),
            )
            res = sim_h.chat(message="巡检当前模型并排查告警", context={"active_model": "秦岭站", "active_page": "overview"})
            self.assertEqual(res["mode"], "local_fallback")
            self.assertIn("秦岭站", res["reply"])
            self.assertIn("24.5%", res["reply"])
            self.assertGreaterEqual(len(res["trace"]), 2)
            self.assertEqual(res["pending_approvals"], [])

            trn_h = PolarAiHarness(
                role="trainee",
                self_base_url="http://127.0.0.1:18720",
                runtime_root=Path(tmp),
                local_http_fn=_make_local_http(executed),
            )
            res_t = trn_h.chat(message="联调诊断", context={"active_model": "新模型", "active_page": "screen"})
            self.assertEqual(res_t["mode"], "local_fallback")
            self.assertIn("接收中", res_t["reply"])
            self.assertIn("closed_loop", res_t["reply"])

    def test_deepseek_multi_step_readonly_loop_and_reasoning(self) -> None:
        executed: list[Any] = []
        fake_llm = _FakeDeepSeekClient([
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "reasoning_content": "先读取快照和告警测点。",
                        "tool_calls": [
                            {"id": "tc_1", "type": "function", "function": {"name": "polar_sim_get_snapshot", "arguments": '{"model_id": "秦岭站"}'}},
                            {"id": "tc_2", "type": "function", "function": {"name": "polar_sim_query_measurements", "arguments": '{"model_id": "秦岭站", "only_alarms": true}'}},
                        ],
                    }
                }]
            },
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "秦岭站当前潮流收敛，但储能1 SOC 降至 24.5% 触发低电量告警，建议适当抬升柴发出力。",
                    }
                }]
            },
        ])
        with tempfile.TemporaryDirectory() as tmp:
            h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                llm_client=fake_llm,
                local_http_fn=_make_local_http(executed),
            )
            h.update_config({"api_key": "sk-testkey12345678"})
            out = h.chat(message="帮我诊断秦岭站", context={"active_model": "秦岭站"})
            self.assertEqual(out["mode"], "deepseek")
            self.assertIn("24.5%", out["reply"])
            self.assertIn("先读取快照", out["reasoning"])
            self.assertEqual(len(out["trace"]), 2)
            self.assertEqual(out["pending_approvals"], [])
            self.assertEqual(len(fake_llm.calls), 2)

    def test_high_risk_approval_gate_approve_and_reject(self) -> None:
        executed: list[Any] = []
        fake_llm = _FakeDeepSeekClient([
            # 1. DeepSeek 请求下发高危遥调 -> 应被拦截等待审批
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "准备将柴发1出力上调至 150 kW，请审批。",
                        "tool_calls": [
                            {
                                "id": "tc_hi_1",
                                "type": "function",
                                "function": {
                                    "name": "polar_sim_execute_controls",
                                    "arguments": '{"model_id": "秦岭站", "yt_names": ["柴发1.P"], "yt_values": [150]}',
                                },
                            }
                        ],
                    }
                }]
            },
            # 2. 用户批准后 DeepSeek 收到执行成功回执并做总结
            {
                "choices": [{
                    "message": {"role": "assistant", "content": "已按批准执行柴发1遥调至 150 kW，下发成功。"}
                }]
            },
            # 3. 另一轮请求高危控机但将被拒绝
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "准备下发分闸操作，请审批。",
                        "tool_calls": [
                            {
                                "id": "tc_hi_2",
                                "type": "function",
                                "function": {
                                    "name": "polar_sim_execute_controls",
                                    "arguments": '{"model_id": "秦岭站", "yk_names": ["主开关"], "yk_values": [0]}',
                                },
                            }
                        ],
                    }
                }]
            },
            # 4. 拒绝后 DeepSeek 给出安全替代建议
            {
                "choices": [{
                    "message": {"role": "assistant", "content": "已取消分闸操作，保持当前供电不变。"}
                }]
            },
        ])

        with tempfile.TemporaryDirectory() as tmp:
            h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                llm_client=fake_llm,
                local_http_fn=_make_local_http(executed),
            )
            h.update_config({"api_key": "sk-testkey12345678"})

            # 第一轮：触发高危审批拦截，后端不得提前执行
            r1 = h.chat(message="把柴发1调到150kW", context={"active_model": "秦岭站"})
            self.assertEqual(len(executed), 0)
            self.assertEqual(len(r1["pending_approvals"]), 1)
            aid1 = r1["pending_approvals"][0]["approval_id"]

            # 用户点击批准 -> 后端执行并续跑总结
            r2 = h.approve(approval_id=aid1, decision="approve")
            self.assertEqual(len(executed), 1)
            self.assertEqual(executed[0]["yt_values"], [150])
            self.assertTrue(r2["refresh_ui"])
            self.assertIn("下发成功", r2["reply"])

            # 第二轮：用户点击拒绝 -> 后端不得新增执行
            r3 = h.chat(message="断开主开关", session_id=r1["session_id"], context={"active_model": "秦岭站"})
            aid2 = r3["pending_approvals"][0]["approval_id"]
            r4 = h.approve(approval_id=aid2, decision="reject")
            self.assertEqual(len(executed), 1)
            self.assertFalse(r4["refresh_ui"])
            self.assertIn("已取消", r4["reply"])

    def test_trainee_role_isolation_blocks_simulator_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trn_h = PolarAiHarness(role="trainee", self_base_url="http://127.0.0.1:18720", runtime_root=Path(tmp))
            tool_names = {t["name"] for t in trn_h.get_public_config()["tools"]}
            self.assertTrue(all(n.startswith("polar_trainee_") for n in tool_names))
            self.assertNotIn("polar_sim_execute_controls", tool_names)


if __name__ == "__main__":
    unittest.main()
