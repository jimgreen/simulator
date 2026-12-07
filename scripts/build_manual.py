"""极地微电网仿真与智能调控系统 — 软件说明书构建脚本。

功能说明：
1. 读取 docs/manual_assets/*.jpg 中的 21 张实机截图，以 Base64 Data URI 内联进单一自包含 HTML，
   下载到本地离线打开不裂图、不依赖外部网络；
2. 生成 shared/simu/web/common/docs/software-manual.html（在线阅读、左侧目录、搜索、灯箱放大、
   深浅阅读切换及一键下载 HTML / PDF）；
3. 自动调用本机 Chrome/Edge Headless（--print-to-pdf）渲染矢量排版 PDF：
   shared/simu/web/common/docs/software-manual.pdf；
4. 配合 scripts/sync_shared_web.py 同步到教员端与学员端 Web 目录。

用法：
  python -X utf8 scripts/build_manual.py
"""

from __future__ import annotations

import base64
import html
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = REPO_ROOT / "docs" / "manual_assets"
DOCS_OUT_DIR = REPO_ROOT / "shared" / "simu" / "web" / "common" / "docs"
HTML_OUT = DOCS_OUT_DIR / "software-manual.html"
PDF_OUT = DOCS_OUT_DIR / "software-manual.pdf"

BROWSER_CANDIDATES = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
)


