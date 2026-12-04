"""Input conversion tests; no model calls or third-party document libraries."""
import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.input import InputError, convert_bytes, read_file


def docx_bytes(document_xml):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document_xml)
    return output.getvalue()


def check_docx_text():
    converted = convert_bytes(
        "message.docx",
        docx_bytes(
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b'<w:body><w:p><w:r><w:t>Families: 10</w:t></w:r></w:p>'
            b'<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Camp Alpha</w:t></w:r></w:p></w:tc>'
            b'<w:tc><w:p><w:r><w:t>20 places</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            b'<w:sectPr/></w:body></w:document>'
        ),
    )
    assert "Families: 10" in converted
    assert "Camp Alpha\t20 places" in converted


def check_file_path_and_upload_conversion():
    from flask import redirect
    from unittest.mock import patch
    import app as web_app

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "note.md")
        with open(path, "wb") as file:
            file.write(b"# Families\n\n- 12")
        assert read_file(path) == "Families\n\n12"

    client = web_app.app.test_client()
    with patch.object(web_app, "run_pack", return_value=redirect("/")) as run_pack:
        response = client.post(
            "/upload",
            data={"file": (io.BytesIO(b"# Families\n\n- 12"), "brief.md"), "mode": "message", "back": "/"},
            content_type="multipart/form-data",
        )
        assert response.status_code == 302
        text, filename, mode, back = run_pack.call_args.args[:4]
        assert (text, filename, mode, back) == ("Families\n\n12", "brief.txt", "message", "/")


def check_empty_upload_is_not_run():
    from flask import redirect
    from unittest.mock import patch
    import app as web_app

    client = web_app.app.test_client()
    with patch.object(web_app, "run_pack", return_value=redirect("/")) as run_pack:
        response = client.post(
            "/upload",
            data={"file": (io.BytesIO(b" \n"), "empty.txt"), "mode": "new_pack", "back": "/"},
            content_type="multipart/form-data",
        )
        assert response.status_code == 302
        run_pack.assert_not_called()
        with client.session_transaction() as session:
            assert session.get("_flashes")


class InputFormatTests(unittest.TestCase):
    def test_text_file_strips_bom_and_whitespace(self):
        self.assertEqual(convert_bytes("message.txt", b"\xef\xbb\xbf  Families: 10  "), "Families: 10")

    def test_markdown_becomes_plain_text(self):
        markdown = b"# Relief\n\n- **Families:** 10\n\n| Camp | Places |\n| --- | ---: |\n| Alpha | 20 |"
        self.assertEqual(
            convert_bytes("message.md", markdown),
            "Relief\n\nFamilies: 10\n\nCamp\tPlaces\nAlpha\t20",
        )

    def test_docx_paragraphs_and_tables_are_extracted(self):
        check_docx_text()

    def test_empty_file_is_rejected(self):
        with self.assertRaises(InputError):
            convert_bytes("empty.txt", b" \n\t")

    def test_invalid_utf8_is_rejected(self):
        with self.assertRaises(InputError):
            convert_bytes("bad.txt", b"\xff\xfe")

    def test_malformed_docx_is_rejected(self):
        with self.assertRaises(InputError):
            convert_bytes("broken.docx", b"not a zip")

    def test_unsupported_format_is_rejected(self):
        with self.assertRaises(InputError):
            convert_bytes("scan.pdf", b"%PDF")

    def test_cli_and_web_upload_convert_markdown(self):
        check_file_path_and_upload_conversion()

    def test_empty_web_upload_does_not_invoke_planner(self):
        check_empty_upload_is_not_run()


if __name__ == "__main__":
    unittest.main()
