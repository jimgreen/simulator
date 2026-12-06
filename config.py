"""极地微电网仿真平台全局配置模块（集中管理 workspace 与 scene 配置）。

所有业务模块、Web 启动入口、IEC104 网关、MCP 服务及命令行脚本均直接从本模块读取
`workspace` 与 `scene` 配置，禁止在业务代码中硬编码数据目录或场景路径。

配置解析优先级（由高到低）：
1. 命令行显式参数：`--workspace`、`--scene`
2. 进程环境变量：`SIMULATOR_WORKSPACE` / `POWER_SIMU_WORKSPACE`、`SIMULATOR_SCENE` / `POWER_SIMU_SCENE`
3. 本文件 `config.py` 中的默认配置：`WORKSPACE`、`SCENE`
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

# 仓库根目录（默认锚定本 config.py 所在目录）
REPO_ROOT: Path = Path(__file__).resolve().parent

# ==================== 1. Workspace 与 Scene 核心配置 ====================

# 工作空间根目录（支持相对 REPO_ROOT 的路径，如 "../workspace"，或绝对路径如 r"D:\codex\workspace"）
WORKSPACE: str = "../workspace"

# 默认仿真场景（支持完整相对路径如 "simulation/qinling" / "realtime/qinling"，
# 或简写场景名如 "qinling"——简写时默认归属 <workspace>/simulation/<scene>）
SCENE: str = "simulation/qinling"

# 当 SCENE 使用单段简写名（不含路径分隔符）时的默认子域目录
DEFAULT_SCENE_DOMAIN: str = "simulation"

# 场景目录下本仿真模块对应的子目录名（<scene_dir>/<MODULE_SUBDIR>/<role>）
MODULE_SUBDIR: str = "simulator"

# 各端服务默认监听参数（可由 startup.json 或命令行参数覆盖）
SERVICES: dict[str, dict[str, Any]] = {
    "simulator": {
        "host": "127.0.0.1",
        "port": 18710,
        "first_service_port": 18711,
    },
    "trainee": {
        "host": "127.0.0.1",
        "port": 18720,
    },
    "mcp": {
        "host": "127.0.0.1",
        "port": 18730,
        "path": "/mcp",
    },
    "scada104": {
        "host": "127.0.0.1",
        "web_port": 8878,
        "first_iec104_port": 2405,
    },
}

# 环境变量名称约定（前者为首选，后者为兼容别名）
WORKSPACE_ENV_VARS: tuple[str, ...] = ("SIMULATOR_WORKSPACE", "POWER_SIMU_WORKSPACE")
SCENE_ENV_VARS: tuple[str, ...] = ("SIMULATOR_SCENE", "POWER_SIMU_SCENE")


# ==================== 2. 路径与配置解析函数 ====================


def _first_env(names: Sequence[str]) -> str:
    """按顺序读取首个非空环境变量值。"""
    for name in names:
        value = str(os.environ.get(name, "") or "").strip()
        if value:
            return value
    return ""


def has_workspace_env_override() -> bool:
    """判断当前进程环境变量是否显式指定了 workspace。"""
    return bool(_first_env(WORKSPACE_ENV_VARS))


def has_scene_env_override() -> bool:
    """判断当前进程环境变量是否显式指定了 scene。"""
    return bool(_first_env(SCENE_ENV_VARS))


def _resolve_workspace_path(raw: str | Path, *, base_dir: Path | None = None) -> Path:
    """将 workspace 字符串解析为规范化绝对路径。"""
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
    """获取当前生效的 workspace 根目录（入参 > 环境变量 > config.py 默认值）。"""
    ws_arg = str(workspace).strip() if workspace is not None else ""
    if ws_arg:
        # 显式传入相对路径时相对当前工作目录解析，更符合命令行直觉
        anchor = Path(base_dir).resolve() if base_dir is not None else Path.cwd().resolve()
        return _resolve_workspace_path(ws_arg, base_dir=anchor)

    env_ws = _first_env(WORKSPACE_ENV_VARS)
    if env_ws:
        anchor = Path(base_dir).resolve() if base_dir is not None else REPO_ROOT
        return _resolve_workspace_path(env_ws, base_dir=anchor)

    return _resolve_workspace_path(WORKSPACE, base_dir=REPO_ROOT)


def get_scene(scene: str | None = None) -> str:
    """获取当前生效的 scene 名称或相对路径（入参 > 环境变量 > config.py 默认值）。"""
    sc_arg = str(scene).strip() if scene is not None else ""
    if sc_arg:
        return sc_arg.replace("\\", "/").strip("/")

    env_sc = _first_env(SCENE_ENV_VARS)
    if env_sc:
        return env_sc.replace("\\", "/").strip("/")

    return str(SCENE).strip().replace("\\", "/").strip("/")


def get_scene_dir(
    workspace: str | Path | None = None,
    scene: str | None = None,
) -> Path:
    """解析当前生效的场景目录路径（例如 <workspace>/simulation/qinling）。

    规则：
    - 若 scene 为绝对路径，直接返回该绝对路径；
    - 若 scene 含多段路径（如 `simulation/qinling` 或 `realtime/qinling`），直接拼接到 workspace 下；
    - 若 scene 为单段简写（如 `qinling`）：
      1. 若 workspace 末尾目录已为 `simulation` 或 `realtime`，直接拼接 `<workspace>/<scene>`；
      2. 若 `<workspace>/<scene>` 已存在且 `<workspace>/simulation/<scene>` 不存在，返回 `<workspace>/<scene>`；
      3. 其余情况默认返回 `<workspace>/<DEFAULT_SCENE_DOMAIN>/<scene>`。
    """
    ws_dir = get_workspace_dir(workspace)
    sc_text = get_scene(scene)
    if not sc_text:
        return ws_dir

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

    direct = (ws_dir / single).resolve()
    domain_dir = (ws_dir / DEFAULT_SCENE_DOMAIN / single).resolve()
    if direct.is_dir() and not domain_dir.is_dir():
        return direct
    return domain_dir


def get_role_data_dir(
    role: str = "simulator",
    *,
    workspace: str | Path | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> Path:
    """获取指定角色（`simulator` 或 `trainee`）的数据根目录。

    优先级：
    1. 显式入参（workspace/scene）或对应环境变量覆写 -> `<scene_dir>/simulator/<role>`；
    2. 未覆写但 startup.json 显式配置了 `data_dir` -> 相对于 `app_root` 解析（兼容独立部署覆盖）；
    3. 默认回退本模块 `config.py` 的 `WORKSPACE` 与 `SCENE` -> `<scene_dir>/simulator/<role>`。
    """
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
    """获取指定角色的模型目录（`<data_dir>/models`）。"""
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
    """获取指定角色的运行态目录（`<data_dir>/runtime`）。"""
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
    """获取教员端 IEC104 专用点库文件路径（`<simulator_data_dir>/scdfe_s.db`）。"""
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


def get_service_url(role: str) -> str:
    """根据本模块配置构造教员端或学员端默认 HTTP 访问地址。"""
    cfg = SERVICES.get(role, {})
    host = str(cfg.get("host") or "127.0.0.1").strip()
    if host == "0.0.0.0":
        host = "127.0.0.1"
    default_port = 18720 if role == "trainee" else 18710
    port = int(cfg.get("port") or default_port)
    return f"http://{host}:{port}"


def get_runtime_summary(
    *,
    role: str = "simulator",
    workspace: str | Path | None = None,
    scene: str | None = None,
    startup_data_dir: str | Path | None = None,
    app_root: Path | None = None,
) -> dict[str, str]:
    """返回序列化友好的 workspace / scene / data_dir 配置摘要。"""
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


# ==================== 3. 命令行参数统一注册与覆写工具 ====================


def add_workspace_scene_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """为任意入口程序统一注册 `--workspace` 与 `--scene` 命令行参数。"""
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
        help="可选：指定仿真场景标识或路径，如 qinling 或 simulation/qinling（未指定时使用 config.py 中的 SCENE）",
    )
    return parser


def resolve_workspace_scene(
    workspace: str | Path | None = None,
    scene: str | None = None,
    *,
    apply_env: bool = True,
) -> dict[str, Any]:
    """按优先级解析并可选将 workspace / scene 覆写应用至当前进程环境变量。"""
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
    return {
        "workspace": eff_ws,
        "scene": eff_sc,
        "scene_dir": eff_sc_dir,
    }


def apply_workspace_scene_args(args: argparse.Namespace | Mapping[str, Any]) -> dict[str, Any]:
    """将命令行解析结果中的 `--workspace` 与 `--scene` 应用到当前运行环境。"""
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
    """在完整 argparse 解析前预先提取 `--workspace` / `--scene`（用于启动器前置加载）。"""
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
    """将当前生效的 workspace / scene 环境变量透传到子进程环境字典中。"""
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


# ==================== 4. 便捷常量 ====================

DEFAULT_SIMULATOR_URL: str = get_service_url("simulator")
DEFAULT_TRAINEE_URL: str = get_service_url("trainee")
