"""Project path helpers for the repository data layout.

统一通过 `simu.runtime_config`（代理至仓库根 `config.py`）解析 `workspace`、`scene`
及角色数据目录，消除业务代码与启动配置中的硬编码路径。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType


def _load_runtime_config() -> ModuleType:
    """加载共享运行时配置模块（不跨越当前部署根目录）。"""
    try:
        from simu import runtime_config as cfg

        return cfg
    except ImportError:
        pass
    shared_root = Path(__file__).resolve().parents[2]
    cfg_file = shared_root / "simu" / "runtime_config.py"
    module_name = "_polar_simu_runtime_config"
    cached = sys.modules.get(module_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(module_name, cfg_file)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载运行时配置模块: {cfg_file}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


_CONFIG = _load_runtime_config()


def _resolve_project_root() -> Path:
    env_root = str(os.environ.get("POWER_SIMU_APP_ROOT", "") or "").strip()
    if env_root:
        return Path(env_root).resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "startup.json").is_file():
        return cwd
    shared_root = Path(__file__).resolve().parents[2]
    if (shared_root / "startup.json").is_file():
        return shared_root
    # 仓库内直接执行单测时，优先回退到同级 simulator/ 数据目录
    repo_sim = shared_root.parent / "simulator"
    if (repo_sim / "startup.json").is_file():
        return repo_sim
    return shared_root


def _infer_role(project_root: Path) -> str:
    env_role = str(os.environ.get("POWER_SIMU_ROLE", "") or "").strip().lower()
    if env_role in {"simulator", "trainee"}:
        return env_role
    if project_root.name.lower() == "trainee":
        return "trainee"
    return "simulator"


PROJECT_ROOT: Path = _resolve_project_root()
ROLE: str = _infer_role(PROJECT_ROOT)
STARTUP_FILE: Path = PROJECT_ROOT / "startup.json"
STARTUP_SETTINGS: dict = (
    json.loads(STARTUP_FILE.read_text(encoding="utf-8")) if STARTUP_FILE.is_file() else {}
)


def get_data_dir(
    *,
    role: str | None = None,
    workspace: str | Path | None = None,
    scene: str | None = None,
) -> Path:
    """按当前配置动态解析角色数据根目录（CLI/环境变量 > startup.json 覆盖 > config.py）。"""
    effective_role = role or ROLE
    return _CONFIG.get_role_data_dir(
        effective_role,
        workspace=workspace,
        scene=scene,
        startup_data_dir=STARTUP_SETTINGS.get("data_dir"),
        app_root=PROJECT_ROOT,
    )


WORKSPACE_DIR: Path = _CONFIG.get_workspace_dir()
SCENE_NAME: str = _CONFIG.get_scene()
SCENE_DIR: Path = _CONFIG.get_scene_dir()
DATA_DIR: Path = get_data_dir()
MODEL_DATA_DIR: Path = DATA_DIR / "model"
MEAS_DATA_DIR: Path = DATA_DIR / "meas"
LF_PARAMETER_DIR: Path = DATA_DIR / "lf"
SE_PARAMETER_DIR: Path = DATA_DIR / "se"


def refresh_paths(
    *,
    role: str | None = None,
    workspace: str | Path | None = None,
    scene: str | None = None,
) -> Path:
    """在运行时应用 `--workspace` / `--scene` 后刷新模块级路径常量并返回最新 `DATA_DIR`。"""
    global PROJECT_ROOT, ROLE, STARTUP_FILE, STARTUP_SETTINGS
    global WORKSPACE_DIR, SCENE_NAME, SCENE_DIR
    global DATA_DIR, MODEL_DATA_DIR, MEAS_DATA_DIR, LF_PARAMETER_DIR, SE_PARAMETER_DIR

    PROJECT_ROOT = _resolve_project_root()
    ROLE = role or _infer_role(PROJECT_ROOT)
    STARTUP_FILE = PROJECT_ROOT / "startup.json"
    STARTUP_SETTINGS = (
        json.loads(STARTUP_FILE.read_text(encoding="utf-8")) if STARTUP_FILE.is_file() else {}
    )
    WORKSPACE_DIR = _CONFIG.get_workspace_dir(workspace)
    SCENE_NAME = _CONFIG.get_scene(scene)
    SCENE_DIR = _CONFIG.get_scene_dir(workspace=workspace, scene=scene)
    DATA_DIR = get_data_dir(role=ROLE, workspace=workspace, scene=scene)
    MODEL_DATA_DIR = DATA_DIR / "model"
    MEAS_DATA_DIR = DATA_DIR / "meas"
    LF_PARAMETER_DIR = DATA_DIR / "lf"
    SE_PARAMETER_DIR = DATA_DIR / "se"
    return DATA_DIR


def add_workspace_scene_args(parser):
    """为命令行解析器统一注册 `--workspace` 与 `--scene` 参数。"""
    return _CONFIG.add_workspace_scene_args(parser)


def apply_workspace_scene_args(args, *, role: str | None = None) -> Path:
    """应用命令行解析结果中的 `--workspace` 与 `--scene` 并刷新当前路径常量。"""
    _CONFIG.apply_workspace_scene_args(args)
    return refresh_paths(role=role)


def _project_path(path: Path) -> Path:
    if path.parts and path.parts[0] == "data":
        return DATA_DIR.joinpath(*path.parts[1:])
    return PROJECT_ROOT / path


def model_file(case_type: str, name: str) -> Path:
    return MODEL_DATA_DIR / case_type / name


def measurement_file(case_type: str, name: str) -> Path:
    return MEAS_DATA_DIR / case_type / name


def resolve_project_file(path: str | Path) -> Path:
    """Resolve old repository-relative data paths to the current data layout."""
    candidate = Path(path)
    if candidate.exists():
        return candidate

    text = candidate.as_posix()
    suffix = candidate.suffix.lower()
    if suffix == ".meas":
        # Measurement files were historically mixed under model paths, so normalize
        # them before the generic data/model rewrites below.
        rewrites = (
            ("data/ac/", "data/meas/ac/"),
            ("data/dc/", "data/meas/dc/"),
            ("data/hybrid/", "data/meas/hybrid/"),
            ("data/model/ac/", "data/meas/ac/"),
            ("data/model/dc/", "data/meas/dc/"),
            ("data/model/hybrid/", "data/meas/hybrid/"),
        )
    else:
        rewrites = ()
    for old, new in rewrites:
        if old in text:
            rewritten = Path(text.replace(old, new))
            if rewritten.exists():
                return rewritten
            if not rewritten.is_absolute():
                absolute = _project_path(rewritten)
                if absolute.exists():
                    return absolute

    rewrites = (
        ("data/ac/", "data/model/ac/"),
        ("data/dc/", "data/model/dc/"),
        ("data/hybrid/", "data/model/hybrid/"),
        ("data/hybrid/", "data/ca/"),
        ("lf.para", "data/lf/lf.para"),
        ("se.para", "data/se/se.para"),
    )
    for old, new in rewrites:
        if old in text:
            rewritten = Path(text.replace(old, new))
            if rewritten.exists():
                return rewritten
            if not rewritten.is_absolute():
                absolute = _project_path(rewritten)
                if absolute.exists():
                    return absolute

    if not candidate.is_absolute():
        absolute = _project_path(candidate)
        if absolute.exists():
            return absolute
    return candidate
