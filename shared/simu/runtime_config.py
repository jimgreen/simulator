"""共享层运行时配置桥接模块。

统一加载仓库根目录的 `config.py`（唯一真源），使 `shared/`、`simulator/`、`trainee/`、
`mcp_server/` 及 `scripts/` 都能在不硬编码路径的前提下读取 `workspace` 与 `scene`；
同时在仅拷贝 `app/ + shared/` 的独立搬迁测试环境中安全回退，避免访问外部仓库路径。
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Mapping, Sequence

_SHARED_ROOT = Path(__file__).resolve().parents[1]
_CANDIDATE_REPO_ROOT = _SHARED_ROOT.parent
_CANDIDATE_CONFIG_FILE = _CANDIDATE_REPO_ROOT / "config.py"


def _load_root_config_module() -> ModuleType | None:
    """加载同级仓库根目录下的 `config.py`（仅探测直接上级目录，不越界遍历）。"""
    if not _CANDIDATE_CONFIG_FILE.is_file():
        return None
    target_path = _CANDIDATE_CONFIG_FILE.resolve()
    existing_config = sys.modules.get("config")
    existing_file = getattr(existing_config, "__file__", None)
    if existing_config is not None and existing_file:
        try:
            if Path(existing_file).resolve() == target_path:
                return existing_config
        except OSError:
            pass
    module_name = "_polar_simu_root_config"
    cached = sys.modules.get(module_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(module_name, _CANDIDATE_CONFIG_FILE)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    # Python 3.11+ 的 @dataclass + from __future__ import annotations 要求模块先注册进 sys.modules
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


_ROOT_CONFIG = _load_root_config_module()

if _ROOT_CONFIG is not None:
    REPO_ROOT: Path = _ROOT_CONFIG.REPO_ROOT
    WORKSPACE: str = _ROOT_CONFIG.WORKSPACE
    RUNTIME: str = _ROOT_CONFIG.RUNTIME
    SCENE: str = _ROOT_CONFIG.SCENE
    HOST: str = _ROOT_CONFIG.HOST
    PORT: int = _ROOT_CONFIG.PORT
    PORTS: dict[str, int] = _ROOT_CONFIG.PORTS
    DEFAULT_SCENE_DOMAIN: str = _ROOT_CONFIG.DEFAULT_SCENE_DOMAIN
    MODULE_SUBDIR: str = _ROOT_CONFIG.MODULE_SUBDIR
    SERVICES: dict[str, dict[str, Any]] = _ROOT_CONFIG.SERVICES
    WORKSPACE_ENV_VARS: tuple[str, ...] = _ROOT_CONFIG.WORKSPACE_ENV_VARS
    RUNTIME_ENV_VARS: tuple[str, ...] = _ROOT_CONFIG.RUNTIME_ENV_VARS
    SCENE_ENV_VARS: tuple[str, ...] = _ROOT_CONFIG.SCENE_ENV_VARS
    DEFAULT_SIMULATOR_URL: str = _ROOT_CONFIG.DEFAULT_SIMULATOR_URL
    DEFAULT_TRAINEE_URL: str = _ROOT_CONFIG.DEFAULT_TRAINEE_URL

    normalize_subpath = _ROOT_CONFIG.normalize_subpath
    normalize_host = _ROOT_CONFIG.normalize_host
    normalize_port = _ROOT_CONFIG.normalize_port
    resolve_config = _ROOT_CONFIG.resolve_config
    get_config = _ROOT_CONFIG.get_config
    configure = _ROOT_CONFIG.configure
    reset_config = _ROOT_CONFIG.reset_config
    has_workspace_env_override = _ROOT_CONFIG.has_workspace_env_override
    has_scene_env_override = _ROOT_CONFIG.has_scene_env_override
    get_workspace = _ROOT_CONFIG.get_workspace
    get_workspace_dir = _ROOT_CONFIG.get_workspace_dir
    get_runtime = _ROOT_CONFIG.get_runtime
    get_scene = _ROOT_CONFIG.get_scene
    get_host = _ROOT_CONFIG.get_host
    get_port = _ROOT_CONFIG.get_port
    get_ports = _ROOT_CONFIG.get_ports
    get_scene_dir = _ROOT_CONFIG.get_scene_dir
    get_sqldb_dir = _ROOT_CONFIG.get_sqldb_dir
    get_role_data_dir = _ROOT_CONFIG.get_role_data_dir
    get_models_dir = _ROOT_CONFIG.get_models_dir
    get_runtime_dir = _ROOT_CONFIG.get_runtime_dir
    get_scada104_db_path = _ROOT_CONFIG.get_scada104_db_path
    get_service_url = _ROOT_CONFIG.get_service_url
    get_runtime_summary = _ROOT_CONFIG.get_runtime_summary
    add_config_arguments = _ROOT_CONFIG.add_config_arguments
    apply_cli_config = _ROOT_CONFIG.apply_cli_config
    add_workspace_scene_args = _ROOT_CONFIG.add_workspace_scene_args
    resolve_workspace_scene = _ROOT_CONFIG.resolve_workspace_scene
    apply_workspace_scene_args = _ROOT_CONFIG.apply_workspace_scene_args
    extract_workspace_scene_argv = _ROOT_CONFIG.extract_workspace_scene_argv
    export_env_overrides = _ROOT_CONFIG.export_env_overrides
else:
    # 独立搬迁隔离部署模式（未随包拷贝仓库根 config.py）下的同构回退实现
    REPO_ROOT = _CANDIDATE_REPO_ROOT
    WORKSPACE = "../workspace"
    RUNTIME = "simulation"
    SCENE = "qinling"
    HOST = "127.0.0.1"
    PORT = 18710
    PORTS = {
        "simulator": 18710,
        "first_service": 18711,
        "trainee": 18720,
        "mcp": 18730,
        "scada104_web": 8878,
        "scada104_iec104": 2405,
    }
    DEFAULT_SCENE_DOMAIN = "simulation"
    MODULE_SUBDIR = "simulator"
    SERVICES = {
        "simulator": {"host": HOST, "port": PORTS["simulator"], "first_service_port": PORTS["first_service"]},
        "trainee": {"host": HOST, "port": PORTS["trainee"]},
        "mcp": {"host": HOST, "port": PORTS["mcp"], "path": "/mcp"},
        "scada104": {"host": HOST, "web_port": PORTS["scada104_web"], "first_iec104_port": PORTS["scada104_iec104"]},
    }
    WORKSPACE_ENV_VARS = ("SIMULATOR_WORKSPACE", "POWER_SIMU_WORKSPACE")
    RUNTIME_ENV_VARS = ("SIMULATOR_RUNTIME", "SIMULATOR_RUNTIME_NAME", "POWER_SIMU_RUNTIME")
    SCENE_ENV_VARS = ("SIMULATOR_SCENE", "POWER_SIMU_SCENE")

    def _first_env(names: Sequence[str]) -> str:
        for name in names:
            value = str(os.environ.get(name, "") or "").strip()
            if value:
                return value
        return ""

    def has_workspace_env_override() -> bool:
        return bool(_first_env(WORKSPACE_ENV_VARS))

    def has_scene_env_override() -> bool:
        return bool(_first_env(SCENE_ENV_VARS))

    def _resolve_workspace_path(raw: str | Path, *, base_dir: Path | None = None) -> Path:
        candidate = Path(str(raw).strip()).expanduser()
        if not candidate.is_absolute():
            anchor = Path(base_dir).resolve() if base_dir is not None else REPO_ROOT
            candidate = anchor / candidate
        return candidate.resolve()

    def get_workspace_dir(
        workspace: str | Path | None = None,
        *,
        base_dir: Path | None = None,
    ) -> Path:
        ws_arg = str(workspace).strip() if workspace is not None else ""
        if ws_arg:
            anchor = Path(base_dir).resolve() if base_dir is not None else Path.cwd().resolve()
            return _resolve_workspace_path(ws_arg, base_dir=anchor)
        env_ws = _first_env(WORKSPACE_ENV_VARS)
        if env_ws:
            anchor = Path(base_dir).resolve() if base_dir is not None else REPO_ROOT
            return _resolve_workspace_path(env_ws, base_dir=anchor)
        return _resolve_workspace_path(WORKSPACE, base_dir=REPO_ROOT)

    def get_scene(scene: str | None = None) -> str:
        sc_arg = str(scene).strip() if scene is not None else ""
        if sc_arg:
            return sc_arg.replace("\\", "/").strip("/")
        env_sc = _first_env(SCENE_ENV_VARS)
        if env_sc:
            return env_sc.replace("\\", "/").strip("/")
        return str(SCENE).strip().replace("\\", "/").strip("/")

    def get_scene_dir(
        workspace: str | Path | None = None,
        runtime: str | None = None,
        scene: str | None = None,
    ) -> Path:
        ws_dir = get_workspace_dir(workspace)
        sc_text = get_scene(scene)
        if not sc_text:
            rt_name = get_runtime(runtime)
            return (ws_dir / rt_name).resolve() if rt_name else ws_dir
        sc_path = Path(sc_text).expanduser()
        if sc_path.is_absolute():
            return sc_path.resolve()
        parts = [part for part in sc_text.replace("\\", "/").split("/") if part and part != "."]
        if not parts:
            return ws_dir
        if len(parts) > 1:
            return (ws_dir.joinpath(*parts)).resolve()
        single = parts[0]
        if ws_dir.name.lower() in {"simulation", "realtime"}:
            return (ws_dir / single).resolve()
        rt_name = get_runtime(runtime) or DEFAULT_SCENE_DOMAIN
        if rt_name:
            direct = (ws_dir / single).resolve()
            domain_dir = (ws_dir / single / rt_name).resolve()
            if (direct / MODULE_SUBDIR).is_dir() and not domain_dir.is_dir() and runtime is None:
                return direct
            return domain_dir
        return (ws_dir / single).resolve()

    def get_role_data_dir(
        role: str = "simulator",
        *,
        workspace: str | Path | None = None,
        scene: str | None = None,
        startup_data_dir: str | Path | None = None,
        app_root: Path | None = None,
    ) -> Path:
        norm_role = "trainee" if str(role or "").strip().lower() == "trainee" else "simulator"
        explicit_override = (
            (workspace is not None and str(workspace).strip() != "")
            or (scene is not None and str(scene).strip() != "")
            or has_workspace_env_override()
            or has_scene_env_override()
        )
        if not explicit_override and startup_data_dir is not None and str(startup_data_dir).strip():
            candidate = Path(str(startup_data_dir).strip()).expanduser()
            if not candidate.is_absolute():
                anchor = Path(app_root).resolve() if app_root is not None else (REPO_ROOT / norm_role)
                candidate = anchor / candidate
            return candidate.resolve()
        scene_dir = get_scene_dir(workspace=workspace, scene=scene)
        return (scene_dir / MODULE_SUBDIR / norm_role).resolve()

    def get_models_dir(
        role: str = "simulator",
        *,
        workspace: str | Path | None = None,
        scene: str | None = None,
        startup_data_dir: str | Path | None = None,
        app_root: Path | None = None,
    ) -> Path:
        return (
            get_role_data_dir(
                role,
                workspace=workspace,
                scene=scene,
                startup_data_dir=startup_data_dir,
                app_root=app_root,
            )
            / "models"
        ).resolve()

    def get_runtime_dir(
        role: str = "simulator",
        *,
        workspace: str | Path | None = None,
        scene: str | None = None,
        startup_data_dir: str | Path | None = None,
        app_root: Path | None = None,
    ) -> Path:
        return (
            get_role_data_dir(
                role,
                workspace=workspace,
                scene=scene,
                startup_data_dir=startup_data_dir,
                app_root=app_root,
            )
            / "runtime"
        ).resolve()

    def get_scada104_db_path(
        *,
        workspace: str | Path | None = None,
        scene: str | None = None,
        startup_data_dir: str | Path | None = None,
        app_root: Path | None = None,
    ) -> Path:
        return (
            get_role_data_dir(
                "simulator",
                workspace=workspace,
                scene=scene,
                startup_data_dir=startup_data_dir,
                app_root=app_root,
            )
            / "scdfe_s.db"
        ).resolve()

    def get_workspace(override: str | Path | None = None, *, base_dir: Path | None = None) -> Path:
        return get_workspace_dir(override, base_dir=base_dir)

    def get_runtime(override: str | None = None) -> str:
        if override is not None:
            return str(override).strip().replace("\\", "/").strip("/")
        env_rt = _first_env(RUNTIME_ENV_VARS)
        if env_rt:
            return env_rt.replace("\\", "/").strip("/")
        return str(RUNTIME).strip().replace("\\", "/").strip("/")

    def get_host(override: str | None = None) -> str:
        if override is not None and str(override).strip():
            return str(override).strip()
        env_host = str(os.environ.get("SIMULATOR_HOST", "") or "").strip()
        return env_host or str(HOST).strip() or "127.0.0.1"

    def get_ports() -> dict[str, int]:
        return {k.lower(): int(v) for k, v in PORTS.items()}

    def get_port(service: str | None = None, *, override: int | str | None = None) -> int:
        if override is not None and (not isinstance(override, str) or override.strip()):
            return int(str(override).strip())
        if service is not None and str(service).strip():
            key = str(service).strip().lower()
            env_name = f"SIMULATOR_{key.upper()}_PORT"
            env_val = str(os.environ.get(env_name, "") or "").strip()
            if env_val:
                return int(env_val)
            return int(PORTS.get(key, PORT))
        env_port = str(os.environ.get("SIMULATOR_PORT", "") or "").strip()
        return int(env_port) if env_port else int(PORT)

    def get_service_url(role: str) -> str:
        host = get_host()
        if host in {"0.0.0.0", "::"}:
            host = "127.0.0.1"
        port = get_port(role)
        return f"http://{host}:{port}"

    def get_runtime_summary(
        *,
        role: str = "simulator",
        workspace: str | Path | None = None,
        scene: str | None = None,
        startup_data_dir: str | Path | None = None,
        app_root: Path | None = None,
    ) -> dict[str, str]:
        ws_dir = get_workspace_dir(workspace)
        sc_name = get_scene(scene)
        sc_dir = get_scene_dir(workspace=workspace, scene=scene)
        data_dir = get_role_data_dir(
            role,
            workspace=workspace,
            scene=scene,
            startup_data_dir=startup_data_dir,
            app_root=app_root,
        )
        return {
            "workspace": str(ws_dir),
            "scene": sc_name,
            "scene_dir": str(sc_dir),
            "data_dir": str(data_dir),
        }

    def add_workspace_scene_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
        parser.add_argument(
            "--workspace",
            "--workspace-dir",
            dest="workspace",
            default=None,
            help="可选：指定工作空间根目录路径（未指定时使用 config.py 中的 WORKSPACE）",
        )
        parser.add_argument(
            "--scene",
            dest="scene",
            default=None,
            help="可选：指定仿真场景标识或路径，如 qinling 或 qinling/simulation（未指定时使用 config.py 中的 SCENE）",
        )
        return parser

    def resolve_workspace_scene(
        workspace: str | Path | None = None,
        scene: str | None = None,
        *,
        apply_env: bool = True,
    ) -> dict[str, Any]:
        ws_arg = str(workspace).strip() if workspace is not None else ""
        sc_arg = str(scene).strip() if scene is not None else ""
        if apply_env:
            if ws_arg:
                resolved_ws = str(_resolve_workspace_path(ws_arg, base_dir=Path.cwd().resolve()))
                for env_name in WORKSPACE_ENV_VARS:
                    os.environ[env_name] = resolved_ws
            if sc_arg:
                norm_sc = sc_arg.replace("\\", "/").strip("/")
                for env_name in SCENE_ENV_VARS:
                    os.environ[env_name] = norm_sc
        eff_ws = get_workspace_dir(None if apply_env else (ws_arg or None))
        eff_sc = get_scene(None if apply_env else (sc_arg or None))
        eff_sc_dir = get_scene_dir(
            workspace=None if apply_env else (ws_arg or None),
            scene=None if apply_env else (sc_arg or None),
        )
        return {"workspace": eff_ws, "scene": eff_sc, "scene_dir": eff_sc_dir}

    def apply_workspace_scene_args(args: argparse.Namespace | Mapping[str, Any]) -> dict[str, Any]:
        if isinstance(args, Mapping):
            workspace = args.get("workspace")
            scene = args.get("scene")
        else:
            workspace = getattr(args, "workspace", None)
            scene = getattr(args, "scene", None)
        return resolve_workspace_scene(workspace=workspace, scene=scene, apply_env=True)

    def extract_workspace_scene_argv(
        argv: Sequence[str],
        *,
        apply_env: bool = True,
        strip_from_argv: bool = False,
    ) -> tuple[str | None, str | None, list[str]]:
        workspace: str | None = None
        scene: str | None = None
        remaining: list[str] = []
        args = list(argv)
        idx = 0
        while idx < len(args):
            token = args[idx]
            if token in ("--workspace", "--workspace-dir"):
                if idx + 1 >= len(args):
                    raise SystemExit(f"参数 {token} 缺少取值")
                workspace = args[idx + 1]
                if not strip_from_argv:
                    remaining.extend((token, workspace))
                idx += 2
                continue
            if token.startswith("--workspace=") or token.startswith("--workspace-dir="):
                workspace = token.split("=", 1)[1]
                if not strip_from_argv:
                    remaining.append(token)
                idx += 1
                continue
            if token == "--scene":
                if idx + 1 >= len(args):
                    raise SystemExit(f"参数 {token} 缺少取值")
                scene = args[idx + 1]
                if not strip_from_argv:
                    remaining.extend((token, scene))
                idx += 2
                continue
            if token.startswith("--scene="):
                scene = token.split("=", 1)[1]
                if not strip_from_argv:
                    remaining.append(token)
                idx += 1
                continue
            remaining.append(token)
            idx += 1
        if apply_env and (workspace is not None or scene is not None):
            resolve_workspace_scene(workspace=workspace, scene=scene, apply_env=True)
        return workspace, scene, remaining

    def export_env_overrides(env: dict[str, str] | None = None) -> dict[str, str]:
        target = os.environ.copy() if env is None else env
        ws_env = _first_env(WORKSPACE_ENV_VARS)
        sc_env = _first_env(SCENE_ENV_VARS)
        if ws_env:
            for name in WORKSPACE_ENV_VARS:
                target[name] = ws_env
        if sc_env:
            for name in SCENE_ENV_VARS:
                target[name] = sc_env
        return target

    DEFAULT_SIMULATOR_URL = get_service_url("simulator")
    DEFAULT_TRAINEE_URL = get_service_url("trainee")
