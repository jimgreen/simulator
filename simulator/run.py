"""Run the simulator console independently of the caller's working directory."""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
ROLE = "simulator"
_DAEMON_FLAGS = frozenset({"--daemon", "--background", "--foreground"})


def _maybe_daemonize(
    service_name: str,
    *,
    script: Path,
    argv: list[str],
    cwd: Path,
    log_dir: Path,
    url_hint: str = "",
) -> tuple[bool, list[str]]:
    """优先调用上级公共 web_daemon.py，独立部署缺失时平滑回退到前台运行。"""
    import importlib.util

    candidates = []
    if len(ROOT.parents) > 1:
        candidates.append(ROOT.parents[1] / "web_daemon.py")
    candidates.extend([ROOT.parent / "web_daemon.py", ROOT / "web_daemon.py"])
    for candidate in candidates:
        if candidate.is_file():
            mod_key = "_codex_web_daemon"
            mod = sys.modules.get(mod_key)
            cached = getattr(mod, "__file__", None) if mod is not None else None
            if mod is None or not cached or Path(cached).resolve() != candidate.resolve():
                spec = importlib.util.spec_from_file_location(mod_key, candidate)
                if spec is not None and spec.loader is not None:
                    loaded = importlib.util.module_from_spec(spec)
                    sys.modules[mod_key] = loaded
                    spec.loader.exec_module(loaded)
                    mod = loaded
            fn = getattr(mod, "maybe_daemonize", None)
            if callable(fn):
                return fn(
                    service_name,
                    script=script,
                    argv=argv,
                    cwd=cwd,
                    log_dir=log_dir,
                    url_hint=url_hint,
                )
    cleaned = [tok for tok in argv if tok not in _DAEMON_FLAGS]
    return False, cleaned


def _resolve_shared_root() -> Path:
    env_shared = str(os.environ.get("POWER_SIMU_SHARED_ROOT", "") or "").strip()
    if env_shared:
        return Path(env_shared).resolve()
    for candidate in (ROOT.parent / "shared", ROOT / "shared"):
        if (candidate / "simu").is_dir():
            return candidate.resolve()
    return ROOT


