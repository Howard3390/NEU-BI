"""Regression coverage for database reports and their shared Python preview."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dbgpt.configs import model_config
from dbgpt_app.openapi.api_v1.tools.analysis_report import (
    build_basic_report,
    ensure_analysis_preview,
    has_primary_chart,
    place_primary_chart,
)
from dbgpt_app.openapi.api_v1.tools.code_interpreter import make_code_interpreter
from dbgpt_app.openapi.api_v1.tools.html_interpreter import make_html_interpreter
from dbgpt_app.openapi.api_v1.tools.sql_query import make_sql_query


class SampleDatabase:
    def run(self, sql):
        return [("category", "sales"), ("A", 10), ("B", 20)]


class AnalysisReportTest(unittest.IsolatedAsyncioTestCase):
    async def test_model_png_is_reused_and_first(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            static = root / "images"
            with (
                patch.dict(
                    "os.environ",
                    {"DBGPT_HOME": dirname, "MPLCONFIGDIR": str(root / "mpl")},
                ),
                patch.object(model_config, "PILOT_PATH", str(root / "pilot")),
                patch.object(model_config, "STATIC_MESSAGE_IMG_PATH", str(static)),
            ):
                state = {"conv_id": "model-chart"}
                make_sql_query(state, SampleDatabase())(sql="SELECT 1")
                code = (
                    "import matplotlib.pyplot as plt\n"
                    "fig, ax = plt.subplots()\n"
                    "ax.bar(['A','B'],[10,20])\n"
                    "fig.savefig(os.path.join(PLOT_DIR,'analysis_preview.png'))\n"
                    "plt.close(fig)"
                )
                chunks = json.loads(await make_code_interpreter(state)(code=code))[
                    "chunks"
                ]
                url = next(c["content"] for c in chunks if c["output_type"] == "image")
                raw = (
                    f'<html><body><h1>Report</h1><svg/><img src="{url}"></body></html>'
                )
                result = json.loads(
                    await make_html_interpreter(state, dirname)(html=raw)
                )
                html = result["chunks"][-1]["content"]
                self.assertTrue(has_primary_chart(html))
                self.assertLess(html.index(url), html.index("<svg"))
                self.assertEqual(html.count(url), 1)
                self.assertEqual(len(list(static.iterdir())), 1)
                self.assertEqual(await ensure_analysis_preview(state), url)

    async def test_missing_report_uses_verified_data(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            static = root / "images"
            with (
                patch.dict(
                    "os.environ",
                    {"DBGPT_HOME": dirname, "MPLCONFIGDIR": str(root / "mpl")},
                ),
                patch.object(model_config, "PILOT_PATH", str(root / "pilot")),
                patch.object(model_config, "STATIC_MESSAGE_IMG_PATH", str(static)),
            ):
                state = {"conv_id": "fallback-chart"}
                self.assertIsNone(await ensure_analysis_preview(state))
                make_sql_query(state, SampleDatabase())(sql="SELECT 1")
                url = await ensure_analysis_preview(state)
                html = place_primary_chart(
                    build_basic_report(state, "<conclusion>"), url
                )
                self.assertTrue(has_primary_chart(html))
                self.assertIn("&lt;conclusion&gt;", html)
                self.assertIn("<td>20</td>", html)
                self.assertTrue(
                    (static / url.rsplit("/", 1)[1]).read_bytes().startswith(b"\x89PNG")
                )
                self.assertEqual(await ensure_analysis_preview(state), url)
                self.assertEqual(len(list(static.iterdir())), 1)
