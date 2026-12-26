"""HTML for TradingView's Advanced Chart embed widget."""

import json

WIDGET_URL = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js"


def chart_html(ticker, interval, height):
    """Return the widget page. interval is TradingView's code, e.g. "D" or "1"."""
    config = {
        # Yahoo writes share classes as BRK-B, TradingView as BRK.B.
        "symbol": ticker.replace("-", "."),
        "interval": interval,
        "timezone": "America/New_York",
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