def main(argv=None):
    caller_cwd = Path.cwd().resolve()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    args = [tok for tok in raw_args if tok not in _DAEMON_FLAGS]
    if any(arg == "--role" or arg.startswith("--role=") for arg in args):
        raise SystemExit(f"This launcher runs the {ROLE} role.")
    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 or newer is required.")
    shared_root = _resolve_shared_root()
    os.environ["POWER_SIMU_APP_ROOT"] = str(ROOT)
    os.environ["POWER_SIMU_SHARED_ROOT"] = str(shared_root)
    os.environ["POWER_SIMU_ROLE"] = ROLE
    # 保证 shared_root 位于 sys.path 最前以加载 shared/simu/__init__.py（extend_path 合并本端 simu/）
    for entry in (str(ROOT), str(shared_root)):
        if entry in sys.path:
            sys.path.remove(entry)
        sys.path.insert(0, entry)

    # 在切换工作目录与加载 paths/algorithm_parameters 之前，先按调用方 cwd 解析 --workspace 与 --scene
    from simu import runtime_config as _cfg

    cli_workspace, cli_scene, forward_args = _cfg.extract_workspace_scene_argv(
        args,
        apply_env=True,
        strip_from_argv=False,
    )

    os.chdir(ROOT)
    try:
        # The package sets numeric thread limits before NumPy/BLAS is loaded.
        from simu.server import main as serve, parse_args
        import numpy
        import scipy
        import algorithm_parameters
        import paths
    except ImportError as exc:
        req_file = shared_root / "requirements.txt" if (shared_root / "requirements.txt").is_file() else ROOT / "requirements.txt"
        raise SystemExit(
            f"Missing dependency: {exc}. Install with: "
            f'"{sys.executable}" -m pip install -r "{req_file}"'
        ) from exc

    data_dir = paths.refresh_paths(role=ROLE)
    lf_parameter_file = algorithm_parameters.get_default_lf_parameter_file()
    settings = paths.STARTUP_SETTINGS
    raw_host = settings.get("host")
    host = str(raw_host).strip() if (raw_host is not None and str(raw_host).strip()) else _cfg.get_host()
    raw_port = settings.get("port")
    port = int(raw_port) if (raw_port is not None and str(raw_port).strip() != "") else _cfg.get_port(ROLE)
    raw_first_port = settings.get("first_service_port")
    first_service_port = (
        int(raw_first_port)
        if (raw_first_port is not None and str(raw_first_port).strip() != "")
        else _cfg.get_port("first_service")
    )

    if not lf_parameter_file.is_file():
        raise SystemExit(f"Missing power-flow parameters: {lf_parameter_file}")

    has_cli_override = (cli_workspace is not None) or (cli_scene is not None)
    models_dir = (
        (ROOT / settings["models_dir"]).resolve()
        if ("models_dir" in settings and not has_cli_override)
        else data_dir / "models"
    )
    runtime_dir = (
        (ROOT / settings["runtime_dir"]).resolve()
        if ("runtime_dir" in settings and not has_cli_override)
        else data_dir / "runtime"
    )
    defaults = [
        "--role", ROLE, "--sim-dir", str(ROOT),
        "--host", host, "--port", str(port),
        "--models-dir", str(models_dir),
        "--runtime-dir", str(runtime_dir),
        "--first-service-port", str(first_service_port),
    ]
    if "--check" in forward_args:
        effective = parse_args(defaults + [arg for arg in forward_args if arg != "--check"])
        modules = {
            name: str(Path(module.__file__).resolve())
            for name, module in list(sys.modules.items())
            if name in {"simu_loop", "ac_lf", "dc_lf", "hybrid_lf", "efile_read", "paths"}
            or name.startswith("simu.")
            if getattr(module, "__file__", None)
        }
        print(json.dumps({
            "role": ROLE, "root": str(ROOT), "python": sys.executable,
            "numpy": numpy.__version__, "scipy": scipy.__version__,
            "host": effective.host, "port": effective.port,
            "workspace": str(_cfg.get_workspace_dir()),
            "scene": _cfg.get_scene(),
            "scene_dir": str(_cfg.get_scene_dir()),
            "data_dir": str(data_dir),
            "models_dir": effective.models_dir, "runtime_dir": effective.runtime_dir,
            "first_service_port": effective.first_service_port,
            "lf_parameters": str(lf_parameter_file),
            "modules": modules,
        }, ensure_ascii=False))
        return 0
    log_dir = ROOT / "log"
    log_dir.mkdir(exist_ok=True)
    if not any(flag in forward_args for flag in ("-h", "--help", "--version")):
        effective = parse_args(defaults + forward_args)
        daemonized, _ = _maybe_daemonize(
            ROLE,
            script=Path(__file__).resolve(),
            argv=raw_args,
            cwd=caller_cwd,
            log_dir=log_dir,
            url_hint=f"http://{effective.host}:{effective.port}/",
        )
        if daemonized:
            return 0
    from shared.simu.runtime_log import configure_runtime_logger
    configure_runtime_logger(log_dir, module="simulator", env_prefix="SIMULATOR")
    handler = RotatingFileHandler(
        log_dir / "web.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    attached_loggers = [logging.getLogger(name) for name in ("simu", "simulator")]
    for lg in attached_loggers:
        lg.setLevel(logging.INFO)
        lg.addHandler(handler)
    logger = logging.getLogger("simu.web")
    try:
        return serve(defaults + forward_args)
    except Exception as exc:
        logger.exception("Web service failed")
        configure_runtime_logger(log_dir, module="simulator", env_prefix="SIMULATOR").log("ERROR", "service", "web_crash", "仿真台 Web 服务异常退出", exc=exc)
        raise
    finally:
        for lg in attached_loggers:
            lg.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    raise SystemExit(main())
