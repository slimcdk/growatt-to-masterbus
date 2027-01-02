"""Tests for eseries.py: series contents, nearest value, ranges, ratio search."""
import math

import pytest

import eseries

# E96 as printed in Vishay document 31001 ("standard series values in a decade")
VISHAY_E96 = [10.0, 10.2, 10.5, 10.7, 11.0, 11.3, 11.5, 11.8, 12.1, 12.4, 12.7, 13.0, 13.3,
              13.7, 14.0, 14.3, 14.7, 15.0, 15.4, 15.8, 16.2, 16.5, 16.9, 17.4, 17.8, 18.2,
              18.7, 19.1, 19.6, 20.0, 20.5, 21.0, 21.5, 22.1, 22.6, 23.2, 23.7, 24.3, 24.9,
              25.5, 26.1, 26.7, 27.4, 28.0, 28.7, 29.4, 30.1, 30.9, 31.6, 32.4, 33.2, 34.0,
              34.8, 35.7, 36.5, 37.4, 38.3, 39.2, 40.2, 41.2, 42.2, 43.2, 44.2, 45.3, 46.4,
              47.5, 48.7, 49.9, 51.1, 52.3, 53.6, 54.9, 56.2, 57.6, 59.0, 60.4, 61.9, 63.4,
              64.9, 66.5, 68.1, 69.8, 71.5, 73.2, 75.0, 76.8, 78.7, 80.6, 82.5, 84.5, 86.6,
              88.7, 90.9, 93.1, 95.3, 97.6]


def test_series_lengths():
    for name, n in (("E6", 6), ("E12", 12), ("E24", 24), ("E48", 48), ("E96", 96), ("E192", 192)):
        vals = eseries.SERIES[name]
        assert len(vals) == n
        assert vals == sorted(vals)
        assert vals[0] == 1.0 and vals[-1] < 10.0


def test_e96_matches_vishay_table():
    assert [round(v * 10, 1) for v in eseries.SERIES["E96"]] == VISHAY_E96


def test_e24_historical_values():
    e24 = eseries.SERIES["E24"]
    # values that differ from round(10^(i/24)): 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 8.2
    for v in (2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 8.2, 9.1):
        assert v in e24


def test_e192_exception_and_nesting():
    e192 = eseries.SERIES["E192"]
    assert 9.20 in e192 and 9.19 not in e192
    assert all(v in e192 for v in eseries.SERIES["E96"])
    assert eseries.SERIES["E48"] == eseries.SERIES["E96"][::2]
    assert eseries.SERIES["E6"] == eseries.SERIES["E12"][::2]


@pytest.mark.parametrize("text,value", [
    ("4.7k", 4700.0), ("4k7", 4700.0), ("4R7", 4.7), ("R47", 0.47), ("1meg", 1e6),
    ("2.2M", 2.2e6), ("100", 100.0), ("10n", 1e-8), ("1u5", 1.5e-6),
])
def test_parse_value(text, value):
    assert math.isclose(eseries.parse_value(text), value, rel_tol=1e-12)


def test_nearest():
    r = eseries.nearest(4950, "E96")
    assert r["nearest"] == 4990 and r["lower"] == 4870 and r["upper"] == 4990
    assert eseries.nearest(3300, "E24")["nearest"] == 3300
    assert eseries.nearest(9190, "E192")["nearest"] == 9200
    # log-scale midpoint between 4.7k and 5.1k is 4.896k
    assert eseries.nearest(4880, "E24")["nearest"] == 4700
    assert eseries.nearest(4910, "E24")["nearest"] == 5100


def test_values_in_range():
    vals = eseries.values_in_range(1e3, 1e4, "E12")
    assert vals[0] == 1000 and vals[-1] == 10000 and len(vals) == 13


def test_divider_ratio_search_exact_e24():
    pairs = eseries.ratio_search(0.3, "divider", "E24", top=3)
    best = pairs[0]
    assert math.isclose(best["r2"] / (best["r1"] + best["r2"]), 0.3, rel_tol=1e-9)
    assert abs(best["error_pct"]) < 1e-9


def test_ratio_worst_case_formula():
    pairs = eseries.ratio_search(3.125, "ratio", "E24", top=1)
    p = pairs[0]
    t = 0.05
    assert math.isclose(p["worst_case_max"], p["r1"] * (1 + t) / (p["r2"] * (1 - t)), rel_tol=1e-12)
    assert math.isclose(p["worst_case_min"], p["r1"] * (1 - t) / (p["r2"] * (1 + t)), rel_tol=1e-12)


def test_divider_error_small_e96():
    pairs = eseries.ratio_search(2.5 / 12, "divider", "E96", rmin=1e3, rmax=1e6)
    assert pairs and abs(pairs[0]["error_pct"]) < 0.5


def test_cli_json(capsys):
    assert eseries.main(["--json", "nearest", "4.95k", "--series", "E96"]) == 0
    out = capsys.readouterr().out
    assert '"nearest": 4990.0' in out
    assert eseries.main(["nearest", "abc"]) == 2