def load_image_data_uri(stem: str) -> str:
    """将指定实机截图编码为 Data URI，实现单文件离线自包含。"""
    jpg_path = ASSETS_DIR / f"{stem}.jpg"
    png_path = ASSETS_DIR / f"{stem}.png"
    target = jpg_path if jpg_path.is_file() else png_path
    if not target.is_file():
        raise FileNotFoundError(f"缺少说明书截图资源：{target}")
    mime = "image/jpeg" if target.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    b64 = base64.b64encode(target.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def figure_block(img_stem: str, fig_no: str, title: str, caption: str) -> str:
    """渲染带图号、说明文字且支持点击放大的实机操作截图块。"""
    uri = load_image_data_uri(img_stem)
    esc_title = html.escape(title)
    esc_caption = html.escape(caption)
    return f"""
    <figure class="manual-figure">
      <div class="figure-frame">
        <img src="{uri}" alt="{esc_title}" loading="lazy" class="manual-shot" data-caption="{html.escape(fig_no + ' ' + title)}" />
      </div>
      <figcaption>
        <span class="fig-badge">{html.escape(fig_no)}</span>
        <strong>{esc_title}</strong>
        <span class="fig-desc">—— {esc_caption}</span>
      </figcaption>
    </figure>
    """


def architecture_svg() -> str:
    """生成系统双端结构与数据流向矢量 SVG 图。"""
    return """
    <figure class="manual-figure svg-figure">
      <div class="svg-wrap">
        <svg viewBox="0 0 980 390" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="系统双端结构与数据流向图">
          <defs>
            <linearGradient id="gBlue" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stop-color="#0284c7" stop-opacity="0.14"/>
              <stop offset="100%" stop-color="#2563eb" stop-opacity="0.05"/>
            </linearGradient>
            <linearGradient id="gTeal" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stop-color="#0d9488" stop-opacity="0.14"/>
              <stop offset="100%" stop-color="#0284c7" stop-opacity="0.05"/>
            </linearGradient>
            <linearGradient id="gAmber" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stop-color="#d97706" stop-opacity="0.14"/>
              <stop offset="100%" stop-color="#ea580c" stop-opacity="0.05"/>
            </linearGradient>
            <marker id="arrBlue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#0284c7"/>
            </marker>
            <marker id="arrTeal" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#0d9488"/>
            </marker>
            <marker id="arrAmber" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#d97706"/>
            </marker>
          </defs>
          <rect x="6" y="6" width="968" height="378" rx="14" fill="var(--svg-bg, #f8fafc)" stroke="var(--svg-border, #cbd5e1)" stroke-width="1.2"/>
          <text x="26" y="34" font-size="15" font-weight="700" fill="var(--svg-ink, #0f172a)">系统是怎么跑起来的：教员端、学员端与外部 104 主站关系图</text>

          <!-- 教员端主域 -->
          <rect x="24" y="52" width="430" height="312" rx="12" fill="url(#gBlue)" stroke="#0284c7" stroke-width="1.4"/>
          <text x="40" y="76" font-size="13.5" font-weight="700" fill="#0369a1">教员端（模拟台 Simulator · 主入口 :18710）</text>

          <rect x="40" y="92" width="185" height="74" rx="8" fill="var(--svg-card, #ffffff)" stroke="#38bdf8" stroke-width="1.2"/>
          <text x="52" y="114" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">总入口与模型管家</text>
          <text x="52" y="133" font-size="11" fill="var(--svg-muted, #475569)">simulator_proxy.py (:18710)</text>
          <text x="52" y="150" font-size="11" fill="var(--svg-muted, #475569)">负责启停各模型、托管页面与手册</text>

          <rect x="244" y="92" width="194" height="74" rx="8" fill="var(--svg-card, #ffffff)" stroke="#0284c7" stroke-width="1.2"/>
          <text x="256" y="114" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">独立模型子服务 (:18711+)</text>
          <text x="256" y="133" font-size="11" fill="var(--svg-muted, #475569)">秦岭站 / IEEE118 / 自建模型</text>
          <text x="256" y="150" font-size="11" fill="var(--svg-muted, #475569)">每个模型单独进程、单独端口</text>

          <rect x="40" y="186" width="398" height="74" rx="8" fill="var(--svg-card, #ffffff)" stroke="#0369a1" stroke-width="1.2"/>
          <text x="52" y="208" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">交直流混合与电氢潮流计算内核（simu_loop）</text>
          <text x="52" y="227" font-size="11" fill="var(--svg-muted, #475569)">根据风速/光照/温度算风光出力，跟踪储能 SOC、柴发限值与制氢储氢</text>
          <text x="52" y="244" font-size="11" fill="var(--svg-muted, #475569)">按时/日/周/月/年曲线推进，支持设故障，每步算出 800+ 测点数值</text>

          <rect x="40" y="278" width="398" height="70" rx="8" fill="url(#gAmber)" stroke="#d97706" stroke-width="1.3"/>
          <text x="52" y="300" font-size="12.5" font-weight="700" fill="#b45309">内置 IEC 104 通信服务（scada104 / scdfe_s.db）</text>
          <text x="52" y="319" font-size="11" fill="var(--svg-muted, #475569)">一个模型固定配 1 个 RTU 和 1 条 TCP 通道（2405 起），自动同步四遥点表</text>
          <text x="52" y="336" font-size="11" fill="var(--svg-muted, #475569)">外部真正的 SCADA / EMS 主站可以直接连进来读数、发指令</text>

          <!-- 学员端主域 -->
          <rect x="526" y="52" width="430" height="312" rx="12" fill="url(#gTeal)" stroke="#0d9488" stroke-width="1.4"/>
          <text x="542" y="76" font-size="13.5" font-weight="700" fill="#0f766e">学员端（调控台 Trainee · 主入口 :18720）</text>

          <rect x="542" y="92" width="398" height="74" rx="8" fill="var(--svg-card, #ffffff)" stroke="#14b8a6" stroke-width="1.2"/>
          <text x="554" y="114" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">数据接收与同步模块（trainee_exchange.py）</text>
          <text x="554" y="133" font-size="11" fill="var(--svg-muted, #475569)">先点「模型初始化」把教员端模型和图拉过来，再点「启动接收」持续同步</text>
          <text x="554" y="150" font-size="11" fill="var(--svg-muted, #475569)">自动挡掉教员端的“上帝视角真值”，只看现场真实能测到的数据</text>

          <rect x="542" y="186" width="398" height="82" rx="8" fill="var(--svg-card, #ffffff)" stroke="#0d9488" stroke-width="1.3"/>
          <text x="554" y="208" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">新能源自动控制引擎（renewable_control）</text>
          <text x="554" y="227" font-size="11" fill="var(--svg-muted, #475569)">支持开环（只算不发）和闭环（算完自动下发），自动识别交直流供电孤岛</text>
          <text x="554" y="244" font-size="11" fill="var(--svg-muted, #475569)">统筹分配风电、光伏、储能、柴发和氢能设备的目标功率</text>
          <text x="554" y="260" font-size="11" fill="var(--svg-muted, #475569)">同屏画 80+ 条曲线，勾选一行就能把实时线和目标线放一起对比</text>

          <rect x="542" y="284" width="398" height="64" rx="8" fill="var(--svg-card, #ffffff)" stroke="#0f766e" stroke-width="1.2"/>
          <text x="554" y="306" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">浏览器操作界面（教员/学员共用一套前端组件）</text>
          <text x="554" y="325" font-size="11" fill="var(--svg-muted, #475569)">10 个业务页 · 可折叠/拖宽/排序的侧边栏 · 14 套皮肤 · 中/英/俄三语</text>
          <text x="554" y="340" font-size="11" fill="var(--svg-muted, #475569)">手动下发遥控遥调看回执 · 顶栏直达本手册并可下载 HTML / PDF</text>

          <!-- 连接箭头 -->
          <line x1="225" y1="128" x2="242" y2="128" stroke="#0284c7" stroke-width="1.8" marker-end="url(#arrBlue)"/>
          <line x1="340" y1="166" x2="340" y2="184" stroke="#0284c7" stroke-width="1.8" marker-end="url(#arrBlue)"/>
          <line x1="240" y1="260" x2="240" y2="276" stroke="#d97706" stroke-width="1.8" marker-end="url(#arrAmber)"/>

          <!-- 跨端闭环交互箭头 -->
          <path d="M 438 118 L 540 118" stroke="#0d9488" stroke-width="2.2" marker-end="url(#arrTeal)"/>
          <rect x="452" y="96" width="78" height="19" rx="4" fill="var(--svg-card, #ffffff)" stroke="#0d9488" stroke-width="1"/>
          <text x="491" y="109" text-anchor="middle" font-size="10.5" font-weight="600" fill="#0f766e">同步量测与图</text>

          <path d="M 540 226 L 440 226" stroke="#0284c7" stroke-width="2.2" stroke-dasharray="6 3" marker-end="url(#arrBlue)"/>
          <rect x="452" y="204" width="78" height="19" rx="4" fill="var(--svg-card, #ffffff)" stroke="#0284c7" stroke-width="1"/>
          <text x="491" y="217" text-anchor="middle" font-size="10.5" font-weight="600" fill="#0369a1">下发控制指令</text>

          <line x1="740" y1="166" x2="740" y2="184" stroke="#0d9488" stroke-width="1.8" marker-end="url(#arrTeal)"/>
          <line x1="740" y1="268" x2="740" y2="282" stroke="#0d9488" stroke-width="1.8" marker-end="url(#arrTeal)"/>
        </svg>
      </div>
      <figcaption>
        <span class="fig-badge">图 2-1</span>
        <strong>教员端、学员端与 IEC 104 服务协作关系图</strong>
        <span class="fig-desc">—— 教员端负责模拟真实电网，学员端只拿现场测点并往回发控制命令，两边完全解耦。</span>
      </figcaption>
    </figure>
    """


def workflow_svg() -> str:
    """生成上手六步流程图 SVG。"""
    return """
    <figure class="manual-figure svg-figure">
      <div class="svg-wrap">
        <svg viewBox="0 0 980 156" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="第一次使用六步上手流程">
          <defs>
            <marker id="arrStep" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#0284c7"/>
            </marker>
          </defs>
          <rect x="4" y="4" width="972" height="148" rx="12" fill="var(--svg-bg, #f8fafc)" stroke="var(--svg-border, #cbd5e1)" stroke-width="1.2"/>
          <g font-family="sans-serif">
            <rect x="20" y="28" width="142" height="98" rx="10" fill="var(--svg-card, #ffffff)" stroke="#0284c7" stroke-width="1.4"/>
            <circle cx="42" cy="50" r="12" fill="#0284c7"/><text x="42" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">1</text>
            <text x="60" y="54" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">起教员端</text>
            <text x="32" y="78" font-size="10.8" fill="var(--svg-muted, #475569)">跑 start.ps1</text>
            <text x="32" y="95" font-size="10.8" fill="var(--svg-muted, #475569)">在列表里启动模型</text>
            <text x="32" y="112" font-size="10.8" fill="#0369a1">:18710 / :18711+</text>

            <line x1="162" y1="77" x2="178" y2="77" stroke="#0284c7" stroke-width="2" marker-end="url(#arrStep)"/>

            <rect x="180" y="28" width="142" height="98" rx="10" fill="var(--svg-card, #ffffff)" stroke="#0284c7" stroke-width="1.4"/>
            <circle cx="202" cy="50" r="12" fill="#0284c7"/><text x="202" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">2</text>
            <text x="220" y="54" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">跑起仿真</text>
            <text x="192" y="78" font-size="10.8" fill="var(--svg-muted, #475569)">选日仿真或年仿真</text>
            <text x="192" y="95" font-size="10.8" fill="var(--svg-muted, #475569)">点启动推进时钟</text>
            <text x="192" y="112" font-size="10.8" fill="#0369a1">按需加天气或故障</text>

            <line x1="322" y1="77" x2="338" y2="77" stroke="#0284c7" stroke-width="2" marker-end="url(#arrStep)"/>

            <rect x="340" y="28" width="142" height="98" rx="10" fill="var(--svg-card, #ffffff)" stroke="#0d9488" stroke-width="1.4"/>
            <circle cx="362" cy="50" r="12" fill="#0d9488"/><text x="362" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">3</text>
            <text x="380" y="54" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">拉模型对齐</text>
            <text x="352" y="78" font-size="10.8" fill="var(--svg-muted, #475569)">打开学员端 :18720</text>
            <text x="352" y="95" font-size="10.8" fill="var(--svg-muted, #475569)">点「模型初始化」</text>
            <text x="352" y="112" font-size="10.8" fill="#0f766e">填教员子服务地址</text>

            <line x1="482" y1="77" x2="498" y2="77" stroke="#0284c7" stroke-width="2" marker-end="url(#arrStep)"/>

            <rect x="500" y="28" width="142" height="98" rx="10" fill="var(--svg-card, #ffffff)" stroke="#0d9488" stroke-width="1.4"/>
            <circle cx="522" cy="50" r="12" fill="#0d9488"/><text x="522" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">4</text>
            <text x="540" y="54" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">开始收数据</text>
            <text x="512" y="78" font-size="10.8" fill="var(--svg-muted, #475569)">点「启动接收」</text>
            <text x="512" y="95" font-size="10.8" fill="var(--svg-muted, #475569)">页面数字开始跳动</text>
            <text x="512" y="112" font-size="10.8" fill="#0f766e">核对能流与接线图</text>

            <line x1="642" y1="77" x2="658" y2="77" stroke="#0284c7" stroke-width="2" marker-end="url(#arrStep)"/>

            <rect x="660" y="28" width="142" height="98" rx="10" fill="var(--svg-card, #ffffff)" stroke="#0d9488" stroke-width="1.4"/>
            <circle cx="682" cy="50" r="12" fill="#0d9488"/><text x="682" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">5</text>
            <text x="700" y="54" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">试算与控制</text>
            <text x="672" y="78" font-size="10.8" fill="var(--svg-muted, #475569)">进「新能源控制」</text>
            <text x="672" y="95" font-size="10.8" fill="var(--svg-muted, #475569)">先开环算一次看数</text>
            <text x="672" y="112" font-size="10.8" fill="#0f766e">没问题再切闭环</text>

            <line x1="802" y1="77" x2="818" y2="77" stroke="#0284c7" stroke-width="2" marker-end="url(#arrStep)"/>

            <rect x="820" y="28" width="142" height="98" rx="10" fill="var(--svg-card, #ffffff)" stroke="#d97706" stroke-width="1.4"/>
            <circle cx="842" cy="50" r="12" fill="#d97706"/><text x="842" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">6</text>
            <text x="860" y="54" font-size="12.5" font-weight="700" fill="var(--svg-ink, #0f172a)">看曲线与导出</text>
            <text x="832" y="78" font-size="10.8" fill="var(--svg-muted, #475569)">勾一行比实线虚线</text>
            <text x="832" y="95" font-size="10.8" fill="var(--svg-muted, #475569)">导出 CSV / PNG</text>
            <text x="832" y="112" font-size="10.8" fill="#b45309">按需开 104 联调</text>
          </g>
        </svg>
      </div>
      <figcaption>
        <span class="fig-badge">图 2-2</span>
        <strong>第一次上手的六步标准操作顺序</strong>
        <span class="fig-desc">—— 照着这六步走，几分钟就能把整套仿真和自动调控跑通。</span>
      </figcaption>
    </figure>
    """


def build_manual_html() -> str:
    """构建完整 9 章、通俗直白、离线自包含的软件说明书 HTML。"""
    build_date = datetime.now().strftime("%Y-%m-%d")

    fig_op_4_1 = figure_block(
        "op_4_1_topbar_popovers",
        "图 4-1",
        "顶部工具栏模型下拉胶囊与运行操作浮层",
        "点击顶栏左上角模型胶囊即可快速切换电网模型、打开模型管理或调整仿真模式；时钟、显示与工具、AI 助手与说明书胶囊依次排布，不遮挡主画布。",
    )
    fig_op_4_2 = figure_block(
        "op_4_2_sidebar_expanded",
        "图 4-2",
        "展开态左侧多级导航目录（清晰的字号阶梯与左引导线）",
        "一级分组标题（13.5px 加粗）与二级页面菜单（12px 内缩 + 左侧引导细线 + 滑动选中条）层次分明，支持分组折叠、拖宽与自定义顺序。",
    )
    fig_ux_flyout = figure_block(
        "ux_sidebar_flyout_dark",
        "图 4-3",
        "左侧栏收起为 56px 图标轨后的悬停浮出菜单",
        "点击「收起侧栏」后仅保留 56px 图标轨，鼠标悬停任意图标即在右侧弹出同组完整菜单（组头 13px 加粗，子项 12px），点击直达。",
    )
    fig_op_4_3_theme = figure_block(
        "op_4_3_theme_lang_panel",
        "图 4-4",
        "顶栏「显示与工具」14 套皮肤色卡与中/英/俄三语切换面板",
        "点击顶栏「显示与工具」胶囊即可一键切换深浅色、14 套专业主题色卡、中/英/俄界面语言及左侧栏内嵌/悬浮模式，并实时查看接口耗时。",
    )
    fig_op_4_3_ctrlk = figure_block(
        "op_4_3_ctrl_k_palette",
        "图 4-5",
        "按 Ctrl + K 弹出的全局快捷命令搜索面板",
        "在任意页面按 Ctrl+K 呼出搜索框，输入关键词即可直跳页面、搜索定位接线图设备、切换皮肤或下载本说明书。",
    )
    fig_ux_ai_drawer = figure_block(
        "ux_ai_assistant_drawer",
        "图 4-6",
        "双端内置 DeepSeek + Harness V3 AI 工作台（宽屏分屏 + HTML 报告主题跟随）",
        "点击顶栏「AI 助手」或按 Ctrl+I 展开可自由缩放的工作台：左栏为可检索/筛选/删除的历史指令栏，中栏为执行步骤卡与日志流，右栏为跟随主画面 14 套皮肤实时换肤的独立 HTML/Markdown 结果页。",
    )
    fig_op_4_4_queue = figure_block(
        "op_4_4_ai_config_queue",
        "图 4-7",
        "AI 工作台 DeepSeek 配置面板与底部等候执行队列托盘",
        "顶部「配置」面板支持脱敏保存 DeepSeek API Key、Base URL、审批策略与一键测试连接；底部等候执行队列支持自动排队、↳ 插入当前（Steer）、上下移/拖拽调序、撤回编辑与删除队列项。",
    )
    fig_op_4_4_light = figure_block(
        "op_4_4_ai_light_confirm",
        "图 4-8",
        "主画面切换「极简明亮」时 AI 工作台与结果页同步换肤及历史删除二次确认",
        "主画面换肤时 AI 工作台及内嵌 HTML 结果页 iframe 实时同步换色；删除历史指令等高危操作均经模态确认弹窗二次确认，防止误删。",
    )
    fig_op_7_1 = figure_block(
        "op_7_1_model_manager_start",
        "图 7-1",
        "示例 1 实操：模型管理弹窗启动模型子服务与右键维护菜单",
        "在「模型管理」中可一键启动/停止模型子服务，右键模型卡片支持启动、导出定义包、复制克隆、修改与删除。",
    )
    fig_op_7_2 = figure_block(
        "op_7_2_trainee_init_receive",
        "图 7-2",
        "示例 2 实操：学员端顶栏模型初始化与启动实时接收操作面板",
        "点击学员端顶栏模型胶囊，依次点击「模型初始化」拉取教员端最新模型定义，再点「启动接收」即可实时同步教员台时钟与测点。",
    )
    fig_op_7_3 = figure_block(
        "op_7_3_weather_inject_modal",
        "图 7-3",
        "示例 3 实操：南极极端气象与工况注入弹窗（「暴风雪切出」预设）",
        "在大屏主画面点「工况注入」弹出 5 档极地气象预设，选「暴风雪切出」并设持续时长后点击「立即注入」即可触发风机切出与储能/柴发顶载。",
    )
    fig_op_7_4 = figure_block(
        "op_7_4_renewable_control_params",
        "图 7-4",
        "示例 4 实操：新能源控制勾选曲线叠加与「控制参数」配置弹窗",
        "先在「开环」模式下核对储能 SOC 上下限与柴发保底参数，执行单次计算并在左侧勾选新能源/储能/柴发曲线对比实线与虚线，确认后再切「闭环」。",
    )
    fig_op_7_5 = figure_block(
        "op_7_5_renewable_hydrogen",
        "图 7-5",
        "示例 5 实操：新能源控制「氢能」页签制氢/燃料电池与储氢压力曲线",
        "切至「氢能」页签勾选电制氢功率、燃料电池功率与储氢罐压力（MPa），可直观追踪“大风富余制氢 → 无风烧氢顶载”全过程。",
    )
    fig_op_7_6_sim = figure_block(
        "op_7_6_fault_inject_model",
        "图 7-6",
        "示例 6 实操（上）：教员端「电网模型 → 故障与模式」设置设备故障",
        "在教员端「模型系统 → 电网模型 → 故障与模式」中可为任意设备注入停机/跳闸故障或设置量测故障，并随时一键清除。",
    )
    fig_op_7_6_trn = figure_block(
        "op_7_6_trainee_commands_yt",
        "图 7-7",
        "示例 6 实操（下）：学员端「控制指令 → 遥调」下发目标值对话框",
        "在学员端「控制指令 → 遥调」点「调值」打开遥调操作弹窗，输入目标值（支持置 0 / ±10% / 当前量测快捷填充）确认下发并在下方看回执曲线。",
    )
    fig_op_7_7 = figure_block(
        "op_7_7_param_audit",
        "图 7-8",
        "示例 7 实操：参数配置表与人工修改撤销/恢复默认操作界面",
        "在「参数配置」页集中修改仿真与 Web 运行参数，底部提供「撤销修改」「恢复默认」与「保存」按钮，改错可随时一键撤回。",
    )
    fig_op_7_8 = figure_block(
        "op_7_8_scada104_points",
        "图 7-9",
        "示例 8 实操：IEC 104 联动「四遥点表」查看点号与导出文件",
        "启动目标模型子服务与 104 通道后，在「四遥点表」可按 YC/YX/YK/YT 核对全部信息体地址（如秦岭站 591 条遥测点）并导出 CSV / E 文件。",
    )
    fig_op_7_9_sim = figure_block(
        "op_7_9_drill_groups_scenarios",
        "图 7-10",
        "示例 9 实操（上）：教员端「演练考核 → 分组与考题」编组与出题界面",
        "教员端可按小组克隆隔离模型并套用极端气象与故障工况预设快速出题，随后切到「演练监控与开考」一键并发开考与自动打分。",
    )
    fig_op_7_9_trn = figure_block(
        "op_7_9_trainee_drill_join",
        "图 7-11",
        "示例 9 实操（下）：学员端「演练考核」自动发现、一键接入与成绩排行",
        "学员端自动发现教员端活跃演练场次，选定小组点击「一键接入演练」即可完成模型对齐并实时同步四项考核指标与同场成绩单。",
    )
    fig_op_8_3 = figure_block(
        "op_8_3_shortcuts_modal",
        "图 8-1",
        "按 ? 键弹出的系统键盘快捷键速查表弹窗",
        "不在输入框打字时直接按键盘 ? 键，即可随时唤出全站快捷键速查弹窗对照使用。",
    )
    fig_sim_01 = figure_block(
        "sim_01_screen",
        "图 5-1",
        "教员端 · 大屏主画面",
        "打开教员端最先看到的页面：左边看运行数、天气和发电占比，中间看站内各电源出力，右边看母线安全和最新事件。",
    )
    fig_sim_02 = figure_block(
        "sim_02_overview",
        "图 5-2",
        "教员端 · 能流总览",
        "左边直流母线、右边交流母线、中间是氢能和双向变流器，谁在发电、谁在充电一目了然；最底下用标签页切换看指令和事件。",
    )
    fig_sim_03 = figure_block(
        "sim_03_model",
        "图 5-3",
        "教员端 · 电网模型",
        "左边按设备分类找设备，右边直接看和改设备参数；模型增删、克隆和 E 文件导入导出都在顶栏「模型管理」里。",
    )
    fig_sim_04 = figure_block(
        "sim_04_diagram",
        "图 5-4",
        "教员端 · 一次接线图",
        "展示整座站的风机、光伏、电池、氢能、柴发和开关连接关系；上面可以切 SCADA/潮流/量测，也能搜设备名直接跳过去。",
    )
    fig_sim_05 = figure_block(
        "sim_05_curves",
        "图 5-5",
        "教员端 · 曲线设置",
        "在这里查看和修改风速、太阳辐照、气温以及电/氢负荷曲线，支持时、日、周、月、年五种时间跨度。",
    )
    fig_sim_06 = figure_block(
        "sim_06_parameters",
        "图 5-6",
        "教员端 · 参数配置",
        "调整潮流计算步长、收敛条件和网页刷新频率，下面列出所有手工改过的定义，改错了可以勾选撤回。",
    )
    fig_sim_07 = figure_block(
        "sim_07_runtime",
        "图 5-7",
        "教员端 · 控制指令与故障注入",
        "教员手动开关设备、改功率、给设备或测点设故障、切预设工况都在这里操作。",
    )
    fig_sim_08 = figure_block(
        "sim_08_measurements",
        "图 5-8",
        "教员端 · 实时量测",
        "全站 800 多个测点按设备树和四遥类型查，能同时看到真实计算值和带误差的量测值，点哪一行底下就画哪一行的历史曲线。",
    )
    fig_sim_09 = figure_block(
        "sim_09_logs",
        "图 5-9",
        "教员端 · 运行日志",
        "每一步算没算通、有没有越限告警、收到了什么指令全记在这里，支持搜关键字、只看告警、点开看详情和导出 CSV。",
    )
    fig_sim_10 = figure_block(
        "sim_10_scada104",
        "图 5-10",
        "教员端 · IEC 104 联动",
        "每个模型固定绑定 1 个 RTU 和 1 条 104 通道，页面分四栏管进程启停、站通道参数、四遥点表和通信报文日志。",
    )
    fig_sim_11 = figure_block(
        "sim_11_drills",
        "图 5-11",
        "教员端 · 演练考核（多学员分组演练、双端联调与自动打分）",
        "教员在「演练监控与开考 / 分组与考题 / 成绩单与排行」三块页签里配置考题与学员小组（支持 5 套极地工况预设与一键克隆隔离模型），开考后实时监控各组「学员联调」状态（在线 · 闭环/指令数）与四项核心指标，并在顶栏挂出跨页速览胶囊，收卷后自动排名并导出 CSV 或可打印 HTML 成绩单。",
    )

    fig_trn_01 = figure_block(
        "trn_01_screen",
        "图 6-1",
        "学员端 · 大屏主画面",
        "学员端首页，实时显示从教员端同步过来的发电、负荷、储能、氢能状态以及通信延迟。",
    )
    fig_trn_02 = figure_block(
        "trn_02_overview",
        "图 6-2",
        "学员端 · 能流总览",
        "和教员端一样看交直流和氢能功率流向，右边标注的是同步到的教员天气和负荷边界，底下切换看接收记录和当前指令。",
    )
    fig_trn_03 = figure_block(
        "trn_03_model",
        "图 6-3",
        "学员端 · 电网模型",
        "查看学员本地模型参数；第一次连教员端之前，需要先点顶栏「模型初始化」把教员模型拉下来。",
    )
    fig_trn_04 = figure_block(
        "trn_04_diagram",
        "图 6-4",
        "学员端 · 接线图",
        "和教员端同步的接线图，只显示现场能采到的量测和开关状态，方便边看图边决定怎么调。",
    )
    fig_trn_05 = figure_block(
        "trn_05_curves",
        "图 6-5",
        "学员端 · 曲线显示",
        "只读查看同步下来的气象和负荷曲线，不能直接篡改教员的天气曲线，但可以用来提前预判后面的风光变化。",
    )
    fig_trn_06 = figure_block(
        "trn_06_measurements",
        "图 6-6",
        "学员端 · 实时量测",
        "列出所有同步到的现场测点（看不到教员隐藏的真值和后台故障细节），点任意测点即可在下方拉历史曲线。",
    )
    fig_trn_07 = figure_block(
        "trn_07_commands",
        "图 6-7",
        "学员端 · 控制指令",
        "分遥控和遥调两张表，手动改完目标值后发给教员端，底下曲线直接对照“下发目标值”和“现场实际值”。",
    )
    fig_trn_08 = figure_block(
        "trn_08_renewable",
        "图 6-8",
        "学员端 · 新能源控制",
        "学员端最核心的页面：左上切开/闭环与点计算，右上看每台设备算出来的目标，左下勾一行同时看实线与虚线曲线，右下画宽幅趋势图。",
    )
    fig_trn_09 = figure_block(
        "trn_09_parameters",
        "图 6-9",
        "学员端 · 参数配置",
        "调整学员端本地运行与界面刷新参数，记录并管理本地改过的定义。",
    )
    fig_trn_10 = figure_block(
        "trn_10_history",
        "图 6-10",
        "学员端 · 运行日志",
        "记录每次数据接收、模型初始化、手动指令和新能源自动控制的计算与回执情况。",
    )
    fig_trn_11 = figure_block(
        "trn_11_drills",
        "图 6-11",
        "学员端 · 演练考核（自动发现、一键接入与闭环上报）",
        "自动发现教员端开考场次并在顶栏点亮状态胶囊；选中所属小组即可一键完成模型初始化与实时接收，支持快捷跳入大屏、接线图、控制指令与新能源闭环控制，实时查看本组四项考核进度、同场排名与成绩单详情弹窗。",
    )

    return f"""<!doctype html>
<html lang="zh-CN" data-reading-theme="light" data-layout="a4">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>极地微电网仿真与智能调控系统 · 软件说明书</title>
  <style>
    :root {{
      --bg: #f4f7fb;
      --surface: #ffffff;
      --surface-subtle: #f8fafc;
      --ink: #0f172a;
      --ink-soft: #334155;
      --muted: #64748b;
      --line: #e2e8f0;
      --line-strong: #cbd5e1;
      --accent: #0284c7;
      --accent-2: #0d9488;
      --accent-soft: rgba(2, 132, 199, 0.10);
      --ok: #15803d;
      --ok-soft: rgba(21, 128, 61, 0.10);
      --warn: #b45309;
      --warn-soft: rgba(217, 119, 6, 0.11);
      --code-bg: #0f172a;
      --code-ink: #e2e8f0;
      --shadow: 0 8px 28px -12px rgba(15, 23, 42, 0.14);
      --svg-bg: #f8fafc;
      --svg-card: #ffffff;
      --svg-border: #cbd5e1;
      --svg-ink: #0f172a;
      --svg-muted: #475569;
      --font-sans: "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
      --font-mono: "JetBrains Mono", "Cascadia Code", "Consolas", ui-monospace, monospace;
    }}

    html[data-reading-theme="dark"] {{
      color-scheme: dark;
      --bg: #0b1220;
      --surface: #111c30;
      --surface-subtle: #16233b;
      --ink: #f1f5f9;
      --ink-soft: #cbd5e1;
      --muted: #94a3b8;
      --line: rgba(148, 163, 184, 0.18);
      --line-strong: rgba(148, 163, 184, 0.32);
      --accent: #38bdf8;
      --accent-2: #2dd4bf;
      --accent-soft: rgba(56, 189, 248, 0.14);
      --ok: #4ade80;
      --ok-soft: rgba(74, 222, 128, 0.14);
      --warn: #fbbf24;
      --warn-soft: rgba(251, 191, 36, 0.14);
      --code-bg: #070d18;
      --code-ink: #e2e8f0;
      --shadow: 0 12px 32px -12px rgba(0, 0, 0, 0.55);
      --svg-bg: #0f1a2e;
      --svg-card: #16243d;
      --svg-border: rgba(148, 163, 184, 0.28);
      --svg-ink: #f1f5f9;
      --svg-muted: #94a3b8;
    }}

    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      font-family: var(--font-sans);
      font-size: 14.5px;
      line-height: 1.75;
      color: var(--ink);
      background: var(--bg);
    }}

    /* 顶部固定阅读与下载工具条 */
    .manual-topbar {{
      position: sticky;
      top: 0;
      z-index: 100;
      height: 54px;
      padding: 0 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      background: color-mix(in srgb, var(--surface) 92%, transparent);
      backdrop-filter: blur(14px);
      border-bottom: 1px solid var(--line);
    }}
    .topbar-brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
    }}
    .brand-badge {{
      width: 30px;
      height: 30px;
      border-radius: 9px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      color: #fff;
      font-weight: 800;
      font-size: 14px;
      flex: 0 0 30px;
    }}
    .brand-titles {{
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}
    .brand-titles strong {{
      font-size: 14.5px;
      line-height: 1.2;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .brand-titles small {{
      font-size: 11.5px;
      color: var(--muted);
      line-height: 1.2;
    }}
    .topbar-actions {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: nowrap;
    }}
    .toc-search {{
      width: 196px;
      height: 32px;
      padding: 0 10px;
      border-radius: 8px;
      border: 1px solid var(--line-strong);
      background: var(--surface-subtle);
      color: var(--ink);
      font-size: 12.5px;
      outline: none;
    }}
    .toc-search:focus {{
      border-color: var(--accent);
      box-shadow: 0 0 0 2px var(--accent-soft);
    }}
    .top-btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      height: 32px;
      padding: 0 12px;
      border-radius: 8px;
      border: 1px solid var(--line-strong);
      background: var(--surface);
      color: var(--ink);
      font-size: 12.5px;
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
      white-space: nowrap;
      transition: border-color 150ms ease, background-color 150ms ease, color 150ms ease;
    }}
    .top-btn:hover {{
      border-color: var(--accent);
      color: var(--accent);
      background: var(--accent-soft);
    }}
    .top-btn.is-primary {{
      background: var(--accent);
      border-color: var(--accent);
      color: #ffffff;
    }}
    .top-btn.is-primary:hover {{
      background: #0369a1;
      border-color: #0369a1;
      color: #ffffff;
    }}
    .top-btn svg {{ width: 14px; height: 14px; }}

    /* 主布局 */
    .manual-layout {{
      max-width: 1440px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: 280px minmax(0, 1fr);
      gap: 24px;
      padding: 20px 24px 60px;
      align-items: start;
    }}
    .manual-toc {{
      position: sticky;
      top: 70px;
      max-height: calc(100vh - 88px);
      overflow-y: auto;
      padding: 14px 12px;
      border-radius: 14px;
      background: var(--surface);
      border: 1px solid var(--line);
      box-shadow: var(--shadow);
    }}
    .toc-heading {{
      font-size: 13px;
      font-weight: 800;
      letter-spacing: 0.06em;
      color: var(--ink);
      padding: 2px 8px 8px;
      border-bottom: 1px solid var(--line);
      margin-bottom: 8px;
    }}
    .toc-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 2px;
    }}
    .toc-list a {{
      display: block;
      padding: 4px 8px;
      border-radius: 7px;
      color: var(--ink-soft);
      text-decoration: none;
      font-size: 12.5px;
      line-height: 1.4;
      border-left: 2px solid transparent;
      transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
    }}
    .toc-list a.toc-l1 {{
      font-size: 14px;
      font-weight: 700;
      line-height: 1.38;
      color: var(--ink);
      padding: 6px 8px;
      margin-top: 10px;
      border-bottom: 1px dashed var(--line);
      border-radius: 7px 7px 2px 2px;
    }}
    .toc-list li:first-child a.toc-l1 {{
      margin-top: 0;
    }}
    .toc-list a.toc-l2 {{
      font-size: 12.5px;
      font-weight: 500;
      color: var(--ink-soft);
      padding: 4px 8px 4px 18px;
      margin-left: 4px;
      border-left: 1.5px solid var(--line);
      border-radius: 0 7px 7px 0;
    }}
    .toc-list a.toc-l3 {{
      font-size: 11.5px;
      font-weight: 400;
      color: var(--muted);
      padding: 3px 8px 3px 30px;
      margin-left: 4px;
      border-left: 1.5px solid var(--line);
      border-radius: 0 6px 6px 0;
    }}
    .toc-list a:hover {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    .toc-list a.is-active {{
      background: var(--accent-soft);
      color: var(--accent);
      border-left-color: var(--accent);
      font-weight: 600;
    }}
    .toc-list li[hidden] {{ display: none; }}

    .manual-content {{
      width: 100%;
      max-width: 100%;
      min-width: 0;
      display: flex;
      flex-direction: column;
      gap: 24px;
    }}

    /* 默认 A4 纸张居中排版（所见即所得，对应 ISO 216 210mm × 297mm） */
    html[data-layout="a4"] .manual-layout {{
      max-width: 1220px;
      grid-template-columns: 264px minmax(0, 1fr);
    }}
    html[data-layout="a4"] .manual-content {{
      width: min(100%, 210mm);
      max-width: 100%;
      margin: 0 auto;
      gap: 20px;
    }}
    html[data-layout="a4"] .cover-card {{
      padding: 16mm 15mm;
      border-radius: 6px;
      border: 1px solid var(--line-strong);
      box-shadow: 0 14px 36px -14px rgba(15, 23, 42, 0.22);
    }}
    html[data-layout="a4"] .chapter-card {{
      padding: 13mm 15mm;
      border-radius: 6px;
      border: 1px solid var(--line-strong);
      box-shadow: 0 10px 28px -14px rgba(15, 23, 42, 0.16);
    }}
    .cover-card,
    .chapter-card {{
      width: 100%;
      max-width: 100%;
      min-width: 0;
      overflow-x: hidden;
    }}
    html[data-layout="a4"] .cover-card h1 {{
      font-size: 26px;
    }}
    html[data-layout="a4"] .meta-grid {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .cover-print-footer {{
      display: none;
    }}
    .print-toc-page {{
      display: none;
    }}

    /* 封面区 */
    .cover-card {{
      padding: 34px 38px;
      border-radius: 18px;
      background:
        radial-gradient(ellipse 65% 80% at 92% 10%, rgba(2, 132, 199, 0.15), transparent 65%),
        radial-gradient(ellipse 55% 70% at 8% 95%, rgba(13, 148, 136, 0.13), transparent 65%),
        var(--surface);
      border: 1px solid var(--line);
      box-shadow: var(--shadow);
    }}
    .cover-kicker {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 4px 12px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 12px;
      font-weight: 700;
    }}
    .cover-card h1 {{
      margin: 14px 0 10px;
      font-size: 31px;
      line-height: 1.26;
      letter-spacing: -0.01em;
    }}
    .cover-subtitle {{
      margin: 0 0 22px;
      font-size: 15px;
      color: var(--ink-soft);
      max-width: 78ch;
    }}
    .meta-grid {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 20px;
    }}
    .meta-box {{
      padding: 12px 14px;
      border-radius: 11px;
      background: var(--surface-subtle);
      border: 1px solid var(--line);
    }}
    .meta-box span {{
      display: block;
      font-size: 11.5px;
      color: var(--muted);
      margin-bottom: 3px;
    }}
    .meta-box strong {{
      font-size: 13.5px;
      font-family: var(--font-mono);
      color: var(--ink);
    }}
    .cover-downloads {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      padding-top: 6px;
    }}

    /* 章节容器 */
    .chapter-card {{
      padding: 28px 34px;
      border-radius: 16px;
      background: var(--surface);
      border: 1px solid var(--line);
      box-shadow: var(--shadow);
    }}
    .chapter-card h2 {{
      margin: 0 0 14px;
      padding-bottom: 10px;
      border-bottom: 2px solid var(--accent-soft);
      font-size: 22px;
      line-height: 1.3;
      color: var(--ink);
      display: flex;
      align-items: center;
      gap: 10px;
    }}
    .chapter-num {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 2px 10px;
      border-radius: 8px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 13px;
      font-family: var(--font-mono);
      font-weight: 700;
    }}
    .chapter-card h3 {{
      margin: 26px 0 10px;
      font-size: 17.5px;
      line-height: 1.35;
      color: var(--ink);
      padding-left: 10px;
      border-left: 3.5px solid var(--accent);
    }}
    .chapter-card h4 {{
      margin: 16px 0 8px;
      font-size: 15px;
      color: var(--ink);
    }}
    p {{ margin: 0 0 12px; color: var(--ink-soft); }}
    ul, ol {{ margin: 0 0 14px; padding-left: 22px; color: var(--ink-soft); }}
    li {{ margin-bottom: 6px; }}
    li strong {{ color: var(--ink); }}

    code {{
      font-family: var(--font-mono);
      font-size: 12.5px;
      padding: 1.5px 6px;
      border-radius: 5px;
      background: var(--accent-soft);
      color: var(--accent);
    }}
    pre {{
      margin: 12px 0 16px;
      padding: 14px 16px;
      border-radius: 10px;
      background: var(--code-bg);
      color: var(--code-ink);
      font-family: var(--font-mono);
      font-size: 12.5px;
      line-height: 1.58;
      overflow-x: auto;
      border: 1px solid rgba(148, 163, 184, 0.2);
    }}
    pre code {{
      background: transparent;
      color: inherit;
      padding: 0;
    }}

    /* 表格 */
    .table-wrap {{
      overflow-x: auto;
      margin: 12px 0 18px;
      border: 1px solid var(--line);
      border-radius: 10px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
      line-height: 1.58;
    }}
    th, td {{
      padding: 9px 12px;
      text-align: left;
      vertical-align: middle;
      border-bottom: 1px solid var(--line);
    }}
    th {{
      background: var(--surface-subtle);
      font-weight: 700;
      color: var(--ink);
      white-space: nowrap;
    }}
    tr:last-child td {{ border-bottom: 0; }}
    td code {{ font-size: 12px; }}

    /* 提示框与特点卡片 */
    .callout {{
      margin: 14px 0 16px;
      padding: 12px 16px;
      border-radius: 10px;
      border-left: 4px solid var(--accent);
      background: var(--accent-soft);
      color: var(--ink-soft);
      font-size: 13.5px;
    }}
    .callout.is-warn {{
      border-left-color: var(--warn);
      background: var(--warn-soft);
    }}
    .callout.is-ok {{
      border-left-color: var(--ok);
      background: var(--ok-soft);
    }}
    .callout strong {{ color: var(--ink); }}

    .feature-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
      margin: 12px 0 18px;
    }}
    .feature-card {{
      padding: 14px 16px;
      border-radius: 11px;
      background: var(--surface-subtle);
      border: 1px solid var(--line);
    }}
    .feature-card h4 {{
      margin: 0 0 6px;
      font-size: 14.5px;
      color: var(--accent);
    }}
    .feature-card p {{
      margin: 0;
      font-size: 13px;
    }}

    /* 实机截图（严格禁止任何视口或 A4 打印下超宽溢出） */
    .manual-figure {{
      width: 100%;
      max-width: 100%;
      min-width: 0;
      box-sizing: border-box;
      overflow: hidden;
      margin: 16px 0 22px;
      padding: 12px;
      border-radius: 12px;
      background: var(--surface-subtle);
      border: 1px solid var(--line);
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .figure-frame,
    .svg-wrap {{
      width: 100%;
      max-width: 100%;
      min-width: 0;
      box-sizing: border-box;
      overflow: hidden;
      border-radius: 8px;
    }}
    .figure-frame {{
      border: 1px solid var(--line-strong);
      background: #0b1220;
    }}
    .manual-shot {{
      display: block;
      width: 100%;
      max-width: 100%;
      height: auto;
      object-fit: contain;
      cursor: zoom-in;
    }}
    .svg-wrap svg {{
      display: block;
      width: 100%;
      max-width: 100%;
      height: auto;
    }}
    .manual-figure figcaption {{
      margin-top: 10px;
      font-size: 12.5px;
      line-height: 1.5;
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 6px;
    }}
    .fig-badge {{
      display: inline-block;
      padding: 1px 7px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
      font-family: var(--font-mono);
      font-size: 11.5px;
      font-weight: 700;
    }}
    .manual-figure figcaption strong {{ color: var(--ink); }}

    /* 示例教学卡片 */
    .tutorial-box {{
      width: 100%;
      max-width: 100%;
      min-width: 0;
      box-sizing: border-box;
      overflow: hidden;
      margin: 18px 0 24px;
      padding: 18px 20px;
      border-radius: 13px;
      background: var(--surface-subtle);
      border: 1px solid var(--line-strong);
      border-top: 3.5px solid var(--accent-2);
    }}
    .tutorial-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 10px;
    }}
    .tutorial-tag {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 2px 10px;
      border-radius: 999px;
      background: rgba(13, 148, 136, 0.14);
      color: var(--accent-2);
      font-size: 12px;
      font-weight: 700;
    }}
    .tutorial-title {{
      margin: 0;
      font-size: 16.5px;
      color: var(--ink);
    }}
    .tutorial-meta {{
      font-size: 12.5px;
      color: var(--muted);
      margin-bottom: 10px;
    }}
    .step-list {{
      counter-reset: tut-step;
      list-style: none;
      padding-left: 0;
      margin: 8px 0 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .step-list li {{
      counter-increment: tut-step;
      position: relative;
      padding-left: 30px;
      margin: 0;
    }}
    .step-list li::before {{
      content: counter(tut-step);
      position: absolute;
      left: 0;
      top: 2px;
      width: 21px;
      height: 21px;
      border-radius: 50%;
      background: var(--accent);
      color: #fff;
      font-size: 11.5px;
      font-weight: 700;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }}
    .expected-box {{
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--ok-soft);
      border-left: 3px solid var(--ok);
      font-size: 13px;
      color: var(--ink-soft);
    }}
    .expected-box strong {{ color: var(--ok); }}

    /* 灯箱 */
    .lightbox {{
      position: fixed;
      inset: 0;
      z-index: 999;
      background: rgba(4, 10, 22, 0.86);
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px;
      cursor: zoom-out;
    }}
    .lightbox[hidden] {{ display: none; }}
    .lightbox img {{
      max-width: 96vw;
      max-height: 86vh;
      border-radius: 10px;
      box-shadow: 0 20px 60px rgba(0, 0, 0, 0.65);
    }}
    .lightbox-cap {{
      margin-top: 12px;
      color: #f8fafc;
      font-size: 13.5px;
      text-align: center;
    }}

    @media (max-width: 1040px) {{
      .manual-layout {{ grid-template-columns: 1fr; padding: 14px; }}
      .manual-toc {{ position: static; max-height: none; }}
      .meta-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .feature-grid {{ grid-template-columns: 1fr; }}
      .toc-search {{ display: none; }}
    }}

    /* 标准 A4（210mm × 297mm）印刷与 PDF 渲染排版 */
    @page {{
      size: A4 portrait;
      margin: 16mm 14mm 17mm 14mm;
      @top-left {{
        content: "极地微电网仿真与智能调控系统 · 软件说明书";
        font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
        font-size: 8pt;
        color: #64748b;
        border-bottom: 0.5pt solid #cbd5e1;
        padding-bottom: 3pt;
        margin-bottom: 4pt;
      }}
      @top-right {{
        content: "V2.7 · A4 印刷版";
        font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
        font-size: 8pt;
        color: #64748b;
        border-bottom: 0.5pt solid #cbd5e1;
        padding-bottom: 3pt;
        margin-bottom: 4pt;
      }}
      @bottom-center {{
        content: "第 " counter(page) " 页 / 共 " counter(pages) " 页";
        font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
        font-size: 8.2pt;
        color: #64748b;
        border-top: 0.5pt solid #e2e8f0;
        padding-top: 3pt;
      }}
    }}
    @page :first {{
      margin: 14mm;
      @top-left {{ content: none; border: none; }}
      @top-right {{ content: none; border: none; }}
      @bottom-center {{ content: none; border: none; }}
    }}
    @media print {{
      html, body {{
        width: auto !important;
        background: #ffffff !important;
        color: #0f172a !important;
        font-size: 9.8pt !important;
        line-height: 1.56 !important;
        -webkit-print-color-adjust: exact !important;
        print-color-adjust: exact !important;
      }}
      .manual-topbar,
      .manual-toc,
      .cover-downloads,
      .lightbox {{
        display: none !important;
      }}
      .manual-layout,
      html[data-layout="a4"] .manual-layout {{
        display: block !important;
        max-width: none !important;
        padding: 0 !important;
        margin: 0 !important;
      }}
      .manual-content,
      html[data-layout="a4"] .manual-content {{
        display: block !important;
        width: auto !important;
        max-width: none !important;
        margin: 0 !important;
      }}
      .cover-card,
      html[data-layout="a4"] .cover-card {{
        display: flex !important;
        flex-direction: column !important;
        justify-content: space-between !important;
        min-height: 262mm !important;
        box-shadow: none !important;
        border: 1.2pt solid #cbd5e1 !important;
        border-radius: 6pt !important;
        padding: 18mm 14mm 14mm !important;
        margin: 0 !important;
        page-break-after: always;
        break-after: page;
      }}
      .cover-card h1,
      html[data-layout="a4"] .cover-card h1 {{
        font-size: 24pt !important;
        margin: 10mm 0 6mm !important;
        line-height: 1.3 !important;
      }}
      .cover-subtitle {{
        font-size: 11pt !important;
        line-height: 1.72 !important;
        margin-bottom: 10mm !important;
      }}
      .meta-grid,
      html[data-layout="a4"] .meta-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
        gap: 4mm !important;
        margin-bottom: 8mm !important;
      }}
      .meta-box {{
        padding: 3.5mm 4mm !important;
      }}
      .cover-print-footer {{
        display: flex !important;
        justify-content: space-between !important;
        align-items: center !important;
        padding-top: 5mm !important;
        border-top: 0.75pt solid #cbd5e1 !important;
        font-size: 8.6pt !important;
        color: #475569 !important;
      }}
      .print-toc-page {{
        display: block !important;
        page-break-after: always;
        break-after: page;
      }}
      .print-toc-title {{
        margin: 0 0 5mm !important;
        padding-bottom: 2.5mm !important;
        border-bottom: 1.5pt solid #0284c7 !important;
        font-size: 17pt !important;
        font-weight: 800 !important;
        color: #0f172a !important;
        letter-spacing: 0.06em;
      }}
      .print-toc-grid {{
        columns: 2;
        column-gap: 8mm;
      }}
      .print-toc-group {{
        break-inside: avoid;
        page-break-inside: avoid;
        margin-bottom: 3.4mm;
      }}
      .print-toc-ch {{
        font-size: 11pt;
        font-weight: 700;
        color: #0f172a;
        padding: 1mm 0 1mm 2.2mm;
        border-left: 2pt solid #0284c7;
        border-bottom: 0.5pt dashed #cbd5e1;
        margin-bottom: 1.2mm;
        line-height: 1.35;
      }}
      .print-toc-group ul {{
        list-style: none;
        margin: 0;
        padding: 0 0 0 3.6mm;
      }}
      .print-toc-group li {{
        font-size: 8.8pt;
        font-weight: 500;
        line-height: 1.48;
        color: #334155;
      }}
      .print-toc-group li.print-toc-l3 {{
        font-size: 7.8pt;
        font-weight: 400;
        padding-left: 3.2mm;
        color: #64748b;
        line-height: 1.42;
      }}
      .chapter-card,
      html[data-layout="a4"] .chapter-card {{
        box-shadow: none !important;
        border: 0 !important;
        border-radius: 0 !important;
        padding: 0 !important;
        margin: 0 0 6mm 0 !important;
        background: transparent !important;
        page-break-before: always;
        break-before: page;
      }}
      #ch1 {{
        page-break-before: auto !important;
        break-before: auto !important;
      }}
      .chapter-card h2 {{
        font-size: 14.5pt !important;
        margin: 0 0 4mm !important;
        padding-bottom: 2mm !important;
      }}
      .chapter-card h3 {{
        font-size: 11.4pt !important;
        margin: 5mm 0 2.4mm !important;
      }}
      .chapter-card h4 {{
        font-size: 10pt !important;
        margin: 3.5mm 0 1.6mm !important;
      }}
      h2, h3, h4 {{
        page-break-after: avoid;
        break-after: avoid;
      }}
      p, li {{
        orphans: 3;
        widows: 3;
      }}
      .manual-figure, .tutorial-head, .callout, .feature-card, pre {{
        page-break-inside: avoid !important;
        break-inside: avoid !important;
      }}
      .tutorial-box {{
        width: 100% !important;
        max-width: 100% !important;
        box-sizing: border-box !important;
        overflow: hidden !important;
        page-break-inside: auto !important;
        break-inside: auto !important;
      }}
      .manual-figure {{
        width: 100% !important;
        max-width: 100% !important;
        box-sizing: border-box !important;
        overflow: hidden !important;
        margin: 3.5mm 0 4.5mm !important;
        padding: 2.5mm !important;
      }}
      .figure-frame,
      .svg-wrap {{
        width: 100% !important;
        max-width: 100% !important;
        box-sizing: border-box !important;
        overflow: hidden !important;
      }}
      .manual-shot {{
        display: block !important;
        width: 100% !important;
        max-width: 100% !important;
        height: auto !important;
        max-height: 100mm !important;
        margin: 0 auto !important;
        object-fit: contain !important;
      }}
      .svg-wrap svg {{
        display: block !important;
        width: 100% !important;
        max-width: 100% !important;
        height: auto !important;
      }}
      .manual-figure figcaption {{
        font-size: 8.4pt !important;
        padding: 2mm 1mm 0.5mm !important;
      }}
      .table-wrap {{
        overflow: visible !important;
        margin: 3mm 0 4.5mm !important;
        border-radius: 4pt !important;
      }}
      table {{
        width: 100% !important;
        font-size: 8.6pt !important;
        border-collapse: collapse !important;
      }}
      thead {{
        display: table-header-group !important;
      }}
      tr {{
        page-break-inside: avoid !important;
        break-inside: avoid !important;
      }}
      th, td {{
        padding: 1.8mm 2.2mm !important;
        overflow-wrap: anywhere !important;
        word-break: break-word !important;
      }}
      pre {{
        white-space: pre-wrap !important;
        overflow-wrap: anywhere !important;
        word-break: break-word !important;
        font-size: 8.2pt !important;
        padding: 2.8mm 3.5mm !important;
      }}
      code {{
        overflow-wrap: anywhere !important;
        word-break: break-word !important;
        font-size: 8.4pt !important;
      }}
      .feature-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
        gap: 3mm !important;
      }}
      .feature-card, .tutorial-box, .callout {{
        padding: 3mm 3.5mm !important;
      }}
      a {{ color: #0369a1 !important; text-decoration: none !important; }}
    }}
  </style>
</head>
<body>
  <header class="manual-topbar">
    <div class="topbar-brand">
      <span class="brand-badge">PM</span>
      <div class="brand-titles">
        <strong>极地微电网仿真与智能调控系统 · 软件说明书</strong>
        <small>教员端（:18710）与学员端（:18720）完整使用手册</small>
      </div>
    </div>
    <div class="topbar-actions">
      <input id="tocSearchInput" class="toc-search" type="search" placeholder="搜章节或功能名..." aria-label="筛选目录章节" />
      <button id="layoutModeToggle" class="top-btn" type="button" title="切换标准 A4 纸张版心与宽屏阅读模式">A4 纸张</button>
      <button id="readingThemeToggle" class="top-btn" type="button" title="切换浅色/深色阅读模式">浅/深色</button>
      <button id="printManualBtn" class="top-btn" type="button" title="直接按标准 A4（210×297mm）排版打印">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>
        <span>打印 A4</span>
      </button>
      <a id="downloadHtmlBtn" class="top-btn" href="/manual/download/html" download="极地微电网仿真与智能调控系统-软件说明书.html">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
        <span>下载 HTML</span>
      </a>
      <a id="downloadPdfBtn" class="top-btn is-primary" href="/manual/download/pdf" download="极地微电网仿真与智能调控系统-软件说明书-A4打印版.pdf">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M12 18v-6M9 15l3 3 3-3"/></svg>
        <span>下载 A4 PDF</span>
      </a>
    </div>
  </header>

  <div class="manual-layout">
    <aside class="manual-toc" aria-label="说明书目录">
      <div class="toc-heading">目录导航</div>
      <ul id="tocList" class="toc-list">
        <li><a class="toc-l1" href="#ch1">第 1 章 项目背景、设计目的与产品特征</a></li>
        <li><a class="toc-l2" href="#sec1-1">1.1 项目背景</a></li>
        <li><a class="toc-l2" href="#sec1-2">1.2 设计目的</a></li>
        <li><a class="toc-l2" href="#sec1-3">1.3 产品特征</a></li>

        <li><a class="toc-l1" href="#ch2">第 2 章 系统架构与工作原理</a></li>
        <li><a class="toc-l2" href="#sec2-1">2.1 教员端与学员端怎么分工</a></li>
        <li><a class="toc-l2" href="#sec2-2">2.2 整体架构与数据流向</a></li>
        <li><a class="toc-l2" href="#sec2-3">2.3 仿真里都算了哪些物理过程</a></li>

        <li><a class="toc-l1" href="#ch3">第 3 章 安装部署与启动</a></li>
        <li><a class="toc-l2" href="#sec3-1">3.1 电脑环境与文件夹说明</a></li>
        <li><a class="toc-l2" href="#sec3-2">3.2 startup.json 怎么配</a></li>
        <li><a class="toc-l2" href="#sec3-3">3.3 启动命令与自检</a></li>

        <li><a class="toc-l1" href="#ch4">第 4 章 界面布局与常用操作</a></li>
        <li><a class="toc-l2" href="#sec4-1">4.1 顶部工具栏按钮说明</a></li>
        <li><a class="toc-l2" href="#sec4-2">4.2 左侧导航栏的 6 个顺手功能</a></li>
        <li><a class="toc-l2" href="#sec4-3">4.3 皮肤、语言与 Ctrl+K 快捷搜索</a></li>
        <li><a class="toc-l2" href="#sec4-4">4.4 AI 助手工作台（DeepSeek + Harness V3）</a></li>

        <li><a class="toc-l1" href="#ch5">第 5 章 教员端（模拟台）11 项功能详解</a></li>
        <li><a class="toc-l2" href="#sec5-1">5.1 大屏主画面与天气工况注入</a></li>
        <li><a class="toc-l2" href="#sec5-2">5.2 能流总览</a></li>
        <li><a class="toc-l2" href="#sec5-3">5.3 电网模型与多模型管理</a></li>
        <li><a class="toc-l2" href="#sec5-4">5.4 一次接线图</a></li>
        <li><a class="toc-l2" href="#sec5-5">5.5 曲线设置（5 种时间尺度）</a></li>
        <li><a class="toc-l2" href="#sec5-6">5.6 参数配置与改参记录</a></li>
        <li><a class="toc-l2" href="#sec5-7">5.7 控制指令、故障注入与预设模式</a></li>
        <li><a class="toc-l2" href="#sec5-8">5.8 实时量测与历史曲线</a></li>
        <li><a class="toc-l2" href="#sec5-9">5.9 运行日志</a></li>
        <li><a class="toc-l2" href="#sec5-10">5.10 IEC 104 联动</a></li>
        <li><a class="toc-l2" href="#sec5-11">5.11 演练考核（分组演练与自动打分）</a></li>

        <li><a class="toc-l1" href="#ch6">第 6 章 学员端（调控台）11 项功能详解</a></li>
        <li><a class="toc-l2" href="#sec6-1">6.1 大屏主画面与联调诊断</a></li>
        <li><a class="toc-l2" href="#sec6-2">6.2 能流总览</a></li>
        <li><a class="toc-l2" href="#sec6-3">6.3 电网模型与模型初始化</a></li>
        <li><a class="toc-l2" href="#sec6-4">6.4 接线图</a></li>
        <li><a class="toc-l2" href="#sec6-5">6.5 曲线显示（只读）</a></li>
        <li><a class="toc-l2" href="#sec6-6">6.6 实时量测</a></li>
        <li><a class="toc-l2" href="#sec6-7">6.7 控制指令与回执曲线</a></li>
        <li><a class="toc-l2" href="#sec6-8">6.8 新能源控制（重点功能）</a></li>
        <li><a class="toc-l2" href="#sec6-9">6.9 参数配置</a></li>
        <li><a class="toc-l2" href="#sec6-10">6.10 运行日志</a></li>
        <li><a class="toc-l2" href="#sec6-11">6.11 演练考核（自动发现与双端联调）</a></li>

        <li><a class="toc-l1" href="#ch7">第 7 章 9 个手把手实操示例</a></li>
        <li><a class="toc-l2" href="#tut1">示例 1：起教员端并跑通日仿真</a></li>
        <li><a class="toc-l2" href="#tut2">示例 2：学员端拉模型并连上教员端</a></li>
        <li><a class="toc-l2" href="#tut3">示例 3：给系统来一场暴风雪和极夜</a></li>
        <li><a class="toc-l2" href="#tut4">示例 4：新能源控制先开环试算再切闭环</a></li>
        <li><a class="toc-l2" href="#tut5">示例 5：大风天制氢存起来、无风天烧氢顶负荷</a></li>
        <li><a class="toc-l2" href="#tut6">示例 6：手动设故障、发遥调并看曲线跟踪</a></li>
        <li><a class="toc-l2" href="#tut7">示例 7：克隆模型改参数、回退与打包导出</a></li>
        <li><a class="toc-l2" href="#tut8">示例 8：开 104 通道对接外部 SCADA 主站</a></li>
        <li><a class="toc-l2" href="#tut9">示例 9：组织多学员分组演练并自动打分</a></li>

        <li><a class="toc-l1" href="#ch8">第 8 章 常见问题排查、MCP 接入与速查表</a></li>
        <li><a class="toc-l2" href="#sec8-1">8.1 遇到问题怎么查（FAQ）</a></li>
        <li><a class="toc-l2" href="#sec8-2">8.2 常用 HTTP 接口速查</a></li>
        <li><a class="toc-l2" href="#sec8-3">8.3 常用键盘快捷键</a></li>
        <li><a class="toc-l2" href="#sec8-4">8.4 AI 接入与 MCP 服务（Streamable HTTP）</a></li>

        <li><a class="toc-l1" href="#ch9">第 9 章 项目总结</a></li>
        <li><a class="toc-l2" href="#sec9-1">9.1 目前已经做成了什么</a></li>
        <li><a class="toc-l2" href="#sec9-2">9.2 给不同角色的一线使用建议</a></li>
        <li><a class="toc-l2" href="#sec9-3">9.3 下一步可以继续打磨的方向</a></li>
      </ul>
    </aside>

    <main class="manual-content">
      <!-- 封面（A4 独立第 1 页） -->
      <section class="cover-card">
        <div class="cover-main">
          <span class="cover-kicker">软件说明书与实操教程 · V2.13 · A4 标准印刷版</span>
          <h1>极地微电网仿真与智能调控系统<br/>使用说明书</h1>
          <p class="cover-subtitle">
            面向南极秦岭站等极地孤岛微电网编写。本书把教员端（模拟台）和学员端（调控台）的每一个页面、每一个关键按钮、怎么配置启动、怎么双端联调、怎么组织多学员分组演练与自动打分、怎么使用内置 DeepSeek + Harness AI 工作台（含自由缩放、历史管理、独立结果页、指令排队/插队/中止及 50+ 人并发隔离）与 MCP（Streamable HTTP）服务以及 9 个常见实操案例都讲明白，全书配齐 42 张真实操作态截图，做到每一项操作都有图可查、照着就能上手。正文与下载 PDF 均按标准 A4 纵向（210mm × 297mm）版心排版，支持直接双面打印装订。
          </p>
          <div class="meta-grid">
            <div class="meta-box"><span>教员端 / 学员端网址</span><strong>:18710 / :18720</strong></div>
            <div class="meta-box"><span>MCP 服务默认端点</span><strong>http://127.0.0.1:18730/mcp</strong></div>
            <div class="meta-box"><span>运行环境</span><strong>Python 3.11+ / Chrome / Edge</strong></div>
            <div class="meta-box"><span>版式与更新日期</span><strong>A4 纵向（210×297mm）· {build_date}</strong></div>
          </div>
          <div class="cover-downloads">
            <a class="top-btn is-primary" href="/manual/download/pdf" download="极地微电网仿真与智能调控系统-软件说明书-A4打印版.pdf">下载 A4 PDF 版（适合直接打印装订）</a>
            <a class="top-btn" href="/manual/download/html" download="极地微电网仿真与智能调控系统-软件说明书.html">下载 HTML 版（单文件离线可看）</a>
            <a class="top-btn" href="#ch7">直接看 9 个实操示例</a>
          </div>
        </div>
        <div class="cover-print-footer">
          <span>极地微电网仿真与智能调控系统 · 软件说明书（V2.13）</span>
          <span>印制规格：ISO 216 A4（210mm × 297mm）· 含 42 张全操作实机截图、9 个实操示例、AI 工作台 V3 与 MCP 规范</span>
        </div>
      </section>

      <!-- 纸质印刷/PDF 专用独立目录页（屏幕端隐藏，打印时固定作为第 2 页） -->
      <section class="print-toc-page" aria-label="印刷版目录">
        <h2 class="print-toc-title">目 录</h2>
        <div class="print-toc-grid">
          <div class="print-toc-group">
            <div class="print-toc-ch">第 1 章 项目背景、设计目的与产品特征</div>
            <ul>
              <li>1.1 项目背景</li>
              <li>1.2 设计目的</li>
              <li>1.3 产品特征</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 2 章 系统架构与工作原理</div>
            <ul>
              <li>2.1 教员端与学员端怎么分工</li>
              <li>2.2 整体架构与数据流向</li>
              <li>2.3 仿真里都算了哪些物理过程</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 3 章 安装部署与启动</div>
            <ul>
              <li>3.1 电脑环境与文件夹说明</li>
              <li>3.2 startup.json 怎么配</li>
              <li>3.3 启动命令与自检</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 4 章 界面布局与常用操作</div>
            <ul>
              <li>4.1 顶部工具栏按钮说明</li>
              <li>4.2 左侧导航栏的 6 个顺手功能</li>
              <li>4.3 皮肤、语言与 Ctrl+K 快捷搜索</li>
              <li>4.4 AI 助手工作台（DeepSeek + Harness V3）</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 5 章 教员端（模拟台 :18710）11 项功能详解</div>
            <ul>
              <li>5.1 大屏主画面与天气工况注入</li>
              <li>5.2 能流总览</li>
              <li>5.3 电网模型与多模型管理</li>
              <li>5.4 一次接线图</li>
              <li>5.5 曲线设置（5 种时间尺度）</li>
              <li>5.6 参数配置与改参记录</li>
              <li>5.7 控制指令、故障注入与预设模式</li>
              <li>5.8 实时量测与历史曲线</li>
              <li>5.9 运行日志</li>
              <li>5.10 IEC 104 联动</li>
              <li>5.11 演练考核（多学员分组演练与自动打分）</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 6 章 学员端（调控台 :18720）11 项功能详解</div>
            <ul>
              <li>6.1 大屏主画面与联调诊断</li>
              <li>6.2 能流总览</li>
              <li>6.3 电网模型与模型初始化</li>
              <li>6.4 接线图</li>
              <li>6.5 曲线显示（只读）</li>
              <li>6.6 实时量测</li>
              <li>6.7 控制指令与回执曲线</li>
              <li>6.8 新能源控制（重点功能）</li>
              <li>6.9 参数配置</li>
              <li>6.10 运行日志</li>
              <li>6.11 演练考核（自动发现与双端联调）</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 7 章 9 个手把手实操示例</div>
            <ul>
              <li>示例 1：起教员端并跑通日仿真</li>
              <li>示例 2：学员端拉模型并连上教员端</li>
              <li>示例 3：给系统来一场暴风雪和极夜</li>
              <li>示例 4：新能源控制先开环试算再切闭环</li>
              <li>示例 5：大风天制氢存起来、无风天烧氢顶负荷</li>
              <li>示例 6：手动设故障、发遥调并看曲线跟踪</li>
              <li>示例 7：克隆模型改参数、回退与打包导出</li>
              <li>示例 8：开 104 通道对接外部 SCADA 主站</li>
              <li>示例 9：组织多学员分组演练并自动打分</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 8 章 常见问题排查、MCP 接入与速查表</div>
            <ul>
              <li>8.1 遇到问题怎么查（FAQ）</li>
              <li>8.2 常用 HTTP 接口速查</li>
              <li>8.3 常用键盘快捷键</li>
              <li>8.4 AI 接入与 MCP 服务（Streamable HTTP）</li>
            </ul>
          </div>
          <div class="print-toc-group">
            <div class="print-toc-ch">第 9 章 项目总结</div>
            <ul>
              <li>9.1 目前已经做成了什么</li>
              <li>9.2 给不同角色的一线使用建议</li>
              <li>9.3 下一步可以继续打磨的方向</li>
            </ul>
          </div>
        </div>
      </section>

      <!-- 第 1 章：新增！项目背景、设计目的与产品特征 -->
      <article id="ch1" class="chapter-card">
        <h2><span class="chapter-num">CH 01</span>项目背景、设计目的与产品特征</h2>

        <h3 id="sec1-1">1.1 项目背景</h3>
        <p>
          南极秦岭站这类极地科考站，跟国内城市电网完全不是一回事：站里没有外接大电网，是一座彻头彻尾的<strong>孤岛微电网</strong>，全站照明、科研设备、通信和生死攸关的供暖全都指望站里自己的发电设备。
        </p>
        <p>
          极地供电最头疼的现实难题有四个：
        </p>
        <ul>
          <li><strong>天气太极端，发电靠天吃饭</strong>：冬季有长达数月的极夜，光伏发不出一度电；一遇到暴风雪，风速超过风机安全上限就必须紧急切出停机，大风反而没电用；气温经常掉到零下三四十度，锂电池容量和充放能力都会明显打折。</li>
          <li><strong>纯靠柴油太贵也不环保</strong>：把柴油从国内运到南极，物流成本远高于油价本身，而且极地对碳排放和生态保护要求极严，能多用风电、光伏就绝不多烧油。</li>
          <li><strong>单靠锂电池扛不住长阴天</strong>：锂电池适合平抑几分钟到几小时的波动，但遇到连续几天无风无光，必须把平时富余的风光用电制氢存进储氢罐，缺电时再通过燃料电池发回电来顶峰——也就是说，站里同时存在<strong>交流网、直流网、锂电池、柴油机和制氢/储氢/燃料电池</strong>，运行关系很复杂。</li>
          <li><strong>真站上不敢随便做实验</strong>：真实科考站绝不允许拿极寒停机、设备跳闸或者新写的控制策略去冒险测试，一旦把母线拉黑、供暖中断，后果不堪设想。</li>
        </ul>
        <p>
          正是因为这些现场痛点，我们需要先在电脑上搭出一套“高仿真、能反复折腾、又和真站规约一致”的极地微电网仿真与调控软件。
        </p>

        <h3 id="sec1-2">1.2 设计目的</h3>
        <p>这套软件不是为了画几个好看的假动画，而是奔着解决四个很实在的工程需求去的：</p>
        <div class="feature-grid">
          <div class="feature-card">
            <h4>1. 给调度和运维人员一个敢放手练手的环境</h4>
            <p>新人上站前，可以在教员端模拟各种暴风雪、极夜、风机跳闸、电池过充等麻烦事，让学员在学员端反复练习怎么稳住母线、怎么切柴发和氢能，练熟了再上真站。</p>
          </div>
          <div class="feature-card">
            <h4>2. 在电脑上提前把自动控制算法调通、验透</h4>
            <p>新能源协调控制、构网/跟网储能配合、电制氢和燃料电池启停阈值，都可以在学员端先用“开环试算”看结果，再切“闭环自动下发”连续跑一天甚至一年，把逻辑漏洞提前暴露出来。</p>
          </div>
          <div class="feature-card">
            <h4>3. 还原真实的“信息隔离”，不让学员开上帝视角</h4>
            <p>真实调度员只能看到现场采集上来的测点（可能带误差、甚至坏数据），看不到物理世界的“绝对真值”。软件专门把教员端和学员端拆开，学员端拿不到教员端内部真值和隐藏故障，演练才更贴近现场。</p>
          </div>
          <div class="feature-card">
            <h4>4. 直接对外吐标准 IEC 104，方便第三方主站联调</h4>
            <p>教员端自带 IEC 60870-5-104 从站通道，把仿真出来的遥测、遥信、遥控、遥调按标准协议发出去。外面真正的 EMS/SCADA 主站不用改代码，配好 IP 和端口就能连进来做联调测试。</p>
          </div>
        </div>

        <h3 id="sec1-3">1.3 产品特征</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th style="width:22%;">产品特征</th><th>具体表现（实际用起来能感受到什么）</th></tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>双端解耦、各跑各的</strong></td>
                <td>教员端（<code>:18710</code>）管物理仿真和出题，学员端（<code>:18720</code>）管看数和调控。两边既可以装在同一台电脑上练手，也可以装在两台电脑上隔着局域网联调。</td>
              </tr>
              <tr>
                <td><strong>一模型一进程一通道</strong></td>
                <td>教员端里建了几个电网模型（如 <code>秦岭站</code>、<code>IEEE118</code>），就能各自独立起服务进程（端口 <code>18711</code> 起），而且每个模型严格绑定 1 个 IEC 104 RTU 和 1 条通道，切模型时点表和通道跟着切，不会串数据。</td>
              </tr>
              <tr>
                <td><strong>交直流 + 电氢统一算潮流</strong></td>
                <td>内置真实的混合潮流求解器，风电、光伏、DC/AC 双向变流器、跟网/构网储能、柴发、电解槽、储氢罐和燃料电池放在一张网里同时求解，算完立刻更新 800 多个测点，不是简单的公式估算。</td>
              </tr>
              <tr>
                <td><strong>极地天气直接联动设备</strong></td>
                <td>大屏上点一下“工况注入”，选“暴风雪切出”或“极夜极寒静风”，风速、光照、气温马上变化，风机自动切出、光伏归零、电池低温受限，结果直接反映到潮流和曲线上。</td>
              </tr>
              <tr>
                <td><strong>开环试算 + 闭环自动调控</strong></td>
                <td>学员端「新能源控制」既能只算方案不下发（开环），也能按周期自动往教员端发指令（闭环），左下角表格勾一个框就能把同一设备的实时值（实线）和目标值（虚线）叠在一张图里对比。</td>
              </tr>
              <tr>
                <td><strong>纯浏览器免装客户端</strong></td>
                <td>只要起好后台 Python 服务，用 Chrome 或 Edge 打开网页就能用；支持 14 套浅色/深色/科幻皮肤、中/英/俄三语切换，工作区侧边栏支持折叠、拖宽、浮出菜单和拖拽排序。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>

      <!-- 第 2 章：系统架构与工作原理 -->
      <article id="ch2" class="chapter-card">
        <h2><span class="chapter-num">CH 02</span>系统架构与工作原理</h2>

        <h3 id="sec2-1">2.1 教员端与学员端怎么分工</h3>
        <p>
          刚开始接触这套软件，最容易混淆的是“为什么有两个网页（18710 和 18720），看起来长得还挺像？”——其实记一句话就行：<strong>教员端假装自己是“真实的南极电站”，学员端则是“控制室里的监控和自动调度电脑”</strong>。
        </p>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>角色</th><th>默认网址</th><th>相当于现实里的什么</th><th>主要干什么活</th></tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>教员端（模拟台）</strong></td>
                <td><code>http://127.0.0.1:18710/</code><br/>模型子端口 <code>18711+</code></td>
                <td>真实的极地微电网 + 现场设备 + 天气环境</td>
                <td>跑潮流算物理状态、改天气、设故障、接收外部指令并反馈真实结果、开 IEC 104 通道对外送数。</td>
              </tr>
              <tr>
                <td><strong>学员端（调控台）</strong></td>
                <td><code>http://127.0.0.1:18720/</code></td>
                <td>调度员面前的能量管理系统（EMS）</td>
                <td>从教员端同步模型和测点、看图看曲线、手动发遥控/遥调、跑新能源自动优化控制算法。</td>
              </tr>
            </tbody>
          </table>
        </div>

        <h3 id="sec2-2">2.2 整体架构与数据流向</h3>
        <p>
          教员端主端口 <code>18710</code> 相当于总控门户，负责管理模型目录、启停模型子进程和托管 IEC 104；真正跑潮流的，是每个模型自己独立的子服务（比如 <code>IEEE118</code> 在 <code>18711</code>，<code>秦岭站</code> 在 <code>18716</code>）。浏览器看实时数据、学员端拉数据，都是直接连对应的模型子服务。
        </p>
        {architecture_svg()}
        {workflow_svg()}

        <h3 id="sec2-3">2.3 仿真里都算了哪些物理过程</h3>
        <ul>
          <li><strong>天气决定风光上限</strong>：每往前走一步，仿真内核从当前选择的曲线（或教员临时注入的极端天气）里读出风速、太阳辐照度和气温，算出每台风机、每片光伏此时此刻最多能发多少电（最大可发功率）。</li>
          <li><strong>交直流潮流联算</strong>：交流母线和直流母线通过 DC/AC 双向变流器连在一起，内核每步求解一次完整交直流潮流，算出各节点电压、支路电流/负载率，并检查有没有越限。</li>
          <li><strong>储能 SOC 实时积分</strong>：跟网储能按指令充放电，构网（平衡）储能自动吸收网内剩余的不平衡功率，每一步按充放电功率和步长积分更新电池电量（SOC），充太满或放太空都会在日志里报越界告警。</li>
          <li><strong>柴发和电氢系统保底</strong>：柴发可以设置最小出力下限防止低载积碳；绿电用不完时电解槽耗电产氢、储氢罐压力上升，缺电时燃料电池耗氢发电顶负荷，全程受储氢罐高低压保护值约束。</li>
        </ul>
      </article>

      <!-- 第 3 章：安装部署与启动 -->
      <article id="ch3" class="chapter-card">
        <h2><span class="chapter-num">CH 03</span>安装部署与启动</h2>

        <h3 id="sec3-1">3.1 电脑环境与文件夹说明</h3>
        <p>
          软件基于 Python 3.11+ 开发，Windows 10/11 上开箱即用，浏览器推荐 Chrome 或 Edge。为了方便把程序搬到别的机器上跑，<strong>代码目录</strong>和<strong>模型数据目录</strong>是分开存放的：
        </p>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>目录</th><th>里面放了什么</th></tr>
            </thead>
            <tbody>
              <tr><td><code>simulator/</code></td><td>教员端启动入口（<code>run.py</code>、<code>start.ps1</code>、<code>startup.json</code>、<code>scada104.py</code>）和教员端网页代码。</td></tr>
              <tr><td><code>trainee/</code></td><td>学员端启动入口（<code>run.py</code>、<code>start.ps1</code>、<code>startup.json</code>）、数据同步客户端、新能源控制算法和学员端网页代码。</td></tr>
              <tr><td><code>shared/</code></td><td>两边共用的潮流内核、HTTP 接口路由，以及共用的网页脚本、皮肤和本说明书真源。</td></tr>
              <tr><td><code>data_dir/models/</code></td><td>实际的电网模型文件夹，里面有 <code>model.e</code>、<code>meas.e</code>、<code>control.e</code>、<code>curves.json</code>、<code>weather.csv</code> 和接线图 <code>diagram.svg</code>。</td></tr>
              <tr><td><code>data_dir/runtime/</code></td><td>跑起来之后保存的快照、历史曲线和服务端口记录；教员端的 104 点表库 <code>scdfe_s.db</code> 也在数据根目录下。</td></tr>
            </tbody>
          </table>
        </div>

        <h3 id="sec3-2">3.2 startup.json 怎么配</h3>
        <p>教员端和学员端目录下各有一个 <code>startup.json</code>，想换端口或者换模型文件夹，直接改这两个文件就行（不用改代码）：</p>
        <pre><code>// simulator/startup.json（教员端配置）
{{
  "host": "127.0.0.1",
  "port": 18710,
  "data_dir": "../../workspace/qinling/simulation/simulator/simulator",
  "first_service_port": 18711
}}

// trainee/startup.json（学员端配置）
{{
  "host": "127.0.0.1",
  "port": 18720,
  "data_dir": "../../workspace/qinling/simulation/simulator/trainee"
}}</code></pre>
        <p>如果只是临时测试一下，也可以直接用命令行参数覆盖，比如 <code>python -X utf8 simulator/run.py --port 18810</code>。</p>

        <h3 id="sec3-3">3.3 启动命令与自检</h3>
        <pre><code># 第一次跑之前，先检查 Python 和依赖包齐不齐（不会真正启动服务）
python -I simulator/run.py --check
python -I trainee/run.py --check

# 平时推荐：直接运行一键后台启动脚本（自带健康检查，已经起过会自动复用）
.\\simulator\\start.ps1
.\\trainee\\start.ps1

# 调试看报错时：在前台窗口直接跑
python -X utf8 simulator/run.py
python -X utf8 trainee/run.py</code></pre>
        <div class="callout is-ok">
          <strong>怎么确认启动好了：</strong>浏览器打开 <code>http://127.0.0.1:18710/</code> 能进教员端，打开 <code>http://127.0.0.1:18720/</code> 能进学员端，右上角都能看到<strong>「说明书」</strong>按钮，就说明全部就绪了。
        </div>
      </article>

      <!-- 第 4 章：界面布局与常用操作 -->
      <article id="ch4" class="chapter-card">
        <h2><span class="chapter-num">CH 04</span>界面布局与常用操作</h2>

        <h3 id="sec4-1">4.1 顶部工具栏按钮说明</h3>
        <p>教员端和学员端的顶部栏风格一致，把最常用的操作收进了几个小按钮里，尽量把屏幕留给图和表：</p>
        <ul>
          <li><strong>最左侧「显隐左栏」小图标</strong>：嫌左栏占地方时，点一下把整个左侧菜单藏起来，再点一下呼出来。</li>
          <li><strong>模型下拉胶囊</strong>（如 <code>IEEE118 · 日仿真</code> / <code>新模型 · 接收中</code>）：鼠标放上去或点开，可以切模型、打开「模型管理」、选仿真尺度；学员端在这里点「模型初始化」和「启动接收」。</li>
          <li><strong>时钟胶囊</strong>（如 <code>00:10:00 · x60</code>）：显示仿真跑到了几点、加速了几倍。教员端鼠标移上去会出现启动、暂停、停止、单步、减速、加速按钮。</li>
          <li><strong>显示与工具胶囊</strong>（带彩色圆点和语言字样）：里面集中放了日/夜切换、中/英/俄语言切换、14 套界面皮肤色卡、左栏「内嵌/悬浮」切换，以及实时接口耗时（毫秒数）。</li>
          <li><strong>「AI 助手」胶囊</strong>（快捷键 <code>Ctrl + I</code>）：点击立即在右侧展开基于 DeepSeek + Harness 的智能值班副驾，不遮挡左侧主画面，支持实时巡检、告警分析与带高危审批的代操作。</li>
          <li><strong>「说明书」胶囊</strong>：点开或悬停有三个选项——<strong>在线阅读说明书</strong>、<strong>下载 HTML 版</strong>、<strong>下载 PDF 版</strong>，随时查阅或发给同事。</li>
          <li><strong>最右侧「全屏」图标</strong>：投大屏演示时点一下全屏，按键盘 <code>Esc</code> 退出。</li>
        </ul>
        {fig_op_4_1}

        <h3 id="sec4-2">4.2 左侧导航栏的 6 个顺手功能</h3>
        <p>左侧导航栏专门按日常操作习惯做了优化，所有改动浏览器都会记住，下次打开还在：</p>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th style="width:22%;">功能</th><th>怎么操作</th><th>有什么用</th></tr>
            </thead>
            <tbody>
              <tr><td><strong>滑动选中条</strong></td><td>点击切换任意页面</td><td>左侧的蓝色/青色亮条和背景框会平滑滑到新选中的页面，一眼就知道自己在哪。</td></tr>
              <tr><td><strong>收起成图标条</strong></td><td>点左下角「收起侧栏」</td><td>左栏从 <code>196px</code> 缩成 <code>56px</code> 只留图标，给右边腾出宽屏空间；图标原地不动不乱跳，右边图表自动重画适应宽度。</td></tr>
              <tr><td><strong>分组折叠与多级字号层次</strong></td><td>点「监控概览 / 运行控制 / 模型系统」标题</td><td>平时只看某几页时可先折叠分组；一级分组标题（<code>13.5px</code> 加粗）与二级页面菜单（<code>12px</code> 内缩 + 左引导竖线）字号梯度分明，展开态与浮出菜单均一眼分清层级。本说明书在线目录（<code>14px / 12.5px / 11.5px</code>）与 A4 印刷目录（<code>11pt / 8.8pt / 7.8pt</code>）同样按阶梯字号排版。</td></tr>
              <tr><td><strong>折叠态浮出菜单</strong></td><td>收起侧栏后，鼠标悬停任意图标</td><td>图标右边马上弹出这一组所有页面的名字和图标，直接点就能跳过去，不用先把侧栏展开。</td></tr>
              <tr><td><strong>拖边缘改宽度</strong></td><td>把鼠标移到左栏右边缘拖动 / 双击边缘</td><td>可以在 <code>156px–320px</code> 之间随便拖宽拖窄，嫌长英文/俄文显示不全可以拖宽一点；<strong>双击边缘立刻恢复默认宽度</strong>。</td></tr>
              <tr><td><strong>自定义菜单顺序</strong></td><td>鼠标移到菜单项右侧按住 6 个小点拖动，或选中后按 <code>Alt+↑/↓</code></td><td>可以把你最常用的页面（比如「新能源控制」或「IEC 104 联动」）挪到最顺手的位置。</td></tr>
            </tbody>
          </table>
        </div>
        {fig_op_4_2}
        {fig_ux_flyout}

        <h3 id="sec4-3">4.3 皮肤、语言与 Ctrl+K 快捷搜索</h3>
        <ul>
          <li><strong>14 套皮肤随便换</strong>：白天办公推荐「极简明亮」「极地冰蓝」「护眼暖纸」，晚上盯盘或大屏演示推荐「精密暗黑」「深海工业蓝」「科幻 · 电光青」，所有表格、曲线和接线图都会跟着换色。</li>
          <li><strong>中 / 英 / 俄三语切换</strong>：在顶栏「显示与工具」里切换，适合国际科考交流演示。</li>
          <li><strong><code>Ctrl + K</code> 快捷搜索</strong>：页面多懒得找时，直接按 <code>Ctrl + K</code>，打几个字就能跳页面、搜设备（回车直接跳接线图并居中定位该设备）、切皮肤或下载本说明书。</li>
        </ul>
        {fig_op_4_3_theme}
        {fig_op_4_3_ctrlk}

        <h3 id="sec4-4">4.4 AI 助手工作台（DeepSeek + Harness V3 · 50+ 人并发隔离）</h3>
        <p>
          <strong>干什么用：</strong>教员端和学员端都内置了一套真正“能看实时数据、能定位告警、能按安全门控代操作、能排队插队并支持 50 人以上同时独立使用”的工程 AI 工作台。点击顶栏<strong>「AI 助手」</strong>按钮或随时按 <code>Ctrl + I</code>，即在窗口右侧展开非阻塞工作台，边看接线图和大屏曲线边让 AI 协同值班。
        </p>
        {fig_ux_ai_drawer}
        <ul>
          <li><strong>窗口自由调节与 14 套皮肤完全跟随</strong>：支持左边缘拖拽调宽（<code>400px ~ 1440px</code>，双击复位）、底边调高及左下角对角自由缩放，顶栏提供「标准 / 宽屏 / 全屏」三档一键预设并持久化记忆；全部配色直接绑定主画面 14 套深浅主题 CSS 变量，并监听 <code>&lt;html data-theme&gt;</code> 变更实时向结果页 HTML <code>iframe</code> 注入同步主题，换肤零穿帮。</li>
          <li><strong>左侧「历史指令」可显隐/可拖宽侧栏</strong>：支持关键词高亮检索、按时间（全部/今天/近 24h/近 7 天）和状态筛选、单条删除以及右键菜单（查看结果、填入重发、加入队列、删单条、删筛选、清空全部）；所有删除与清空操作均经模态二次确认并自动保护运行中任务；历史按角色本地持久化，底部输入框还支持按 <code>↑ / ↓</code> 键快速翻阅历史指令。</li>
          <li><strong>独立「结果」页与宽屏「分屏」视图</strong>：主区顶部单行切换「日志 / 结果 / 分屏」（宽度 <code>≥780px</code> 自动解锁可拖比例分隔条的分屏视图）。选择输出格式为「文字」或「HTML 报告」后，结果页可直接渲染富文本 Markdown（带代码块一键复制）或交互式 HTML 报告 <code>iframe</code>，顶部工具条支持「上一份 / 下一份」翻阅历史结果、「网页视图 / 原文」切换、打印、下载（<code>.html/.md</code>）及新窗口打开。</li>
          <li><strong>指令排队、实时插队（Steer）、调序与中止</strong>：当上一条指令仍在执行时发送新指令会自动进入底部<strong>「等候执行队列」</strong>托盘（不阻塞、不丢失），队列项支持<strong>「↳ 插入当前」</strong>（调用 <code>POST /api/ai/steer</code> 实时注入当前 DeepSeek Harness 循环并挂为子项）、上下移与鼠标拖拽排序、撤回编辑、删除队列项以及执行中一键红色「中止」（<code>POST /api/ai/cancel</code>）。</li>
          <li><strong>透明 Harness 轨迹、高危审批门控与角色隔离</strong>：教员端开放 <code>polar_sim_*</code> / <code>polar_drill_*</code> / <code>polar_scada104_*</code> 工具集，学员端严格隔离仅开放 <code>polar_trainee_*</code>；无 DeepSeek Key 时亦自动启用本地只读诊断（支持 Markdown 与 HTML 简报）。凡涉及启停时钟、下发遥控/遥调、注入故障、开考/收卷、切闭环控机等高危动作，Harness 自动挂起弹出<strong>高危审批卡片</strong>，经值班员核对后点红色「确认执行」方可落盘。</li>
          <li><strong>后端 ≥50 人独立并发交互零冲突</strong>：每浏览器自动持有独立 <code>client_id</code> 与会话锁（<code>session_lock</code>），全局锁仅保护短临界区不阻塞 LLM/工具 I/O；会话池容量 <code>512</code>（运行中与待审批会话永不被误淘汰），双端 <code>ThreadingHTTPServer</code> 接入队列 <code>request_queue_size = 256</code>，配合 <code>threading.local()</code> 线程隔离连接池，确保 50 人以上同时提问、插队、中止、审批与重置会话互不串话、互不干扰。</li>
        </ul>
        {fig_op_4_4_queue}
        {fig_op_4_4_light}
      </article>

      <!-- 第 5 章：教员端 11 项功能详解 -->
      <article id="ch5" class="chapter-card">
        <h2><span class="chapter-num">CH 05</span>教员端（模拟台 :18710）11 项功能详解</h2>

        <h3 id="sec5-1">5.1 大屏主画面与天气工况注入</h3>
        <p>
          <strong>干什么用：</strong>教员端总览门面，一页看清全站跑没跑起来、天气怎样、谁发了多少电、有没有告警，还带一个非常实用的“天气工况注入”入口。
        </p>
        {fig_sim_01}
        <ul>
          <li><strong>左上角运行卡片</strong>：看投入了多少台设备（如 <code>94/94</code>）、多少测点有效（如 <code>810/810</code>）、当前几条控制指令在生效、有几条越限告警。</li>
          <li><strong>左侧「极地气象」与「工况注入」按钮</strong>：实时显示风速、辐照、气温、气压、湿度和总负荷，底下三个小标签告诉你风机/光伏/电池此刻处于什么状态（比如 <code>爬坡发电</code>、<code>极夜归零</code>、<code>低温受限</code>）。点右上角<strong>「工况注入」</strong>可以挑现成模板（暴风雪切出、极夜极寒静风、寒潮强风高发等）或手填风速/温度并选持续时间，点「立即注入」马上生效。</li>
          <li><strong>左下发电占比与中下曲线</strong>：环图看风、光、储氢、柴发各自占多少，折线图看绿电、总负荷和柴发的变化趋势。</li>
          <li><strong>右侧安全指标与事件流</strong>：看母线电压、综合 SOC、储氢压力和最新运行日志，点「日志」直接跳去完整日志页。</li>
        </ul>

        <h3 id="sec5-2">5.2 能流总览</h3>
        <p>
          <strong>干什么用：</strong>把全站能量流动摊开来看——直流母线接了哪些设备、交流母线接了哪些设备、中间制氢/储氢/燃料电池和双向变流器怎么倒腾功率，全都摆在一张图里。
        </p>
        {fig_sim_02}
        <ul>
          <li><strong>顶部信息条</strong>：看当前运行状态、模型名，最关键的是<strong>访问链接（如 <code>127.0.0.1:18711</code>）</strong>——学员端初始化连教员端时填的就是这个地址。</li>
          <li><strong>左右双母线卡片</strong>：每张卡片上既有“当前实际发/用了多少 kW”，也有“目标值”和“最大可发 / SOC 电量条”，充放电方向用箭头标得清清楚楚。</li>
          <li><strong>底部两张分页标签</strong>：点「当前控制指令」看此刻生效和排队中的指令，点「最新运行事件」看最近 200 条计算与告警事件，占满整行宽度不挤字。</li>
        </ul>

        <h3 id="sec5-3">5.3 电网模型与多模型管理</h3>
        <p>
          <strong>干什么用：</strong>管理站里所有电网模型（新建、克隆、删除、启停子服务、导入导出 E 文件），以及直接查看和修改某台设备的电气参数。
        </p>
        {fig_sim_03}
        <ul>
          <li><strong>启停模型子服务</strong>：在顶栏点开「模型管理」，每个模型后面都有「启动 / 停止 / 克隆 / 导出 / 删除」。记住：<strong>只有状态为绿色「运行中」的模型，才能推进仿真和被学员端连上</strong>。</li>
          <li><strong>在线改参数</strong>：在「电网模型」页左边设备树里点中设备类型（如电化学储能、风力发电机、支路等），右边表格直接单击数字就能改，改完按回车生效。</li>
        </ul>

        <h3 id="sec5-4">5.4 一次接线图</h3>
        <p>
          <strong>干什么用：</strong>把站里真实的电气和氢能接线图画出来，把算出来的电压、功率、电流、SOC 实时标在对应设备旁边。
        </p>
        {fig_sim_04}
        <ul>
          <li><strong>三种数据视图</strong>：顶上可以切 <code>SCADA</code>、<code>潮流</code>、<code>量测</code>，按习惯看对应数值。</li>
          <li><strong>找设备与看图</strong>：滚轮放大缩小、左键拖动画布；设备太多找不到时，在顶部「定位设备…」敲名字回车，画面会自动移过去并高亮；右下角有可折叠的小地图。</li>
          <li><strong>重载与越限提醒</strong>：线路负载太高或电压越限时图上会自动变色提醒，方便一眼锁定出事位置。</li>
        </ul>

        <h3 id="sec5-5">5.5 曲线设置（5 种时间尺度）</h3>
        <p>
          <strong>干什么用：</strong>设置驱动仿真的“剧本”——每个时刻刮多大风、太阳多大、气温几度、站里用多少电和多少氢，全由这里的曲线决定。
        </p>
        {fig_sim_05}
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>仿真类型</th><th>总点数</th><th>每步间隔</th><th>总时长</th><th>一般什么时候选</th></tr>
            </thead>
            <tbody>
              <tr><td><strong>时仿真</strong></td><td>3600 点</td><td>1 秒</td><td>1 小时</td><td>想看秒级阵风突变、快速调节响应时选它</td></tr>
              <tr><td><strong>日仿真</strong></td><td>1440 点</td><td>1 分钟</td><td>24 小时</td><td>日常演练最常用，一天里白天光伏、晚上无光、储能充放全能看到</td></tr>
              <tr><td><strong>周仿真</strong></td><td>10080 点</td><td>1 分钟</td><td>7 天</td><td>想测连续几天大风或阴天，看氢能和储能扛不扛得住</td></tr>
              <tr><td><strong>月仿真</strong></td><td>720 点</td><td>1 小时</td><td>30 天</td><td>看一个月跨度的极昼/极夜过渡平衡</td></tr>
              <tr><td><strong>年仿真</strong></td><td>8760 点</td><td>1 小时</td><td>365 天</td><td>算一整年的绿电占比、用油量和设备配置合不合理</td></tr>
            </tbody>
          </table>
        </div>
        <p>左边点选风速、太阳辐照、气温或各类负荷，右边看波形，底下表格可以直接改某几个点的数值然后保存。</p>

        <h3 id="sec5-6">5.6 参数配置与改参记录</h3>
        <p>
          <strong>干什么用：</strong>调后台仿真参数（如收敛精度、迭代上限）和前端网页刷新速度；下面专门有一张「人工定义修改」表，记下你在页面上改过哪些参数。
        </p>
        {fig_sim_06}
        <p>如果不小心把某个参数改乱了，不用到处翻文件，直接在这张表里勾选那条记录点撤回或还原就行；点「恢复默认」会先弹窗确认，防止手滑误点。</p>

        <h3 id="sec5-7">5.7 控制指令、故障注入与预设模式</h3>
        <p>
          <strong>干什么用：</strong>教员的“发令台”和“出题台”。手动开关设备、下发功率设定、制造设备或测点故障、一键切换演练模式都在这一页。
        </p>
        {fig_sim_07}
        <ul>
          <li><strong>手动遥控 / 遥调</strong>：选定设备直接下开关指令或改目标功率，下一步仿真马上响应。</li>
          <li><strong>故障注入</strong>：可以故意让某台风机跳闸停机、让某块电池掉线，或者给某个测点加上假偏置/冻结住，用来考学员能不能从现象里发现异常。</li>
          <li><strong>预设模式</strong>：把常用的演练场景做成一键模式，上课或测试时点一下就能复现。</li>
        </ul>

        <h3 id="sec5-8">5.8 实时量测与历史曲线</h3>
        <p>
          <strong>干什么用：</strong>翻查全站 800 多个测点的实时读数和历史走势。
        </p>
        {fig_sim_08}
        <p>左边按设备树筛选，上面按遥测/遥信/遥调/遥控和关键字过滤。教员端能同时看到“潮流算出的真值”和“对外发送的量测值”；点表格里任意一行，底部马上画出该测点的历史曲线，支持切 15 分钟到 1 年的窗口并导出 CSV。</p>

        <h3 id="sec5-9">5.9 运行日志</h3>
        <p>
          <strong>干什么用：</strong>排查“刚才为什么告警了”“哪条指令没生效”的第一现场。
        </p>
        {fig_sim_09}
        <p>同时记了现实时间和仿真时间，按潮流计算、控制响应、环境负荷、运行告警分类。勾上右上角<strong>「仅看告警」</strong>可以把正常日志全滤掉，只留越限和异常；点任意一行弹窗看完整明细，也能导出 CSV。</p>

        <h3 id="sec5-10">5.10 IEC 104 联动</h3>
        <p>
          <strong>干什么用：</strong>把教员端变成一台标准 IEC 60870-5-104 远动从站，让外部真正的 EMS/SCADA 主站接进来联调。
        </p>
        {fig_sim_10}
        <ul>
          <li><strong>严格 1 对 1 绑定</strong>：一个模型只配 1 个 RTU 和 1 条通道（例如 <code>秦岭站</code> 走 RTU 1 / 端口 <code>2405</code>，<code>IEEE118</code> 走 RTU 2 / 端口 <code>2406</code>）。顶栏一切换模型，104 页面上的进程、通道参数、四遥点表和日志全部自动切过去，不会把两个模型的点混在一起。</li>
          <li><strong>改四遥不破坏通道</strong>：模型里增删测点时，原来的 RTU 和通道配置不动，只增量更新四遥点表并清理废弃点，保住已有测点的点号。</li>
          <li><strong>四个页签各管一摊</strong>：「服务与进程」负责启停通道和看谁连进来了；「站与通道配置」改 IP、端口和公共地址；「四遥点表」查 YC/YX/YK/YT 地址、临时停用单点或导出 E 文件；「通信日志」盯总召和收发报文。</li>
        </ul>

        <h3 id="sec5-11">5.11 演练考核（多学员分组演练、双端联调与自动打分）</h3>
        <p>
          <strong>干什么用：</strong>把教员端变成一台自动监考台和阅卷机。教员选好故障考题、把学员分成若干演练小组并同步开考，系统全程盯着每一组的运行快照和学员端报到心跳，自动算出恢复供电耗时、越限次数、弃风弃光率和耗油量，考完直接给出排名和百分制成绩单。
        </p>
        {fig_sim_11}
        <ul>
          <li><strong>三块页签分工明确</strong>：「演练监控与开考」负责选考题、设时长、全选/勾选参演小组、一键开考、手动触发采样或经高危确认后收卷评分，并实时刷新每组的「学员联调」状态（绿色 <code>在线 · 闭环</code> / <code>在线 · 开环</code> / <code>在线 · 接收中</code> 与累计指令数）及四项考核指标；「分组与考题」在宽屏下采用左右双栏并排，左侧维护学员小组与绑定模型（支持一键克隆独立隔离模型与复制连接地址），右侧维护 5 套内置极地考题及自定义考题，内置<strong>暴风雪低照 / 极夜无风 / 常规大风 / 极昼强风高照 / 低温晴朗</strong> 5 档南极工况预设下拉一键填参，点击「编辑」亮起行高亮与编辑徽标；「成绩单与排行」汇总历次考场归档，点击任意小组可弹出四项得分明细与告警列表，支持导出 <strong>CSV 成绩表</strong> 或直接打开 <strong>A4 可打印 HTML 成绩单</strong>。</li>
          <li><strong>跨页顶栏速览与原地切组巡视</strong>：只要场次在考，顶部模型胶囊旁会自动亮起绿色 <code>演练中 · 在线数 · 剩余时长</code> 胶囊、侧栏「演练考核」亮起绿色呼吸点；教员切到大屏或一次接线图查看某组时，把鼠标悬停或点开顶栏演练胶囊即可展开速览浮层，直接原地切换巡视其他小组的模型，不用反复切回演练页。</li>
          <li><strong>并发安全开考与无损收卷</strong>：开考时后台并发拉起未运行的模型子服务、按权威曲线网格安全注入极端天气与设备故障（保留教员原有手工故障）；正在演练的模型禁止误删；到时自动收卷或由教员经高危确认框收卷后，只精准清理本场考题注入的故障。</li>
          <li><strong>四项量化自动评分（百分制）</strong>：默认按<strong>恢复供电耗时（30 分，支持多次失电累加）</strong>、<strong>越限次数（25 分，自动过滤普通遥控拒绝噪点）</strong>、<strong>弃风弃光率（25 分）</strong>和<strong>耗油量（20 分）</strong>四项分别按阈值扣分并折算等级（A/B/C/D），界面支持中/英/俄三语与全 14 套深浅主题无缝切换。</li>
        </ul>
      </article>

      <!-- 第 6 章：学员端 11 项功能详解 -->
      <article id="ch6" class="chapter-card">
        <h2><span class="chapter-num">CH 06</span>学员端（调控台 :18720）11 项功能详解</h2>

        <h3 id="sec6-1">6.1 大屏主画面与联调诊断</h3>
        <p>
          <strong>干什么用：</strong>学员端首页，盯全站同步过来的发电、负荷、储能、氢能状态，以及和教员端连得稳不稳。
        </p>
        {fig_trn_01}
        <p>如果怀疑没收到新数据，直接点左上角连接状态字样（如「接收中」），会弹出<strong>「系统联调诊断」</strong>窗口，里面写清楚了连的是哪个教员地址、延迟多少毫秒、收了多少帧、有没有报错。</p>

        <h3 id="sec6-2">6.2 能流总览</h3>
        <p>
          <strong>干什么用：</strong>以同样的交直流+氢能能流图实时看现场情况；右边标着「教员数据」显示同步到的风速、光照、气温和负荷，最底下两张标签页分别看「最新交互事件」和「当前有效/排队指令」。
        </p>
        {fig_trn_02}

        <h3 id="sec6-3">6.3 电网模型与模型初始化</h3>
        <p>
          <strong>干什么用：</strong>管理学员本地模型，并把教员端的模型定义和接线图拉过来对齐。
        </p>
        {fig_trn_03}
        <div class="callout is-warn">
          <strong>新手最容易漏的一步：</strong>点「启动接收」之前，务必先选好本地模型，再点一次<strong>「模型初始化」</strong>并填入教员模型子服务地址（如 <code>http://127.0.0.1:18711</code>）。初始化会覆盖当前选中学员模型的定义，请先确认没选错模型。
        </div>

        <h3 id="sec6-4">6.4 接线图</h3>
        <p>
          <strong>干什么用：</strong>同步查看一次接线图、开关分合位置和现场量测数值，支持搜设备定位、缩放和平移，方便判断哪条支路带电、哪个开关合着。
        </p>
        {fig_trn_04}

        <h3 id="sec6-5">6.5 曲线显示（只读）</h3>
        <p>
          <strong>干什么用：</strong>以只读方式查看同步下来的五尺度风速、光照、气温和负荷曲线，方便提前看看后面几个小时有没有大风或晚高峰，好提前安排储能充放电。
        </p>
        {fig_trn_05}

        <h3 id="sec6-6">6.6 实时量测</h3>
        <p>
          <strong>干什么用：</strong>查同步到的所有现场可观测测点，点任意一行在底下画历史跟踪曲线。这里会自动屏蔽教员端内部真值，确保演练条件和真实调度室一致。
        </p>
        {fig_trn_06}

        <h3 id="sec6-7">6.7 控制指令与回执曲线</h3>
        <p>
          <strong>干什么用：</strong>手动给教员端发遥控（开关/启停）或遥调（改功率目标）指令，并盯着看现场到底跟没跟上。
        </p>
        {fig_trn_07}
        <p>顶上可以筛选「人工指令」或「自动指令」（新能源自动控制发出去的也在里面）。点某条可控点后弹窗填数值确认下发，底下「指令跟踪曲线」会把<strong>你发的控制值</strong>和<strong>现场实际值</strong>画在一张图上对照。</p>

        <h3 id="sec6-8">6.8 新能源控制（重点功能）</h3>
        <p>
          <strong>干什么用：</strong>学员端最核心的自动调度界面。系统会根据当前同步到的量测和电网拓扑，自动算出风电、光伏、跟网储能、平衡储能、柴发、变流器和氢能设备各自该发（或吃）多少功率，既能单次试算，也能闭环自动连续发指令。
        </p>
        {fig_trn_08}
        <div class="feature-grid">
          <div class="feature-card">
            <h4>左上：参数配置与开关</h4>
            <p><strong>开环</strong>＝只算方案、不往教员端发指令（适合先验算）；<strong>闭环</strong>＝算完自动发遥调/遥控指令。点「单次计算」跑一轮，点「启动实时控制」按周期一直跑；点「控制参数」可改储能目标 SOC、柴发保底、氢能启停门槛等。</p>
          </div>
          <div class="feature-card">
            <h4>右上：控制策略表</h4>
            <p>按交流风电、直流风电、光伏、跟网储能、平衡储能、柴发、变流器、氢能分标签列出每台设备的控制状态（如 <code>可控-拓扑岛优化</code>）、当前功率、可用上限和算出来的目标值。</p>
          </div>
          <div class="feature-card">
            <h4>左下：统计指标 · 曲线（一行同选）</h4>
            <p>分「交流 / 直流 / 氢能 / 系统」四类显示实时值和目标值。每行最前面只有 <strong>1 个复选框</strong>，勾上它就会在右边图里<strong>同时画出实时值（实线）和目标值（虚线）</strong>，取消就同时去掉；上面还能搜名字、只看已选、一键清空或全选。</p>
          </div>
          <div class="feature-card">
            <h4>右下：宽幅趋势图、日志与统计</h4>
            <p>画布左右双纵轴支持同时叠画 kW、%、MPa、Nm³/h、m/s 等不同单位的曲线，能调时间窗口、翻页看历史、点图例单独藏某条线，还能导出 CSV 和 PNG；旁边两个页签可看控制日志和统计汇总。</p>
          </div>
        </div>

        <h3 id="sec6-9">6.9 参数配置</h3>
        <p>
          <strong>干什么用：</strong>修改学员端本地运行参数和网页刷新参数，以及核对和撤回本地做过的手工定义修改。
        </p>
        {fig_trn_09}

        <h3 id="sec6-10">6.10 运行日志</h3>
        <p>
          <strong>干什么用：</strong>按时间倒序记下学员端每一次数据接收、模型初始化、手工下发、教员回执和自动调控动作，方便事后复盘。
        </p>
        {fig_trn_10}

        <h3 id="sec6-11">6.11 演练考核（自动发现、一键接入与双端实时联调）</h3>
        <p>
          <strong>干什么用：</strong>学员端的“考场大厅与实时成绩看板”。只要教员端一开考，学员端不管停在哪个页面都会自动收到通知并点亮顶栏胶囊，不用手工去查端口号或填复杂连接参数，选中自己的小组点一下即可连上对应教员模型直接投入应急处置。
        </p>
        {fig_trn_11}
        <ul>
          <li><strong>自动发现与一键接入演练</strong>：默认监听同机或局域网教员台地址（输入框自带历史地址下拉联想，且后台做了本机/内网白名单安全校验防非法地址）。发现教员开考后，顶栏模型胶囊旁会亮起琥珀色「待接入」提示、侧栏「演练考核」亮起橙色角标；进入本页选好所属小组点<strong>「一键接入演练」</strong>，后台自动完成连接预检、拉取并对齐教员模型初始化、启动实时接收，并在接入异常时自动回滚保住原有会话；接入成功后顶栏切换为绿色 <code>演练中 · 当前得分 · 剩余时长</code> 胶囊。</li>
          <li><strong>调控页快捷联动与闭环实时上报</strong>：页面顶部提供「大屏主画面 / 接线图 / 控制指令 / 新能源控制」四个快捷入口，当在「新能源控制」开启实时闭环控制后，「新能源控制」按钮上的状态圆点自动亮绿、徽标切为<code>已联调 · 新能源闭环</code>，同时学员端后台线程会异步把接收态、开/闭环模式和指令计数实时上报给教员台。</li>
          <li><strong>零切页跨页速览浮层</strong>：学员在大屏、接线图或新能源控制页专心调参时，无需切回「演练考核」，只需悬停或点开顶栏绿色演练胶囊，即可在速览浮层里随时一眼扫完当前考题气象/故障与本组四项考核得分。</li>
          <li><strong>实时四维进度条、详情弹窗与成绩单导出</strong>：页面上半部实时展示本组四项考核维度（恢复供电耗时、越限次数、弃风弃光率、耗油量）的彩色进度条与综合评定；下半部展示同场所有小组实时排名与历次场次切换，点任意小组「详情」弹出完整得分卡片与告警记录，并可直接导出 <strong>CSV</strong> 或打开 <strong>可打印 HTML 成绩单</strong> 留存复盘。</li>
        </ul>
      </article>

      <!-- 第 7 章：9 个手把手实操示例 -->
      <article id="ch7" class="chapter-card">
        <h2><span class="chapter-num">CH 07</span>9 个手把手实操示例</h2>
        <p>光看功能说明不如亲手操作一遍。下面按从易到难排了 9 个真实演练示例，照着步骤一步步点就行。</p>

        <div id="tut1" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 1：起教员端并跑通「日仿真」</h3>
            <span class="tutorial-tag">新手第一课 · 3 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>把教员端跑起来，启动一个模型子服务，调成 60 倍速日仿真，确认全站数字都在动。</div>
          <ol class="step-list">
            <li>在 PowerShell 里敲 <code>.\\simulator\\start.ps1</code>，等提示启动成功后，浏览器打开 <code>http://127.0.0.1:18710/</code>。</li>
            <li>点顶栏左上角的模型胶囊 → 点<strong>「模型管理」</strong>，在列表里找到 <code>IEEE118</code> 或 <code>秦岭站</code>，点它后面的<strong>「启动」</strong>，等状态变成绿色「运行中」，记下端口（比如 <code>127.0.0.1:18711</code>）。</li>
            <li>把仿真模式选为<strong>「日仿真」</strong>（1 分钟一步，一共 1440 步）。</li>
            <li>鼠标移到顶栏时钟（<code>00:00:00 · x1</code>），多点几次加速（<code>&gt;&gt;</code>）调到 <code>x60</code>，再点<strong>「启动（▶）」</strong>；如果想一帧一帧慢慢看，就点「暂停」再点「单步」。</li>
            <li>点左侧「能流总览」和「接线图」，看看风电、光伏、储能和线路潮流是不是都在跟着时钟跳动。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>能流总览顶部显示绿色「运行中」，有效量测满点（如 <code>810/810</code>），底部「最新运行事件」不断刷出 <code>潮流计算 · 完成</code>。
          </div>
          {fig_op_7_1}
        </div>

        <div id="tut2" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 2：学员端拉模型并连上教员端</h3>
            <span class="tutorial-tag">双端联调 · 3 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>前提：</strong>示例 1 里教员端的模型子服务正在运行（比如 <code>http://127.0.0.1:18711</code>）。</div>
          <ol class="step-list">
            <li>在 PowerShell 里敲 <code>.\\trainee\\start.ps1</code>，浏览器打开 <code>http://127.0.0.1:18720/</code>。</li>
            <li>打开顶栏左上角模型胶囊，先选好一个本地模型（如 <code>新模型</code>，注意后面初始化会覆盖它）。</li>
            <li>点<strong>「模型初始化」</strong>，输入教员模型子服务地址 <code>http://127.0.0.1:18711</code>（或者在下拉发现列表里直接选），确认执行。</li>
            <li>提示初始化完成后，点<strong>「启动接收」</strong>，看到顶栏变成绿色「接收中」就连通了。</li>
            <li>切到学员端「能流总览」和「接线图」，对照教员端看看时间、风速、负荷是不是一模一样。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>学员端时钟跟着教员端走，能流总览底下的「最新交互事件」持续显示 <code>实时交互 · 接收成功</code>，左上角联调诊断延迟在几十毫秒以内。
          </div>
          {fig_op_7_2}
        </div>

        <div id="tut3" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 3：给系统来一场「暴风雪」和「极夜」</h3>
            <span class="tutorial-tag">极端天气 · 5 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>体验南极极端天气突然来袭时，风机切出、光伏归零、储能低温降容和柴发顶上的全过程。</div>
          <ol class="step-list">
            <li>在教员端打开<strong>「大屏主画面」</strong>，保持仿真运行。</li>
            <li>在左侧「极地气象」框右上角点<strong>「工况注入」</strong>。</li>
            <li>选预设<strong>「暴风雪切出」</strong>，持续时长选 <code>1 小时</code>，点<strong>「立即注入」</strong>。</li>
            <li>盯着大屏看：风速飙升后风电小标签变成 <code>高风切出</code>，风电出力直接归 0，构网储能和柴油发电立刻把缺口顶上。</li>
            <li>过半分钟再点一次「工况注入」，改选<strong>「极夜极寒静风」</strong>，可以看到光伏变成 <code>极夜归零</code>、储能提示 <code>极寒降容</code>，同时运行日志记下告警信息。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>大屏上的天气数值、耦合标签和源荷曲线马上出现台阶式变化；如果学员端开着接收，学员端「新能源控制」里的实时风速和最大可发上限也会同步变化。
          </div>
          {fig_op_7_3}
        </div>

        <div id="tut4" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 4：新能源控制先开环试算，确认没问题再切闭环</h3>
            <span class="tutorial-tag">核心实操 · 8 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>前提：</strong>学员端已连上教员端并处于「接收中」。</div>
          <ol class="step-list">
            <li>在学员端左侧进入<strong>「运行控制 → 新能源控制」</strong>（对应图 6-8）。</li>
            <li><strong>先开环试算：</strong>保持左上控制方式为<strong>「开环」</strong>，点「控制参数」看一眼储能 SOC 上下限和柴发保底设置，然后点<strong>「单次计算」</strong>。</li>
            <li>在右上「控制策略」里切几个设备标签（交流风电、直流风电、跟网储能、平衡储能），检查算出来的目标功率合不合理、有没有越界。</li>
            <li><strong>勾选对比曲线：</strong>在左下「统计指标 · 曲线」里，勾选「新能源 (kW)」「储能 (kW)」「柴发 (kW)」行首的复选框——勾一个框，右边画布上会同时多出一条实线（实时值）和一条虚线（目标值）。</li>
            <li><strong>切闭环自动控：</strong>确认策略靠谱后，把控制方式切到<strong>「闭环」</strong>，点<strong>「启动实时控制」</strong>，软件就会自动按周期给教员端发指令。</li>
            <li>看着右边画布里各设备的实线往虚线靠拢；需要写报告时，点画布右上角<strong>「CSV」</strong>导数据、点<strong>「PNG」</strong>存图。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>开环时教员端不受影响；切闭环后，教员端「当前控制指令」和学员端「控制指令」里出现自动指令记录，趋势图上实线紧跟着虚线走。
          </div>
          {fig_op_7_4}
        </div>

        <div id="tut5" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 5：大风天制氢存起来、无风天烧氢顶负荷</h3>
            <span class="tutorial-tag">电氢配合 · 6 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>观察绿电富余时电解槽怎么把电变成氢存进储氢罐，以及缺电时燃料电池怎么把氢变回电。</div>
          <ol class="step-list">
            <li>在教员端「大屏主画面 → 工况注入」注入<strong>「寒潮强风高发」</strong>，让风机大发，总发电远超当前负荷。</li>
            <li>在学员端「新能源控制」保持<strong>闭环实时控制</strong>运行，把左下「统计指标 · 曲线」切到<strong>「氢能」</strong>页签，勾选「电制氢功率 (kW)」「产氢流量 (Nm³/h)」「储氢罐压力 (MPa)」「储氢罐SOC (%)」。</li>
            <li>等电池充到较高 SOC 后，就能看到电解槽自动投入吃掉富余绿电，右侧双纵轴图上功率、产氢流量和储氢压力一起往上走。</li>
            <li>接着在教员端改注<strong>「极夜极寒静风」</strong>切断风光出力，在学员端「氢能」页签再勾上「燃料电池功率 (kW)」和「耗氢流量 (Nm³/h)」。</li>
            <li>看着电池 SOC 降下来后燃料电池自动顶上发电，储氢压力缓慢下降并在压力下限附近受保护停机。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>教员端能流图中间的氢能三件套与学员端氢能曲线完整走出“富余制氢 → 缺电发电”的过程，储氢罐压力始终没跌破下限保护值。
          </div>
          {fig_op_7_5}
        </div>

        <div id="tut6" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 6：手动设故障、发遥调并看曲线跟踪</h3>
            <span class="tutorial-tag">故障处置 · 5 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>练习从发现异常、接线图定位到手动发遥调补救的完整过程。</div>
          <ol class="step-list">
            <li>在教员端进入<strong>「模型系统 → 电网模型 → 故障与模式」</strong>，在「设备故障」里选中一台在运风机（如 <code>交流风力发电机-24</code>），给它设一个停机故障。</li>
            <li>切去<strong>「接线图」</strong>，在顶部搜这个设备名定位过去，确认它出力已经掉到 0，缺口由构网储能或柴发接过去了。</li>
            <li>去<strong>「实时量测」</strong>点该风机的有功测点，看底部曲线明显往下掉了一个台阶。</li>
            <li>换到学员端进入<strong>「控制指令 → 遥调」</strong>，选一台可调的柴发、储能或负荷点，点「调值」打开遥调操作弹窗输入新的目标值（例如 <code>40 kW</code>）确认下发。</li>
            <li>在底部「指令跟踪曲线」里看实际值追上控制值；演练完记得回教员端「电网模型 → 故障与模式」把刚才设的故障清掉。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>故障设置与清除都在下一步仿真生效并记入日志；学员端弹窗提示「接收完成，遥调生效」，曲线上能看到清晰响应。
          </div>
          {fig_op_7_6_sim}
          {fig_op_7_6_trn}
        </div>

        <div id="tut7" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 7：克隆模型改参数、改错了撤回与打包迁移</h3>
            <span class="tutorial-tag">模型维护 · 5 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>学会安全改模型的正确姿势——先克隆备份，再改参，改乱了能撤回，改好了能打包带走。</div>
          <ol class="step-list">
            <li>在教员端顶栏打开<strong>「模型管理」</strong>，先对原模型（如 <code>秦岭站</code>）点<strong>「克隆」</strong>，起个新名字（比如 <code>秦岭站_测试</code>），不要直接动原始基线。</li>
            <li>切到新克隆的模型，进<strong>「电网模型」</strong>，在左边挑出储能设备，直接点表格里的额定功率或初始 SOC 单元格改个值，回车保存。</li>
            <li>进<strong>「参数配置」</strong>，调整仿真或 Web 参数后可随时点<strong>「撤销修改」</strong>或<strong>「恢复默认」</strong>；人工模型定义变更也可在审计表里勾选还原。</li>
            <li>要把这个改好的模型拷给另一台电脑时，在模型管理里点<strong>「导出定义」</strong>存成一个包；到另一台电脑点「新建模型 / 导入定义」传上去即可，导入前会自动帮你检查文件有没有语法错误。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>原模型丝毫不受影响，测试模型改参即时生效、撤回准确无误，导出的定义包重新导入可以通过预检并正常跑潮流。
          </div>
          {fig_op_7_7}
        </div>

        <div id="tut8" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 8：开 IEC 104 通道对接外部 SCADA 主站</h3>
            <span class="tutorial-tag">协议联调 · 6 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>起一个模型的 104 从站通道，核对点号，让外部 104 测试工具或真实 SCADA 主站连进来读写。</div>
          <ol class="step-list">
            <li>确认教员端目标模型（如 <code>IEEE118</code>）已经启动，点左侧<strong>「模型系统 → IEC 104 联动」</strong>（对应图 5-10）。</li>
            <li>在「服务与进程」里确认它绑定的是 <code>IEEE118 · RTU 2 · 127.0.0.1:2406</code>，点<strong>「启动通道」</strong>，等状态变绿并出现 PID。</li>
            <li>点「四遥点表」切 YC / YX / YK / YT 看信息体地址和设备测点对应关系，如果需要把点表交给外面的 SCADA 建库，直接点<strong>「导出 CSV / E 文件」</strong>。</li>
            <li>打开外部 104 主站测试工具，填入 IP <code>127.0.0.1</code>、端口 <code>2406</code>、公共地址 <code>2</code>，发起连接并点一次总召唤。</li>
            <li>切回教员端 104 页面：「客户端连接监控」里能看到刚刚连进来的客户端 IP，<code>RX / TX</code> 帧数持续上涨；去「通信日志」能看到总召回复和遥测变化上送记录。</li>
            <li>此时在顶栏把教员模型切到 <code>秦岭站</code>，104 页面会自动跟着切到 <code>秦岭站 · RTU 1 · 2405</code>，互不串扰。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>外部 104 工具总召能拿到全站遥测和遥信；外部发过来的遥控/遥调会转进对应仿真模型执行，并在下一步通过遥测变化回报给主站。
          </div>
          {fig_op_7_8}
        </div>

        <div id="tut9" class="tutorial-box">
          <div class="tutorial-head">
            <h3 class="tutorial-title" style="margin:0;border:0;padding:0;">示例 9：教员端与学员端双端联动分组演练、自动打分并导出成绩单</h3>
            <span class="tutorial-tag">双端联调考核 · 6 分钟</span>
          </div>
          <div class="tutorial-meta"><strong>目标：</strong>教员用一套故障考题同时考多个学员小组，学员端自动发现并一键接入投入闭环/手动调控，教员台实时监测在线闭环状态与四项指标，收卷后自动排名并导出成绩单存档。</div>
          <ol class="step-list">
            <li>在教员端左侧点<strong>「运行控制 → 演练考核」</strong>（对应图 5-11），切到<strong>「分组与考题」</strong>：左侧确认或新建参演小组（需多组互不干扰时可一键克隆独立隔离模型），右侧选择内置考题或套用「工况预设」快速自定义极端气象与故障考题。</li>
            <li>切回<strong>「演练监控与开考」</strong>，选好考题、设好考核时长并勾选参演小组（支持全选/清空），点击<strong>「一键开考」</strong>；后台并发拉起模型子服务、按曲线网格安全注入极端天气与设备故障并开始计时采样，顶栏亮起绿色 <code>演练中</code> 胶囊。</li>
            <li>各组学员打开学员端（<code>:18720</code>）看到顶栏琥珀色「待接入」提醒后进入<strong>「运行控制 → 演练考核」</strong>（对应图 6-11），选中自己所属小组点<strong>「一键接入演练」</strong>，系统自动完成模型初始化与实时接收，顶栏切换为绿色运行态胶囊。</li>
            <li>学员点击演练页快捷按钮跳到<strong>「接线图 / 控制指令 / 新能源控制」</strong>开展应急处置（例如切闭环并点击「启动实时控制」自动稳压降弃电、压低柴发油耗）；教员端监控表的「学员联调」列随即实时亮起绿色<strong><code>在线 · 闭环</code></strong>与递增指令计数，且教员在大屏或接线图页可直接通过顶栏速览浮层原地切组巡视。</li>
            <li>考核到时自动收卷，或由教员点击红色<strong>「收卷评分」</strong>并在高危确认框内确认结束；后台只清理考题注入故障（保留教员原有手工故障）并锁定成绩。</li>
            <li>在教员端<strong>「成绩单与排行」</strong>或学员端<strong>「同场排行与演练成绩单」</strong>中点击「详情」查看四项评分进度与告警记录，并点击<strong>「导出 CSV」</strong>或<strong>「打印成绩单」</strong>下载 A4 可打印 HTML 成绩单存档复盘。</li>
          </ol>
          <div class="expected-box">
            <strong>做到什么算成功：</strong>开考后学员端自动发现并一键接入，开启闭环控制后教员端实时显示绿色「在线 · 闭环」与指令数；双端四项考核指标实时同步刷新；收卷后成绩单页自动归档排名，CSV 和 HTML 成绩单都能正常下载打开。
          </div>
          {fig_op_7_9_sim}
          {fig_op_7_9_trn}
        </div>
      </article>

      <!-- 第 8 章：常见问题排查、MCP 接入与速查表 -->
      <article id="ch8" class="chapter-card">
        <h2><span class="chapter-num">CH 08</span>常见问题排查、MCP 接入与速查表</h2>

        <h3 id="sec8-1">8.1 遇到问题怎么查（FAQ）</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th style="width:24%;">常见状况</th><th style="width:30%;">多半是什么原因</th><th>怎么解决</th></tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>起 <code>start.ps1</code> 报端口被占</strong></td>
                <td>别的程序占了 <code>18710</code> 或 <code>18720</code>。</td>
                <td>跑 <code>netstat -ano | findstr 18710</code> 看看是谁占着；或者直接改 <code>startup.json</code> 换个端口。</td>
              </tr>
              <tr>
                <td><strong>教员端页面上全是 <code>--</code></strong></td>
                <td>当前选中的模型子服务还没起，或者时钟一步都没走过。</td>
                <td>点顶栏「模型管理」把当前模型启动，再点时钟「单步」或「启动」。</td>
              </tr>
              <tr>
                <td><strong>学员端点「启动接收」收不到数</strong></td>
                <td>还没做「模型初始化」，或者教员端对应的模型子服务停了。</td>
                <td>先看教员端模型是不是绿色「运行中」，记住它的端口号，回到学员端先点「模型初始化」，再点「启动接收」。</td>
              </tr>
              <tr>
                <td><strong>顶栏冒出红底「潮流异常」</strong></td>
                <td>参数改过头、负荷太大或者设了极端故障，潮流没算收敛或电压越限了。</td>
                <td>把鼠标放红徽标上看 Top-3 异常设备并点击直达接线图；或者去「运行日志」勾上「仅看告警」看具体报错。</td>
              </tr>
              <tr>
                <td><strong>新能源控制勾了一行但看不到虚线</strong></td>
                <td>SOC、最大可发、负荷、天气这些指标本来就只有实时值；或者还没点过「单次计算」，目标值还是 <code>--</code>。</td>
                <td>先点一下「单次计算」或开启「实时控制」算出目标值；有实时和目标两列的行，勾一个框就会实线虚线一起出来。</td>
              </tr>
              <tr>
                <td><strong>外部 104 工具连不上</strong></td>
                <td>对应模型的 104 通道没启动，或者端口号/公共地址填错了。</td>
                <td>去教员端「IEC 104 联动」看通道是不是绿色「运行中」，核对端口（如 2405/2406）和公共地址；改完通道参数要重启一下通道才生效。</td>
              </tr>
            </tbody>
          </table>
        </div>

        <h3 id="sec8-2">8.2 常用 HTTP 接口速查</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>在哪一端</th><th>接口</th><th>用途</th></tr>
            </thead>
            <tbody>
              <tr><td>双端通用</td><td><code>GET /manual</code></td><td>在线打开本软件说明书</td></tr>
              <tr><td>双端通用</td><td><code>GET /manual/download/html</code></td><td>直接下载离线版 HTML 说明书</td></tr>
              <tr><td>双端通用</td><td><code>GET /manual/download/pdf</code></td><td>直接下载 PDF 版说明书</td></tr>
              <tr><td>双端通用</td><td><code>GET /api/health</code></td><td>检查服务活没活着</td></tr>
              <tr><td>双端通用</td><td><code>GET / POST /api/ai/config</code></td><td>读取/保存脱敏 DeepSeek 配置、审批策略、并发态与一键连通测试</td></tr>
              <tr><td>双端通用</td><td><code>POST /api/ai/chat</code> / <code>/api/ai/approve</code></td><td>发起 DeepSeek + Harness 多轮对话（支持 <code>client_id</code> 多人隔离与 <code>markdown/html</code> 格式）或审批高危控机</td></tr>
              <tr><td>双端通用</td><td><code>POST /api/ai/steer</code> / <code>/api/ai/cancel</code> / <code>/api/ai/sessions/reset</code></td><td>向本人正在运行的任务实时插入补充指令、精准中止任务或重置独立会话（跨人严格 403 隔离）</td></tr>
              <tr><td>教员端</td><td><code>GET /api/models</code></td><td>查所有模型列表、端口和运行状态</td></tr>
              <tr><td>教员端</td><td><code>POST /api/simulator-services/start</code></td><td>启动某个模型子服务（如 <code>{{"model": "IEEE118"}}</code>）</td></tr>
              <tr><td>教员端</td><td><code>GET /api/simulator104/service</code></td><td>查当前模型绑定的 IEC 104 通道与进程状态</td></tr>
              <tr><td>教员端</td><td><code>GET /api/drills/overview</code></td><td>查演练考题库、分组在线联调态、活跃场次与历史成绩单</td></tr>
              <tr><td>教员端</td><td><code>POST /api/drills/sessions/start</code></td><td>一键并发拉起模型并启动多学员分组演练与自动打分</td></tr>
              <tr><td>教员端</td><td><code>POST /api/drills/sessions/&lt;id&gt;/finish</code></td><td>手动收卷评分、清理考题注入故障并归档成绩单</td></tr>
              <tr><td>教员端</td><td><code>GET /api/drills/sessions/&lt;id&gt;/report?format=html</code></td><td>导出某场演练的可打印 HTML 成绩单（<code>format=csv</code> 导 CSV）</td></tr>
              <tr><td>模型子服务</td><td><code>GET /api/snapshot</code></td><td>拉一帧仿真快照（支持 <code>lite=1</code> 精简采样模式）</td></tr>
              <tr><td>模型子服务</td><td><code>POST /api/clock</code> / <code>/api/step</code></td><td>启动/暂停/变速时钟，或手动走一步</td></tr>
              <tr><td>学员端</td><td><code>POST /api/trainee/model-initialize</code></td><td>连教员模型子服务并初始化覆盖本地模型</td></tr>
              <tr><td>学员端</td><td><code>POST /api/trainee/receive</code></td><td>启动或停止接收教员端实时数据</td></tr>
              <tr><td>学员端</td><td><code>POST /api/trainee/renewable-control</code></td><td>触发新能源单次计算、启停实时控制或改控制参数</td></tr>
              <tr><td>学员端</td><td><code>GET /api/trainee/drills/status</code></td><td>发现教员端演练场次并异步上报本机在线/闭环遥测心跳</td></tr>
              <tr><td>学员端</td><td><code>POST /api/trainee/drills/join</code></td><td>按选定小组一键完成模型初始化与实时数据接收接入</td></tr>
              <tr><td>学员端</td><td><code>GET /api/trainee/drills/report?session_id=&lt;id&gt;&amp;format=html</code></td><td>学员端代理导出当前或历史场次 HTML / CSV 成绩单</td></tr>
            </tbody>
          </table>
        </div>

        <h3 id="sec8-3">8.3 常用键盘快捷键</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>按键</th><th>什么时候有效</th><th>干什么用</th></tr>
            </thead>
            <tbody>
              <tr><td><code>Ctrl + K</code> / <code>⌘ + K</code></td><td>任意页面</td><td>打开快捷搜索框（跳页面、找设备、切皮肤/语言、下说明书）</td></tr>
              <tr><td><code>Ctrl + I</code> / <code>⌘ + I</code></td><td>任意页面</td><td>一键展开或收起右侧「AI 助手工作台（DeepSeek + Harness V3）」</td></tr>
              <tr><td><code>↑</code> / <code>↓</code></td><td>AI 工作台输入框首行</td><td>快速翻阅当前端历史指令（自动保留当前编辑草稿）</td></tr>
              <tr><td><code>Alt + 1</code> ~ <code>Alt + 0</code></td><td>任意页面</td><td>直接切左侧菜单第 1 到第 10 个页面</td></tr>
              <tr><td><code>Alt + ↑</code> / <code>Alt + ↓</code></td><td>光标在左侧菜单项上</td><td>上下调当前菜单项的排序并自动保存</td></tr>
              <tr><td><code>?</code></td><td>不在输入框打字时</td><td>弹出快捷键速查表</td></tr>
              <tr><td><code>F</code> 或 <code>0</code></td><td>接线图页面</td><td>把接线图一键居中铺满</td></tr>
              <tr><td><code>Esc</code></td><td>有弹窗或全屏时</td><td>关弹窗、关浮出菜单或退出全屏</td></tr>
            </tbody>
          </table>
        </div>
        {fig_op_8_3}

        <h3 id="sec8-4">8.4 AI 接入与 MCP 服务（Streamable HTTP）</h3>
        <p>
          <strong>干什么用：</strong>系统内置独立封装的 <code>mcp_server/</code> 包，基于官方 Python <code>mcp</code> SDK（<code>FastMCP</code>）把教员端模拟台、各电网模型子服务、多学员分组演练、学员端新能源闭环控制及 IEC 104 联动全部封装成标准 <strong>Model Context Protocol（MCP）</strong> 服务，让大模型或 AI 智能体可以直接做运行巡检、故障出题、自动演练与闭环辅助调度。
        </p>
        <div class="feature-grid">
          <div class="feature-card">
            <h4>统一 Streamable HTTP 传输</h4>
            <p>默认启动监听 <code>127.0.0.1:18730</code>，同时开放 <code>POST /mcp</code> 与兼容别名 <code>POST /api/mcp</code>，并提供 <code>GET /health</code> 探活；也支持 <code>--transport stdio</code>、<code>--stateless</code> 与 <code>--json-response</code> 参数。</p>
          </div>
          <div class="feature-card">
            <h4>标准协议能力全覆盖</h4>
            <p>完整支持 <code>initialize</code>、<code>tools/list</code>、<code>tools/call</code>、<code>resources/list</code>、<code>resources/read</code>（4 个 <code>polar://</code> 只读资源）及 <code>prompts/list</code>、<code>prompts/get</code>（3 个业务编排模板）。</p>
          </div>
          <div class="feature-card">
            <h4>四模块统一前缀命名</h4>
            <p>全部 <strong>33 个工具</strong>按模块清晰前缀命名：<code>polar_sim_*</code>（15 个）、<code>polar_drill_*</code>（8 个）、<code>polar_trainee_*</code>（8 个）、<code>polar_scada104_*</code>（2 个），天然避免多服务聚合时的工具重名冲突。</p>
          </div>
          <div class="feature-card">
            <h4>严格读写分离与高危标注</h4>
            <p>每个工具均附带标准 MCP <code>ToolAnnotations</code>（<code>readOnlyHint</code> / <code>destructiveHint</code> / <code>idempotentHint</code>）、<code>meta.requires_confirmation</code> 及描述前缀（<code>[只读]</code>、<code>[写操作]</code>、<code>[高危控机]</code>、<code>[高危写操作]</code>、<code>[高危删除]</code>），方便 AI 网关对控机和删除操作做审批拦截。</p>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr><th style="width:18%;">模块前缀</th><th style="width:16%;">工具数</th><th style="width:32%;">代表只读工具（<code>readOnlyHint=true</code>）</th><th>代表写/高危控机工具（<code>destructiveHint=true</code>）</th></tr>
            </thead>
            <tbody>
              <tr>
                <td><code>polar_sim_*</code></td>
                <td>15 个（8 只读 / 7 写控）</td>
                <td><code>polar_sim_health_overview</code>、<code>polar_sim_list_models</code>、<code>polar_sim_get_snapshot</code>、<code>polar_sim_query_measurements</code>、<code>polar_sim_get_logs</code></td>
                <td><code>polar_sim_control_service</code>、<code>polar_sim_control_clock</code>、<code>polar_sim_set_faults</code>、<code>polar_sim_execute_controls</code>、<code>polar_sim_delete_model</code></td>
              </tr>
              <tr>
                <td><code>polar_drill_*</code></td>
                <td>8 个（3 只读 / 5 写控）</td>
                <td><code>polar_drill_get_overview</code>、<code>polar_drill_sample_session</code>、<code>polar_drill_export_report</code></td>
                <td><code>polar_drill_start_session</code>、<code>polar_drill_finish_session</code>、<code>polar_drill_delete_entity</code>（另含 <code>save_group</code> / <code>save_scenario</code>）</td>
              </tr>
              <tr>
                <td><code>polar_trainee_*</code></td>
                <td>8 个（3 只读 / 5 高危控）</td>
                <td><code>polar_trainee_get_status</code>、<code>polar_trainee_get_renewable_state</code>、<code>polar_trainee_get_drill_status</code></td>
                <td><code>polar_trainee_initialize_model</code>、<code>polar_trainee_set_receive</code>、<code>polar_trainee_send_commands</code>、<code>polar_trainee_control_renewable</code>、<code>polar_trainee_join_drill</code></td>
              </tr>
              <tr>
                <td><code>polar_scada104_*</code></td>
                <td>2 个（1 只读 / 1 高危控）</td>
                <td><code>polar_scada104_get_status</code>（状态 / 四遥点表 / 报文日志）</td>
                <td><code>polar_scada104_control_process</code>（启停或重启模型专属 104 通道进程）</td>
              </tr>
            </tbody>
          </table>
        </div>

        <pre><code># 1. 启动 MCP Streamable HTTP 服务（确保教员端 :18710 和/或学员端 :18720 已运行）
python -X utf8 -m mcp_server

# 2. 自定义端口或连接远端教员/学员地址（兼容 /mcp 与 /api/mcp）
python -X utf8 -m mcp_server --host 127.0.0.1 --port 18730 --simulator-url http://127.0.0.1:18710 --trainee-url http://127.0.0.1:18720

# 3. 运行 MCP 服务全套自动化单元测试（命名规范、高危标注、业务防越界及 /mcp 与 /api/mcp 双路径协议测试）
python -X utf8 -m unittest simulator.tests.test_mcp_server -v</code></pre>

        <div class="callout is-ok">
          <strong>客户端接入模板：</strong>仓库内已提供开箱即用的配置样例 <code>mcp_server/mcp_config.example.json</code> 与完整工具文档 <code>mcp_server/README.md</code>。主流支持 Streamable HTTP 的 AI 客户端直接填入 <code>http://127.0.0.1:18730/mcp</code>（或 <code>/api/mcp</code>）即可发现并调用全部工具与资源。
        </div>
      </article>

      <!-- 第 9 章：新增！项目总结 -->
      <article id="ch9" class="chapter-card">
        <h2><span class="chapter-num">CH 09</span>项目总结</h2>

        <h3 id="sec9-1">9.1 目前已经做成了什么</h3>
        <p>
          经过多轮实际建模、算法调试和现场联调验证，这套极地微电网仿真与智能调控系统已经把最初定下的目标全部跑通落地：
        </p>
        <ul>
          <li><strong>算得真</strong>：不再是简单的功率加减表，而是交直流混合潮流 + 极地气象耦合 + 构网/跟网储能 SOC + 电制氢/储氢/燃料电池联立求解，每一步都能产出 800 多点真实可核对的电气与氢能数据。</li>
          <li><strong>分得清</strong>：教员端按模型起独立子服务，学员端通过网络拉模型、收测点、发指令，严格屏蔽教员内部真值；每个模型对应独立的 IEC 104 RTU 与通道，多模型并行不打架。</li>
          <li><strong>控得住</strong>：学员端新能源控制打通了“开环试算 → 策略核对 → 闭环自动下发 → 实线/虚线同图跟踪”的完整闭环，在暴风雪切出、极夜低光、设备跳闸等恶劣工况下都能自动兜底。</li>
          <li><strong>考得准</strong>：内置「演练考核」引擎，教员可出故障考题、为多学员小组一键克隆隔离模型并同步开考，自动统计恢复供电耗时、越限次数、弃风弃光率和耗油量，直接生成排名和可打印成绩单。</li>
          <li><strong>用得顺</strong>：纯浏览器操作免装客户端，界面高密度不浪费屏幕，侧边栏支持折叠、浮出菜单、拖宽和排序，配齐 14 套皮肤、三语切换以及本手册的在线阅读、标准 A4 直接打印和 HTML/PDF 一键下载。</li>
          <li><strong>AI 接得上、用得顺、扛得住多人并发</strong>：教员端与学员端均内置 DeepSeek + Harness V3 AI 工作台（<code>Ctrl+I</code> 唤起、窗口自由缩放、14 套皮肤与结果 <code>iframe</code> 同步跟随、左侧历史侧栏、独立结果页/宽屏分屏、等候排队/实时插队/中止与高危审批），后端采用 <code>client_id</code> 租户隔离 + 会话级锁 + <code>512</code> 会话池支撑 <strong>50+ 人独立并发零冲突</strong>（已通过 60 并发与 55 HTTP 端到端压测）；同时提供独立 <code>mcp_server/</code> 标准 MCP 服务（Streamable HTTP <code>/mcp</code> 与 <code>/api/mcp</code>，33 项分级工具）与 Python 3.11+ 统一依赖规范。</li>
        </ul>

        <h3 id="sec9-2">9.2 给不同角色的一线使用建议</h3>
        <div class="feature-grid">
          <div class="feature-card">
            <h4>给教员 / 培训讲师</h4>
            <p>上课前先在「模型管理」或「演练考核」里把基线模型克隆成各组演练副本，保留原模型做基线；出极端考题时，既可以用大屏「工况注入」即兴演练，也可以直接在「演练考核」里组卷自动打分并导出成绩单。</p>
          </div>
          <div class="feature-card">
            <h4>给学员 / 算法研发人员</h4>
            <p>调新能源控制参数时，养成<strong>先开环点「单次计算」看策略表、确认没问题再切闭环</strong>的习惯；想分析某类设备跟得准不准，直接在左下表勾一个框把实线和虚线叠在一起看最直观。</p>
          </div>
          <div class="feature-card">
            <h4>给 SCADA / 104 联调测试人员</h4>
            <p>联调前先确认教员端对应模型子服务和 104 通道都是绿色「运行中」；在「四遥点表」导出的 E 文件可以直接交给主站建库；凡是改过端口、IP 或公共地址，记得点一下「重启通道」。</p>
          </div>
          <div class="feature-card">
            <h4>给运维与部署人员</h4>
            <p>平时直接用 <code>start.ps1</code> 后台起服务最省心；如果发现代码更新后浏览器界面还是旧样子，按 <code>Ctrl+Shift+R</code> 强制刷新一次即可；需要离线发文档或打印装订给甲方，直接点顶栏「说明书 → 下载 PDF」。</p>
          </div>
        </div>

        <h3 id="sec9-3">9.3 下一步可以继续打磨的方向</h3>
        <p>结合后续实际科考站运行与培训需求，这套平台还有几块值得继续加深的工作：</p>
        <ul>
          <li><strong>接入更多南极实测气象与负荷年份数据</strong>：把不同年份、不同季节的实测风速、辐照和科考站用电记录整理成标准曲线库，让年度仿真更贴合历史真实情况。</li>
          <li><strong>演练过程录像回放与时间轴复盘</strong>：在现有自动打分基础上，把演练期间的关键操作指令和越限节点挂到时间轴上，考完讲评时可以拖着进度条回放每一分钟发生了什么。</li>
          <li><strong>细化低温热管理与设备老化模型</strong>：进一步把极寒环境下的蓄电池保温能耗、电解槽冷启动预热时间和柴油机启停寿命折损纳入模型，让长期经济性评估更精确。</li>
        </ul>
        <div class="callout is-ok">
          <strong>文档维护说明：</strong>本说明书由仓库内脚本 <code>scripts/build_manual.py</code> 自动生成，按标准 A4 纵向（210mm × 297mm）排版，内含全部 24 张实机截图与 2 张架构图。后续如果软件新增了页面或按钮，只要更新截图和脚本说明并重新跑一遍构建命令，在线 A4 版、HTML 下载版和 A4 PDF 打印版就会同步保持最新。
        </div>
      </article>
    </main>
  </div>

  <!-- 截图放大灯箱 -->
  <div id="shotLightbox" class="lightbox" hidden role="dialog" aria-modal="true" aria-label="截图预览">
    <img id="shotLightboxImg" src="" alt="" />
    <div id="shotLightboxCap" class="lightbox-cap"></div>
  </div>

  <script>
    (function () {{
      const root = document.documentElement;
      try {{
        const saved = localStorage.getItem("polarManualTheme");
        if (saved === "dark" || saved === "light") {{
          root.dataset.readingTheme = saved;
        }} else {{
          const appTheme = localStorage.getItem("polarUiTheme") || "";
          if (/dark|slate|nord|amber|glass|sci-fi/.test(appTheme) && appTheme !== "slate-daylight") {{
            root.dataset.readingTheme = "dark";
          }}
        }}
      }} catch (_e) {{}}

      document.getElementById("readingThemeToggle")?.addEventListener("click", () => {{
        const next = root.dataset.readingTheme === "dark" ? "light" : "dark";
        root.dataset.readingTheme = next;
        try {{ localStorage.setItem("polarManualTheme", next); }} catch (_e) {{}}
      }});

      const layoutBtn = document.getElementById("layoutModeToggle");
      function syncLayoutButton() {{
        const mode = root.dataset.layout === "wide" ? "wide" : "a4";
        if (layoutBtn) {{
          layoutBtn.textContent = mode === "a4" ? "A4 纸张" : "宽屏阅读";
        }}
      }}
      try {{
        const savedLayout = localStorage.getItem("polarManualLayout");
        if (savedLayout === "wide" || savedLayout === "a4") {{
          root.dataset.layout = savedLayout;
        }}
      }} catch (_e) {{}}
      syncLayoutButton();
      layoutBtn?.addEventListener("click", () => {{
        const next = root.dataset.layout === "wide" ? "a4" : "wide";
        root.dataset.layout = next;
        syncLayoutButton();
        try {{ localStorage.setItem("polarManualLayout", next); }} catch (_e) {{}}
      }});

      document.getElementById("printManualBtn")?.addEventListener("click", () => {{
        window.print();
      }});

      const isFileProtocol = window.location.protocol === "file:";
      if (isFileProtocol) {{
        document.querySelectorAll('a[href="/manual/download/html"]').forEach((a) => {{
          a.addEventListener("click", (e) => {{
            e.preventDefault();
            const blob = new Blob(["<!doctype html>\\n" + document.documentElement.outerHTML], {{ type: "text/html;charset=utf-8" }});
            const url = URL.createObjectURL(blob);
            const tmp = document.createElement("a");
            tmp.href = url;
            tmp.download = "极地微电网仿真与智能调控系统-软件说明书.html";
            document.body.appendChild(tmp);
            tmp.click();
            tmp.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
          }});
        }});
        document.querySelectorAll('a[href="/manual/download/pdf"]').forEach((a) => {{
          a.addEventListener("click", (e) => {{
            e.preventDefault();
            window.print();
          }});
        }});
      }}

      const searchInput = document.getElementById("tocSearchInput");
      const tocItems = Array.from(document.querySelectorAll("#tocList li"));
      searchInput?.addEventListener("input", () => {{
        const q = (searchInput.value || "").trim().toLowerCase();
        tocItems.forEach((li) => {{
          const txt = (li.textContent || "").toLowerCase();
          li.hidden = Boolean(q && !txt.includes(q));
        }});
      }});

      const tocLinks = Array.from(document.querySelectorAll("#tocList a[href^='#']"));
      const targets = tocLinks.map((a) => document.querySelector(a.getAttribute("href"))).filter(Boolean);
      if (typeof IntersectionObserver === "function" && targets.length) {{
        const linkById = new Map(tocLinks.map((a) => [a.getAttribute("href").slice(1), a]));
        const io = new IntersectionObserver((entries) => {{
          entries.forEach((entry) => {{
            if (entry.isIntersecting) {{
              tocLinks.forEach((a) => a.classList.remove("is-active"));
              const active = linkById.get(entry.target.id);
              active?.classList.add("is-active");
            }}
          }});
        }}, {{ rootMargin: "-68px 0px -72% 0px", threshold: 0.01 }});
        targets.forEach((el) => io.observe(el));
      }}

      const lb = document.getElementById("shotLightbox");
      const lbImg = document.getElementById("shotLightboxImg");
      const lbCap = document.getElementById("shotLightboxCap");
      document.querySelectorAll(".manual-shot").forEach((img) => {{
        img.addEventListener("click", () => {{
          if (!lb || !lbImg || !lbCap) return;
          lbImg.src = img.src;
          lbImg.alt = img.alt;
          lbCap.textContent = img.dataset.caption || img.alt || "";
          lb.hidden = false;
        }});
      }});
      lb?.addEventListener("click", () => {{ lb.hidden = true; }});
      document.addEventListener("keydown", (e) => {{
        if (e.key === "Escape" && lb && !lb.hidden) lb.hidden = true;
      }});
    }})();
  </script>
</body>
</html>
"""


def find_headless_browser() -> Path:
    """定位本机 Chrome 或 Edge 可执行文件以渲染矢量 PDF。"""
    for candidate in BROWSER_CANDIDATES:
        if candidate.is_file():
            return candidate
    for exe in ("chrome", "msedge", "google-chrome", "chromium"):
        found = shutil.which(exe)
        if found:
            return Path(found)
    raise FileNotFoundError("未找到 Chrome 或 Edge 浏览器，无法生成矢量 PDF。")


def render_pdf_from_html(html_path: Path, pdf_path: Path) -> None:
    """使用 Headless Chrome/Edge 将自包含 HTML 渲染为高清矢量排版 PDF。"""
    browser = find_headless_browser()
    file_url = html_path.resolve().as_uri()
    cmd = [
        str(browser),
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={pdf_path.resolve()}",
        file_url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0 or not pdf_path.is_file() or pdf_path.stat().st_size < 10_000:
        raise RuntimeError(
            f"PDF 渲染失败（rc={proc.returncode}）：{proc.stderr or proc.stdout}"
        )


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import config as _app_config

    parser = argparse.ArgumentParser(description="构建极地微电网仿真与智能调控系统离线 HTML/PDF 软件说明书")
    _app_config.add_workspace_scene_args(parser)
    args = parser.parse_args(argv)
    _app_config.apply_workspace_scene_args(args)

    DOCS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    html_text = build_manual_html()
    HTML_OUT.write_text(html_text, encoding="utf-8")
    print(f"[OK] 已生成离线自包含 HTML 说明书：{HTML_OUT.relative_to(REPO_ROOT)} ({HTML_OUT.stat().st_size // 1024} KB)")
    render_pdf_from_html(HTML_OUT, PDF_OUT)
    print(f"[OK] 已生成高清矢量排版 PDF 说明书：{PDF_OUT.relative_to(REPO_ROOT)} ({PDF_OUT.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
