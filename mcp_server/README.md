# 极地微电网仿真与智能调控系统 · MCP 服务端

基于官方 Python `mcp` SDK（`mcp>=2.4.1` / `MCPServer`）构建，将教员端模拟台（`:18710`）、各电网模型数据面子服务、多学员分组演练引擎、IEC 104 联动服务与学员端调控台（`:18720`）的全部核心功能封装为标准 MCP 服务供 AI 调用。

## 1. 快速启动

环境要求：**Python 3.11+**（首次使用请先安装依赖：`python -m pip install -r mcp_server/requirements.txt`）。

确保教员端（`simulator/run.py`）和/或学员端（`trainee/run.py`）已启动后，运行：

```powershell
# 推荐：默认启动 Streamable HTTP 服务（监听 127.0.0.1:18730）
# 同时支持 POST /mcp 与 POST /api/mcp，并提供 GET /health 探活
python -X utf8 -m mcp_server

# 可选：自定义端口、后端地址或启用无状态 / 纯 JSON 响应模式
python -X utf8 -m mcp_server --host 127.0.0.1 --port 18730 --simulator-url http://127.0.0.1:18710 --trainee-url http://127.0.0.1:18720

# 可选：用于仅支持 stdio 的本地 MCP 客户端
python -X utf8 -m mcp_server --transport stdio
```

接入配置示例见 [mcp_config.example.json](mcp_config.example.json)。

## 2. 支持的标准 MCP 协议能力

- 生命周期：支持最新无状态 `2026-07-28` 协议（`server/discover` + 信封元数据），同时兼容 `initialize`、`notifications/initialized`、`ping`
- 工具调用：`tools/list`、`tools/call`（全部工具均附带 `ToolAnnotations` 与风险 `meta`）
- 只读资源：`resources/list`、`resources/read`
  - `polar://status/overview`（双端实时巡检总览）
  - `polar://models`（教员端全部模型目录与端口）
  - `polar://drills/overview`（分组演练总览）
  - `polar://manual/guide`（AI 分级操作指南）
- 场景提示词：`prompts/list`、`prompts/get`（`diagnose_microgrid`、`run_polar_drill`、`trainee_emergency_response`）

## 3. 工具目录（按模块前缀与安全分级）

> 安全规范：`[只读]` 对应 `readOnlyHint=true, destructiveHint=false`；`[写操作]` 对应 `destructiveHint=false`；`[高危写操作]`、`[高危控机]`、`[高危删除]` 统一标注 `destructiveHint=true` 与 `meta.requires_confirmation=true`。

### 教员端仿真与模型集群（`polar_sim_*`）
| 工具名 | 风险级别 | 说明 |
| --- | --- | --- |
| `polar_sim_health_overview` | `[只读]` | 双端健康态、全部模型端口与当前活跃演练总览 |
| `polar_sim_list_models` | `[只读]` | 查询教员端模型列表、子服务状态与端口 |
| `polar_sim_get_snapshot` | `[只读]` | 读取模型精简快照（时钟、潮流、风光柴储氢功率、边界与日志） |
| `polar_sim_query_measurements` | `[只读]` | 检索实时量测点（YC/YX/越限告警） |
| `polar_sim_list_devices` | `[只读]` | 查询电网设备台账 |
| `polar_sim_get_logs` | `[只读]` | 查询仿真运行日志（支持仅看告警） |
| `polar_sim_list_controls` | `[只读]` | 查询对外开放的可控 YK/YT 点名 |
| `polar_sim_list_faults` | `[只读]` | 查看当前已注入设备故障与量测故障 |
| `polar_sim_clone_model` | `[写操作]` | 基于源模型克隆隔离演练模型 |
| `polar_sim_inject_weather` | `[写操作]` | 注入 5 档南极预设或自定义天气工况（自动对齐采样网格） |
| `polar_sim_control_service` | `[高危控机]` | 启动或停止电网模型仿真子服务进程 |
| `polar_sim_control_clock` | `[高危控机]` | 启停、暂停、重置、变速或单步推进仿真时钟 |
| `polar_sim_set_faults` | `[高危控机]` | 追加、替换或清空设备与量测故障 |
| `polar_sim_execute_controls` | `[高危控机]` | 直接向教员模型下发遥控(YK)/遥调(YT)指令 |
| `polar_sim_delete_model` | `[高危删除]` | 永久删除模型（正在演练的模型自动拦截） |

### 多学员分组演练与自动打分（`polar_drill_*`）
| 工具名 | 风险级别 | 说明 |
| --- | --- | --- |
| `polar_drill_get_overview` | `[只读]` | 查询考题库、学员分组在线闭环态、活跃场次与历史成绩单 |
| `polar_drill_sample_session` | `[只读]` | 立即采样刷新在考演练各组得分与排名 |
| `polar_drill_export_report` | `[只读]` | 导出 CSV 或 A4 可打印 HTML 成绩单（支持落盘） |
| `polar_drill_save_group` | `[写操作]` | 新建/更新学员小组（支持一键克隆隔离模型） |
| `polar_drill_save_scenario` | `[写操作]` | 新建/更新故障考题与打分规则 |
| `polar_drill_start_session` | `[高危控机]` | 并发拉起模型、注入故障并一键开考 |
| `polar_drill_finish_session` | `[高危控机]` | 收卷评分、暂停时钟并仅清理考题注入故障 |
| `polar_drill_delete_entity` | `[高危删除]` | 永久删除小组、考题或历史演练场次 |

### 学员端联调、人工调控与新能源闭环控制（`polar_trainee_*`）
| 工具名 | 风险级别 | 说明 |
| --- | --- | --- |
| `polar_trainee_get_status` | `[只读]` | 查询学员端模型、接收态与联调诊断延迟 |
| `polar_trainee_get_renewable_state` | `[只读]` | 查询新能源控制开/闭环态、优化目标与统计 |
| `polar_trainee_get_drill_status` | `[只读]` | 自动发现教员演练场次并查看本组四维得分 |
| `polar_trainee_initialize_model` | `[高危写操作]` | 拉取教员模型定义并覆盖学员本地模型 |
| `polar_trainee_set_receive` | `[高危控机]` | 启停学员端实时数据接收链路 |
| `polar_trainee_send_commands` | `[高危控机]` | 通过学员端向教员端下发遥控/遥调指令 |
| `polar_trainee_control_renewable` | `[高危控机]` | 切开/闭环、单次试算、启停实时闭环控制与调参 |
| `polar_trainee_join_drill` | `[高危控机]` | 一键初始化并接入指定小组演练 |

### IEC 104 外部主站联动（`polar_scada104_*`）
| 工具名 | 风险级别 | 说明 |
| --- | --- | --- |
| `polar_scada104_get_status` | `[只读]` | 查询指定模型 104 进程状态、通道、四遥点表或报文日志 |
| `polar_scada104_control_process` | `[高危控机]` | 启停或重启模型专属 IEC 104 通道进程 |
