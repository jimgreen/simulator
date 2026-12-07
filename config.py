"""全平台统一格式运行配置模块（workspace + runtime + scene + host + port/ports）· SIMULATOR。

结构约定：
1. 【公共标准段】与全平台各模块格式完全一致，管理 ``WORKSPACE``、``RUNTIME``、``SCENE``、
   ``HOST``、``PORT`` 与多服务 ``PORTS``（``simulator`` / ``first_service`` / ``trainee`` /
   ``mcp`` / ``scada104_web`` / ``scada104_iec104``）；
2. 【模块专有扩展段】完整保留仿真平台既有的 ``SERVICES``、``get_role_data_dir()``、
   ``get_models_dir()``、``get_runtime_dir()``、``get_scada104_db_path()``、
   ``get_service_url()``、``extract_workspace_scene_argv()``、``export_env_overrides()`` 等全部接口。
"""

from __future__ import annotations

import argparse
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Mapping, Sequence

# ==================== 1. 公共基础配置（统一由上级公共 config.py 下发） ====================
MODULE_NAME: str = "simulator"
ENV_PREFIX: str = "SIMULATOR"

# 本模块仓库根目录（用于解析相对路径形式的 WORKSPACE）
PROJECT_ROOT: Path = Path(__file__).resolve().parent


def _load_platform_defaults(
    module_name: str,
    project_root: Path,
    fallback: Mapping[str, object],
) -> dict[str, object]:
    """优先从上级公共 config.py（如 D:\\codex\\config.py）加载公用字段，缺失时平滑回退。"""
    import importlib.util
    import sys

    shared_path = project_root.parent / "config.py"
    if shared_path.is_file():
        mod_key = "_codex_platform_config"
        shared_mod = sys.modules.get(mod_key)
        cached_file = getattr(shared_mod, "__file__", None) if shared_mod is not None else None
        if shared_mod is None or not cached_file or Path(cached_file).resolve() != shared_path.resolve():
            spec = importlib.util.spec_from_file_location(mod_key, shared_path)
            if spec is not None and spec.loader is not None:
                loaded = importlib.util.module_from_spec(spec)
                sys.modules[mod_key] = loaded
                spec.loader.exec_module(loaded)
                shared_mod = loaded
        getter = getattr(shared_mod, "get_module_config", None)
        if callable(getter):
            return dict(getter(module_name, project_root=project_root, fallback=fallback))
    return {
        "workspace": fallback["workspace"],
        "runtime": fallback["runtime"],
        "scene": fallback["scene"],
        "host": fallback["host"],
        "port": fallback["port"],
        "ports": dict(fallback["ports"]),  # type: ignore[arg-type]
    }


# 默认工作区 / 运行态 / 场景 / 监听地址 / 端口统一从公共 config.py 读取（独立部署无上级文件时使用兜底）
_PLATFORM_DEFAULTS = _load_platform_defaults(
    MODULE_NAME,
    PROJECT_ROOT,
    fallback={
        "workspace": "../workspace",
        "runtime": "simulation",
        "scene": "qinling",
        "host": "127.0.0.1",
        "port": 18710,
        "ports": {
            "simulator": 18710,
            "first_service": 18711,
            "trainee": 18720,
            "mcp": 18730,
            "scada104_web": 8878,
            "scada104_iec104": 2405,
        },
    },
)
WORKSPACE: str = str(_PLATFORM_DEFAULTS["workspace"])
RUNTIME: str = str(_PLATFORM_DEFAULTS["runtime"])
SCENE: str = str(_PLATFORM_DEFAULTS["scene"])
HOST: str = str(_PLATFORM_DEFAULTS["host"])
PORT: int = int(_PLATFORM_DEFAULTS["port"])  # type: ignore[arg-type]
PORTS: dict[str, int] = {str(k): int(v) for k, v in dict(_PLATFORM_DEFAULTS["ports"]).items()}  # type: ignore[arg-type]


