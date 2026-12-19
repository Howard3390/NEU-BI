"""Regression tests for Windows subprocess output and local report images."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dbgpt.configs import model_config
from dbgpt_app.openapi.api_v1.subagent.react_tools import make_react_tools
from dbgpt_app.openapi.api_v1.tools.code_interpreter import make_code_interpreter
from dbgpt_app.openapi.api_v1.tools.html_interpreter import make_html_interpreter


class ChartImagesTest(unittest.IsolatedAsyncioTestCase):
    async def test_snapshot_chart_and_chinese_output(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            static_dir = root / "static"
            with (
                patch.dict("os.environ", {"DBGPT_HOME": dirname, "PYTHONIOENCODING": "gbk"}),
                patch.object(model_config, "PILOT_PATH", str(root / "pilot")),
                patch.object(model_config, "STATIC_MESSAGE_IMG_PATH", str(static_dir)),
            ):
                state = {"conv_id": "main"}
                sub_state = {"conv_id": "sub"}
                sub_tools = make_react_tools(sub_state)
                tool_sets = [
                    (state, make_code_interpreter(state), make_html_interpreter(state, dirname)),
                    (sub_state, sub_tools["code_interpreter"], sub_tools["html_interpreter"]),
                ]
                for state, execute, render in tool_sets:
                    chart = root / "workspace" / "op_snapshots" / state["conv_id"] / "sales chart.svg"
                    chart.parent.mkdir(parents=True)
                    code = (
                        "from pathlib import Path\n"
                        f"Path({str(chart)!r}).write_text('<svg/>', encoding='utf-8')\n"
                        "print('男装 总销量: 43328')"
                    )
                    chunks = json.loads(await execute(code=code))["chunks"]
                    self.assertIn({"output_type": "text", "content": "男装 总销量: 43328"}, chunks)
                    url = next(c["content"] for c in chunks if c["output_type"] == "image")
                    self.assertEqual((static_dir / url.rsplit("/", 1)[1]).read_text(), "<svg/>")
                    report = json.loads(await render(html=f'<img src="{chart.as_posix()}">'))["chunks"][-1]["content"]
                    self.assertIn(f'src="{url}"', report)
                    self.assertEqual(report.count(url), 1)

                    updated = json.loads(await execute(code=code.replace("<svg/>", "<svg></svg>")))["chunks"]
                    new_url = next(c["content"] for c in updated if c["output_type"] == "image")
                    self.assertNotEqual(url, new_url)
                    report = json.loads(await render(html=f'<img src="{chart.as_uri()}">'))["chunks"][-1]["content"]
                    self.assertIn(new_url, report)
                    self.assertNotIn(url, report)

    async def test_report_resolves_existing_snapshot_only_in_current_conversation(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            own = root / "workspace" / "op_snapshots" / "own" / "chart.png"
            other = own.parent.parent / "other" / "chart.png"
            for path in (own, other):
                path.parent.mkdir(parents=True)
                path.write_bytes(path.parent.name.encode())
            with (
                patch.dict("os.environ", {"DBGPT_HOME": dirname}),
                patch.object(model_config, "PILOT_PATH", str(root / "pilot")),
                patch.object(model_config, "STATIC_MESSAGE_IMG_PATH", str(root / "static")),
            ):
                render = make_html_interpreter({"conv_id": "own"}, dirname)
                html = (
                    f'<img src="{own.as_posix()}"><img src="{other.as_posix()}">'
                    '<img src="https://example.com/chart.png">'
                )
                report = json.loads(await render(html=html))["chunks"][-1]["content"]
                self.assertIn('/images/', report)
                self.assertNotIn(own.as_posix(), report)
                self.assertIn(other.as_posix(), report)
                self.assertIn('https://example.com/chart.png', report)
                self.assertEqual([path.read_bytes() for path in (root / "static").iterdir()], [b"own"])

    async def test_project_plot_dir_and_markdown_image(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            static_dir = root / "static"
            with (
                patch.dict("os.environ", {"DBGPT_HOME": dirname, "MPLBACKEND": "TkAgg"}),
                patch.object(model_config, "PILOT_PATH", str(root / "pilot")),
                patch.object(model_config, "STATIC_MESSAGE_IMG_PATH", str(static_dir)),
            ):
                state = {"conv_id": "project-chart"}
                execute = make_code_interpreter(state)
                render = make_html_interpreter(state, dirname)
                code = (
                    "from pathlib import Path\n"
                    "Path(PLOT_DIR, 'chart with spaces.svg').write_text('<svg/>')\n"
                    "print(os.environ['MPLBACKEND'])"
                )
                chunks = json.loads(await execute(code=code))["chunks"]
                self.assertIn({"output_type": "text", "content": "Agg"}, chunks)
                url = next(c["content"] for c in chunks if c["output_type"] == "image")
                chart = root / "pilot" / "tmp" / state["conv_id"] / "chart with spaces.svg"
                markdown = f'![chart]({chart.as_posix()})'
                html = f'<p>{markdown}</p><pre>{markdown}</pre>'
                report = json.loads(await render(html=html))["chunks"][-1]["content"]
                self.assertIn(f'<img src="{url}" alt="chart"', report)
                self.assertIn(f'<pre>{markdown}</pre>', report)
                self.assertEqual(report.count(url), 1)
