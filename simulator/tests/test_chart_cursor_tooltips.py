"""模拟器与学员端 5 处 Canvas 曲线游标自适应宽度、名称截断、数值保护与安全钳位回归测试。"""

from __future__ import annotations

import http.server
import html as html_mod
import json
import os
import re
import socketserver
import subprocess
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

JS_FILES = {
    "sim_core": REPO_ROOT / "simulator" / "simu" / "web" / "simulator" / "js" / "01-state-core.js",
    "sim_curves": REPO_ROOT / "simulator" / "simu" / "web" / "simulator" / "js" / "05-curves.js",
    "trainee_core": REPO_ROOT / "trainee" / "simu" / "web" / "trainee" / "js" / "01-state-core.js",
    "trainee_curves": REPO_ROOT / "trainee" / "simu" / "web" / "trainee" / "js" / "05-curves.js",
}

BROWSER_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)


class SimulatorChartCursorTooltipTests(unittest.TestCase):
    """验证教员端与学员端全部 5 处 Canvas 游标框排版与边界钳位。"""

    def test_static_tooltip_contracts_in_all_four_files(self) -> None:
        for key in ("sim_core", "trainee_core"):
            src = JS_FILES[key].read_text(encoding="utf-8")
            self.assertIn("function truncateCanvasText", src)
            self.assertIn("function drawAdaptiveChartTooltipCard", src)
            self.assertIn("Math.max(120 * ratio, plotW - 12 * ratio)", src)
            self.assertIn("const safeMargin = 4 * ratio;", src)

        sim_curves = JS_FILES["sim_curves"].read_text(encoding="utf-8")
        self.assertIn("drawAdaptiveChartTooltipCard", sim_curves)
        self.assertNotIn("ctx.fillText(line.text, tooltipX + 26", sim_curves)

        trainee_curves = JS_FILES["trainee_curves"].read_text(encoding="utf-8")
        self.assertIn("drawAdaptiveChartTooltipCard", trainee_curves)

        trainee_core = JS_FILES["trainee_core"].read_text(encoding="utf-8")
        self.assertNotIn("ctx.measureText(text).width + 18 * ratio", trainee_core)
        self.assertNotIn("textWidth + 16 * ratio + pillPadX", trainee_core)

    def test_browser_canvas_syntax_and_clamping_behavior(self) -> None:
        browser = next((p for p in BROWSER_CANDIDATES if os.path.exists(p)), None)
        if not browser:
            self.skipTest("Chrome/Edge headless browser not available")

        payload = {k: p.read_text(encoding="utf-8") for k, p in JS_FILES.items()}
        html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head><body>
