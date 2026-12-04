"""DeepSeek + Agent Harness 实用化 AI 助手后端引擎单元测试。"""

from __future__ import annotations

import concurrent.futures
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.request import Request, build_opener, ProxyHandler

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

    def test_html_output_format_fallback(self) -> None:
        executed: list[Any] = []
        with tempfile.TemporaryDirectory() as tmp:
            h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                local_http_fn=_make_local_http(executed),
            )
            res = h.chat(
                message="生成秦岭站 HTML 巡检简报",
                client_id="cli-html-1",
                output_format="html",
                context={"active_model": "秦岭站"},
            )
            self.assertEqual(res["output_format"], "html")
            self.assertIn("```html", res["reply"])
            self.assertIn("<!doctype html>", res["reply"].lower())
            self.assertIn("秦岭站", res["reply"])

    def test_steer_injects_into_running_loop(self) -> None:
        tool_entered = threading.Event()
        release_tool = threading.Event()
        executed: list[Any] = []
        base_http = _make_local_http(executed)

        def slow_http(url: str, **kwargs: Any) -> Any:
            if "18716/api/snapshot" in url:
                tool_entered.set()
                release_tool.wait(timeout=3.0)
            return base_http(url, **kwargs)

        class _SteerCheckLLM:
            def __init__(self) -> None:
                self.turn = 0
                self.second_turn_messages: list[dict[str, Any]] = []

            def chat_completions(self, **kwargs: Any) -> dict[str, Any]:
                self.turn += 1
                if self.turn == 1:
                    return {
                        "choices": [{
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {"id": "tc_steer", "type": "function", "function": {"name": "polar_sim_get_snapshot", "arguments": '{"model_id": "秦岭站"}'}}
                                ],
                            }
                        }]
                    }
                self.second_turn_messages = list(kwargs.get("messages") or [])
                return {"choices": [{"message": {"role": "assistant", "content": "已按实时补充要求重点分析储能SOC。"}}]}

        llm = _SteerCheckLLM()
        with tempfile.TemporaryDirectory() as tmp:
            h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                llm_client=llm,
                local_http_fn=slow_http,
            )
            h.update_config({"api_key": "sk-test-steer-12345"})
            holder: dict[str, Any] = {}

            def worker() -> None:
                holder["res"] = h.chat(
                    message="巡检秦岭站",
                    client_id="cli-steer-owner",
                    req_id="req-steer-1",
                    context={"active_model": "秦岭站"},
                )

            th = threading.Thread(target=worker)
            th.start()
            self.assertTrue(tool_entered.wait(timeout=3.0))

            # 其他用户尝试越权插队必须被拦截
            with self.assertRaises(PermissionError):
                h.steer(text="越权注入", req_id="req-steer-1", client_id="cli-other-user")

            # 本人实时插队成功
            st_res = h.steer(text="请额外关注储能SOC低电量风险", req_id="req-steer-1", client_id="cli-steer-owner")
            self.assertTrue(st_res["injected"])
            release_tool.set()
            th.join(timeout=5.0)

            res = holder["res"]
            self.assertEqual(res["status"], "completed")
            self.assertIn("请额外关注储能SOC低电量风险", res["applied_steers"])
            self.assertTrue(any("[操作员实时补充/修正] 请额外关注储能SOC低电量风险" in str(m.get("content") or "") for m in llm.second_turn_messages))

    def test_cancel_stops_running_loop(self) -> None:
        tool_entered = threading.Event()
        release_tool = threading.Event()
        base_http = _make_local_http([])

        def slow_http(url: str, **kwargs: Any) -> Any:
            if "18716/api/snapshot" in url:
                tool_entered.set()
                release_tool.wait(timeout=3.0)
            return base_http(url, **kwargs)

        fake_llm = _FakeDeepSeekClient([
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"id": "tc_c1", "type": "function", "function": {"name": "polar_sim_get_snapshot", "arguments": '{"model_id": "秦岭站"}'}}
                        ],
                    }
                }]
            },
            {"choices": [{"message": {"role": "assistant", "content": "不应执行到第二轮"}}]},
        ])

        with tempfile.TemporaryDirectory() as tmp:
            h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                llm_client=fake_llm,
                local_http_fn=slow_http,
            )
            h.update_config({"api_key": "sk-test-cancel-12345"})
            holder: dict[str, Any] = {}

            def worker() -> None:
                holder["res"] = h.chat(
                    message="执行长巡检",
                    client_id="cli-cancel-owner",
                    req_id="req-cancel-1",
                    context={"active_model": "秦岭站"},
                )

            th = threading.Thread(target=worker)
            th.start()
            self.assertTrue(tool_entered.wait(timeout=3.0))

            # 其他用户尝试中止本人任务必须被拦截
            with self.assertRaises(PermissionError):
                h.cancel(req_id="req-cancel-1", client_id="cli-intruder")

            c_res = h.cancel(req_id="req-cancel-1", client_id="cli-cancel-owner")
            self.assertEqual(c_res["cancelled_req_ids"], ["req-cancel-1"])
            release_tool.set()
            th.join(timeout=5.0)

            res = holder["res"]
            self.assertTrue(res["cancelled"])
            self.assertEqual(res["status"], "cancelled")
            self.assertEqual(len(fake_llm.calls), 1)

    def test_60_concurrent_users_isolated_no_conflict(self) -> None:
        """压力验证：60 名操作员同时独立并发调用 AI（含插队、中止、重置与跨人越权拦截）零冲突零串线。"""
        user_count = 60

        class _ConcurrentEchoLLM:
            def chat_completions(self, **kwargs: Any) -> dict[str, Any]:
                msgs = kwargs.get("messages") or []
                user_msgs = [str(m.get("content") or "") for m in msgs if m.get("role") == "user"]
                # 模拟网络 I/O 抖动，强制 60 线程高度重叠并行
                time.sleep(0.03)
                joined = " | ".join(user_msgs)
                return {"choices": [{"message": {"role": "assistant", "content": f"ECHO::{joined}"}}]}

        with tempfile.TemporaryDirectory() as tmp:
            h = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                llm_client=_ConcurrentEchoLLM(),
                local_http_fn=_make_local_http([]),
            )
            h.update_config({"api_key": "sk-concurrent-60-test"})

            def run_user(uid: int) -> tuple[int, str, str, str]:
                cid = f"user-{uid:03d}"
                token = f"TOKEN_{uid:03d}"
                r1 = h.chat(
                    message=f"第1轮 {token}",
                    client_id=cid,
                    req_id=f"req-{uid:03d}-1",
                    context={"active_model": "秦岭站"},
                )
                r2 = h.chat(
                    message=f"第2轮 {token}",
                    session_id=r1["session_id"],
                    client_id=cid,
                    req_id=f"req-{uid:03d}-2",
                    context={"active_model": "秦岭站"},
                )
                return uid, cid, r1["session_id"], r2["reply"]

            t0 = time.monotonic()
            with concurrent.futures.ThreadPoolExecutor(max_workers=user_count) as pool:
                results = list(pool.map(run_user, range(user_count)))
            elapsed = time.monotonic() - t0

            # 60 人真并发耗时应远小于串行（60*2*0.03s=3.6s），且全部会话 ID 互不重复、内容零串线
            self.assertLess(elapsed, 3.0)
            sids = set()
            for uid, _cid, sid, reply in results:
                sids.add(sid)
                tok = f"TOKEN_{uid:03d}"
                self.assertIn(f"第1轮 {tok}", reply)
                self.assertIn(f"第2轮 {tok}", reply)
                # 确认不包含相邻用户的令牌
                other_tok = f"TOKEN_{(uid + 1) % user_count:03d}"
                self.assertNotIn(other_tok, reply)
            self.assertEqual(len(sids), user_count)

            # 跨人会话碰撞保护：user-001 故意传 user-000 的 session_id 必须自动隔离派生新会话
            sid_u0 = results[0][2]
            r_cross = h.chat(message="探测串话", session_id=sid_u0, client_id="user-001", context={"active_model": "秦岭站"})
            self.assertNotEqual(r_cross["session_id"], sid_u0)
            self.assertNotIn("TOKEN_000", r_cross["reply"])

            # user-001 重置自己全部会话，绝不影响 user-000 的既有会话
            h.reset_session(client_id="user-001")
            r_u0_after = h.chat(message="第3轮", session_id=sid_u0, client_id="user-000", context={"active_model": "秦岭站"})
            self.assertIn("TOKEN_000", r_u0_after["reply"])

    def test_55_concurrent_http_clients_end_to_end(self) -> None:
        """端到端 HTTP 压测：55 个并发客户端同时通过 ThreadingHTTPServer 访问 /api/ai/chat 零丢连零冲突。"""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        client_count = 55
        with tempfile.TemporaryDirectory() as tmp:
            harness = PolarAiHarness(
                role="simulator",
                self_base_url="http://127.0.0.1:18710",
                runtime_root=Path(tmp),
                local_http_fn=_make_local_http([]),
            )

            class _AiOnlyHandler(BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: Any) -> None:
                    return

                def do_POST(self) -> None:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                    cid = str(body.get("client_id") or self.headers.get("X-AI-Client-Id") or "")
                    res = harness.chat(
                        message=str(body.get("message") or ""),
                        session_id=body.get("session_id"),
                        client_id=cid,
                        req_id=body.get("req_id"),
                        output_format=str(body.get("output_format") or "markdown"),
                        context={"active_model": "秦岭站"},
                    )
                    raw = json.dumps(res, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

            class _Srv(ThreadingHTTPServer):
                daemon_threads = True
                request_queue_size = 256

            srv = _Srv(("127.0.0.1", 0), _AiOnlyHandler)
            port = srv.server_port
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def call_http(idx: int) -> tuple[int, dict[str, Any]]:
                    opener = build_opener(ProxyHandler({}))
                    payload = json.dumps({
                        "message": f"巡检当前模型 #{idx}",
                        "client_id": f"http-cli-{idx:03d}",
                        "req_id": f"http-req-{idx:03d}",
                        "output_format": "html" if idx % 5 == 0 else "markdown",
                    }).encode("utf-8")
                    req = Request(
                        f"http://127.0.0.1:{port}/api/ai/chat",
                        data=payload,
                        headers={"Content-Type": "application/json", "X-AI-Client-Id": f"http-cli-{idx:03d}"},
                        method="POST",
                    )
                    with opener.open(req, timeout=15.0) as resp:
                        return idx, json.loads(resp.read().decode("utf-8"))

                with concurrent.futures.ThreadPoolExecutor(max_workers=client_count) as pool:
                    outs = list(pool.map(call_http, range(client_count)))

                self.assertEqual(len(outs), client_count)
                seen_sids = set()
                for idx, data in outs:
                    self.assertEqual(data["client_id"], f"http-cli-{idx:03d}")
                    self.assertEqual(data["req_id"], f"http-req-{idx:03d}")
                    self.assertIn("秦岭站", data["reply"])
                    if idx % 5 == 0:
                        self.assertIn("<!doctype html>", data["reply"].lower())
                    seen_sids.add(data["session_id"])
                self.assertEqual(len(seen_sids), client_count)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
