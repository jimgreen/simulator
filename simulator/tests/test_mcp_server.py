"""极地微电网 MCP 服务端单元测试（含命名/安全标注校验与 Streamable HTTP 双路径协议测试）。"""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping, Optional

import httpx
from mcp_types.version import LATEST_PROTOCOL_VERSION

from mcp_server.client import PolarBackendClient
from mcp_server.run import build_streamable_http_app
from mcp_server.server import create_mcp_server

ALLOWED_PREFIXES = ("polar_sim_", "polar_drill_", "polar_trainee_", "polar_scada104_")
RISK_TAGS = ("[只读]", "[写操作]", "[高危写操作]", "[高危控机]", "[高危删除]")
MODERN_META = {
    "io.modelcontextprotocol/protocolVersion": LATEST_PROTOCOL_VERSION,
    "io.modelcontextprotocol/clientCapabilities": {},
}


def _make_fake_backend(recorded: list[tuple[str, str, Any]]) -> PolarBackendClient:
    """构造无网络依赖的仿真双端 Mock 后端客户端。"""

    def fake_http(
        url: str,
        *,
        method: str = "GET",
        payload: Optional[Mapping[str, Any]] = None,
        timeout: float = 12.0,
    ) -> Any:
        recorded.append((method.upper(), url, payload))
        if url.endswith("/api/health"):
            return {"ok": True, "status": "healthy"}
        if "18710/api/models" in url and method == "GET":
            return {
                "default_model": "秦岭站",
                "models": [
                    {
                        "id": "秦岭站",
                        "name": "秦岭站",
                        "service": {
                            "state": "running",
                            "port": 18716,
                            "base_url": "http://127.0.0.1:18716",
                            "access_link": "http://127.0.0.1:18716",
                        },
                    }
                ],
            }
        if "18720/api/models" in url and method == "GET":
            return {"models": [{"id": "新模型", "name": "新模型"}]}
        if "/api/drills/overview" in url:
            return {
                "summary": {"active": False, "group_count": 2, "scenario_count": 5},
                "active_session": None,
                "groups": [{"id": "grp-1", "name": "第一组", "model_id": "秦岭站"}],
                "scenarios": [{"id": "scn-blizzard-cutout", "name": "暴风雪风机切出保供演练"}],
                "sessions": [],
            }
        if "/api/drills/sessions/drill-abc/report" in url:
            return "排名,小组,总分\n1,第一组,96.5\n"
        if "/api/drills/sessions/start" in url:
            return {"session": {"id": "drill-abc", "status": "running"}, "summary": {"active": True}}
        if "/api/drills/sessions/finish" in url:
            return {"session": {"id": "drill-abc", "status": "finished"}, "summary": {"active": False}}
        if "18716/api/snapshot" in url:
            return {
                "clock": {"state": "running", "time": "01:15:00", "day": 1, "minute": 75, "absolute_minute": 75.0, "speed": 60, "step_count": 75},
                "summary": {"alarm_count": 0, "power_flow_alarm_count": 0, "measurement_alarm_count": 0},
                "compute": {"status": "ok"},
                "result": {"converged": True, "operating_warnings": []},
                "power_summary": {
                    "load": 180.0,
                    "wind": 120.0,
                    "solar": 40.0,
                    "diesel": 20.0,
                    "soc": 62.5,
                    "flowGroups": {"acLoad": {"power": 180.0, "deadIslandCount": 0}},
                },
                "curve_boundary": {"wind_speed_mps": 11.2, "solar_irradiance_w_m2": 320.0, "air_temp_c": -18.0, "load_kw": 180.0},
                "runtime_logs": [{"seq": 1, "type": "潮流计算", "level": "info", "result": "收敛"}],
            }
        if "18716/api/external/realtime-inputs" in url and method == "GET":
            return {
                "target_point": {"index": 1430, "day": 1, "time": "23:50:00", "point_interval_seconds": 60},
                "curve_contract": {"point_interval_seconds": 60, "point_count": 1440},
            }
        if "18716/api/external/realtime-inputs" in url and method == "POST":
            return {"ok": True, "accepted": len((payload or {}).get("points") or [])}
        if "18716/api/settings" in url and method == "GET":
            return {"device_faults": [{"dev_type": "ACLine", "dev_name": "已有手工故障"}], "measurement_faults": []}
        if "18716/api/device-faults" in url and method == "POST":
            return {"ok": True, "count": len((payload or {}).get("items") or [])}
        if "18716/api/external/controls/execute" in url:
            return {"ok": True, "executed": True}
        if "18720/api/trainee/renewable-control" in url:
            return {
                "enabled": True,
                "loopMode": "closed_loop",
                "runState": "running",
                "trend": [[1, 2, 3]] * 50,
                "trendRows": [[1, 2, 3]] * 50,
            }
        if "18720/api/trainee/drills/join" in url:
            return {"ok": True, "joined_group_id": (payload or {}).get("group_id")}
        if "18710/api/simulator104/service/process" in url:
            return {"ok": True, "action": (payload or {}).get("action")}
        return {"ok": True}

    return PolarBackendClient(
        simulator_url="http://127.0.0.1:18710",
        trainee_url="http://127.0.0.1:18720",
        http_fn=fake_http,
    )


