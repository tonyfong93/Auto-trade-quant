"""Shared dashboard presentation and responsive layouts."""

from urllib.parse import quote

BRAND = '<div class="brand"><i aria-hidden="true"></i>AutoTrade<span>Quant</span></div>'


def _wave_image():
    """Create one decorative vector layer at import time, then move it with CSS."""
    lines = ''.join(
        f'<path d="M0 {90 + i} C120 {160 - i * 4} 160 {-80 + i * 6} 285 {77 + i} '
        f'S450 {115 - i * 6} 565 {48 + 3 * i} S690 {130 - i * 4} 740 60"/>'
        for i in range(27)
    )
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 740 180" fill="none">
        <defs><linearGradient id="s"><stop stop-color="#0ac9ef"/>
        <stop offset=".48" stop-color="#a177ff"/><stop offset=".81" stop-color="#43ebff"/>
        <stop offset="1" stop-color="#6e75fc"/></linearGradient></defs>
        <g stroke="url(#s)" stroke-width="1">{lines}</g></svg>'''
    return 'url("data:image/svg+xml,' + quote(svg) + '")'


def health_panel(detail, total, rating, above, eligible):
    labels = {
        "Very strong": ("非常強", "#43d6ae"), "Strong": ("偏強", "#43d6ae"),
        "Neutral": ("中性", "#e6c16a"), "Weak": ("偏弱", "#ff9f78"),
        "Very weak": ("非常弱", "#ff818b"),
    }
    if rating is None:
        summary = f"<p>Insufficient coverage</p><small>{eligible} of {total} stocks have 50 sessions of prices. At least 80% required.</small>"
    else:
        translation, color = labels[rating]
        share = above / eligible
        summary = f"""
            <div class="score"><strong>{share:.1%}</strong>
            <span style="color:{color}">{rating} · {translation}</span></div>
            <small>{above} of {eligible} stocks above their 50-day average</small>
            <div class="scale"><i style="left:{share:%}"></i></div>
            <small style="display:flex;justify-content:space-between"><span>Very weak</span><span>Neutral</span><span>Very strong</span></small>"""
    rows = []
    for window in (20, 50, 200):
        average = detail[f"SMA {window}"]
        count = average.count()
        passing = (detail["Latest"] > average).sum()
        ratio = passing / count if count else 0
        value = f"{ratio:.1%}" if count else "N/A"
        rows.append(f"""<div class="ma-row"><span>{window}-day <small>({passing}/{count})</small></span>
            <b>{value}</b></div><div class="track"><i style="width:{ratio:%}"></i></div>""")
    return f"""<div class="health-panel">
        <section><div class="eyebrow">Market health · 市場健康度</div>{summary}</section>
        <section><div class="eyebrow">Above moving average</div>{''.join(rows)}</section>
    </div>"""

CSS = """<style>
:root {
  --panel:#0c1829; --line:#233950; --muted:#a6bdd4; --accent:#52e6ff; --violet:#ae97ff;
  --snap:cubic-bezier(.16,1,.3,1); --mono:ui-monospace,Consolas,monospace;
}
[data-testid="stMain"] {
  background:radial-gradient(ellipse at 88% 0%,#663ce622,transparent 46%),
    linear-gradient(#4ad5ff06 1px,transparent 1px) 0 0/36px 36px,
    linear-gradient(90deg,#4ad5ff06 1px,transparent 1px) 0 0/36px 36px,#060b14;
  font-variant-numeric:tabular-nums;
}
[data-testid="stMainBlockContainer"] { padding: 4.5rem 3rem; max-width: 1520px; }
[data-testid="stSidebar"] { border-right:1px solid var(--line); background:linear-gradient(165deg,#0b2033,#09111f 32%,#0c1123); }
[data-testid="stSidebarUserContent"] { padding-top: 1rem; }
.brand { display:flex; align-items:center; font-size:1.35rem; font-weight:700; letter-spacing:-.04em; margin-bottom:1rem; }
.brand i { width:32px; height:30px; margin-right:.65rem; background:linear-gradient(145deg,#b3fcff,#21d4fb 50%,#9062ff);
  clip-path:polygon(0 90%,38% 5%,62% 5%,100% 90%,74% 90%,50% 34%,36% 66%,55% 66%,65% 90%); }
.brand span { color:var(--accent); margin-left:.25rem; text-shadow:0 0 18px #10deff55; }
.eyebrow { color:var(--accent); font:700 .8rem var(--mono); letter-spacing:.15em; text-transform:uppercase; }
.st-key-section [role="radiogroup"] { gap:.25rem; counter-reset:page; align-items:stretch; }
.st-key-section [role="radiogroup"] > div { width:100%; }
.st-key-section label:has(input) {
  display:flex; flex-direction:row; align-items:center; counter-increment:page;
  padding:.62rem .75rem; margin:0; border-radius:5px; color:var(--muted);
  width:100%; transition:transform 150ms var(--snap);
}
.st-key-section label:has(input)::before { content:counter(page,decimal-leading-zero); font: .8rem var(--mono); margin-right:.85rem; color:#849db7; }
.st-key-section [data-testid="stRadioOption"] > div > div:first-child:not([data-testid]) { display:none; }
.st-key-section label:has(input):hover { background:#14273c; transform:translateX(2px); }
.st-key-section label:has(input:checked) { background:linear-gradient(95deg,#00d9ff24,#635afa15); color:white; box-shadow:inset 3px 0 var(--accent); }
.st-key-section label:has(input:checked)::before { color:var(--accent); }
.st-key-section label:has(input:focus-visible) { outline:2px solid var(--accent); }
[data-testid="stSidebar"] [data-testid="stForm"] { border:0; padding:0; }
[data-testid="stCaptionContainer"], [data-testid="stMetricLabel"] { color:var(--muted); }
[data-testid="stHeadingDivider"] { background:linear-gradient(90deg,#52e6ff88,#7559ff66 32%,transparent) !important; height:1px; }
h1,h2,h3 { letter-spacing:-.025em; }
.st-key-hero {
  position:relative; isolation:isolate; overflow:hidden; padding:1.4rem 1.6rem;
  border:1px solid #28455f; border-radius:10px;
  background:radial-gradient(ellipse at 95% 30%,#5622a435,transparent 55%),linear-gradient(110deg,#0b2033,#0b1224 60%);
}
.st-key-hero::before, .st-key-hero::after { content:""; position:absolute; z-index:-1; pointer-events:none; }
.st-key-hero::before {
  inset:-12% -10% -12% 38%; background:WAVE_IMAGE center right / cover no-repeat;
  mask-image:linear-gradient(90deg,transparent,#000 44%); opacity:.85;
}
.st-key-hero::after { height:2px; width:30%; bottom:0; left:0; background:linear-gradient(90deg,transparent,var(--accent),transparent); }
.st-key-hero .eyebrow::before { content:'//'; color:var(--violet); margin-right:.65rem; }
.st-key-hero h1 { padding:.4rem 0 .6rem; letter-spacing:-.04em; }
.st-key-hero [data-testid="stCaptionContainer"] { max-width:62%; margin-top:.55rem; }
.st-key-hero [data-testid="stCaptionContainer"] p { color:#bdd3e5; }
[data-testid="stMetric"], .health-panel {
  position:relative; background:linear-gradient(120deg,#102439,#0b1424 78%); font-variant-numeric:tabular-nums;
}
[data-testid="stMetric"] { transition:transform 160ms var(--snap); }
[data-testid="stMetric"]::before, .health-panel::before {
  content:""; position:absolute; right:0; top:0; width:18px; height:12px; border-radius:0 7px 0 0;
  border-top:2px solid var(--accent); border-right:2px solid var(--accent); opacity:.8; pointer-events:none;
}
[class*="st-key-cards_"] > :nth-child(even) [data-testid="stMetric"]::before { border-color:var(--violet); }
[data-testid="stMetric"]::after {
  content:""; position:absolute; inset:0; border-radius:inherit; pointer-events:none; opacity:0;
  box-shadow:inset 0 0 0 1px #52e6ff80,0 6px 20px #00bdff16; transition:opacity 160ms var(--snap);
}
[data-testid="stMetricValue"] { font:600 1.5rem var(--mono); letter-spacing:-.045em; }
[data-testid="stMetricLabel"] p { font-size:.92rem; color:#b6cce0; }
[data-testid="stBaseButton-primaryFormSubmit"] {
  position:relative; overflow:hidden; background:linear-gradient(110deg,#37e5ff,#73b4ff); color:#041421; border:0;
  box-shadow:0 3px 18px #19d7ff21; transition:transform 120ms var(--snap);
}
[data-testid="stBaseButton-primaryFormSubmit"] p { font-weight:700; }
[data-testid="stBaseButton-primaryFormSubmit"]::after {
  content:""; position:absolute; inset:0; background:linear-gradient(110deg,transparent 25%,#ffffff66,transparent 75%);
  transform:translateX(-100%); pointer-events:none;
}
[data-testid="stBaseButton-primaryFormSubmit"]:active { transform:scale(.98); }
[data-testid="stDataFrame"], [data-testid="stVegaLiteChart"] { border-radius:8px; box-shadow:0 0 0 1px #233c55,0 8px 28px #0002; }
[class*="st-key-cards_"] { display:grid !important; grid-template-columns:repeat(4,minmax(0,1fr)); gap:.85rem; }
[class*="st-key-cards_"] > * { width:100% !important; min-width:0; }
/* Only five-card groups need to wrap freely. Day detail uses the regular 4 × 2 grid. */
:is(.st-key-cards_swing_detail, .st-key-cards_alerts_detail) { display:flex !important; flex-flow:row wrap; }
:is(.st-key-cards_swing_detail, .st-key-cards_alerts_detail) > * { flex:1 1 155px !important; width:auto !important; }
.st-key-cards_day_detail > *,
.st-key-cards_day_detail [data-testid="stMetric"] { height:100% !important; }
.st-key-cards_day_detail [data-testid="stMetricValue"] > div,
.st-key-cards_day_detail [data-testid="stMetricLabel"] p { white-space:normal; overflow-wrap:anywhere; }
.st-key-cards_breadth > :first-child [data-testid="stMetricValue"] { color:#43d6ae; }
.st-key-cards_breadth > :nth-child(2) [data-testid="stMetricValue"] { color:#ff818b; }
.health-panel { display:grid; grid-template-columns:1fr 1fr; border:1px solid var(--line); border-radius:8px; }
.health-panel section { padding:1.45rem; min-width:0; }
.health-panel section + section { border-left:1px solid var(--line); }
.health-panel .score { display:flex; align-items:center; gap:.9rem; flex-wrap:wrap; margin:.8rem 0; }
.score strong { font-size:2.4rem; letter-spacing:-.04em; line-height:1.2; }
.score span { background:#ffffff09; border:1px solid currentColor; padding:.3rem .75rem; border-radius:2rem; font-weight:600; }
.health-panel small { color:var(--muted); font-size:.92rem; }
.scale,.track { height:7px; border-radius:6px; background:#293951; }
.scale { position:relative; margin:1.2rem 0 .6rem; background:linear-gradient(to right,#e46173 25%,#ef976b 25% 40%,#e6c16a 40% 60%,#44c3ae 60% 75%,#28ad83 75%); }
.scale i { position:absolute; top:50%; transform:translate(-50%,-50%); width:14px; height:14px; border-radius:50%; background:white; border:3px solid #0b111b; box-shadow:0 0 0 1px white; }
.ma-row { display:flex; justify-content:space-between; margin:1rem 0 .35rem; gap:.5rem; }
.track i { display:block; background:linear-gradient(90deg,#776cff,#41e5ff); height:100%; border-radius:6px; transform-origin:left; }
@keyframes signal-in { from { opacity:0; transform:translateY(5px); } }
@keyframes wire-drift { to { transform:translate3d(-4%,3%,0) scale(1.05); } }
@keyframes sweep { from { transform:translateX(-100%); } to { transform:translateX(340%); } }
@keyframes fill-track { from { transform:scaleX(0); } }
@media (prefers-reduced-motion:no-preference) {
  .st-key-hero::before { animation:wire-drift 9s ease-in-out infinite alternate; }
  .st-key-hero::after { animation:sweep 5s linear infinite; }
  .st-key-hero, .health-panel, [class*="st-key-cards_"] > * { animation:signal-in 200ms var(--snap); }
  .track i { animation:fill-track 220ms var(--snap); }
  [data-testid="stBaseButton-primaryFormSubmit"]:hover::after { animation:sweep 220ms var(--snap); }
}
@media (hover:hover) and (prefers-reduced-motion:no-preference) {
  [data-testid="stMetric"]:hover { transform:translateY(-2px); }
  [data-testid="stMetric"]:hover::after { opacity:1; }
}
@media (prefers-reduced-motion:reduce) {
  .st-key-section label:has(input):hover, [data-testid="stBaseButton-primaryFormSubmit"]:active { transform:none; }
}
@media(max-width:1000px) {
  [data-testid="stMainBlockContainer"] { padding-inline:1.25rem; }
  [class*="st-key-cards_"] { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .health-panel { grid-template-columns:1fr; }
  .health-panel section + section { border-left:0; border-top:1px solid var(--line); }
}
@media(max-width:520px) {
  .st-key-breadth_range button { min-width:0; padding-inline:.38rem; }
  .st-key-hero { padding:1.15rem; }
  .st-key-hero::before { opacity:.25; inset:0 -25% 0 8%; }
  .st-key-hero h1 { font-size:1.65rem; }
  .st-key-hero [data-testid="stCaptionContainer"] { max-width:100%; }
  .health-panel section { padding:1rem; }
  [data-testid="stMetricValue"] { font-size:1.25rem; }
}
</style>""".replace("WAVE_IMAGE", _wave_image())
