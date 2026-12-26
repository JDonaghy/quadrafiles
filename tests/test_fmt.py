

def test_office_documents_get_a_readable_kind():
    from quadrafiles.fmt import human_kind

    assert human_kind("Memo.docx", False) == "Word Document"
    assert human_kind("Budget.xlsx", False) == "Excel Spreadsheet"
    assert human_kind("Deck.pptx", False) == "PowerPoint Presentation"


def test_vendor_mime_types_and_package_files_read_cleanly():
    from quadrafiles.fmt import human_kind

    assert human_kind("a.deb", False) == "Debian Package"
    assert "Vnd" not in human_kind("x.vsix", False) and "Vnd" not in human_kind("a.rpm", False)