class McpServerUnitTests(unittest.TestCase):
    """验证 MCP 工具命名规范、高危标注、业务调用与 Streamable HTTP 双路径协议合规性。"""

    def test_tool_naming_prefixes_and_security_annotations(self) -> None:
        recorded: list[tuple[str, str, Any]] = []
        mcp = create_mcp_server(_make_fake_backend(recorded))

        async def _inspect() -> tuple[list[Any], list[Any], list[Any]]:
            tools = await mcp.list_tools()
            resources = await mcp.list_resources()
            prompts = await mcp.list_prompts()
            return tools, resources, prompts

        tools, resources, prompts = asyncio.run(_inspect())
        self.assertEqual(len(tools), 37)
        self.assertEqual(len(resources), 4)
        self.assertEqual(len(prompts), 3)

        high_risk_names: set[str] = set()
        read_only_names: set[str] = set()
        for t in tools:
            self.assertTrue(
                t.name.startswith(ALLOWED_PREFIXES),
                f"工具 {t.name} 缺少统一模块前缀 {ALLOWED_PREFIXES}",
            )
            desc = str(t.description or "")
            self.assertTrue(
                any(desc.startswith(tag) for tag in RISK_TAGS),
                f"工具 {t.name} 描述缺少风险级别前缀：{desc[:30]}",
            )
            self.assertIsNotNone(t.annotations, f"工具 {t.name} 缺少 ToolAnnotations")
            if desc.startswith("[只读]"):
                self.assertTrue(t.annotations.read_only_hint, f"只读工具 {t.name} read_only_hint 应为 True")
                self.assertFalse(t.annotations.destructive_hint, f"只读工具 {t.name} destructive_hint 应为 False")
                read_only_names.add(t.name)
            elif desc.startswith(("[高危控机]", "[高危写操作]", "[高危删除]")):
                self.assertFalse(t.annotations.read_only_hint, f"高危工具 {t.name} read_only_hint 应为 False")
                self.assertTrue(t.annotations.destructive_hint, f"高危工具 {t.name} destructive_hint 应为 True")
                high_risk_names.add(t.name)

        # 确认核心控机与删改工具均纳入高危清单
        for expected_high_risk in (
            "polar_sim_control_service",
            "polar_sim_delete_model",
            "polar_sim_control_clock",
            "polar_sim_set_faults",
            "polar_sim_execute_controls",
            "polar_drill_start_session",
            "polar_drill_finish_session",
            "polar_drill_delete_entity",
            "polar_trainee_initialize_model",
            "polar_trainee_send_commands",
            "polar_trainee_control_renewable",
            "polar_trainee_join_drill",
            "polar_scada104_control_process",
            "polar_sim_set_runtime_log_retention",
        ):
            self.assertIn(expected_high_risk, high_risk_names)
        self.assertGreaterEqual(len(read_only_names), 17)

    def test_core_tool_calls_and_guards(self) -> None:
        recorded: list[tuple[str, str, Any]] = []
        mcp = create_mcp_server(_make_fake_backend(recorded))

        async def _call(name: str, args: dict[str, Any]) -> Any:
            res = await mcp.call_tool(name, args)
            self.assertFalse(res.is_error, f"Tool {name} returned is_error=True: {res}")
            if isinstance(res.structured_content, dict):
                return res.structured_content
            return json.loads(res.content[0].text)

        async def _run() -> None:
            snap = await _call("polar_sim_get_snapshot", {"model_id": "秦岭站"})
            self.assertEqual(snap["model_id"], "秦岭站")
            self.assertEqual(snap["power_summary"]["soc_pct"], 62.5)
            self.assertTrue(snap["compute"]["converged"])

            # 天气注入在 index=1430 / total=1440 下请求 30 分钟时，必须自动截断至剩余 10 点防 400
            weather = await _call(
                "polar_sim_inject_weather",
                {"model_id": "秦岭站", "preset": "blizzard_low_solar", "duration_minutes": 30},
            )
            self.assertEqual(weather["point_count"], 10)
            self.assertEqual(weather["weather"]["wind_speed_mps"], 27.0)

            # 故障追加应保留教员原有手工故障
            faults = await _call(
                "polar_sim_set_faults",
                {
                    "fault_kind": "device",
                    "action": "append",
                    "model_id": "秦岭站",
                    "items": [{"dev_type": "Breaker", "dev_name": "新增测试故障"}],
                },
            )
            self.assertEqual(faults["count"], 2)

            # 新能源控制响应自动剥离超长 trend* 点阵
            ren = await _call(
                "polar_trainee_control_renewable",
                {"action": "set_loop_mode", "loop_mode": "closed_loop"},
            )
            self.assertEqual(ren["loopMode"], "closed_loop")
            self.assertNotIn("trend", ren)
            self.assertNotIn("trendRows", ren)

            # 演练成绩单导出与落盘 + 路径穿越拦截
            with tempfile.TemporaryDirectory() as tmp:
                out_csv = Path(tmp) / "scorecard.csv"
                rep = await _call(
                    "polar_drill_export_report",
                    {"session_id": "drill-abc", "fmt": "csv", "save_path": str(out_csv)},
                )
                self.assertEqual(rep["format"], "csv")
                self.assertTrue(out_csv.exists())
                self.assertIn("96.5", out_csv.read_text(encoding="utf-8"))

            with self.assertRaises(Exception):
                await _call("polar_drill_export_report", {"session_id": "../etc/passwd", "fmt": "csv"})

        asyncio.run(_run())

    def test_streamable_http_protocol_on_mcp_and_api_mcp(self) -> None:
        """验证 Streamable HTTP 在 /mcp、/api/mcp 与 /health 上完整支持 mcp 2.4.1 (2026-07-28) 无状态协议与经典握手。"""
        self.assertEqual(LATEST_PROTOCOL_VERSION, "2026-07-28")
        recorded: list[tuple[str, str, Any]] = []
        app = build_streamable_http_app(
            _make_fake_backend(recorded),
            primary_path="/mcp",
            alias_path="/api/mcp",
            stateless_http=True,
            json_response=True,
        )

        async def _verify_endpoint(endpoint: str) -> None:
            base_headers = {
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            }

            async def _post_modern(
                client: httpx.AsyncClient,
                method: str,
                params: Optional[dict[str, Any]] = None,
                req_id: int = 1,
            ) -> dict[str, Any]:
                req_params = dict(params or {})
                req_params["_meta"] = dict(MODERN_META)
                hdrs = {
                    **base_headers,
                    "MCP-Protocol-Version": LATEST_PROTOCOL_VERSION,
                    "MCP-Method": method,
                }
                target_name = req_params.get("name") or req_params.get("uri")
                if isinstance(target_name, str):
                    hdrs["MCP-Name"] = target_name
                resp = await client.post(
                    endpoint,
                    headers=hdrs,
                    json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": req_params},
                )
                self.assertEqual(resp.status_code, 200, f"{endpoint} {method} -> {resp.status_code}: {resp.text}")
                body = resp.json()
                self.assertNotIn("error", body, f"JSON-RPC error on {method}: {body.get('error')}")
                return body["result"]

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:18730") as client:
                # 1. GET /health 与 /api/health
                for health_path in ("/health", "/api/health"):
                    h = await client.get(health_path)
                    self.assertEqual(h.status_code, 200)
                    self.assertTrue(h.json()["ok"])

                # 2. 最新 2026-07-28 协议：server/discover 无状态发现
                disc = await _post_modern(client, "server/discover", {}, req_id=1)
                self.assertIn(LATEST_PROTOCOL_VERSION, disc["supportedVersions"])
                self.assertIn("tools", disc["capabilities"])
                self.assertIn("resources", disc["capabilities"])
                self.assertIn("prompts", disc["capabilities"])
                server_info = (disc.get("_meta") or {}).get("io.modelcontextprotocol/serverInfo") or {}
                self.assertEqual(server_info.get("name"), "polar-microgrid-mcp")

                # 3. 兼容经典 initialize 握手
                r_init = await client.post(
                    endpoint,
                    headers=base_headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-11-25",
                            "capabilities": {},
                            "clientInfo": {"name": "unittest-client", "version": "2.4.1"},
                        },
                    },
                )
                self.assertEqual(r_init.status_code, 200, r_init.text)
                init_json = r_init.json()
                self.assertIn("result", init_json)
                self.assertEqual(init_json["result"]["serverInfo"]["name"], "polar-microgrid-mcp")

                # 4. tools/list（2026-07-28 无状态请求）
                tool_list = (await _post_modern(client, "tools/list", {}, req_id=3))["tools"]
                self.assertEqual(len(tool_list), 37)
                # 校验响应中保留了 annotations 与高危 destructiveHint
                by_name = {t["name"]: t for t in tool_list}
                self.assertTrue(by_name["polar_sim_execute_controls"]["annotations"]["destructiveHint"])
                self.assertTrue(by_name["polar_sim_health_overview"]["annotations"]["readOnlyHint"])

                # 5. tools/call（2026-07-28 无状态请求，带 MCP-Name 头）
                call_res = await _post_modern(
                    client,
                    "tools/call",
                    {"name": "polar_sim_health_overview", "arguments": {}},
                    req_id=4,
                )
                self.assertFalse(call_res.get("isError", False))

                # 6. resources/list & resources/read & prompts/list
                uris = [r["uri"] for r in (await _post_modern(client, "resources/list", {}, req_id=5))["resources"]]
                self.assertIn("polar://status/overview", uris)

                read_res = await _post_modern(client, "resources/read", {"uri": "polar://manual/guide"}, req_id=6)
                self.assertIn("polar_sim_*", read_res["contents"][0]["text"])

                prompts = (await _post_modern(client, "prompts/list", {}, req_id=7))["prompts"]
                self.assertEqual(len(prompts), 3)

        async def _run_with_lifespan() -> None:
            # 触发 Starlette / StreamableHTTPSessionManager lifespan 上下文
            started = asyncio.Event()
            stopped = asyncio.Event()
            recv_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            await recv_q.put({"type": "lifespan.startup"})

            async def _send(msg: dict[str, Any]) -> None:
                if msg["type"] == "lifespan.startup.complete":
                    started.set()
                elif msg["type"] == "lifespan.shutdown.complete":
                    stopped.set()

            task = asyncio.create_task(app({"type": "lifespan"}, recv_q.get, _send))
            await started.wait()
            try:
                await _verify_endpoint("/mcp")
                await _verify_endpoint("/api/mcp")
            finally:
                await recv_q.put({"type": "lifespan.shutdown"})
                await stopped.wait()
                await task

        asyncio.run(_run_with_lifespan())

    def test_runtime_log_mcp_tools_local_and_remote_modes(self) -> None:
        """回归验证按天运行日志 4 个 MCP 工具在本地回退模式与远程代理模式下均可靠工作。"""
        from datetime import date, timedelta
        from mcp_server.server import _load_runtime_log_module

        rlog_mod = _load_runtime_log_module()
        orig_logger = rlog_mod._GLOBAL_LOGGER

        async def _call(mcp_obj: Any, name: str, args: dict[str, Any]) -> Any:
            res = await mcp_obj.call_tool(name, args)
            self.assertFalse(res.is_error, f"Tool {name} returned is_error=True: {res}")
            if isinstance(res.structured_content, dict):
                return res.structured_content
            return json.loads(res.content[0].text)

        try:
            with tempfile.TemporaryDirectory() as tmp:
                log_dir = Path(tmp)
                logger = rlog_mod.configure_runtime_logger(log_dir, module="simulator", env_prefix="SIMULATOR")
                today_str = date.today().isoformat()
                old_day = (date.today() - timedelta(days=20)).strftime("%Y%m%d")
                old_file = log_dir / f"simulator-runtime-{old_day}.log"
                old_file.write_text("2025-01-01 00:00:00.000 [INFO] [sys] [old] expired log\n", encoding="utf-8")

                logger.log("INFO", "service", "boot", "simulator boot ok")
                logger.log("WARNING", "drill", "slow_sample", "sample latency high")
                logger.log("ERROR", "http", "proxy_500", "backend boom keyword_hit")

                # 1. 本地回退模式（fake_http 未实现 /api/system-logs/*）
                recorded: list[tuple[str, str, Any]] = []
                mcp_local = create_mcp_server(_make_fake_backend(recorded))

                async def _run_local() -> None:
                    listed = await _call(mcp_local, "polar_sim_list_runtime_logs", {"date": today_str, "filename": "simulator"})
                    self.assertEqual(len(listed["files"]), 1)
                    today_fname = listed["files"][0]["name"]

                    queried_err = await _call(
                        mcp_local,
                        "polar_sim_query_runtime_logs",
                        {"date": today_str, "filename": today_fname, "keyword": "keyword_hit", "level": "ERROR", "limit": 50},
                    )
                    self.assertEqual(queried_err["matched_lines"], 1)
                    self.assertEqual(queried_err["items"][0]["level"], "ERROR")
                    self.assertIn("keyword_hit", queried_err["items"][0]["message"])

                    queried_warn = await _call(
                        mcp_local,
                        "polar_sim_query_runtime_logs",
                        {"level": "WARNING", "limit": 10},
                    )
                    self.assertEqual(queried_warn["matched_lines"], 1)
                    self.assertEqual(queried_warn["items"][0]["level"], "WARNING")

                    cfg = await _call(mcp_local, "polar_sim_get_runtime_log_retention", {})
                    self.assertEqual(cfg["retention_days"], 90)

                    # 非法保留天数与路径穿越必须被拦截
                    with self.assertRaises(Exception):
                        await _call(mcp_local, "polar_sim_set_runtime_log_retention", {"retention_days": 0})
                    with self.assertRaises(Exception):
                        await _call(mcp_local, "polar_sim_set_runtime_log_retention", {"retention_days": 4000})
                    with self.assertRaises(Exception):
                        await _call(mcp_local, "polar_sim_query_runtime_logs", {"filename": "../secret.log"})

                    # 设置保留 7 天并立即清理过期旧文件
                    updated = await _call(mcp_local, "polar_sim_set_runtime_log_retention", {"retention_days": 7})
                    self.assertEqual(updated["retention_days"], 7)
                    self.assertEqual(updated["removed_files"], 1)
                    self.assertFalse(old_file.exists())

                    cfg2 = await _call(mcp_local, "polar_sim_get_runtime_log_retention", {})
                    self.assertEqual(cfg2["retention_days"], 7)

                asyncio.run(_run_local())

                # 2. 远程代理模式（后端响应 /api/system-logs/*）
                remote_calls: list[tuple[str, str, Any]] = []

                def remote_http(url: str, *, method: str = "GET", payload: Any = None, timeout: float = 12.0) -> Any:
                    remote_calls.append((method.upper(), url, payload))
                    if "/api/system-logs/files" in url:
                        return {"module": "simulator", "retention_days": 30, "dates": [today_str], "total_files": 1, "files": [{"name": "remote.log", "date": today_str}]}
                    if "/api/system-logs/read" in url:
                        return {"module": "simulator", "file": "remote.log", "matched_lines": 1, "items": [{"level": "INFO", "message": "from_remote"}]}
                    if "/api/system-logs/config" in url and method.upper() == "GET":
                        return {"module": "simulator", "retention_days": 30, "default_retention_days": 90}
                    if "/api/system-logs/config" in url and method.upper() == "PUT":
                        return {"module": "simulator", "retention_days": (payload or {}).get("retention_days")}
                    if "/api/system-logs/cleanup" in url and method.upper() == "POST":
                        return {"skipped": False, "retention_days": 15, "removed_files": 2, "freed_bytes": 512}
                    return {"ok": True}

                mcp_remote = create_mcp_server(
                    PolarBackendClient(simulator_url="http://127.0.0.1:18710", trainee_url="http://127.0.0.1:18720", http_fn=remote_http)
                )

                async def _run_remote() -> None:
                    r_list = await _call(mcp_remote, "polar_sim_list_runtime_logs", {"date": today_str})
                    self.assertEqual(r_list["files"][0]["name"], "remote.log")
                    r_read = await _call(mcp_remote, "polar_sim_query_runtime_logs", {"filename": "remote.log", "level": "INFO"})
                    self.assertEqual(r_read["items"][0]["message"], "from_remote")
                    r_cfg = await _call(mcp_remote, "polar_sim_get_runtime_log_retention", {})
                    self.assertEqual(r_cfg["retention_days"], 30)
                    r_set = await _call(mcp_remote, "polar_sim_set_runtime_log_retention", {"retention_days": 15})
                    self.assertEqual(r_set["retention_days"], 15)
                    self.assertEqual(r_set["removed_files"], 2)

                asyncio.run(_run_remote())
        finally:
            rlog_mod._GLOBAL_LOGGER = orig_logger


if __name__ == "__main__":
    unittest.main()
