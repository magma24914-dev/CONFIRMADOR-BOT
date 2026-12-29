"""Indicadores técnicos (pandas), equivalentes a ta.* de Pine."""
import numpy as np
import pandas as pd


def build_df(klines: list) -> pd.DataFrame:
    """Convierte velas de BingX en un DataFrame limpio y ordenado."""
    df = pd.DataFrame(klines)
    if df.empty:
        return df
    for col in ("time", "open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("time").reset_index(drop=True)
    return df


def sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).mean()


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    return pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ATR con suavizado de Wilder, como ta.atr() en Pine."""
    return true_range(df).ewm(alpha=1.0 / length, adjust=False).mean()


def highest(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).max()


def lowest(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).min()


def dmi_adx(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ADX con suavizado de Wilder, como ta.dmi() en Pine."""
    high, low, close = df["high"], df["low"], df["close"]
    up = high.diff()
    down = -low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    atr_ = true_range(df).ewm(alpha=1.0 / length, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1.0 / length, adjust=False).mean() / atr_.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1.0 / length, adjust=False).mean() / atr_.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1.0 / length, adjust=False).mean()


def interval_ms(timeframe: str) -> int:
    """Duración de la temporalidad en milisegundos ('5m' -> 300000)."""
    units = {"s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000}
    unit = timeframe[-1]
    try:
        return int(timeframe[:-1]) * units.get(unit, 60_000)
    except ValueError:
        return 300_000