"""Monthly demand forecast per plant, and what to start growing now.

Several simple, explainable methods are tried on each plant. Each is tested on
the last 3 known months (fit on the months before, compare to what really
sold) and the most accurate one is used. The range shown is based on that
test error, so a plant with erratic sales gets a wider range.
"""
import math
import warnings

import numpy as np
import pandas as pd

from . import db
from .analytics import data_end, load_stock

HOLDOUT = 3


def last_full_month(df):
    end = data_end(df)
    m = end.to_period("M")
    return m if end.day == end.days_in_month else m - 1


def product_series(df, product, last):
    d = df[(df["product"] == product) & (df["month"] <= last)]
    if d.empty:
        return pd.Series(dtype=float)
    s = d.groupby("month")["qty"].sum()
    s = s.reindex(pd.period_range(s.index.min(), last, freq="M"), fill_value=0)
    return s.clip(lower=0).astype(float)


# --- methods: train (np.array) -> forecast for h months ---
def m_recent_average(y, h):
    return np.repeat(y[-3:].mean(), h)


def m_smoothed(y, h, alpha=0.4):
    level = y[0]
    for v in y[1:]:
        level = alpha * v + (1 - alpha) * level
    return np.repeat(level, h)


def m_last_year(y, h):
    if len(y) < 15:
        return None
    recent, before = y[-3:].sum(), y[-15:-12].sum()
    ratio = np.clip(recent / before, 0.5, 2.0) if before > 0 else 1.0
    base = [y[len(y) - 12 + (k % 12)] for k in range(h)]
    return np.array(base) * ratio


def m_recent_trend(y, h):
    """Level + damped trend, no seasonality: suits short histories with steady growth or decline."""
    if len(y) < 6 or y.sum() == 0:
        return None
    try:
        from statsmodels.tsa.holtwinters import ExponentialSmoothing

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = ExponentialSmoothing(y, trend="add", damped_trend=True, initialization_method="estimated").fit()
        out = fit.forecast(h)
        return None if not np.all(np.isfinite(out)) else out
    except Exception:
        return None


def m_holt_winters(y, h):
    if len(y) < 24 or y.sum() == 0:
        return None
    try:
        from statsmodels.tsa.holtwinters import ExponentialSmoothing

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = ExponentialSmoothing(
                y, trend="add", damped_trend=True, seasonal="add", seasonal_periods=12, initialization_method="estimated"
            ).fit()
        out = fit.forecast(h)
        return None if not np.all(np.isfinite(out)) else out
    except Exception:
        return None


METHODS = {
    "Recent average": m_recent_average,
    "Smoothed level": m_smoothed,
    "Recent trend": m_recent_trend,
    "Same months last year": m_last_year,
    "Seasonal trend (Holt-Winters)": m_holt_winters,
}


def forecast_series(y, horizon=6):
    """Returns (method, forecast array, typical monthly error)."""
    y = np.asarray(y, dtype=float)
    if len(y) == 0:
        return "No sales", np.zeros(horizon), 0.0
    if len(y) < HOLDOUT + 3:
        return "Too little history (average)", np.repeat(y.mean(), horizon), y.std() if len(y) > 1 else y.mean() * 0.5
    train, test = y[:-HOLDOUT], y[-HOLDOUT:]
    scores = {}
    for name, fn in METHODS.items():
        pred = fn(train, HOLDOUT)
        if pred is not None:
            scores[name] = float(np.mean(np.abs(np.clip(pred, 0, None) - test)))
    best = min(scores, key=lambda k: (round(scores[k], 6), list(METHODS).index(k)))
    fc = METHODS[best](y, horizon)
    if fc is None:  # e.g. method needs more data than the full series supports
        best, fc = "Recent average", m_recent_average(y, horizon)
    return best, np.clip(fc, 0, None), scores[best]


def history_by_source(df):
    """{system: (first full month, number of full months)} used for forecasting."""
    from .analytics import full_start

    last = last_full_month(df)
    return {s: (m, max(0, (last - m).n + 1)) for s, m in full_start(df).items()}


