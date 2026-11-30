from datetime import date, timedelta
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


def test_offline_dashboard_journey(tmp_path, monkeypatch):
    monkeypatch.setenv("COPILOT_DB", str(tmp_path / "app.sqlite3"))
    dashboard = AppTest.from_file(str(APP)).run()
    assert not dashboard.exception
    dashboard.button[0].click().run()
    assert dashboard.success[0].value == "Research run 1 saved. Open Report to review it."

    dashboard.sidebar.radio[0].set_value("Report").run()
    assert not dashboard.exception
    assert any("Total assets" in item.label and "Met" in item.label for item in dashboard.expander)
    dashboard.text_area[0].set_value("Assets check passed")
    dashboard.text_area[1].set_value("A later filing changes the balance sheet")
    dashboard.date_input[0].set_value(date.today() + timedelta(days=7))
    dashboard.button[-1].click().run()
    assert not dashboard.exception
    assert dashboard.success[0].value == "Decision saved to Journal."

    dashboard.sidebar.radio[0].set_value("Journal").run()
    dashboard.text_input[0].set_value("DEMO").run()
    dashboard.text_area[0].set_value("Reviewed the latest fictional filing")
    dashboard.text_input[1].set_value("Still watching")
    dashboard.button[0].click().run()
    assert not dashboard.exception
    assert any("Still watching" in item.value for item in dashboard.text)

    restarted = AppTest.from_file(str(APP)).run()
    restarted.sidebar.radio[0].set_value("Journal").run()
    assert not restarted.exception
    assert any("Assets check passed" in item.value for item in restarted.text)
    assert any("Still watching" in item.value for item in restarted.text)
