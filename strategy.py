"""Motor combinado: Trampas Smart Money v5 + Confirmador Pro 5m.

Flujo de una señal:
  1. TRAMPA: vela barre el extremo de las últimas N velas y lo recupera
     con mecha dominante y pico de volumen (Trampas SM v5).
  2. CONFIRMACIÓN: cierre sobre el extremo de la trampa en <= 3 velas;
     si el precio vuelve al extremo de la trampa, se anula.
  3. FILTROS DE BLOQUE v5: tendencia EMA en TF superior, ADX mínimo,
     cierre en el tramo fuerte de la vela y vela no explosiva.
  4. PUNTOS DE VOLUMEN: mínimo 2 de 3 (RVOL, clímax/absorción, delta).
  5. CONFLUENCIAS (Confirmador Pro 5m): mínimo 4 de 6
     (pila EMAs, ADX, delta, sesión Londres/NY, BTC, ROC 50 días).
  6. NIVELES: orden límite (cierre -/+ offset*ATR), stop tras el extremo
     de la trampa +/- margen*ATR, TP1 = +1R (parcial y stop a entrada),
     TP2 = +2R.
"""
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

import numpy as np
import pandas as pd

from config import Config
from indicators import atr, dmi_adx, ema, sma

log = logging.getLogger("strategy")


@dataclass
class Contexto:
    """Datos de contexto que el escáner aporta a la estrategia (con caché)."""
    htf_trend: int = 0        # 1 = EMA superior alcista, -1 = bajista, 0 = sin datos
    htf_pila: int = 0         # 1 = pila de EMAs alcista, -1 = bajista, 0 = entrelazada
    roc50: float = math.nan   # ROC 50 días de ayer
    roc50_ant: float = math.nan  # ROC 50 días de hace 5 días
    btc_animo: int = 0        # 1 = BTC sube hoy, -1 = BTC en baja, 0 = neutral/sin datos
    sesion_conf: bool = False # ¿hora de Londres/NY?


@dataclass
class Signal:
    symbol: str
    side: str                 # "LONG" | "SHORT"
    limit: float              # precio de la orden límite sugerida
    stop: float
    tp1: float
    tp2: float
    risk: float               # distancia límite-stop = 1R
    atr: float = 0.0
    vol_ratio: float = 0.0
    delta_pct: float = 0.0
    vol_stars: str = ""
    filtros_txt: str = ""
    conf_txt: str = ""
    conf_pts: int = 0
    expiry_bars: int = 3
    reasons: List[str] = field(default_factory=list)
    timestamp: int = 0        # ms de la vela de confirmación

    @property
    def reward_r(self) -> float:
        if not self.risk:
            return 0.0
        dist = (self.tp2 - self.limit) if self.side == "LONG" else (self.limit - self.tp2)
        return dist / self.risk


def _better_volume_delta(o: float, h: float, l: float, c: float, v: float) -> float:
    """Delta estimado en % (fórmula Better Volume de los Pine Scripts)."""
    if v <= 0:
        return 0.0
    rng = max(h - l, 1e-12)
    if c > o:
        compra = v * rng / (2 * rng + o - c)
    elif c < o:
        compra = v * (rng + c - o) / (2 * rng + c - o)
    else:
        compra = v * 0.5
    return 100.0 * (2 * compra - v) / v


def _build_levels(side: str, close: float, extreme: float, a: float, cfg: Config):
    """Stop tras el extremo + orden límite + TP1/TP2. None si el stop no es válido."""
    if side == "LONG":
        stop = extreme - a * cfg.margen_atr
        limit = min(close - cfg.limit_offset_atr * a, close)
        limit = max(limit, stop + a * 0.05)
    else:
        stop = extreme + a * cfg.margen_atr
        limit = max(close + cfg.limit_offset_atr * a, close)
        limit = min(limit, stop - a * 0.05)
    risk = abs(limit - stop)
    if risk <= 0:
        return None
    min_r = close * cfg.min_stop_pct / 100
    max_r = a * cfg.max_stop_atr
    if not (min_r <= risk <= max_r):
        return None
    if side == "LONG":
        tp1, tp2 = limit + risk * cfg.tp1_r, limit + risk * cfg.tp2_r
    else:
        tp1, tp2 = limit - risk * cfg.tp1_r, limit - risk * cfg.tp2_r
    return stop, limit, risk, tp1, tp2


