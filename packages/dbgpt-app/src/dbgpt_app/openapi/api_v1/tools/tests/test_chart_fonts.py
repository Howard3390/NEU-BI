"""Regression test for Chinese tick labels in saved Python charts."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dbgpt.configs import model_config
from dbgpt_app.openapi.api_v1.subagent.react_tools import make_react_tools
from dbgpt_app.openapi.api_v1.tools.chart_fonts import find_chart_font
from dbgpt_app.openapi.api_v1.tools.code_interpreter import make_code_interpreter


class ChartFontsTest(unittest.IsolatedAsyncioTestCase):
    async def test_chinese_tick_labels_survive_explicit_default_font(self):
        if not find_chart_font():
            self.skipTest("No installed Chinese font")
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            static = root / "static"
            with (
                patch.dict(
                    "os.environ",
                    {"DBGPT_HOME": dirname, "MPLCONFIGDIR": str(root / "mpl")},
                ),
                patch.object(model_config, "PILOT_PATH", str(root / "pilot")),
                patch.object(model_config, "STATIC_MESSAGE_IMG_PATH", str(static)),
            ):
                code = """import warnings
import matplotlib.pyplot as plt
plt.rcParams['font.family'] = 'DejaVu Sans'
fig, ax = plt.subplots()
ax.bar([1, 2], [10, 20])
ax.set_xticks([1, 2])
ax.set_xticklabels(['1月', '2月'])
ax.set_title('雪鞋销量')
ax.set_xlabel('月份')
ax.legend(['销量'])
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always')
    fig.savefig(os.path.join(PLOT_DIR, 'chart.png'), bbox_inches='tight')
    missing = [str(w.message) for w in caught
               if 'Glyph' in str(w.message) and 'missing' in str(w.message)]
assert not missing, missing
print('no missing glyphs')
plt.close(fig)
"""
                for name in ("main", "sub"):
                    state = {"conv_id": name}
                    execute = (
                        make_code_interpreter(state)
                        if name == "main"
                        else make_react_tools(state)["code_interpreter"]
                    )
                    chunks = json.loads(await execute(code=code))["chunks"]
                    self.assertIn(
                        {"output_type": "text", "content": "no missing glyphs"}, chunks
                    )
                    url = next(
                        c["content"] for c in chunks if c["output_type"] == "image"
                    )
                    self.assertTrue(
                        (static / url.rsplit("/", 1)[1])
                        .read_bytes()
                        .startswith(b"\x89PNG")
                    )
