"""Escáner de TODOS los perpetuos USDT de BingX → señales Trampas SM v5 +
Confirmador Pro 5m a Telegram (trades manuales con órdenes límite).

No opera la cuenta: solo datos públicos. Cada barrido:
  1. Contratos + tickers 24h → universo TOP_N por volumen.
  2. Por símbolo: velas 5m cerradas → TrapEngine (trampa → confirmación).
  3. Contexto con caché: tendencia/pila 1H (15 min), ROC50 diario (1 h),
     ánimo de BTC (una vez por barrido).
  4. Señal válida → Telegram con orden límite, stop, TP1/TP2 y B/R.
"""
import logging
import math
import signal as os_signal
import time
import traceback
from collections import deque
from datetime import datetime, timezone

from bingx_client import BingXPublicClient, BingXError
from config import Config
from indicators import build_df, ema, interval_ms
from strategy import Contexto, Signal, TrapEngine
from telegram_notify import TelegramNotifier

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
log = logging.getLogger("main")


class ScannerBot:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = BingXPublicClient(cfg.base_url)
        self.tg = TelegramNotifier(cfg.tg_token, cfg.tg_chat)
        self.engine = TrapEngine()
        self.running = True
        self.seen: dict = {}        # symbol -> deque de claves enviadas
        self.htf_cache: dict = {}   # symbol -> (ts, htf_trend, htf_pila)
        self.daily_cache: dict = {} # symbol -> (ts, roc50, roc50_ant)
        self.btc_cache = (0.0, 0)   # (ts, animo)

    # ── Universo ────────────────────────────────────────────────────
    def get_universe(self) -> list:
        """Símbolos perpetuos USDT ordenados por volumen 24h (desc)."""
        contracts = self.client.get_contracts()
        validos = {c.get("symbol") for c in contracts if c.get("symbol", "").endswith("-USDT")}
        tickers = self.client.get_tickers()
        vol_map = {}
        for t in tickers:
            sym = t.get("symbol")
            if sym not in validos:
                continue
            try:
                qv = float(t.get("quoteVolume") or 0)
                if qv <= 0:
                    qv = float(t.get("volume") or 0) * float(t.get("lastPrice") or 0)
            except (TypeError, ValueError):
                continue
            vol_map[sym] = qv
        candidatos = [(s, v) for s, v in vol_map.items() if v >= self.cfg.min_quote_volume]
        candidatos.sort(key=lambda x: x[1], reverse=True)
        return [s for s, _ in candidatos[: self.cfg.top_n]]

    # ── Contexto con caché ──────────────────────────────────────────
    def _htf_ctx(self, symbol: str):
        """(tendencia, pila) de la EMA en la temporalidad superior."""
        ahora = time.time()
        hit = self.htf_cache.get(symbol)
        if hit and ahora - hit[0] < self.cfg.htf_cache_seconds:
            return hit[1], hit[2]
        trend, pila = 0, 0
        try:
            kl = self.client.get_klines(symbol, self.cfg.tf_htf,
                                         min(1000, self.cfg.htf_len + 50))
            df = build_df(kl)
            if len(df) >= self.cfg.htf_len + 5:
                c = df["close"]
                e_last = float(c.iloc[-1])
                e200 = float(ema(c, self.cfg.htf_len).iloc[-1])
                trend = 1 if e_last > e200 else -1
                e20 = float(ema(c, 20).iloc[-1])
                e50 = float(ema(c, 50).iloc[-1])
                e100 = float(ema(c, 100).iloc[-1])
                if e20 > e50 > e100 > e200:
                    pila = 1
                elif e20 < e50 < e100 < e200:
                    pila = -1
        except BingXError as exc:
            log.debug("%s: sin datos %s (%s)", symbol, self.cfg.tf_htf, exc)
        self.htf_cache[symbol] = (ahora, trend, pila)
        return trend, pila

    def _roc_ctx(self, symbol: str):
        """(roc50 ayer, roc50 hace 5 días) desde velas diarias."""
        ahora = time.time()
        hit = self.daily_cache.get(symbol)
        if hit and ahora - hit[0] < self.cfg.daily_cache_seconds:
            return hit[1], hit[2]
        roc, roc_ant = math.nan, math.nan
        try:
            kl = self.client.get_klines(symbol, "1d", self.cfg.daily_kline_limit)
            df = build_df(kl)
            closes = df["close"]
            if len(closes) >= 57:
                roc = (float(closes.iloc[-2]) / float(closes.iloc[-52]) - 1) * 100
                roc_ant = (float(closes.iloc[-7]) / float(closes.iloc[-57]) - 1) * 100
        except BingXError as exc:
            log.debug("%s: sin datos diarios (%s)", symbol, exc)
        self.daily_cache[symbol] = (ahora, roc, roc_ant)
        return roc, roc_ant

    def _btc_animo(self) -> int:
        """Ánimo de BTC hoy: +1 sube, -1 baja, 0 neutral (caché por barrido)."""
        ahora = time.time()
        if ahora - self.btc_cache[0] < self.cfg.scan_interval:
            return self.btc_cache[1]
        animo = 0
        try:
            kl = self.client.get_klines(self.cfg.btc_symbol, "1d", 3)
            df = build_df(kl)
            if len(df) >= 2:
                apertura = float(df["open"].iloc[-1])
                cierre = float(df["close"].iloc[-1])
                if apertura > 0:
                    pct = (cierre / apertura - 1) * 100
                    animo = 1 if pct >= self.cfg.btc_min else -1 if pct <= -self.cfg.btc_min else 0
        except BingXError as exc:
            log.warning("BTC: sin datos (%s)", exc)
        self.btc_cache = (ahora, animo)
        return animo

    # ── Escaneo ─────────────────────────────────────────────────────
    def _closed_df(self, symbol: str):
        raw = self.client.get_klines(symbol, self.cfg.timeframe, self.cfg.kline_limit)
        if not raw:
            return None
        df = build_df(raw)
        if len(df) < 2:
            return None
        now_ms = int(time.time() * 1000)
        # Descartar la vela en formación
        if df["time"].iloc[-1] + interval_ms(self.cfg.timeframe) > now_ms:
            df = df.iloc[:-1]
        return df if len(df) >= 2 else None

    def _already_sent(self, sig: Signal) -> bool:
        clave = f"{sig.side}|{sig.timestamp}"
        vistas = self.seen.setdefault(sig.symbol, deque(maxlen=60))
        if clave in vistas:
            return True
        vistas.append(clave)
        return False

    def _build_contexto(self, symbol: str, ts_ms: int) -> Contexto:
        dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
        trend, pila = self._htf_ctx(symbol)
        roc, roc_ant = self._roc_ctx(symbol)
        return Contexto(
            htf_trend=trend,
            htf_pila=pila,
            roc50=roc,
            roc50_ant=roc_ant,
            btc_animo=self._btc_animo(),
            sesion_conf=self.cfg.in_session_conf(dt),
        )

    def scan_once(self):
        ahora = datetime.now(timezone.utc)
        if not self.cfg.in_session(ahora):
            log.info("Fuera del horario configurado; escaneo en pausa")
            return
        universo = self.get_universe()
        log.info("Escaneando %s símbolos (volumen 24h >= %s USDT)",
                 len(universo), f"{self.cfg.min_quote_volume:,.0f}")
        n_senal = 0
        n_error = 0
        for i, symbol in enumerate(universo):
            if not self.running:
                break
            try:
                df = self._closed_df(symbol)
                if df is None:
                    continue
                # El contexto 1H/diario se pide SOLO cuando la trampa se
                # confirma (callback), ahorra peticiones en el barrido habitual.
                ctx_fn = (lambda sym=symbol, ts=int(df["time"].iloc[-1]):
                          self._build_contexto(sym, ts))
                for sig in self.engine.process(symbol, df, ctx_fn, self.cfg,
                                               interval_ms(self.cfg.timeframe)):
                    if self._already_sent(sig):
                        continue
                    self.tg.notify_signal(sig, self.cfg.timeframe, self.cfg.scan_interval)
                    n_senal += 1
                    log.info("Señal %s %s límite=%.6g conf=%d/6",
                             sig.side, sig.symbol, sig.limit, sig.conf_pts)
            except BingXError as exc:
                n_error += 1
                log.warning("%s: error de API: %s", symbol, exc)
            except Exception:
                n_error += 1
                log.error("%s: error inesperado:\n%s", symbol, traceback.format_exc())
            if self.cfg.request_delay > 0 and i < len(universo) - 1:
                time.sleep(self.cfg.request_delay)
        log.info("Barrido terminado: %s señales, %s errores", n_senal, n_error)

    # ── Bucle principal ─────────────────────────────────────────────
    def run(self):
        os_signal.signal(os_signal.SIGINT, self._stop)
        os_signal.signal(os_signal.SIGTERM, self._stop)
        try:
            universo = self.get_universe()
        except BingXError as exc:
            log.error("No se pudo cargar el universo: %s", exc)
            universo = []
        self.tg.notify_start(len(universo), self.cfg.timeframe,
                             self.cfg.min_quote_volume, self.cfg.min_conf,
                             self.cfg.puntos_min)
        log.info("Escáner iniciado: %s símbolos, tf=%s, intervalo=%ss",
                 len(universo), self.cfg.timeframe, self.cfg.scan_interval)
        while self.running:
            inicio = time.time()
            try:
                self.scan_once()
            except BingXError as exc:
                log.error("Error de API en barrido: %s", exc)
                self.tg.notify_error(str(exc))
            except Exception:
                log.error("Error en barrido:\n%s", traceback.format_exc())
            espera = max(5.0, self.cfg.scan_interval - (time.time() - inicio))
            # Dormir en trozos para responder rápido a SIGTERM
            while self.running and espera > 0:
                time.sleep(min(5.0, espera))
                espera -= 5.0
        self.tg.send("🛑 <b>Escáner detenido</b>")
        log.info("Escáner detenido")

    def _stop(self, *_args):
        self.running = False


def main():
    cfg = Config.from_env()
    if not cfg.tg_token or not cfg.tg_chat:
        log.warning("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID no definidos: "
                    "las señales solo se mostrarán por log")
    ScannerBot(cfg).run()


if __name__ == "__main__":
    main()