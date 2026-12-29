"""Cliente REST público de BingX (sin claves: solo datos de mercado).

Endpoints usados (documentación: open-api.bingx.com, sección Swap):
  GET /openApi/swap/v2/quote/contracts  -> todos los contratos perpetuos
  GET /openApi/swap/v2/quote/ticker     -> tickers 24h de todos los símbolos
  GET /openApi/swap/v2/quote/klines     -> velas de un símbolo
"""
import logging
import time

import requests

log = logging.getLogger("bingx")


class BingXError(Exception):
    """Error devuelto por la API de BingX."""


class BingXPublicClient:
    def __init__(self, base_url: str = "https://open-api.bingx.com"):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()

    def _get(self, path: str, params: dict = None):
        params = params or {}
        url = self.base_url + path
        for intento in range(3):
            try:
                r = self.session.get(url, params=params, timeout=15)
                if r.status_code == 429:  # rate limit: esperar y reintentar
                    time.sleep(3 * (intento + 1))
                    continue
                data = r.json()
            except (requests.RequestException, ValueError) as exc:
                if intento == 2:
                    raise BingXError(f"Fallo de red/JSON en {path}: {exc}") from exc
                time.sleep(2)
                continue
            code = data.get("code")
            if code is not None and code not in (0, 200, "0"):
                raise BingXError(f"{path} -> [{code}] {data.get('msg')}")
            return data.get("data", data)
        raise BingXError(f"{path}: rate limit agotado")

    # ── Datos de mercado ────────────────────────────────────────────
    def get_contracts(self) -> list:
        """Todos los contratos perpetuos disponibles."""
        data = self._get("/openApi/swap/v2/quote/contracts")
        return data if isinstance(data, list) else []

    def get_tickers(self) -> list:
        """Tickers 24h de todos los símbolos (volumen, último precio...)."""
        data = self._get("/openApi/swap/v2/quote/ticker")
        return data if isinstance(data, list) else []

    def get_klines(self, symbol: str, interval: str = "5m", limit: int = 300) -> list:
        data = self._get("/openApi/swap/v2/quote/klines",
                         {"symbol": symbol, "interval": interval, "limit": limit})
        out = []
        for k in data or []:
            try:
                out.append({
                    "time": int(k.get("time", 0)),
                    "open": float(k.get("open", 0)),
                    "high": float(k.get("high", 0)),
                    "low": float(k.get("low", 0)),
                    "close": float(k.get("close", 0)),
                    "volume": float(k.get("volume", 0)),
                })
            except (TypeError, ValueError):
                continue
        return out