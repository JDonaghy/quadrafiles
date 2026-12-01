"""#69 black-box coverage: zebra striping on the details grid
(`details_table`'s own `striped: True`, JDonaghy/quadraui#2448) -- every
other body row paints with the theme's alternate background, on every
backend; a 16-color terminal just drops it back to the row's own color,
nothing this app branches on."""

from conftest import find_row

from quadrafiles import FileManager


def test_adjacent_rows_paint_different_background_cells(sample_tree):
    # Three rows (alpha, beta, readme.txt), none selected -- `striped`
    # alone, with no selection highlight in the way, drives the
    # difference between these two.
    fm = FileManager(sample_tree, width=120, height=30)
    x1, y1 = find_row(fm, "alpha")
    x2, y2 = find_row(fm, "beta")
    assert y2 == y1 + 1, "alpha/beta aren't adjacent rows on screen"
    _fg1, bg1 = fm.app.qui.cell_colors(int(x1) + 5, int(y1))
    _fg2, bg2 = fm.app.qui.cell_colors(int(x2) + 5, int(y2))
    assert bg1 != bg2, f"adjacent rows share a background: {bg1}"