def forecast_all(df, horizon=6, active_only_months=12):
    """Long table: product, month, forecast, low, high, method, error."""
    if df.empty:
        return pd.DataFrame(), pd.DataFrame()
    last = last_full_month(df)
    # Each system is forecast from its own first full month and the results are added up, so a system
    # that started later (or mid-month) doesn't look like a sudden jump in sales.
    hist = history_by_source(df)
    parts = {s: df[(df["source"] == s) & (df["month"] >= start)] for s, (start, _) in hist.items()}
    all_in = max(start for start, _ in hist.values())  # first month every system is complete
    recent = set(df[df["month"] > last - active_only_months]["product"])
    rows, summary = [], []
    for product in sorted(recent):
        fc, errs, methods, ys = np.zeros(horizon), [], [], []
        for s, d in parts.items():
            y_s = product_series(d, product, last)
            if y_s.sum() <= 0:
                continue
            m_s, fc_s, err_s = forecast_series(y_s.values, horizon)
            fc += fc_s
            errs.append(err_s)
            methods.append((y_s.sum(), m_s))
            ys.append(y_s)
        if not ys:
            continue
        y = pd.concat(ys, axis=1).fillna(0).sum(axis=1).sort_index()
        err = float(np.sqrt(np.sum(np.square(errs))))
        method = max(methods)[1]  # the method used for the bigger system
        spread = 1.28 * 1.25 * err  # ~80% range, MAE -> std
        for k, v in enumerate(fc):
            rows.append({
                "product": product, "month": last + 1 + k, "forecast": float(v),
                "low": max(0.0, float(v) - spread), "high": float(v) + spread,
            })
        avg = y[y.index >= all_in][-12:].mean() if (y.index >= all_in).any() else y[-12:].mean()
        summary.append({
            "product": product, "method": method,
            "next_3_months": float(fc[:3].sum()),
            "last_3_months": float(y[-3:].sum()),
            "avg_month_last_year": float(avg),
            "error_pct": float(err / avg) if avg > 0 else None,
        })
    return pd.DataFrame(rows), pd.DataFrame(summary)


def _daily_demand(fc_product, start, end):
    """Units expected between two dates, spreading each month's forecast evenly over its days."""
    if fc_product.empty or end <= start:
        return 0.0
    rates = {r.month: r.forecast / r.month.days_in_month for r in fc_product.itertuples()}
    first, last = min(rates), max(rates)
    days = pd.date_range(start, end, inclusive="left")
    months = days.to_period("M")
    total = 0.0
    for m, n in pd.Series(1, index=months).groupby(level=0).sum().items():
        key = first if m < first else (last if m > last else m)
        total += rates.get(key, 0.0) * n
    return total


def production_plan(conn, df, fc_long):
    """What to start growing now so stock covers demand when the batch becomes saleable."""
    if fc_long.empty:
        return pd.DataFrame()
    now = data_end(df).normalize() + pd.Timedelta(days=1)
    default_grow = db.num_setting(conn, "default_grow_weeks")
    default_loss = db.num_setting(conn, "default_loss_pct")
    cover_weeks = db.num_setting(conn, "cover_weeks")
    prods = pd.read_sql_query("SELECT id, name, grow_weeks, loss_pct, active FROM products", conn)
    stock = load_stock(conn).groupby("product")["stock"].sum()
    growing = pd.read_sql_query(
        """SELECT p.name AS product, SUM(b.qty) AS qty, MIN(b.ready_on) AS next_ready
           FROM batches b JOIN products p ON p.id = b.product_id WHERE b.status = 'growing' GROUP BY p.name""",
        conn,
    ).set_index("product")

    rows = []
    for product, fc_p in fc_long.groupby("product"):
        p = prods[prods["name"] == product]
        if not p.empty and not p.iloc[0]["active"]:
            continue
        gw = p.iloc[0]["grow_weeks"] if not p.empty and pd.notna(p.iloc[0]["grow_weeks"]) else None
        lp = p.iloc[0]["loss_pct"] if not p.empty and pd.notna(p.iloc[0]["loss_pct"]) else None
        grow_weeks = float(gw) if gw is not None else default_grow
        loss = min(float(lp) if lp is not None else default_loss, 90) / 100
        ready = now + pd.Timedelta(weeks=grow_weeks)
        until_ready = _daily_demand(fc_p, now, ready)
        window = _daily_demand(fc_p, ready, ready + pd.Timedelta(weeks=cover_weeks))
        on_hand = float(stock.get(product, 0) or 0)
        in_growth = float(growing["qty"].get(product, 0) or 0) if not growing.empty else 0.0
        supply = max(on_hand, 0) + in_growth * (1 - loss)
        start_qty = math.ceil(max(0.0, until_ready + window - supply) / (1 - loss))
        short = max(on_hand, 0) + in_growth * (1 - loss) < until_ready
        if start_qty > 0 and short:
            note = "Start now. Stock may also run out before this batch is ready"
        elif start_qty > 0:
            note = "Start now"
        elif short:
            note = "Enough planned overall, but may run short before batches are ready"
        else:
            note = "Covered"
        rows.append({
            "product": product, "start_qty": start_qty, "ready_on": ready.date(), "stock": on_hand,
            "growing": in_growth, "demand_until_ready": round(until_ready), "demand_after_ready": round(window),
            "grow_weeks": grow_weeks, "loss_pct": loss * 100, "uses_defaults": gw is None or lp is None, "note": note,
        })
    return pd.DataFrame(rows).sort_values(["start_qty", "demand_until_ready"], ascending=False).reset_index(drop=True)
