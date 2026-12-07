"""Simulator 按天运行日志文件、90 天清理与检索回归测试。"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

from shared.simu.runtime_log import configure_runtime_logger, render_runtime_log_viewer_html


class SimulatorRuntimeLogTests(unittest.TestCase):
    def test_daily_log_and_90d_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp) / "log"
            rlog = configure_runtime_logger(log_dir)
            self.assertEqual(rlog.get_retention_days(), 90)
            rlog.log("WARNING", "solver", "ac_lf_not_converged", "交流潮流未收敛")
            rlog.log("ERROR", "drill", "poll_loop_error", "演练后台采样轮询异常")

            old_day = (datetime.now() - timedelta(days=95)).strftime("%Y%m%d")
            old_file = log_dir / f"simulator-runtime-{old_day}.log"
            old_file.write_text("2025-01-01 00:00:00.000 [ERROR] [solver] [old] expired\n", encoding="utf-8")

            res = rlog.read_logs(log_type="solver", keyword="未收敛")
            self.assertEqual(res["matched_lines"], 1)
            self.assertEqual(res["items"][0]["level"], "WARNING")

            cleaned = rlog.cleanup_expired(force=True)
            self.assertEqual(cleaned["removed_files"], 1)
            self.assertFalse(old_file.exists())

            html_doc = render_runtime_log_viewer_html(module_title="Simulator 运行日志", api_prefix="/api/system-logs")
            self.assertIn("/api/system-logs", html_doc)


if __name__ == "__main__":
    unittest.main()
