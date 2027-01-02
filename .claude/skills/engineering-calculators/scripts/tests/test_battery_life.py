"""Tests for battery_life.py. Run from the plugin root:
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider skills/engineering-calculators/scripts/tests
"""

import json
import os
import subprocess
import sys

import pytest

sys.dont_write_bytecode = True  # keep the plugin free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import battery_life as bl  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "battery_life.py")

# Sensor node waking every 60 s on a CR2032 (Energizer: 235 mAh, about 1 %/year).
NODE = ["--period", "60s", "--regulator", "none", "--capacity", "235mAh", "--self-discharge", "1",
        "--state", "sleep:3uA:rest", "--state", "measure:1.2mA:20ms", "--state", "radio:15mA:6ms"]


def run_json(argv, capsys):
    code = bl.main(list(argv) + ["--json"])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def test_sensor_node_example(capsys):
    code, r = run_json(NODE, capsys)
    res = r["details"]["results"]
    q = 3e-6 * (60 - 0.026) + 1.2e-3 * 0.02 + 15e-3 * 0.006
    i_sd = 0.235 * 0.01 / 8766
    i_avg = q / 60 + i_sd
    assert res["average_current_a"] == pytest.approx(i_avg)
    assert res["life_h"] == pytest.approx(0.235 / i_avg)
    assert res["life_years"] == pytest.approx(5.19, abs=0.01)
    assert res["dominant"] == "sleep"
    shares = {s["name"]: s["share"] for s in res["states"]}
    assert shares["radio"] == pytest.approx(15e-3 * 0.006 / 60 / i_avg)
    # no derating factors given -> upper bound -> warn, exit 0
    assert r["status"] == "warn" and code == 0


def test_derating_and_target(capsys):
    code, r = run_json(NODE + ["--derate", "temperature:0.8", "--derate", "pulse:90%",
                               "--target-life", "5y"], capsys)
    res = r["details"]["results"]
    assert res["usable_capacity_ah"] == pytest.approx(0.235 * 0.72)
    assert res["life_years"] < 5 and code == 1


def test_switcher_conversion_and_per_state_efficiency(capsys):
    code, r = run_json(["--period", "600s", "--regulator", "switcher", "--rail-voltage", "3.3",
                        "--battery-voltage", "3.7", "--efficiency", "0.9", "--iq", "11u",
                        "--capacity", "1000mAh", "--state", "sleep:15uA:rest:0.7",
                        "--state", "wifi:80mA:2s", "--extra", "dw01:4uA",
                        "--derate", "ageing:0.8"], capsys)
    st = {s["name"]: s for s in r["details"]["results"]["states"]}
    assert st["sleep"]["i_battery_a"] == pytest.approx(15e-6 * 3.3 / (0.7 * 3.7) + 11e-6)
    assert st["wifi"]["i_battery_a"] == pytest.approx(80e-3 * 3.3 / (0.9 * 3.7) + 11e-6)
    avg = (st["sleep"]["i_battery_a"] * 598 + st["wifi"]["i_battery_a"] * 2) / 600 + 4e-6
    assert r["details"]["results"]["average_current_a"] == pytest.approx(avg)
    assert r["details"]["results"]["dominant"] == "wifi"
    assert code == 0


def test_ldo_adds_iq(capsys):
    code, r = run_json(["--regulator", "ldo", "--iq", "1u", "--capacity", "2.6Ah", "--duty",
                        "idle:50uA:99%", "--duty", "active:20mA:1%", "--derate", "temp:1"], capsys)
    res = r["details"]["results"]
    assert res["average_current_a"] == pytest.approx(0.99 * 51e-6 + 0.01 * 20.001e-3)
    assert code == 0 and r["status"] == "ok"


def test_duty_rest(capsys):
    code, r = run_json(["--regulator", "none", "--capacity", "1Ah", "--duty", "on:10mA:2%",
                        "--duty", "off:10uA:rest", "--derate", "x:1"], capsys)
    assert r["details"]["results"]["average_current_a"] == pytest.approx(0.02 * 10e-3 + 0.98 * 10e-6)


def test_max_current_check(capsys):
    code, r = run_json(NODE + ["--max-current", "10mA"], capsys)
    assert code == 1


def test_profile_errors(capsys):
    cases = [
        ["--regulator", "none", "--capacity", "1Ah"],                                 # no states
        ["--regulator", "none", "--capacity", "1Ah", "--state", "a:1mA:rest"],        # rest w/o period
        ["--regulator", "none", "--capacity", "1Ah", "--state", "a:1mA:1s",
         "--duty", "b:1mA:50%"],                                                      # mixed
        ["--regulator", "none", "--capacity", "1Ah", "--duty", "a:1mA:50%"],          # sum != 1
        ["--regulator", "none", "--capacity", "1Ah", "--period", "1s",
         "--state", "a:1mA:2s", "--state", "b:1uA:rest"],                             # too long
        ["--regulator", "none", "--capacity", "1Ah", "--state", "a:1mA"],             # bad spec
        ["--regulator", "switcher", "--capacity", "1Ah", "--state", "a:1mA:1s",
         "--iq", "1u"],                                                               # no voltages
        ["--regulator", "ldo", "--capacity", "1Ah", "--state", "a:1mA:1s"],           # no iq
        ["--capacity", "1Ah", "--state", "a:1mA:1s"],                                 # no regulator
        ["--regulator", "none", "--state", "a:1mA:1s"],                               # no capacity
        ["--regulator", "none", "--capacity", "1Ah", "--state", "a:1mA:1s",
         "--derate", "t:1.2"],                                                        # factor > 1
    ]
    for argv in cases:
        code, r = run_json(argv, capsys)
        assert code == 2 and r["status"] == "error", argv


def test_state_parser_direct():
    states, cycle = bl.parse_states(["a:1mA:1s", "b:2uA:rest"], [], 10.0)
    assert cycle == 10.0 and states[1]["t"] == pytest.approx(9.0)
    with pytest.raises(bl.UsageError):
        bl.parse_states(["a:1mA:1s", "a:2uA:1s"], [], None)  # duplicate names


def test_cli_text_json_help(tmp_path):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    txt = subprocess.run([sys.executable, SCRIPT] + NODE, capture_output=True, text=True,
                         cwd=tmp_path, env=env)
    assert txt.returncode == 0 and "[WARN]" in txt.stdout and "sleep" in txt.stdout
    js = subprocess.run([sys.executable, SCRIPT, "--json"] + NODE, capture_output=True, text=True,
                        cwd=tmp_path, env=env)
    obj = json.loads(js.stdout)
    assert set(obj) == {"status", "action", "summary", "details", "error"}
    assert obj["action"] == "battery_life"
    hlp = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True,
                         cwd=tmp_path, env=env)
    assert hlp.returncode == 0 and "CR2032" in hlp.stdout


def test_boulder_toml_lists(tmp_path, monkeypatch, capsys):
    (tmp_path / "boulder.toml").write_text(
        '[battery_life]\nregulator = "none"\ncapacity = "235mAh"\nperiod = "60s"\n'
        'state = ["sleep:3uA:rest", "radio:15mA:6ms"]\nderate = ["temp:0.9"]\n')
    monkeypatch.chdir(tmp_path)
    code, r = run_json([], capsys)
    names = [s["name"] for s in r["details"]["results"]["states"]]
    assert names == ["sleep", "radio"] and code == 0
