"""HTML for TradingView's Advanced Chart embed widget."""

import json

WIDGET_URL = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js"
HK_SUFFIX = ".HK"


def widget_symbol(ticker):
    """Return (TradingView symbol, timezone) for a dashboard or alert ticker."""
    code = str(ticker).strip().upper()
    if code.startswith("HKEX:"):
        return code, "Asia/Hong_Kong"
    if code.endswith(HK_SUFFIX) or code.isdigit():
        # Yahoo writes HK shares as 0700.HK, Longbridge as 700.HK, TradingView
        # as HKEX:700; a bare HKEX number such as 100 means HKEX:100.
        number = code[: -len(HK_SUFFIX)] if code.endswith(HK_SUFFIX) else code
        number = number.lstrip("0") or "0"
        return f"HKEX:{number}", "Asia/Hong_Kong"
    # Yahoo writes share classes as BRK-B, TradingView as BRK.B.
    return str(ticker).replace("-", "."), "America/New_York"


def chart_html(ticker, interval, height):
    """Return the widget page. interval is TradingView's code, e.g. "D" or "1"."""
    symbol, timezone = widget_symbol(ticker)
    config = {
        "symbol": symbol,
        "interval": interval,
        "timezone": timezone,
        "theme": "dark",
        "style": "1",
        "locale": "en",
        "allow_symbol_change": True,
        "width": "100%",
        "height": height - 32,
    }
    settings = json.dumps(config).replace("<", "\\u003c")
    return f"""<style>body {{ margin: 0; background: #0e1117; }} a {{ color: #8b949e; }}</style>
<div class="tradingview-widget-container">
<div class="tradingview-widget-container__widget"></div>
<div style="font: 12px sans-serif"><a href="https://www.tradingview.com/" rel="noopener nofollow" target="_blank">Chart by TradingView</a></div>
<script type="text/javascript" src="{WIDGET_URL}" async>{settings}</script>
</div>"""
