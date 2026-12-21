import pytest

from cciwr_mcp import dataset as ds


@pytest.mark.parametrize(
    "season, south, north, expected",
    [
        ("yearly", 45.75, 45.75, "annual total"),
        ("JJA", 45.75, 45.75, "June-August (summer here)"),  # Lyon
        ("JJA", -33.25, -33.25, "June-August (winter here)"),  # Santiago de Chile
        ("DJF", -33.25, -33.25, "December-February (summer here)"),
        ("MAM", -33.25, -33.25, "March-May (autumn here)"),
        ("JJA", 6.25, 6.25, "June-August (in the tropics: not a temperate summer or winter)"),
        ("JJA", 34.0, 72.0, "June-August (summer here)"),  # a box in the north
        ("JJA", -45.0, -18.0, "June-August: summer in the Northern Hemisphere, winter in the Southern"),  # crosses the tropic
        ("SON", None, None, "September-November: autumn in the Northern Hemisphere, spring in the Southern"),
    ],
)
def test_season_description(season, south, north, expected):
    assert ds.season_description(season, south, north) == expected


def test_store_reads_have_timeouts():
    config = ds.STORAGE_OPTIONS["config_kwargs"]
    assert config["connect_timeout"] and config["read_timeout"]
    assert ds.STORAGE_OPTIONS["anon"] is True