# ==================== 2. 公共标准配置核心（跨模块格式完全一致） ====================
def normalize_subpath(value: str | os.PathLike[str] | None, *, field_name: str = "subpath") -> str:
    """规范化并校验相对子路径（runtime / scene），禁止绝对路径与向上穿越（..）。"""
    if value is None:
        return ""
    raw = os.fspath(value).strip()
    if not raw or raw in (".", "./", ".\\"):
        return ""
    if PureWindowsPath(raw).is_absolute() or PurePosixPath(raw).is_absolute() or raw.startswith(("/", "\\")):
        raise ValueError(f"{field_name} 必须是相对子路径，不能使用绝对路径：{raw!r}")
    parts: list[str] = []
    for part in raw.replace("\\", "/").split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            raise ValueError(f"{field_name} 不能包含向上穿越路径 '..'：{raw!r}")
        parts.append(part)
    return "/".join(parts)


def normalize_host(value: str | None, *, default: str = HOST) -> str:
    if value is None:
        return str(default).strip() or "127.0.0.1"
    text = str(value).strip()
    return text if text else (str(default).strip() or "127.0.0.1")


def normalize_port(value: int | str | None, *, default: int = PORT) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        port = int(default)
    elif isinstance(value, bool):
        raise ValueError(f"port 必须为 1..65535 的整数，不能为布尔值：{value!r}")
    else:
        try:
            port = int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(f"port 必须为 1..65535 的整数：{value!r}") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"port 超出合法范围（1..65535）：{port}")
    return port


def _normalize_service_key(service: str) -> str:
    key = str(service).strip().lower()
    if not key:
        raise ValueError("service 标识不能为空")
    return key