def _f_estrellas(n: int) -> str:
    return "★★★" if n >= 3 else "★★☆" if n == 2 else "★☆☆" if n == 1 else "☆☆☆"


class TrapEngine:
    """Máquina de estados por símbolo: trampa pendiente → confirmación → señal."""

    def __init__(self):
        # symbol -> {"side", "low", "high", "bar_ts", "climax"}
        self.pending: dict = {}

    # ── Detección y confirmación ────────────────────────────────────
    def process(self, symbol: str, df: pd.DataFrame, ctx_provider,
                cfg: Config, interval: int) -> List[Signal]:
        """Procesa la última vela CERRADA. Devuelve 0 o 1 señales nuevas.

        ctx_provider: callable que devuelve el Contexto; se invoca SOLO si
        la trampa se confirma, para no gastar peticiones 1H/diarias en vano.
        """
        signals: List[Signal] = []
        n = cfg.trap_lookback
        if len(df) < n + 30:
            return signals
        last = df.iloc[-1]
        a = float(atr(df, 14).iloc[-1])
        if not a or a != a or a <= 0:
            return signals

        ts = int(last["time"])
        o, h, l, c, v = (float(last[k]) for k in ("open", "high", "low", "close", "volume"))
        dt = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
        if not cfg.in_session(dt):
            return signals  # fuera del horario global: no entrar

        vol_media = float(sma(df["volume"], 20).iloc[-1])
        vol_ratio = v / vol_media if vol_media > 0 else 0.0
        delta_pct = _better_volume_delta(o, h, l, c, v)
        rng_vela = max(h - l, 1e-12)
        cuerpo = abs(c - o)
        mecha_inf = min(o, c) - l
        mecha_sup = h - max(o, c)

        # 1) ¿Se confirma/anula/caduca la trampa pendiente?
        p = self.pending.get(symbol)
        if p and ts > p["bar_ts"]:
            bars = int(round((ts - p["bar_ts"]) / interval))
            lado = p["side"]
            if (lado == "LONG" and l < p["low"]) or (lado == "SHORT" and h > p["high"]):
                del self.pending[symbol]                     # trampa anulada
            elif (lado == "LONG" and c > p["high"]) or (lado == "SHORT" and c < p["low"]):
                del self.pending[symbol]                     # confirmada
                ctx = ctx_provider()
                sig = self._evaluate(symbol, df, p, ctx, cfg, a, vol_ratio, delta_pct, dt)
                if sig:
                    signals.append(sig)
            elif bars >= cfg.velas_conf:
                del self.pending[symbol]                     # caducada

        # 2) ¿Trampa nueva en esta vela? (sin solapar pendientes)
        if symbol not in self.pending:
            hist = df.iloc[-(n + 1):-1]
            lo_n = float(hist["low"].min())
            hi_n = float(hist["high"].max())
            vol_ok = (cfg.trap_vol_mult <= 0) or vol_ratio >= cfg.trap_vol_mult
            # Clímax/absorción en la vela de la trampa: densidad de volumen máxima
            dens = df["volume"] / (df["high"] - df["low"]).replace(0, np.nan)
            dens_max = float(dens.rolling(20, min_periods=5).max().iloc[-1])
            climax = dens_max == dens_max and float(dens.iloc[-1]) >= dens_max

            if l < lo_n and c > lo_n and c > o and mecha_inf > cuerpo and vol_ok:
                self.pending[symbol] = {"side": "LONG", "low": l, "high": h,
                                        "bar_ts": ts, "climax": climax}
            elif h > hi_n and c < hi_n and c < o and mecha_sup > cuerpo and vol_ok:
                self.pending[symbol] = {"side": "SHORT", "low": l, "high": h,
                                        "bar_ts": ts, "climax": climax}
        return signals

    # ── Evaluación de la entrada (filtros + puntos + niveles) ───────
    def _evaluate(self, symbol: str, df: pd.DataFrame, p: dict, ctx: Contexto,
                  cfg: Config, a: float, vol_ratio: float, delta_pct: float,
                  dt: datetime) -> Optional[Signal]:
        lado = p["side"]
        long = lado == "LONG"
        last = df.iloc[-1]
        h, l, c = float(last["high"]), float(last["low"]), float(last["close"])
        rng_vela = max(h - l, 1e-12)

        # 3) Filtros de BLOQUE (Trampas SM v5)
        adx_v = float(dmi_adx(df, 14).iloc[-1])
        tend_ok = (not cfg.use_htf_trend) or ctx.htf_trend == 0 or ctx.htf_trend == (1 if long else -1)
        adx_ok = (not cfg.use_adx) or (adx_v != adx_v) or adx_v >= cfg.adx_min
        cierre = (c - l) / rng_vela if long else (h - c) / rng_vela
        cierre_ok = (not cfg.use_cierre) or cierre >= cfg.fraccion
        vela_ok = rng_vela <= a * cfg.max_vela_atr
        filtros = [
            (f"Tend {cfg.tf_htf}", tend_ok),
            (f"ADX {adx_v:.0f}", adx_ok),
            (f"Cierre {cierre * 100:.0f}%", cierre_ok),
            (f"Vela {rng_vela / a:.1f}xATR", vela_ok),
        ]
        if not all(ok for _, ok in filtros):
            return None
        filtros_txt = " · ".join(f"{nom} {'✔' if ok else '✘'}" for nom, ok in filtros)

        # 4) Puntos de volumen (mínimo cfg.puntos_min de 3)
        p_rvol = vol_ratio >= cfg.rvol_min
        p_climax = bool(p.get("climax"))
        p_delta = delta_pct >= cfg.delta_min if long else delta_pct <= -cfg.delta_min
        pts_vol = int(p_rvol) + int(p_climax) + int(p_delta)
        if pts_vol < cfg.puntos_min:
            return None

        # 5) Confluencias del Confirmador (mínimo cfg.min_conf de 6)
        c1 = (not cfg.use_pila) or ctx.htf_pila == (1 if long else -1)
        c2 = (not cfg.use_adx) or (adx_v == adx_v and adx_v >= cfg.adx_min)
        c3 = (not cfg.use_delta_conf) or (delta_pct >= cfg.conf_delta_min if long
                                          else delta_pct <= -cfg.conf_delta_min)
        c4 = (not cfg.use_ses_conf) or ctx.sesion_conf
        c5 = (not cfg.use_btc) or ctx.btc_animo == (1 if long else -1)
        roc_ok = ctx.roc50 == ctx.roc50 and ctx.roc50_ant == ctx.roc50_ant
        c6 = (not cfg.use_roc) or (roc_ok and (ctx.roc50 > ctx.roc50_ant if long
                                               else ctx.roc50 < ctx.roc50_ant))
        conf = [c1, c2, c3, c4, c5, c6]
        conf_pts = int(sum(conf))
        if conf_pts < cfg.min_conf:
            return None
        conf_txt = (f"EMAs{'✔' if c1 else '✘'} ADX{'✔' if c2 else '✘'} "
                    f"Δvol{'✔' if c3 else '✘'} Sesión{'✔' if c4 else '✘'} "
                    f"BTC{'✔' if c5 else '✘'} 50d{'✔' if c6 else '✘'}")

        # 6) Niveles con orden límite
        extreme = p["low"] if long else p["high"]
        lv = _build_levels(lado, c, extreme, a, cfg)
        if not lv:
            return None
        stop, limit, risk, tp1, tp2 = lv

        reasons = [
            f"Trampa {'COMPRA' if long else 'VENTA'}: barrido del extremo de {cfg.trap_lookback} velas y recuperación",
            f"Confirmación: cierre {'sobre' if long else 'bajo'} el extremo de la trampa ({c:.6g})",
            f"Volumen {vol_ratio:.1f}x media · Δ {delta_pct:+.0f}%",
        ]
        return Signal(
            symbol=symbol, side=lado, limit=limit, stop=stop, tp1=tp1, tp2=tp2,
            risk=risk, atr=a, vol_ratio=vol_ratio, delta_pct=delta_pct,
            vol_stars=_f_estrellas(pts_vol), filtros_txt=filtros_txt,
            conf_txt=conf_txt, conf_pts=conf_pts, expiry_bars=cfg.expiry_bars,
            reasons=reasons, timestamp=int(last["time"]),
        )