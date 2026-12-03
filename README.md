# 教员端与学员端

根目录保留两个应用文件夹和仓库元数据。模型、潮流参数及运行数据由各应用的 `startup.json` 指向工作区数据目录。

| 应用 | 使用说明 | 默认地址 |
| --- | --- | --- |
| 教员端 | [simulator/README.md](simulator/README.md) | http://127.0.0.1:18710/ |
| 学员端 | [trainee/README.md](trainee/README.md) | http://127.0.0.1:18720/ |
| MCP 服务 | [mcp_server/README.md](mcp_server/README.md) | http://127.0.0.1:18730/mcp |

```powershell
# 环境要求：Python 3.11+（推荐 3.11）
python -m pip install -r requirements.txt

.\simulator\start.ps1
.\trainee\start.ps1
python -X utf8 -m mcp_server
```

首次使用时，请使用 Python 3.11+ 安装根目录 `requirements.txt`（或按需分别安装 `shared/requirements.txt` 与 `mcp_server/requirements.txt`），并检查 `startup.json` 的 `data_dir`。当前数据根目录分别为 `D:\codex\workspace\simulation\qinling\simulator\simulator` 与 `D:\codex\workspace\simulation\qinling\simulator\trainee`。