def _service_env_token(service: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", _normalize_service_key(service)).strip("_").upper()


def _resolve_workspace_path(
    value: str | os.PathLike[str],
    *,
    base_dir: Path | None = None,
) -> Path:
    path = Path(os.fspath(value)).expanduser()
    if not path.is_absolute():
        anchor = Path(base_dir).resolve() if base_dir is not None else PROJECT_ROOT
        path = anchor / path
    return Path(os.path.abspath(path))


@dataclass(frozen=True)
class BaseRuntimeConfig:
    """全平台统一运行配置基类（workspace / runtime / scene / host / port + 多服务 ports）。"""

    workspace: Path
    runtime: str
    scene: str
    host: str
    port: int
    ports: tuple[tuple[str, int], ...] = ()
    overridden: bool = False
    path_overridden: bool = False

    @property
    def ports_dict(self) -> dict[str, int]:
        return dict(self.ports)

    def get_port(self, service: str | None = None) -> int:
        if service is None or not str(service).strip():
            return self.port
        key = _normalize_service_key(service)
        return self.ports_dict.get(key, self.port)

    @property
    def scene_root_dir(self) -> Path:
        target = Path(os.path.abspath(self.workspace / self.scene)) if self.scene else self.workspace
        try:
            target.relative_to(self.workspace)
        except ValueError as exc:
            raise ValueError(f"scene 路径不能超出 workspace 根目录：{self.scene!r}") from exc
        return target

    @property
    def runtime_dir(self) -> Path:
        base = self.scene_root_dir
        target = Path(os.path.abspath(base / self.runtime)) if self.runtime else base
        try:
            target.relative_to(self.workspace)
        except ValueError as exc:
            raise ValueError(f"runtime 路径不能超出 workspace 根目录：{self.runtime!r}") from exc
        return target

    @property
    def scene_dir(self) -> Path:
        return self.runtime_dir

    @property
    def sqldb_dir(self) -> Path:
        return self.scene_dir / "sqldb"

    def to_dict(self) -> dict[str, object]:
        return {
            "module": MODULE_NAME,
            "workspace": str(self.workspace),
            "runtime": self.runtime,
            "scene": self.scene,
            "host": self.host,
            "port": self.port,
            "ports": self.ports_dict,
            "scene_dir": str(self.scene_dir),
            "sqldb_dir": str(self.sqldb_dir),
        }


# ==================== 3. 模块专有配置与路径扩展区（SIMULATOR 专有接口与兼容） ====================
REPO_ROOT: Path = PROJECT_ROOT
DEFAULT_SCENE_DOMAIN: str = RUNTIME or "simulation"
MODULE_SUBDIR: str = "simulator"

SERVICES: dict[str, dict[str, Any]] = {
    "simulator": {
        "host": HOST,
        "port": PORTS["simulator"],
        "first_service_port": PORTS["first_service"],
    },
    "trainee": {
        "host": HOST,
        "port": PORTS["trainee"],
    },
    "mcp": {
        "host": HOST,
        "port": PORTS["mcp"],
        "path": "/mcp",
    },
    "scada104": {
        "host": HOST,
        "web_port": PORTS["scada104_web"],
        "first_iec104_port": PORTS["scada104_iec104"],
    },
}

WORKSPACE_ENV_VARS: tuple[str, ...] = ("SIMULATOR_WORKSPACE", "POWER_SIMU_WORKSPACE")
RUNTIME_ENV_VARS: tuple[str, ...] = ("SIMULATOR_RUNTIME", "SIMULATOR_RUNTIME_NAME", "POWER_SIMU_RUNTIME")
SCENE_ENV_VARS: tuple[str, ...] = ("SIMULATOR_SCENE", "POWER_SIMU_SCENE")


@dataclass(frozen=True)
class RuntimeConfig(BaseRuntimeConfig):
    """Simulator 模块运行配置：扩展角色数据目录属性。"""

    def role_data_dir(self, role: str = "simulator") -> Path:
        norm_role = "trainee" if str(role or "").strip().lower() == "trainee" else "simulator"
        return (self.scene_dir / MODULE_SUBDIR / norm_role).resolve()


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


def get_workspace_dir(
    workspace: str | Path | None = None,
    *,
    base_dir: Path | None = None,
) -> Path:
    ws_arg = str(workspace).strip() if workspace is not None else ""
    if ws_arg:
        anchor = Path(base_dir).resolve() if base_dir is not None else Path.cwd().resolve()
        return _resolve_workspace_path(ws_arg, base_dir=anchor)

    if base_dir is None and get_config().path_overridden:
        return get_config().workspace

    return resolve_config(base_dir=base_dir or REPO_ROOT).workspace


def get_role_data_dir(
    role: str = "simulator",
    *,
    workspace: str | Path | None = None,
    runtime: str | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> Path:
    norm_role = "trainee" if str(role or "").strip().lower() == "trainee" else "simulator"
    explicit_override = (
        (workspace is not None and str(workspace).strip() != "")
        or (runtime is not None)
        or (scene is not None and str(scene).strip() != "")
        or has_workspace_env_override()
        or has_scene_env_override()
        or bool(_first_env(RUNTIME_ENV_VARS))
        or get_config().path_overridden
    )
    if not explicit_override and startup_data_dir is not None and str(startup_data_dir).strip():
        candidate = Path(str(startup_data_dir).strip()).expanduser()
        if not candidate.is_absolute():
            anchor = Path(app_root).resolve() if app_root is not None else (REPO_ROOT / norm_role)
            candidate = anchor / candidate
        return candidate.resolve()

    scene_dir = get_scene_dir(workspace=workspace, runtime=runtime, scene=scene)
    return (scene_dir / MODULE_SUBDIR / norm_role).resolve()


def get_models_dir(
    role: str = "simulator",
    *,
    workspace: str | Path | None = None,
    runtime: str | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> Path:
    return (
        get_role_data_dir(
            role,
            workspace=workspace,
            runtime=runtime,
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
    runtime: str | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> Path:
    return (
        get_role_data_dir(
            role,
            workspace=workspace,
            runtime=runtime,
            scene=scene,
            startup_data_dir=startup_data_dir,
            app_root=app_root,
        )
        / "runtime"
    ).resolve()


def get_scada104_db_path(
    *,
    workspace: str | Path | None = None,
    runtime: str | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> Path:
    return (
        get_role_data_dir(
            "simulator",
            workspace=workspace,
            runtime=runtime,
            scene=scene,
            startup_data_dir=startup_data_dir,
            app_root=app_root,
        )
        / "scdfe_s.db"
    ).resolve()


def get_service_url(role: str) -> str:
    norm_role = _normalize_service_key(role)
    host = get_host()
    if host in {"0.0.0.0", "::"}:
        host = "127.0.0.1"
    port = get_port(norm_role)
    return f"http://{host}:{port}"


def get_runtime_summary(
    *,
    role: str = "simulator",
    workspace: str | Path | None = None,
    runtime: str | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> dict[str, str]:
    ws_dir = get_workspace_dir(workspace)
    rt_name = get_runtime(runtime)
    sc_name = get_scene(scene)
    sc_dir = get_scene_dir(workspace=workspace, runtime=runtime, scene=scene)
    data_dir = get_role_data_dir(
        role,
        workspace=workspace,
        runtime=runtime,
        scene=scene,
        startup_data_dir=startup_data_dir,
        app_root=app_root,
    )
    return {
        "workspace": str(ws_dir),
        "runtime": rt_name,
        "scene": sc_name,
        "scene_dir": str(sc_dir),
        "data_dir": str(data_dir),
    }


def add_workspace_scene_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """向后兼容：为任意入口程序统一注册 ``--workspace`` / ``--runtime`` / ``--scene`` 参数。"""
    return add_config_arguments(parser, include_server=False)


def resolve_workspace_scene(
    workspace: str | Path | None = None,
    scene: str | None = None,
    *,
    runtime: str | None = None,
    apply_env: bool = True,
) -> dict[str, Any]:
    ws_arg = str(workspace).strip() if workspace is not None else ""
    rt_arg = str(runtime).strip() if runtime is not None else ""
    sc_arg = str(scene).strip() if scene is not None else ""

    if apply_env:
        if ws_arg:
            resolved_ws = str(_resolve_workspace_path(ws_arg, base_dir=Path.cwd().resolve()))
            for env_name in WORKSPACE_ENV_VARS:
                os.environ[env_name] = resolved_ws
        if runtime is not None:
            for env_name in RUNTIME_ENV_VARS:
                os.environ[env_name] = rt_arg
        if sc_arg:
            norm_sc = sc_arg.replace("\\", "/").strip("/")
            for env_name in SCENE_ENV_VARS:
                os.environ[env_name] = norm_sc

    eff_ws = get_workspace_dir(None if apply_env else (ws_arg or None))
    eff_rt = get_runtime(None if apply_env else runtime)
    eff_sc = get_scene(None if apply_env else (sc_arg or None))
    eff_sc_dir = get_scene_dir(
        workspace=None if apply_env else (ws_arg or None),
        runtime=None if apply_env else runtime,
        scene=None if apply_env else (sc_arg or None),
    )
    return {
        "workspace": eff_ws,
        "runtime": eff_rt,
        "scene": eff_sc,
        "scene_dir": eff_sc_dir,
    }


def apply_workspace_scene_args(args: argparse.Namespace | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(args, Mapping):
        workspace = args.get("workspace")
        runtime = args.get("runtime")
        scene = args.get("scene")
    else:
        workspace = getattr(args, "workspace", None)
        runtime = getattr(args, "runtime", None)
        scene = getattr(args, "scene", None)
    return resolve_workspace_scene(workspace=workspace, runtime=runtime, scene=scene, apply_env=True)


def extract_workspace_scene_argv(
    argv: Sequence[str],
    *,
    apply_env: bool = True,
    strip_from_argv: bool = False,
) -> tuple[str | None, str | None, list[str]]:
    workspace: str | None = None
    runtime: str | None = None
    scene: str | None = None
    remaining: list[str] = []
    args = list(argv)
    idx = 0
    while idx < len(args):
        token = args[idx]
        if token in ("--workspace", "--workspace-dir", "--workspace-root"):
            if idx + 1 >= len(args):
                raise SystemExit(f"参数 {token} 缺少取值")
            workspace = args[idx + 1]
            if not strip_from_argv:
                remaining.extend((token, workspace))
            idx += 2
            continue
        if token.startswith(("--workspace=", "--workspace-dir=", "--workspace-root=")):
            workspace = token.split("=", 1)[1]
            if not strip_from_argv:
                remaining.append(token)
            idx += 1
            continue
        if token in ("--runtime", "--runtime-name"):
            if idx + 1 >= len(args):
                raise SystemExit(f"参数 {token} 缺少取值")
            runtime = args[idx + 1]
            if not strip_from_argv:
                remaining.extend((token, runtime))
            idx += 2
            continue
        if token.startswith(("--runtime=", "--runtime-name=")):
            runtime = token.split("=", 1)[1]
            if not strip_from_argv:
                remaining.append(token)
            idx += 1
            continue
        if token in ("--scene", "--scene-name", "--scenario"):
            if idx + 1 >= len(args):
                raise SystemExit(f"参数 {token} 缺少取值")
            scene = args[idx + 1]
            if not strip_from_argv:
                remaining.extend((token, scene))
            idx += 2
            continue
        if token.startswith(("--scene=", "--scene-name=", "--scenario=")):
            scene = token.split("=", 1)[1]
            if not strip_from_argv:
                remaining.append(token)
            idx += 1
            continue
        remaining.append(token)
        idx += 1

    if apply_env and (workspace is not None or runtime is not None or scene is not None):
        resolve_workspace_scene(workspace=workspace, runtime=runtime, scene=scene, apply_env=True)
    return workspace, scene, remaining


def export_env_overrides(env: dict[str, str] | None = None) -> dict[str, str]:
    target = os.environ.copy() if env is None else env
    ws_env = _first_env(WORKSPACE_ENV_VARS)
    rt_env = _first_env(RUNTIME_ENV_VARS)
    sc_env = _first_env(SCENE_ENV_VARS)
    if ws_env:
        for name in WORKSPACE_ENV_VARS:
            target[name] = ws_env
    if rt_env:
        for name in RUNTIME_ENV_VARS:
            target[name] = rt_env
    if sc_env:
        for name in SCENE_ENV_VARS:
            target[name] = sc_env
    return target


# ==================== 4. 公共运行时管理与统一 CLI 参数接口 ====================
ConfigListener = Callable[[RuntimeConfig], None]

_CONFIG_LOCK = threading.RLock()
_LISTENERS: list[ConfigListener] = []


def _read_env(*names: str) -> str | None:
    for name in names:
        if name in os.environ:
            return os.environ[name]
    return None


def _default_ports_map() -> dict[str, int]:
    merged: dict[str, int] = {}
    for key, val in PORTS.items():
        merged[_normalize_service_key(key)] = normalize_port(val, default=PORT)
    if not merged:
        merged["default"] = normalize_port(PORT, default=PORT)
    return merged


def resolve_config(
    workspace: str | os.PathLike[str] | None = None,
    runtime: str | os.PathLike[str] | None = None,
    scene: str | os.PathLike[str] | None = None,
    host: str | None = None,
    port: int | str | None = None,
    *,
    service: str | None = None,
    ports: Mapping[str, int | str] | None = None,
    use_env: bool = True,
    base_dir: Path | None = None,
) -> RuntimeConfig:
    """无副作用地解析生效配置：显式参数 > 环境变量 > 本模块默认常量。"""
    prefix = ENV_PREFIX.strip().upper()
    ws_override = workspace is not None and bool(os.fspath(workspace).strip())
    rt_override = runtime is not None
    sc_override = scene is not None
    host_override = host is not None and bool(str(host).strip())
    port_override = port is not None and (not isinstance(port, str) or bool(port.strip()))
    ports_override = bool(ports)

    if ws_override:
        ws_raw: str | os.PathLike[str] = workspace  # type: ignore[assignment]
    else:
        env_ws = _read_env(*WORKSPACE_ENV_VARS, f"{prefix}_WORKSPACE_ROOT") if (use_env and prefix) else None
        ws_raw = env_ws.strip() if (env_ws is not None and env_ws.strip()) else WORKSPACE

    if rt_override:
        rt_raw = runtime
    else:
        env_rt = _read_env(*RUNTIME_ENV_VARS) if (use_env and prefix) else None
        rt_raw = env_rt if env_rt is not None else RUNTIME

    if sc_override:
        sc_raw = scene
    else:
        env_sc = _read_env(*SCENE_ENV_VARS, f"{prefix}_SCENE_NAME") if (use_env and prefix) else None
        sc_raw = env_sc if env_sc is not None else SCENE

    if host_override:
        host_raw: str | None = host
    else:
        env_host = _read_env(f"{prefix}_HOST") if (use_env and prefix) else None
        host_raw = env_host if (env_host is not None and env_host.strip()) else HOST

    resolved_ports = _default_ports_map()
    if use_env and prefix:
        for svc_key, default_p in list(resolved_ports.items()):
            env_svc_port = _read_env(f"{prefix}_{_service_env_token(svc_key)}_PORT")
            if env_svc_port is not None and env_svc_port.strip():
                resolved_ports[svc_key] = normalize_port(env_svc_port, default=default_p)
    if ports:
        for svc_key, val in ports.items():
            norm_key = _normalize_service_key(svc_key)
            resolved_ports[norm_key] = normalize_port(val, default=resolved_ports.get(norm_key, PORT))

    svc_key = _normalize_service_key(service) if (service is not None and str(service).strip()) else None
    if svc_key is not None:
        default_svc_port = resolved_ports.get(svc_key, normalize_port(PORT, default=PORT))
        if port_override:
            active_port = normalize_port(port, default=default_svc_port)
        elif use_env and prefix:
            env_specific = _read_env(f"{prefix}_{_service_env_token(svc_key)}_PORT")
            active_port = normalize_port(env_specific, default=default_svc_port) if (env_specific is not None and env_specific.strip()) else default_svc_port
        else:
            active_port = default_svc_port
        resolved_ports[svc_key] = active_port
    else:
        if port_override:
            active_port = normalize_port(port, default=PORT)
        else:
            env_port = _read_env(f"{prefix}_PORT") if (use_env and prefix) else None
            active_port = normalize_port(env_port, default=PORT) if (env_port is not None and env_port.strip()) else normalize_port(PORT, default=PORT)
        if port_override and not ports_override:
            for k, v in PORTS.items():
                if v == PORT:
                    resolved_ports[_normalize_service_key(k)] = active_port
                    break

    path_overridden = ws_override or rt_override or sc_override
    return RuntimeConfig(
        workspace=_resolve_workspace_path(ws_raw, base_dir=base_dir),
        runtime=normalize_subpath(rt_raw, field_name="runtime"),
        scene=normalize_subpath(sc_raw, field_name="scene"),
        host=normalize_host(host_raw, default=HOST),
        port=active_port,
        ports=tuple(resolved_ports.items()),
        overridden=path_overridden or host_override or port_override or ports_override,
        path_overridden=path_overridden,
    )


_ACTIVE_CONFIG: RuntimeConfig = resolve_config()


def get_config() -> RuntimeConfig:
    with _CONFIG_LOCK:
        return _ACTIVE_CONFIG


def get_workspace(
    override: str | os.PathLike[str] | None = None,
    *,
    base_dir: Path | None = None,
) -> Path:
    if override is not None and os.fspath(override).strip():
        return _resolve_workspace_path(override, base_dir=base_dir)
    if base_dir is not None or not get_config().path_overridden:
        return resolve_config(base_dir=base_dir).workspace
    return get_config().workspace


def get_runtime(override: str | os.PathLike[str] | None = None) -> str:
    if override is not None:
        return normalize_subpath(override, field_name="runtime")
    return resolve_config().runtime if not get_config().path_overridden else get_config().runtime


def get_scene(scene: str | os.PathLike[str] | None = None) -> str:
    if scene is not None and os.fspath(scene).strip():
        return os.fspath(scene).strip().replace("\\", "/").strip("/")
    if not get_config().path_overridden:
        env_sc = _first_env(SCENE_ENV_VARS)
        if env_sc:
            return env_sc.replace("\\", "/").strip("/")
        return resolve_config().scene
    return get_config().scene


def get_host(override: str | None = None) -> str:
    if override is not None and str(override).strip():
        return normalize_host(override, default=HOST)
    return resolve_config().host if not get_config().overridden else get_config().host


def get_port(service: str | None = None, *, override: int | str | None = None) -> int:
    base_cfg = resolve_config(service=service) if not get_config().overridden else get_config()
    base_port = base_cfg.get_port(service)
    if override is not None and (not isinstance(override, str) or override.strip()):
        return normalize_port(override, default=base_port)
    return base_port


def get_ports() -> dict[str, int]:
    return resolve_config().ports_dict if not get_config().overridden else get_config().ports_dict


def get_scene_dir(
    workspace: str | Path | None = None,
    runtime: str | None = None,
    scene: str | None = None,
) -> Path:
    """解析当前生效的场景目录路径，兼容三段式（``<workspace>/<scene>/<runtime>``）与多段 scene（如 ``qinling/simulation``）。"""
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

    rt_name = get_runtime(runtime)
    if rt_name:
        direct = (ws_dir / single).resolve()
        domain_dir = (ws_dir / single / rt_name).resolve()
        if (direct / MODULE_SUBDIR).is_dir() and not domain_dir.is_dir() and runtime is None:
            return direct
        return domain_dir
    return (ws_dir / single).resolve()


def get_sqldb_dir(
    workspace: str | Path | None = None,
    runtime: str | None = None,
    scene: str | None = None,
) -> Path:
    return get_scene_dir(workspace=workspace, runtime=runtime, scene=scene) / "sqldb"


def register_config_listener(listener: ConfigListener) -> None:
    with _CONFIG_LOCK:
        if listener not in _LISTENERS:
            _LISTENERS.append(listener)


def configure(
    workspace: str | os.PathLike[str] | None = None,
    runtime: str | os.PathLike[str] | None = None,
    scene: str | os.PathLike[str] | None = None,
    host: str | None = None,
    port: int | str | None = None,
    *,
    service: str | None = None,
    ports: Mapping[str, int | str] | None = None,
    use_env: bool = True,
) -> RuntimeConfig:
    global _ACTIVE_CONFIG
    cfg = resolve_config(
        workspace=workspace,
        runtime=runtime,
        scene=scene,
        host=host,
        port=port,
        service=service,
        ports=ports,
        use_env=use_env,
    )
    with _CONFIG_LOCK:
        _ACTIVE_CONFIG = cfg
        listeners = tuple(_LISTENERS)
    for listener in listeners:
        listener(cfg)
    return cfg


def reset_config(*, use_env: bool = True) -> RuntimeConfig:
    return configure(workspace=None, runtime=None, scene=None, host=None, port=None, use_env=use_env)


def add_config_arguments(
    parser: argparse.ArgumentParser,
    *,
    service: str | None = None,
    include_server: bool = True,
) -> argparse.ArgumentParser:
    parser.add_argument(
        "--workspace", "--workspace-root", "--workspace-dir",
        dest="workspace", default=None,
        help=f"工作区根目录路径（未指定时默认使用 config.WORKSPACE: {WORKSPACE}）",
    )
    parser.add_argument(
        "--runtime", "--runtime-name",
        dest="runtime", default=None,
        help=f"运行态目录名称，如 simulation / realtime，空串表示跳过（默认 config.RUNTIME: {RUNTIME!r}）",
    )
    parser.add_argument(
        "--scene", "--scene-name", "--scenario",
        dest="scene", default=None,
        help=f"场景名称或子路径，空串表示跳过（默认 config.SCENE: {SCENE!r}）",
    )
    if include_server:
        default_port = _default_ports_map().get(_normalize_service_key(service), PORT) if service else PORT
        port_label = f"config.PORTS[{service!r}]: {default_port}" if service else f"config.PORT: {default_port}"
        parser.add_argument("--host", dest="host", default=None, help=f"服务监听主机地址（默认 config.HOST: {HOST}）")
        parser.add_argument("--port", dest="port", type=int, default=None, help=f"服务监听端口（默认 {port_label}）")
    return parser


def apply_cli_config(args: argparse.Namespace, *, service: str | None = None) -> RuntimeConfig:
    return configure(
        workspace=getattr(args, "workspace", None),
        runtime=getattr(args, "runtime", None),
        scene=getattr(args, "scene", None),
        host=getattr(args, "host", None),
        port=getattr(args, "port", None),
        service=service,
    )


# ==================== 5. 便捷常量 ====================
DEFAULT_SIMULATOR_URL: str = get_service_url("simulator")
DEFAULT_TRAINEE_URL: str = get_service_url("trainee")
