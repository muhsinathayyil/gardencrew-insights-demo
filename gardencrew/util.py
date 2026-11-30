"""Small helpers: AED money formatting and product-name normalisation."""
import re

import pandas as pd


def inr(x):
    """AED 1,234,567 (whole dirhams, thousands separators). Name kept for the existing call sites."""
    if x is None or pd.isna(x):
        return "–"
    v = float(x)
    return f"{'-' if v < 0 else ''}AED {abs(v):,.0f}"


aed = inr


def short_inr(x):
    """AED 197.7K / AED 1.2M for headlines."""
    if x is None or pd.isna(x):
        return "–"
    a = abs(float(x))
    sign = "-" if x < 0 else ""
    if a >= 1e6:
        return f"{sign}AED {a / 1e6:.2f}M"
    if a >= 1e3:
        return f"{sign}AED {a / 1e3:.1f}K"
    return f"{sign}AED {a:.0f}"


def pct(x, signed=True):
    if x is None or pd.isna(x):
        return "–"
    return f"{x:+.0%}" if signed else f"{x:.0%}"


def normalize(name):
    """Comparable form of a product name: 'Areca Palm 6"' == 'areca palm 6 inch' == 'ARECA-PALM 6in'."""
    s = str(name or "").lower().strip()
    s = s.replace("''", " in ").replace('"', " in ")
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(inches|inch|in)\b", r"\1in", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(centimeters|centimetres|cm)\b", r"\1cm", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(litres|liters|litre|liter|ltr|l)\b", r"\1l", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(kilograms|kilogram|kgs|kg)\b", r"\1kg", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(grams|gram|gms|gm|g)\b", r"\1g", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def to_number(series):
    """'₹1,234.50' / '(12)' / '' -> float."""
    s = series.astype(str).str.strip()
    neg = s.str.match(r"^\(.*\)$")
    s = s.str.replace(r"[₹,\s()]|Rs\.?|INR", "", regex=True)
    out = pd.to_numeric(s, errors="coerce")
    out[neg] = -out[neg].abs()
    return out
