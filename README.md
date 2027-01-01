# 极地微电网仿真与智能调控系统（教员端 / 学员端 / SCADA104 / MCP）

面向极地微电网的仿真与调控演练平台（`polar-microgrid-simulator` v2.9.0，Python 3.11+），由 **教员端模拟台**、**学员端调控台**、**SCADA IEC 104 联动服务** 与 **标准 MCP 服务端** 组成；共享核心引擎位于 `shared/`，工作区、场景与多服务端口统一由根目录 `config.py` 管理。

## 架构与服务端口

| 模块 / 服务 | 说明文档 | 默认地址 / 端口 | 核心职责 |
| --- | --- | --- | --- |
| **教员端模拟台** (`simulator/`) | [simulator/README.md](simulator/README.md) | `http://127.0.0.1:18710/`（模型子服务自 `18711` 起分配，秦岭站默认 `18716`） | 电网模型管理与多子服务调度、潮流与动态仿真时钟、天气/故障注入、多学员分组演练与自动打分、AI 助手工作台 |
| **学员端调控台** (`trainee/`) | [trainee/README.md](trainee/README.md) | `http://127.0.0.1:18720/` | 自带本地潮流计算内核，支持模型初始化、实时接收教员数据与图形、遥控/遥调下发、新能源开/闭环优化控制与演练接入 |
| **SCADA IEC 104 联动** (`simulator/scada104.py`) | [simulator/README.md](simulator/README.md#scada-iec104-联动) | Web `http://127.0.0.1:8878/simulator104` · IEC 104 首端口 `2405` | 复用 `D:\codex\scada` 为在线模型生成专用 IEC 104 通道与四遥点表（`scdfe_s.db`，`BEGIN IMMEDIATE` + SQLite 忙重试），支撑外部主站联调 |
| **统一 MCP 服务** (`mcp_server/`) | [mcp_server/README.md](mcp_server/README.md) | `http://127.0.0.1:18730/mcp`（别名 `/api/mcp`，探活 `GET /health`） | 基于 `mcp>=2.4.1,<3`（`MCPServer`）封装教员/演练/学员/104/日志全部能力供 AI 调用 |

## 统一工作区与目录配置

- **统一配置（`config.py`）**：优先继承上级公共 `D:\codex\config.py`，统一管理 `WORKSPACE`（独立兜底 `../workspace`）、`SCENE`（默认 `qinling`）、`RUNTIME`（默认 `simulation`）、`HOST`（默认 `127.0.0.1`）与多服务 `PORTS`。所有入口均支持 `--workspace` / `--scene` / `--runtime` / `--host` / `--port` 覆盖。
- **工作区层级**：统一遵循 `<workspace>/<scene>/<runtime>`，电网模型文件规范为 `devices.svg` / `devices.e`。
- **数据目录**：由 `config.py` 与各应用 `startup.json` 的 `data_dir` 共同决定；当前默认数据根目录分别为：
  - 教员端：`D:\codex\workspace\qinling\simulation\simulator\simulator`（含 `models/`、`lf/lf.para`、`runtime/`、`scdfe_s.db`）
  - 学员端：`D:\codex\workspace\qinling\simulation\simulator\trainee`（含 `models/`、`lf/lf.para`、`runtime/`）

## 快速安装与后台脱离启动

环境要求：**Python 3.11+**（首次使用请安装根目录 `requirements.txt`，或按需安装 `shared/requirements.txt`、`mcp_server/requirements.txt` / `pip install -e ".[mcp]"`）：

```powershell
# 1. 安装基础与 MCP 依赖
python -m pip install -r requirements.txt
python -m pip install -r mcp_server/requirements.txt

# 2. 推荐：后台脱离终端启动（隐藏窗口、自动校验健康态、复用已运行实例，关闭终端不退出）
.\simulator\start.ps1
.\trainee\start.ps1
.\mcp_server\start_mcp.ps1

# 3. 可选：启动 SCADA IEC 104 联动服务（支持 --daemon / --foreground）
python -X utf8 .\simulator\scada104.py

# 4. 前台调试或本地 Stdio MCP 模式
.\simulator\start.ps1 -Foreground
.\trainee\start.ps1 -Foreground
.\mcp_server\start_mcp.ps1 -Foreground
python -X utf8 -m mcp_server --transport stdio
```

> 也可在各应用目录执行 `python -I run.py --check` 检查解释器、依赖版本与模块路径而不启动服务。

## MCP 服务能力与按天运行日志

- **协议与传输**：基于官方 `mcp>=2.4.1,<3` 的 `MCPServer` 构建，支持最新 **`2026-07-28` 无状态协议**（`server/discover` 信封元数据）并向后兼容 `initialize` 握手；提供 Streamable HTTP（`POST /mcp` 与 `/api/mcp` 别名，`GET /health` 探活）、`stdio` 与 `sse` 三种传输，支持 `--stateless` 与 `--json-response` 开关。
- **37 项标准工具与分级安全**：按 `polar_sim_*`（教员仿真与模型集群）、`polar_drill_*`（多学员分组演练与自动打分）、`polar_trainee_*`（学员联调与新能源闭环控制）、`polar_scada104_*`（IEC 104 联动）分模块组织，内置 4 项按天运行日志工具（`polar_sim_list_runtime_logs`、`polar_sim_query_runtime_logs`、`polar_sim_get_runtime_log_retention`、`polar_sim_set_runtime_log_retention`）、4 项只读资源与 3 项场景 Prompts；高危控机与删除操作统一标注 `destructiveHint=true` 与确认元数据。
- **按天运行日志与告警治理**：共享模块 `shared/simu/runtime_log.py` 提供按天切分 `.log` 文件与默认 **90 天留存**自动清理，接入潮流求解、演练调度、学员通信与新能源控制异常告警；教员端与学员端均内置 `/runtime-logs` 页面及 `/api/runtime-logs` 接口。

## 测试与验证

```powershell
# 运行全量自动化测试（覆盖配置/CLI、集群代理、潮流闭环、分组演练、SCADA 104、AI Harness、MCP 服务与运行日志）
python -m pytest -q simulator/tests tests

# 教员端与学员端独立打包目录回归验证
python -m unittest discover -s simulator/tests -p test_standalone.py -v
python -m unittest discover -s trainee/tests -p test_standalone.py -v
```