<canvas id="cv" width="420" height="220"></canvas>
<pre id="out"></pre>
<script>
const SRC = {json.dumps(payload, ensure_ascii=False)};
const errs = [];
for (const [k, code] of Object.entries(SRC)) {{
  try {{ new Function(code); }} catch (e) {{ errs.push(k + ': ' + e.message); }}
}}
function extractFn(src, fnName) {{
  const re = new RegExp(`^function\\\\s+${{fnName}}\\\\s*\\\\([\\\\s\\\\S]*?^\\\\}}`, "m");
  const m = re.exec(src);
  if (!m) throw new Error("Missing " + fnName);
  return m[0];
}}
function probeCanvas(prefix, coreKey, curvesKey, curveFn) {{
  const bundle = [
    "const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));",
    "const formatNumber = (v) => Number(v ?? 0).toFixed(2);",
    "const formatMeasurementValue = (v) => Number(v ?? 0).toFixed(2);",
    "const translatePhrase = (s) => s;",
    "const chartThemePalette = () => ({{ cursorLine:'#999', axis:'#999', markerFill:'#fff', tooltipBg:'#111', tooltipBorder:'#444', tooltipTitle:'#fff', tooltipText:'#eee', text:'#ccc', labelBg:'#111', labelBorder:'#444', labelText:'#fff', labelMuted:'#aaa' }});",
    "const canvasLogicalSize = (c) => ({{ width: c.width, height: c.height }});",
    "const isChartSeriesHidden = () => false;",
    "const selectedChartSeriesKey = (k, d) => d;",
    "const chartCursorSnapshot = (list) => ({{ anchorPoint: list[0].points[0], samples: list.map((s) => ({{ series: s, point: s.points[0] }})) }});",
    "const state = {{ chartCursors: {{ demo: {{ visible: true, x: 360 }} }}, curveCursor: {{ visible: true, index: 0, y: 100 }}, curveDisplayCursor: {{ visible: true, index: 0, y: 100 }}, curveSeries: {{ s1: [1234.56] }} }};",
    "const curvePointCount = () => 10; const curveXFromPointIndex = () => 360; const pointMinute = () => 60; const formatCurveTableTime = () => '01:00'; const roundCurveValue = (k, v) => Number(v).toFixed(2); const valueToY = () => 100;",
    "const curveDisplayConfig = () => ({{ pointCount: 10 }}); const curveDisplayXFromPointIndex = () => 360; const curveDisplayPointMinute = () => 60; const formatCurveDisplayTableTime = () => '01:00'; const curveDisplayValueToY = () => 100;",
    extractFn(SRC[coreKey], "truncateCanvasText"),
    extractFn(SRC[coreKey], "drawCanvasTooltipRoundedRect"),
    extractFn(SRC[coreKey], "drawAdaptiveChartTooltipCard"),
    ...(prefix === "trainee" ? [extractFn(SRC[coreKey], "drawInlineChartCursorLabels")] : []),
    extractFn(SRC[coreKey], "drawChartCursor"),
    extractFn(SRC[curvesKey], curveFn),
    `return {{ drawChartCursor, ${{curveFn}} }};`,
  ].join("\\n");
  const api = new Function(bundle)();
  const canvas = document.getElementById("cv");
  const realCtx = canvas.getContext("2d");
  const plot = {{ left: 40, right: 20, top: 20, bottom: 20 }};
  const series = [{{ key: "s1", color: "#f59e0b", label: "超长新能源直流微网负荷母线名称_" + "A".repeat(40), unit: "kW", points: [{{ x: 360, y: 100, value: 1234.56, time: "12:00" }}] }}];

  function capture(drawFn) {{
    const texts = [], boxes = [];
    let b = null;
    const ctx = new Proxy(realCtx, {{
      get(t, p) {{
        if (p === "fillText") return (txt, x, y) => {{ texts.push({{ txt: String(txt), x, align: t.textAlign }}); return t.fillText(txt, x, y); }};
        if (p === "beginPath") return () => {{ b = {{ minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity }}; return t.beginPath(); }};
        if (p === "moveTo" || p === "lineTo") return (x, y) => {{ if (b) {{ b.minX = Math.min(b.minX, x); b.maxX = Math.max(b.maxX, x); b.minY = Math.min(b.minY, y); b.maxY = Math.max(b.maxY, y); }} return t[p](x, y); }};
        if (p === "quadraticCurveTo") return (cx, cy, x, y) => {{ if (b) {{ b.minX = Math.min(b.minX, cx, x); b.maxX = Math.max(b.maxX, cx, x); b.minY = Math.min(b.minY, cy, y); b.maxY = Math.max(b.maxY, cy, y); }} return t.quadraticCurveTo(cx, cy, x, y); }};
        if (p === "fill") return (...a) => {{ if (b && Number.isFinite(b.minX) && (b.maxX - b.minX) >= 30) boxes.push({{ ...b }}); return t.fill(...a); }};
        const v = t[p]; return typeof v === "function" ? v.bind(t) : v;
      }},
      set(t, p, v) {{ t[p] = v; return true; }},
    }});
    drawFn(ctx);
    if (!boxes.length) errs.push(prefix + ": no box drawn");
    for (const bx of boxes) {{
      if (bx.minX < plot.left + 3.5 || bx.maxX > canvas.width - plot.right - 3.5) errs.push(prefix + ": x out of bounds");
      if (bx.minY < plot.top + 3.5 || bx.maxY > canvas.height - plot.bottom - 3.5) errs.push(prefix + ": y out of bounds");
    }}
    if (!texts.some((t) => t.txt === "1234.56 kW" && t.align === "right")) errs.push(prefix + ": value missing or not right-aligned");
    if (!texts.some((t) => t.txt.includes("…"))) errs.push(prefix + ": long label not truncated");
  }}

  capture((ctx) => api.drawChartCursor(ctx, "demo", canvas, plot, series, {{ ratio: 1 }}));
  if (prefix === "trainee") capture((ctx) => api.drawChartCursor(ctx, "demo", canvas, plot, series, {{ ratio: 1, inlineSeriesLabels: true }}));
  capture((ctx) => {{
    const metas = [{{ key: "s1", color: "#f59e0b", label: "超长曲线名称_" + "B".repeat(45), unit: "kW" }}];
    if (curveFn === "drawCurveCursor") api.drawCurveCursor(ctx, canvas, plot, metas);
    else api.drawCurveDisplayCursor(ctx, canvas, plot, metas, new Map([["s1", [1234.56]]]), {{}});
  }});
}}
probeCanvas("sim", "sim_core", "sim_curves", "drawCurveCursor");
probeCanvas("trainee", "trainee_core", "trainee_curves", "drawCurveDisplayCursor");
document.getElementById("out").textContent = JSON.stringify(errs);
</script></body></html>""".encode("utf-8")

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, format, *args):
                pass

        server = socketserver.TCPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            proc = subprocess.run(
                [browser, "--headless=new", "--disable-gpu", "--no-sandbox", "--dump-dom", f"http://127.0.0.1:{port}/"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
        finally:
            server.shutdown()
            server.server_close()

        m = re.search(r'<pre id="out">([\s\S]*?)</pre>', proc.stdout)
        self.assertIsNotNone(m, f"浏览器未产出结果：{proc.stderr[:400]}")
        errs = json.loads(html_mod.unescape(m.group(1)))
        self.assertEqual(errs, [], f"Canvas 游标验证失败：{errs}")


if __name__ == "__main__":
    unittest.main()
