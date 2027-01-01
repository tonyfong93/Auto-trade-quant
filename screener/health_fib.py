"""Manual, browser-side Fibonacci drawing for market health."""

from pathlib import Path

import pandas as pd
import streamlit as st


_chart = st.components.v2.component(
    "health_fib",
    js=Path(__file__).with_suffix(".js").read_text(encoding="utf-8"),
    html="""
    <div class="toolbar">
      <label><input type="checkbox"> Snap to health line</label>
      <button id="reverse">Reverse</button>
      <button id="clear">Clear drawing</button>
    </div>
    <div id="hint" role="status"></div>
    <svg tabindex="0" role="application" aria-label="Draw a Fibonacci retracement. Arrow keys to move, Enter to place each anchor, Escape to cancel, Delete to clear.">
      <g id="series"></g><g id="drawing"></g><g id="cursor"></g>
    </svg>
    <div id="readout"></div>
    <div id="off-scale"></div>
    """,
    css="""
    .toolbar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:13px; }
    label { display:flex; gap:5px; align-items:center; margin-right:auto; cursor:pointer; }
    input { accent-color:#42e2ff; }
    button { font:inherit; padding:6px 10px; border-radius:6px; border:1px solid #34516b;
             color:#ebf5ff; background:#101c2d; cursor:pointer; }
    button:disabled { opacity:.45; cursor:default; }
    button:enabled:hover, :focus-visible { outline:1px solid #52e6ff; }
    #hint, #readout { color:#b6cce0; font-size:13px; margin:8px 0; }
    #readout { font-variant-numeric:tabular-nums; min-height:1.5em; }
    #off-scale { color:#ffcf54; font:12px/1.6 ui-monospace,Consolas,monospace; }
    svg { display:block; width:100%; height:clamp(335px,48vh,540px); background:#081221;
          border-radius:7px; cursor:crosshair; touch-action:none; user-select:none;
          font:11px ui-monospace,Consolas,monospace; }
    svg g { pointer-events:none; }
    #drawing line { filter:drop-shadow(0 1px 1px #030a12); }
    @media (max-width:520px) { #hint, #readout { min-height:3em; } }
    """,
)


def draw_health_chart(visible, universe, symbols):
    health = visible["Market health (%)"]
    scope = ",".join(sorted(symbols)) if universe == "Custom US stocks" else universe
    _chart(key="health_drawing", data={
        "scope": scope,
        "dates": visible.index.strftime("%Y-%m-%d").tolist(),
        "values": [None if pd.isna(v) else float(v) for v in health],
        "eligible": visible["Eligible stocks"].tolist(),
    })
