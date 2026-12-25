"""Delta and gamma exposure from an options chain.

A chain is a DataFrame with one row per contract and the columns:
strike, t (years to expiry), iv (decimal), oi (contracts), is_call (bool).

Sign convention: calls count as positive exposure and puts as negative. This
is the common open-interest convention; it assumes nothing about who is
actually long or short each contract.
"""

import math

import numpy as np
import pandas as pd

CONTRACT_SIZE = 100
_erf = np.vectorize(math.erf, otypes=[float])


def _norm_cdf(x):
    return 0.5 * (1.0 + _erf(x / math.sqrt(2.0)))


def _norm_pdf(x):
    return np.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def greeks(spot, strike, t, iv, is_call, rate=0.04):
    """Black-Scholes delta and gamma for arrays of contracts."""
    strike = np.asarray(strike, dtype=float)
    t = np.asarray(t, dtype=float)
    iv = np.asarray(iv, dtype=float)
    is_call = np.asarray(is_call, dtype=bool)
    vol_sqrt_t = iv * np.sqrt(t)
    d1 = (np.log(spot / strike) + (rate + 0.5 * iv * iv) * t) / vol_sqrt_t
    call_delta = _norm_cdf(d1)
    delta = np.where(is_call, call_delta, call_delta - 1.0)
    gamma = _norm_pdf(d1) / (spot * vol_sqrt_t)
    return delta, gamma


def _contract_exposures(chain, spot, rate):
    delta, gamma = greeks(
        spot, chain["strike"], chain["t"], chain["iv"], chain["is_call"], rate
    )
    oi = chain["oi"].to_numpy(dtype=float)
    sign = np.where(chain["is_call"].to_numpy(dtype=bool), 1.0, -1.0)
    # Dollar delta, and dollar gamma per 1% move in the underlying.
    dex = delta * oi * CONTRACT_SIZE * spot
    gex = sign * gamma * oi * CONTRACT_SIZE * spot * spot * 0.01
    return dex, gex


def exposure_by_strike(chain, spot, rate=0.04):
    """Return call/put/net delta and gamma exposure in dollars per strike."""
    dex, gex = _contract_exposures(chain, spot, rate)
    is_call = chain["is_call"].to_numpy(dtype=bool)
    frame = pd.DataFrame(
        {
            "strike": chain["strike"].to_numpy(dtype=float),
            "call_dex": np.where(is_call, dex, 0.0),
            "put_dex": np.where(is_call, 0.0, dex),
            "call_gex": np.where(is_call, gex, 0.0),
            "put_gex": np.where(is_call, 0.0, gex),
        }
    )
    table = frame.groupby("strike").sum().sort_index()
    table["net_dex"] = table["call_dex"] + table["put_dex"]
    table["net_gex"] = table["call_gex"] + table["put_gex"]
    return table


def net_gex_at(chain, spot, rate=0.04):
    return float(_contract_exposures(chain, spot, rate)[1].sum())


def gamma_flip(chain, spot, span=0.3, steps=121, rate=0.04):
    """Price nearest to spot where net gamma exposure changes sign, or None.

    Net gamma is re-priced across hypothetical spot prices within +/- span of
    the current spot, holding implied volatility and open interest fixed.
    """
    grid = np.linspace(spot * (1 - span), spot * (1 + span), steps)
    values = np.array([net_gex_at(chain, price, rate) for price in grid])
    crossings = []
    for i in range(len(grid) - 1):
        a, b = values[i], values[i + 1]
        if a == 0.0:
            crossings.append(grid[i])
        elif a * b < 0:
            crossings.append(grid[i] + (grid[i + 1] - grid[i]) * a / (a - b))
    if not crossings:
        return None
    return float(min(crossings, key=lambda price: abs(price - spot)))


def summarize(chain, spot, rate=0.04):
    """Headline exposure numbers for one underlying."""
    table = exposure_by_strike(chain, spot, rate)
    net_dex = float(table["net_dex"].sum())
    gross_dex = float(table["call_dex"].sum() - table["put_dex"].sum())
    return {
        "net_dex": net_dex,
        # +1 means all delta is on the call side, -1 all on the put side.
        "dex_ratio": net_dex / gross_dex if gross_dex else 0.0,
        "net_gex": float(table["net_gex"].sum()),
        "gamma_flip": gamma_flip(chain, spot, rate=rate),
        "call_wall": float(table["call_gex"].idxmax()),
        "put_wall": float(table["put_gex"].idxmin()),
    }
