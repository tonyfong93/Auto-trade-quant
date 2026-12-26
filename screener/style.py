"""Page styling that Streamlit's theme settings do not cover."""

CSS = """<style>
[data-testid="stMainBlockContainer"] { padding-top: 3.5rem; }

/* Summary cards: four per row, two on a phone. */
[class*="st-key-cards_"] {
  display: grid !important;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0.75rem;
}
[class*="st-key-cards_"] > * { width: 100% !important; min-width: 0; }
/* Detail cards: as many as fit, and the last row fills the width. */
[class*="st-key-cards_"][class*="_detail"] { display: flex !important; flex-flow: row wrap; }
[class*="st-key-cards_"][class*="_detail"] > * { flex: 1 1 150px !important; width: auto !important; }
[data-testid="stHeadingDivider"] { background-color: #2a313c !important; height: 1px; }
[data-testid="stMetric"] {
  background: #161b22;
  transition: transform 0.18s ease, border-color 0.18s ease;
}
[data-testid="stMetricLabel"] { color: #8b949e; }

@keyframes rise { from { opacity: 0; transform: translateY(10px); } }
@keyframes appear { from { opacity: 0; } }
[data-testid="stMetric"] { animation: rise 0.35s ease-out backwards; }
[class*="st-key-cards_"] > :nth-child(2) [data-testid="stMetric"] { animation-delay: 0.05s; }
[class*="st-key-cards_"] > :nth-child(3) [data-testid="stMetric"] { animation-delay: 0.1s; }
[class*="st-key-cards_"] > :nth-child(4) [data-testid="stMetric"] { animation-delay: 0.15s; }
[class*="st-key-cards_"] > :nth-child(5) [data-testid="stMetric"] { animation-delay: 0.2s; }
[data-testid="stVegaLiteChart"], [data-testid="stDataFrame"], [data-testid="stAlert"] {
  animation: appear 0.45s ease-out;
}
[data-testid="stBaseButton-primaryFormSubmit"] { transition: filter 0.18s ease, transform 0.1s ease; }
[data-testid="stBaseButton-primaryFormSubmit"]:active { transform: scale(0.98); }

@media (hover: hover) {
  [data-testid="stMetric"]:hover { transform: translateY(-2px); border-color: #2f81f7; }
  [data-testid="stBaseButton-primaryFormSubmit"]:hover { filter: brightness(1.1); }
}
@media (max-width: 640px) {
  [class*="st-key-cards_"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (prefers-reduced-motion: reduce) {
  [data-testid] { animation: none !important; transition: none !important; }
}
</style>"""
