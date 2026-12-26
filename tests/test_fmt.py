

def test_office_documents_get_a_readable_kind():
    from quadrafiles.fmt import human_kind

    assert human_kind("Memo.docx", False) == "Word Document"
    assert human_kind("Budget.xlsx", False) == "Excel Spreadsheet"
    assert human_kind("Deck.pptx", False) == "PowerPoint Presentation"
