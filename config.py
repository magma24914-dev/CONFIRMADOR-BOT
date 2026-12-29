"""Configuración del escáner Trampas SM v5 + Confirmador Pro 5m."""
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _s(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _i(key: str, default: int) -> int:
    raw = os.getenv(key)
    try:
        return int(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _f(key: str, default: float) -> float:
    raw = os.getenv(key)
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _b(key: str, default: bool = False) -> bool:
    raw = os.getenv(key)
    if raw in (None, ""):
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_hours(raw: str) -> List[Tuple[int, int]]:
    """'07:00-10:00,13:30-16:00' -> [(420, 600), (810, 960)] en minutos UTC."""
    out: List[Tuple[int, int]] = []
    for part in raw.split(","):
        part = part.strip()
        if "-" not in part:
            continue
        a, b = part.split("-", 1)
        try:
            ah, am = a.strip().split(":")
            bh, bm = b.strip().split(":")
            out.append((int(ah) * 60 + int(am), int(bh) * 60 + int(bm)))
        except ValueError:
            continue
    return out


def _parse_session(raw: str) -> Optional[Tuple[int, int]]:
    """'0700-1000' -> (420, 600) en minutos."""
    try:
        a, b = raw.split("-")
        return (int(a[:2]) * 60 + int(a[2:4]), int(b[:2]) * 60 + int(b[2:4]))
    except Exception:
        return None


@dataclass
class Config:
    # Infraestructura
    tg_token: str = ""
    tg_chat: str = ""
    base_url: str = "https://open-api.bingx.com"
    # Universo
    timeframe: str = "5m"
    kline_limit: int = 300
    top_n: int = 150
    min_quote_volume: float = 1_000_000
    scan_interval: int = 60
    request_delay: float = 0.2
    # Trampa de liquidez (Trampas SM v5)
    trap_lookback: int = 20
    trap_vol_mult: float = 1.8
    velas_conf: int = 3
    margen_atr: float = 0.2
    # Filtros de bloque v5
    use_htf_trend: bool = True
    tf_htf: str = "1h"
    htf_len: int = 200
    htf_cache_seconds: int = 900
    use_adx: bool = True
    adx_min: float = 20.0
    use_cierre: bool = True
    fraccion: float = 0.66
    max_vela_atr: float = 3.0
    # Puntos de volumen (mínimo para entrar)
    puntos_min: int = 2
    rvol_min: float = 1.8
    delta_min: float = 15.0
    # Confluencias (Confirmador Pro 5m)
    use_pila: bool = True
    use_delta_conf: bool = True
    conf_delta_min: float = 10.0
    use_ses_conf: bool = True
    ses_lon: str = "0700-1000"
    ses_ny: str = "1330-1600"
    use_btc: bool = True
    btc_symbol: str = "BTC-USDT"
    btc_min: float = 0.3
    use_roc: bool = True
    daily_kline_limit: int = 100
    daily_cache_seconds: int = 3600
    min_conf: int = 4
    # Gestión sugerida de la señal
    tp1_r: float = 1.0
    tp2_r: float = 2.0
    limit_offset_atr: float = 0.1
    expiry_bars: int = 3
    min_stop_pct: float = 0.3
    max_stop_atr: float = 2.5
    # Horario global (UTC); vacío = 24/7
    hours: List[Tuple[int, int]] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            tg_token=_s("TELEGRAM_BOT_TOKEN"),
            tg_chat=_s("TELEGRAM_CHAT_ID"),
            base_url=_s("BINGX_BASE_URL", "https://open-api.bingx.com"),
            timeframe=_s("TIMEFRAME", "5m"),
            kline_limit=min(1000, max(100, _i("KLINE_LIMIT", 300))),
            top_n=max(1, _i("TOP_N", 150)),
            min_quote_volume=_f("MIN_QUOTE_VOLUME", 1_000_000),
            scan_interval=max(30, _i("SCAN_INTERVAL", 60)),
            request_delay=max(0.0, _f("REQUEST_DELAY", 0.2)),
            trap_lookback=max(5, _i("TRAP_LOOKBACK", 20)),
            trap_vol_mult=_f("TRAP_VOL_MULTIPLIER", 1.8),
            velas_conf=max(1, _i("VELAS_CONFIRMACION", 3)),
            margen_atr=_f("MARGIN_ATR", 0.2),
            use_htf_trend=_b("USE_HTF_TREND", True),
            tf_htf=_s("TF_HTF", "1h"),
            htf_len=max(20, _i("HTF_LEN", 200)),
            htf_cache_seconds=max(60, _i("HTF_CACHE_SECONDS", 900)),
            use_adx=_b("USE_ADX", True),
            adx_min=_f("ADX_MIN", 20.0),
            use_cierre=_b("USE_CIERRE_FUERTE", True),
            fraccion=min(0.9, max(0.5, _f("FRACCION_CIERRE", 0.66))),
            max_vela_atr=max(1.0, _f("MAX_VELA_ATR", 3.0)),
            puntos_min=max(0, min(3, _i("PUNTOS_MIN", 2))),
            rvol_min=_f("RVOL_MIN", 1.8),
            delta_min=_f("DELTA_MIN", 15.0),
            use_pila=_b("USE_PILA_EMAS", True),
            use_delta_conf=_b("USE_DELTA_CONF", True),
            conf_delta_min=_f("CONF_DELTA_MIN", 10.0),
            use_ses_conf=_b("USE_SESION_CONF", True),
            ses_lon=_s("SES_LONDRES", "0700-1000"),
            ses_ny=_s("SES_NY", "1330-1600"),
            use_btc=_b("USE_BTC", True),
            btc_symbol=_s("BTC_SYMBOL", "BTC-USDT"),
            btc_min=_f("BTC_MIN", 0.3),
            use_roc=_b("USE_ROC50", True),
            daily_kline_limit=min(200, max(60, _i("DAILY_KLINE_LIMIT", 100))),
            daily_cache_seconds=max(300, _i("DAILY_CACHE_SECONDS", 3600)),
            min_conf=max(0, min(6, _i("MIN_CONFLUENCIAS", 4))),
            tp1_r=_f("TP1_R", 1.0),
            tp2_r=_f("TP2_R", 2.0),
            limit_offset_atr=max(0.0, _f("LIMIT_OFFSET_ATR", 0.1)),
            expiry_bars=max(1, _i("EXPIRY_BARS", 3)),
            min_stop_pct=_f("MIN_STOP_PCT", 0.3),
            max_stop_atr=_f("MAX_STOP_ATR", 2.5),
            hours=_parse_hours(_s("TRADING_HOURS_UTC")),
        )

    def in_session(self, moment: datetime) -> bool:
        """Horario global de escaneo (TRADING_HOURS_UTC)."""
        if not self.hours:
            return True
        minutes = moment.hour * 60 + moment.minute
        return any(a <= minutes < b for a, b in self.hours)

    def in_session_conf(self, moment: datetime) -> bool:
        """Confluencia de horas líquidas (Londres/NY)."""
        if not self.use_ses_conf:
            return True
        minutes = moment.hour * 60 + moment.minute
        for raw in (self.ses_lon, self.ses_ny):
            win = _parse_session(raw)
            if win and win[0] <= minutes < win[1]:
                return True
        return False