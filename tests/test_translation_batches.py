import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "translation_batches.py"


class TranslationBatchesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "checked.md"
        self.parts = self.root / "parts"
        self.out = self.root / "draft.md"

    def run_cli(self, command):
        args = [sys.executable, str(CLI), command, str(self.source), str(self.parts)]
        if command == "merge":
            args += ["-o", str(self.out)]
        return subprocess.run(args, capture_output=True)

    def test_reverse_completion_preserves_source_order_and_untouched_blocks(self):
        fixed = "```python\nx = 1\n\nprint(x)\n```"
        refs = "J. Doe (2024), A study."
        original = ["X" * 8000, fixed, "Y" * 8000, refs + "   <!-- 不翻译 -->", "Z" * 8000]
        self.source.write_text("\n\n".join(original), encoding="utf-8")
        result = self.run_cli("prepare")
        self.assertEqual(result.returncode, 0, result.stderr)
        inputs = sorted(self.parts.glob("part-*.md"), reverse=True)
        self.assertEqual(len(inputs), 3)
        for path, letter in zip(inputs, "ZYX"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(refs, text)
            self.assertNotIn("print(x)", text)
            self.assertIn(letter * 8000, text)
            path.with_suffix(".zh.md").write_text(
                text.replace(letter * 8000, "译" + letter), encoding="utf-8")
        result = self.run_cli("merge")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.out.read_text(encoding="utf-8"),
                         "\n\n".join(["译X", fixed, "译Y", refs, "译Z"]) + "\n")
        self.assertNotEqual(self.run_cli("prepare").returncode, 0)
        self.assertNotEqual(self.run_cli("merge").returncode, 0)

    def test_short_paper_stays_in_one_job(self):
        self.source.write_text("\n\n".join(["A" * 3100] * 3), encoding="utf-8")
        self.assertEqual(self.run_cli("prepare").returncode, 0)
        self.assertEqual(len(list(self.parts.glob("part-*.md"))), 1)

    def test_display_math_is_never_sent_to_translators_and_survives_merge(self):
        equations = "$$x=1$$\n\n$$\ny = 2\n\n+ 3\n$$"
        self.source.write_text("First.\n\n" + equations + "\n\nLast.", encoding="utf-8")
        self.assertEqual(self.run_cli("prepare").returncode, 0)
        src, = self.parts.glob("part-*.md")
        job = src.read_text(encoding="utf-8")
        self.assertNotIn("$$", job)
        src.with_suffix(".zh.md").write_text(
            job.replace("First.", "A").replace("Last.", "B"), encoding="utf-8")
        self.assertEqual(self.run_cli("merge").returncode, 0)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "A\n\n" + equations + "\n\nB\n")

    def test_figure_anchor_reaches_its_caption_and_cannot_disappear_at_merge(self):
        self.source.write_text("[[FIG 2 -> media/fig02.jpg]]\n\nBody cites Fig. 2.\n\n"
                               "**CAPTION Fig 2** Figure 2. The spectrum.\n", encoding="utf-8")
        self.assertEqual(self.run_cli("prepare").returncode, 0)
        src, = self.parts.glob("part-*.md")
        draft = src.with_suffix(".zh.md")
        text = src.read_text(encoding="utf-8")
        image = "![Figure 2. The spectrum.](media/fig02.jpg)"
        self.assertIn(image, text)
        for bad in ("图 2 光谱。", "![图 2 光谱。](media/fig01.jpg)"):
            draft.write_text(text.replace(image, bad), encoding="utf-8")
            self.assertNotEqual(self.run_cli("merge").returncode, 0)
            self.assertFalse(self.out.exists())
        draft.write_text(text.replace(image, "![图 2 光谱。](media/fig02.jpg)"), encoding="utf-8")
        self.assertEqual(self.run_cli("merge").returncode, 0)
        self.assertIn("![图 2 光谱。](media/fig02.jpg)", self.out.read_text(encoding="utf-8"))

    def test_unpaired_figure_does_not_create_partial_job_directory(self):
        self.source.write_text("Text.\n\n[[FIG 2 -> media/fig02.jpg]]", encoding="utf-8")
        self.assertNotEqual(self.run_cli("prepare").returncode, 0)
        self.assertFalse(self.parts.exists())

    def test_missing_empty_duplicate_reordered_or_stale_drafts_are_not_published(self):
        self.source.write_text("First.\n\nSecond.\n", encoding="utf-8")
        self.assertEqual(self.run_cli("prepare").returncode, 0)
        src, = self.parts.glob("part-*.md")
        draft = src.with_suffix(".zh.md")
        self.assertNotEqual(self.run_cli("merge").returncode, 0)
        text = src.read_text(encoding="utf-8").replace("First.", "第一段。").replace("Second.", "第二段。")
        header, _, rest = text.partition("\n")
        first, second = rest.strip().split("\n\n")
        for body in (first, first + "\n\n" + first, second + "\n\n" + first,
                     rest.replace("第二段。", "")):
            with self.subTest(body=body):
                draft.write_text(header + "\n" + body, encoding="utf-8")
                self.assertNotEqual(self.run_cli("merge").returncode, 0)
                self.assertFalse(self.out.exists())
        draft.write_text(text, encoding="utf-8")
        self.source.write_text("Changed.\n\nSecond.\n", encoding="utf-8")
        self.assertNotEqual(self.run_cli("merge").returncode, 0)
        self.assertFalse(self.out.exists())
