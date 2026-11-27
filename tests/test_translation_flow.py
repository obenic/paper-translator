import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import docx_extract
import insert_figures
import md_to_pdf
import pymupdf
import verify_figure_positions


class TranslationFlowTests(unittest.TestCase):
    def test_installed_headless_shell_is_used_without_downloading_a_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rev in (999, 1000):
                exe = Path(tmp) / f"chromium_headless_shell-{rev}/chrome-headless-shell-win64/chrome-headless-shell.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
            with patch.dict(os.environ, {"PLAYWRIGHT_BROWSERS_PATH": tmp}), \
                    patch.object(md_to_pdf.sys, "platform", "win32"), \
                    patch.object(md_to_pdf.shutil, "which", return_value=None):
                self.assertEqual(Path(md_to_pdf.find_browser()), exe)

    def test_appendix_resumes_translation_after_back_matter(self):
        records = docx_extract.classify([
            ("text", "References to earlier work are discussed here."),
            ("heading", (1, "Data availability")), ("text", "All data are archived."),
            ("heading", (1, "Appendix A: Derivation")), ("text", "We derive the bound."),
            ("heading", (1, "References")), ("text", "Doe, J. (2024)."),
        ])
        self.assertEqual([r["translate"] for r in records],
                         [True, False, False, True, True, False, False])

    def test_figures_sharing_a_paragraph_follow_the_complete_display_equation(self):
        text = ("见图 1 和图 2，结果如下：\n\n$$\na=b\n\n+c\n$$\n\n后文。\n\n"
                "![图 1](fig01.png)\n\n![图 2](fig02.png)\n")
        result, report = insert_figures.relocate(text)
        self.assertTrue(all(r["placed"] for r in report))
        self.assertEqual(result, "见图 1 和图 2，结果如下：\n\n$$\na=b\n\n+c\n$$\n\n"
                         "![图 1](fig01.png)\n\n![图 2](fig02.png)\n\n后文。\n")

    def test_two_column_captions_follow_page_flow_not_height_or_figure_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "columns.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page(width=600, height=800)
                page.insert_text((55, 310), "Figure 6. Left column.")
                page.insert_text((320, 280), "Figure 7. Right column.")
                page = doc.new_page(width=600, height=800)
                page.insert_text((55, 200), "Figure 9. First caption.")
                page.insert_text((55, 360), "Figure 8. Second caption.")
                doc.save(path)
            rows, _ = verify_figure_positions.source_anchors(path)
            self.assertEqual([r["figure"] for r in rows], [6, 7, 9, 8])

    def test_browser_failure_cannot_publish_an_existing_pdf_as_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            md = Path(tmp) / "paper.md"
            out = md.with_suffix(".pdf")
            md.write_text("# Title\n\n## Section\n", encoding="utf-8")
            out.write_bytes(b"old output")

            def run(cmd, **kwargs):
                if cmd[0] == "pandoc":
                    Path(cmd[cmd.index("-o") + 1]).write_text("<h1>Title</h1>", encoding="utf-8")
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                return subprocess.CompletedProcess(cmd, 1, "", "print failed")

            with patch.object(sys, "argv", ["md_to_pdf", str(md)]), \
                    patch.object(md_to_pdf, "find_browser", return_value="browser"), \
                    patch.object(md_to_pdf.shutil, "which", return_value="pandoc"), \
                    patch.object(md_to_pdf.subprocess, "run", side_effect=run), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertNotEqual(md_to_pdf.main(), 0)
            self.assertEqual(out.read_bytes(), b"old output")
