import pytest

from cciwr_mcp.chart import NothingToPlot, off_scale_labels, percentile_box_png
from cciwr_mcp.point import summarise_point
from test_point import synthetic_cell

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_renders_png():
    change, base = synthetic_cell(change=-0.2, baseline=100.0)
    png = percentile_box_png(summarise_point(change, base, "qtot", "yearly", query=(45.75, 4.75)))
    assert png.startswith(PNG_MAGIC)


def test_partial_insufficient_still_renders():
    change, base = synthetic_cell(change=-0.2, baseline=100.0)
    result = summarise_point(change, base, "qtot", "yearly", query=(45.75, 4.75))
    result["results"][0] = {**result["results"][0], "insufficient_members": True}
    assert percentile_box_png(result).startswith(PNG_MAGIC)


def pct(p10, p25, p50, p75, p90):
    return dict(p10=p10, p25=p25, p50=p50, p75=p75, p90=p90)


@pytest.mark.parametrize(
    "change, expected",
    [
        (pct(-60, -40, -30, -20, -5), {}),
        (pct(-60, -40, -30, -20, 100), {}),  # exactly on the edge: drawn, not cut
        (pct(10, 40, 80, 95, 306), {100: "P90 +306%"}),
        (pct(30, 60, 124, 180, 306), {100: "P50 +124%\nP75 +180%\nP90 +306%"}),
        (pct(-130, -90, -50, -10, 5), {-100: "P10 -130%"}),
        (pct(-130, -60, -20, 10, 150), {100: "P90 +150%", -100: "P10 -130%"}),
        # whole box above the axis: the label must carry the full range, P10 included
        (pct(120, 150, 200, 250, 400), {100: "P10 +120%\nP25 +150%\nP50 +200%\nP75 +250%\nP90 +400%"}),
    ],
)
def test_off_scale_labels(change, expected):
    assert off_scale_labels(change) == expected


def test_off_scale_chart_renders():
    change, base = synthetic_cell(change=3.0, baseline=100.0)  # +300 %
    png = percentile_box_png(summarise_point(change, base, "qtot", "yearly", query=(6.0, 44.0)))
    assert png.startswith(PNG_MAGIC)


def test_no_chart_when_nothing_to_plot():
    change, base = synthetic_cell(baseline=0.5)  # every member masked
    with pytest.raises(NothingToPlot):
        percentile_box_png(summarise_point(change, base, "qtot", "yearly", query=(23.0, 10.0)))
