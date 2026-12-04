"""Input conversion tests; no model calls or third-party document libraries."""
import io
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.input import InputError, convert_bytes, read_file


def docx_bytes(document_xml):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document_xml)
    return output.getvalue()


def expect_input_error(filename, data):
    try:
        convert_bytes(filename, data)
    except InputError:
        return
    raise AssertionError("expected InputError")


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


def check(name, test):
    try:
        test()
    except Exception as error:
        print(f"FAIL {name}: {type(error).__name__}: {error}")
        return False
    print(f"PASS {name}")
    return True


failed = []
cases = [
    ("text file strips BOM and whitespace", lambda: (
        convert_bytes("message.txt", b"\xef\xbb\xbf  Families: 10  ") == "Families: 10"
    )),
    ("markdown becomes readable plain text", lambda: (
        convert_bytes("message.md", b"# Relief\n\n- **Families:** 10\n\n| Camp | Places |\n| --- | ---: |\n| Alpha | 20 |")
        == "Relief\n\nFamilies: 10\n\nCamp\tPlaces\nAlpha\t20"
    )),
    ("docx paragraphs and tables are extracted", check_docx_text),
    ("empty file is rejected", lambda: expect_input_error("empty.txt", b" \n\t")),
    ("invalid UTF-8 is rejected", lambda: expect_input_error("bad.txt", b"\xff\xfe")),
    ("malformed DOCX is rejected", lambda: expect_input_error("broken.docx", b"not a zip")),
    ("unsupported format is rejected clearly", lambda: expect_input_error("scan.pdf", b"%PDF")),
    ("CLI file loading and web upload convert Markdown to text", check_file_path_and_upload_conversion),
    ("empty web upload does not invoke planner", check_empty_upload_is_not_run),
]

for name, test in cases:
    if not check(name, test):
        failed.append(name)

print(f"{len(cases) - len(failed)}/{len(cases)} passed")
raise SystemExit(1 if failed else 0)
