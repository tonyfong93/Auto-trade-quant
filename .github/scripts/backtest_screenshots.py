"""Run the dashboard backtests with default settings and save the results."""

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

SOURCE = os.environ.get("SOURCE", "Yahoo Finance")
PORT = os.environ.get("PORT", "8501")
URL = f"http://127.0.0.1:{PORT}"
OUT = Path("backtest-output")


def wait_for_server():
    for _ in range(60):
        try:
            urllib.request.urlopen(f"{URL}/_stcore/health", timeout=2)
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError("dashboard did not start")


def run_setup(page, setup, day_setup=None):
    """Save one backtest; return whether it finished without load problems."""
    page.goto(URL)
    sidebar = page.get_by_test_id("stSidebar")
    sidebar.get_by_text("Backtest", exact=True).click()
    setups = sidebar.get_by_role("radiogroup", name="Setup to test")
    setups.get_by_text(setup, exact=True).click()
    if day_setup:
        sidebar.get_by_role("radiogroup", name="Day-trade setup").get_by_text(day_setup, exact=True).click()
    page.get_by_role("heading", name=f"Backtest: {setup.lower()}").wait_for(timeout=120_000)

    source = sidebar.get_by_test_id("stSelectbox").first
    if source.get_by_text(SOURCE, exact=True).count() == 0:
        source.locator("[data-baseweb=select], [role=combobox], input").first.click()
        page.get_by_role("option", name=SOURCE, exact=True).click()
        sidebar.get_by_role("button", name="Run backtest").click()

    main = page.get_by_test_id("stMain")
    entry = "Entry at Fib 0.786" if day_setup == "0.786 setup" else "Entry:"
    main.get_by_text(f"Source: {SOURCE}. {entry}").wait_for(timeout=120_000)
    finished = main.get_by_text("Past results do not predict").or_(
        main.get_by_text("No ticker could be tested")
    ).or_(main.get_by_text("The setup produced no trades"))
    finished.first.wait_for(timeout=400_000)
    page.wait_for_timeout(8_000)

    name = setup.split()[0].lower() + ("-0786" if day_setup == "0.786 setup" else "")
    page.screenshot(path=OUT / f"{name}.png")
    print(f"\n===== {setup} {day_setup or ''} =====")
    print(main.inner_text())
    download = main.get_by_role("button", name="Download trades")
    if download.count():
        with page.expect_download() as event:
            download.click()
        event.value.save_as(OUT / f"{name}.csv")
        print((OUT / f"{name}.csv").read_text())
    return main.get_by_text("No ticker could be tested").count() == 0


def main():
    OUT.mkdir(exist_ok=True)
    server = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "dashboard.py", "--server.headless=true",
         "--server.address=127.0.0.1", f"--server.port={PORT}",
         "--browser.gatherUsageStats=false"]
    )
    try:
        wait_for_server()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1440, "height": 2000})
            results = [
                run_setup(page, "Swing trade"),
                run_setup(page, "Day trade", "Range breakout"),
                run_setup(page, "Day trade", "0.786 setup"),
            ]
            browser.close()
    finally:
        server.terminate()
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
