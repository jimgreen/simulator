"""集中配置模块 `config.py` 与各入口程序 `--workspace` / `--scene` 参数覆盖单元测试。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SIMULATOR_ROOT = REPO_ROOT / "simulator"
TRAINEE_ROOT = REPO_ROOT / "trainee"
SHARED_ROOT = REPO_ROOT / "shared"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SHARED_ROOT) not in sys.path:
    sys.path.insert(0, str(SHARED_ROOT))

import config as app_config  # noqa: E402
from simu import runtime_config  # noqa: E402


def _clean_env() -> dict[str, str]:
    """返回不含 workspace / scene 环境变量覆写的纯净子进程环境。"""
    env = os.environ.copy()
    for key in (
        *app_config.WORKSPACE_ENV_VARS,
        *app_config.SCENE_ENV_VARS,
        "POWER_SIMU_APP_ROOT",
        "POWER_SIMU_SHARED_ROOT",
        "POWER_SIMU_ROLE",
    ):
        env.pop(key, None)
    return env


class ConfigModuleTests(unittest.TestCase):
    """验证 `config.py` 默认读取、路径解析规则与多级覆盖优先级。"""

    def setUp(self) -> None:
        self._saved_env = {
            key: os.environ.get(key)
            for key in (*app_config.WORKSPACE_ENV_VARS, *app_config.SCENE_ENV_VARS)
        }
        for key in self._saved_env:
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_defaults_and_shared_bridge_consistency(self) -> None:
        self.assertEqual(runtime_config.get_workspace_dir(), app_config.get_workspace_dir())
        self.assertEqual(runtime_config.get_scene(), app_config.get_scene())
        self.assertEqual(runtime_config.get_scene_dir(), app_config.get_scene_dir())
        self.assertEqual(
            app_config.get_role_data_dir("simulator"),
            (app_config.get_scene_dir() / "simulator" / "simulator").resolve(),
        )
        self.assertEqual(
            app_config.get_role_data_dir("trainee"),
            (app_config.get_scene_dir() / "simulator" / "trainee").resolve(),
        )

    def test_scene_shorthand_and_explicit_domain_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            # 简写场景名默认落到 <workspace>/<scene>/simulation
            self.assertEqual(
                app_config.get_scene_dir(workspace=ws, scene="kunlun"),
                (ws / "kunlun" / "simulation").resolve(),
            )
            # 当 <workspace>/<scene> 已存在但无 simulator/ 子目录（例如仅含 realtime/）时，仍落到 <workspace>/<scene>/simulation
            (ws / "qinling" / "realtime").mkdir(parents=True, exist_ok=True)
            self.assertEqual(
                app_config.get_scene_dir(workspace=ws, scene="qinling"),
                (ws / "qinling" / "simulation").resolve(),
            )
            # 仅当 <workspace>/<scene>/simulator 已存在且 <workspace>/<scene>/simulation 不存在且未显式传 runtime 时才回退直连
            (ws / "flat_case" / "simulator").mkdir(parents=True, exist_ok=True)
            self.assertEqual(
                app_config.get_scene_dir(workspace=ws, scene="flat_case"),
                (ws / "flat_case").resolve(),
            )
            # 显式多段场景路径原样拼接
            self.assertEqual(
                app_config.get_scene_dir(workspace=ws, scene="qinling/realtime"),
                (ws / "qinling" / "realtime").resolve(),
            )
            # workspace 末尾已是 simulation 时不重复叠加 simulation
            sim_ws = ws / "simulation"
            self.assertEqual(
                app_config.get_scene_dir(workspace=sim_ws, scene="qinling"),
                (sim_ws / "qinling").resolve(),
            )

    def test_priority_explicit_over_env_over_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws_env = root / "ws_env"
            ws_cli = root / "ws_cli"
            os.environ["SIMULATOR_WORKSPACE"] = str(ws_env)
            os.environ["SIMULATOR_SCENE"] = "env_scene/simulation"

            # 环境变量覆盖 config.py
            self.assertEqual(app_config.get_workspace_dir(), ws_env)
            self.assertEqual(app_config.get_scene(), "env_scene/simulation")

            # 显式入参覆盖环境变量
            self.assertEqual(app_config.get_workspace_dir(ws_cli), ws_cli)
            self.assertEqual(app_config.get_scene("cli_scene/simulation"), "cli_scene/simulation")
            self.assertEqual(
                app_config.get_role_data_dir("simulator", workspace=ws_cli, scene="cli_scene"),
                (ws_cli / "cli_scene" / "simulation" / "simulator" / "simulator").resolve(),
            )

    def test_startup_json_has_no_hardcoded_data_dir(self) -> None:
        for role_dir in (SIMULATOR_ROOT, TRAINEE_ROOT):
            cfg = json.loads((role_dir / "startup.json").read_text(encoding="utf-8"))
            self.assertNotIn("data_dir", cfg, f"{role_dir.name}/startup.json 不应硬编码 data_dir")


class EntrypointCliOverrideTests(unittest.TestCase):
    """验证各入口程序支持 `--workspace` / `--scene`，缺省时自动回退至 `config.py`。"""

    def _prepare_custom_scene_data(self, ws_root: Path, scene: str, role: str) -> Path:
        target = (ws_root / scene / "simulator" / role).resolve()
        src_lf = app_config.get_role_data_dir(role) / "lf"
        if not src_lf.is_dir():
            legacy_lf = app_config.get_workspace_dir() / app_config.get_runtime() / app_config.get_scene() / "simulator" / role / "lf"
            if legacy_lf.is_dir():
                src_lf = legacy_lf
        if src_lf.is_dir():
            shutil.copytree(src_lf, target / "lf")
        else:
            (target / "lf").mkdir(parents=True, exist_ok=True)
            (target / "lf" / "lf.para").write_text("# minimal lf para\n", encoding="utf-8")
        (target / "models").mkdir(parents=True, exist_ok=True)
        (target / "runtime").mkdir(parents=True, exist_ok=True)
        return target

    def test_simulator_and_trainee_run_default_and_override(self) -> None:
        env = _clean_env()
        # 1. 不带参数：回退 config.py 配置值（若默认物理目录已迁移到位则端到端校验 --check）
        default_ready = all(
            (app_config.get_role_data_dir(role) / "lf" / "lf.para").is_file()
            for role in ("simulator", "trainee")
        )
        if default_ready:
            for role, launcher in (("simulator", SIMULATOR_ROOT / "run.py"), ("trainee", TRAINEE_ROOT / "run.py")):
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", str(launcher), "--check"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                info = json.loads(proc.stdout)
                self.assertEqual(Path(info["workspace"]), app_config.get_workspace_dir())
                self.assertEqual(info["scene"], app_config.get_scene())
                self.assertEqual(Path(info["data_dir"]), app_config.get_role_data_dir(role))
                self.assertEqual(Path(info["models_dir"]), app_config.get_models_dir(role))
                self.assertEqual(Path(info["runtime_dir"]), app_config.get_runtime_dir(role))

        # 2. 带 --workspace 与 --scene：优先使用命令行指定值
        with tempfile.TemporaryDirectory() as tmp:
            custom_ws = Path(tmp).resolve() / "my_ws"
            custom_scene = "zhongshan/simulation"
            for role, launcher in (("simulator", SIMULATOR_ROOT / "run.py"), ("trainee", TRAINEE_ROOT / "run.py")):
                expected_data = self._prepare_custom_scene_data(custom_ws, custom_scene, role)
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-X",
                        "utf8",
                        str(launcher),
                        "--workspace",
                        str(custom_ws),
                        "--scene",
                        custom_scene,
                        "--check",
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                info = json.loads(proc.stdout)
                self.assertEqual(Path(info["workspace"]), custom_ws)
                self.assertEqual(info["scene"], custom_scene)
                self.assertEqual(Path(info["data_dir"]), expected_data)
                self.assertEqual(Path(info["models_dir"]), expected_data / "models")
                self.assertEqual(Path(info["runtime_dir"]), expected_data / "runtime")
                self.assertEqual(Path(info["lf_parameters"]), expected_data / "lf" / "lf.para")

    def test_all_cli_entrypoints_expose_workspace_and_scene_options(self) -> None:
        env = _clean_env()
        entrypoints = [
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "simu" / "server.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SIMULATOR_ROOT / "scada104.py"), "--help"],
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "mcp_server" / "run.py"), "--help"],
            [sys.executable, "-X", "utf8", "-m", "mcp_server", "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "simu_loop.py"), "--help"],
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "scripts" / "weather_simu.py"), "--help"],
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "scripts" / "smoke_web_ui.py"), "--help"],
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "scripts" / "sync_shared_web.py"), "--help"],
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "scripts" / "build_manual.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "scripts" / "update_meas_from_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "ac_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "dc_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "hybrid_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "gas_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "heat_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "hydro_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "lfcore" / "steam_lf.py"), "--help"],
            [sys.executable, "-X", "utf8", str(SHARED_ROOT / "src" / "hybrid_power_system_analysis" / "model" / "ac_model.py"), "--help"],
        ]
        # 确保 shared/simu/server.py 单独执行时也可导入 simu_loop
        env_with_shared = dict(env)
        env_with_shared["PYTHONPATH"] = os.pathsep.join(
            [str(SHARED_ROOT), str(REPO_ROOT), env.get("PYTHONPATH", "")]
        ).strip(os.pathsep)
        for cmd in entrypoints:
            proc = subprocess.run(
                cmd,
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env_with_shared,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"{cmd} 失败: {proc.stderr}")
            self.assertIn("--workspace", proc.stdout, f"{cmd} 缺少 --workspace 参数")
            self.assertIn("--scene", proc.stdout, f"{cmd} 缺少 --scene 参数")

    def test_mcp_server_parse_args_and_health_reflect_workspace_scene(self) -> None:
        import importlib.util
        from mcp_server.run import build_streamable_http_app, parse_args

        saved = {k: os.environ.get(k) for k in (*app_config.WORKSPACE_ENV_VARS, *app_config.SCENE_ENV_VARS)}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp).resolve()
                args = parse_args(["--workspace", str(ws), "--scene", "taishan/simulation"])
                eff = app_config.apply_workspace_scene_args(args)
                self.assertEqual(eff["workspace"], ws)
                self.assertEqual(eff["scene"], "taishan/simulation")
                # 若本机已安装 mcp 依赖则同步验证 ASGI 应用构建
                if importlib.util.find_spec("mcp") is not None:
                    app = build_streamable_http_app()
                    self.assertTrue(callable(app))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_web_daemon_integration_and_stdio_mcp_guard(self) -> None:
        """验证 simulator / trainee / mcp_server / scada104 后台脱离接入，且 stdio MCP 绝不转后台。"""
        import importlib.util
        from unittest.mock import MagicMock, patch
        import mcp_server.run as mcp_run

        # 1. mcp_server --transport stdio 绝不调用 _maybe_daemonize
        fake_mcp = MagicMock()
        with patch.object(mcp_run, "_maybe_daemonize") as mock_d, patch.object(
            mcp_run, "_load_create_mcp_server", return_value=lambda *a, **kw: fake_mcp
        ):
            mcp_run.main(["--transport", "stdio", "--daemon"])
            mock_d.assert_not_called()
            fake_mcp.run.assert_called_once_with(transport="stdio")

        # 2. mcp_server --transport streamable-http 允许转后台
        with patch.object(mcp_run, "_maybe_daemonize", return_value=(True, [])) as mock_d:
            mcp_run.main(["--transport", "streamable-http", "--daemon"])
            mock_d.assert_called_once()

        # 3. simulator/run.py 与 trainee/run.py 支持 --daemon / --foreground 透传至 _maybe_daemonize
        saved_cwd = os.getcwd()
        saved_sys_path = list(sys.path)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                daemon_ws = Path(tmp).resolve() / "daemon_ws"
                daemon_scene = "qinling/simulation"
                for role, rel in (("simulator", SIMULATOR_ROOT / "run.py"), ("trainee", TRAINEE_ROOT / "run.py")):
                    self._prepare_custom_scene_data(daemon_ws, daemon_scene, role)
                    spec = importlib.util.spec_from_file_location(f"_test_{rel.parent.name}_run", rel)
                    assert spec is not None and spec.loader is not None
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    with patch.dict(os.environ, os.environ.copy(), clear=True), patch.object(
                        mod, "_maybe_daemonize", return_value=(True, [])
                    ) as mock_d:
                        rc = mod.main(["--workspace", str(daemon_ws), "--scene", daemon_scene, "--daemon"])
                        self.assertEqual(rc, 0)
                        mock_d.assert_called_once()
        finally:
            os.chdir(saved_cwd)
            sys.path[:] = saved_sys_path

        # 4. simulator_cluster 子进程拉起设置 stdin=DEVNULL 与 CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        cluster_src = (SIMULATOR_ROOT / "simu" / "simulator_cluster.py").read_text(encoding="utf-8")
        self.assertIn('"stdin": subprocess.DEVNULL', cluster_src)
        self.assertIn("CREATE_NEW_PROCESS_GROUP", cluster_src)
        self.assertIn("CREATE_NO_WINDOW", cluster_src)


if __name__ == "__main__":
    unittest.main()
