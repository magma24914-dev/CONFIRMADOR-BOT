"""Envío de señales detalladas a Telegram (Trampas SM v5 + Confirmador Pro 5m)."""
import logging
import time
from datetime import datetime, timezone

import requests

from strategy import Signal

log = logging.getLogger("telegram")


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str):
        self.token = (token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.enabled = bool(self.token and self.chat_id)
        if not self.enabled:
            log.warning("Telegram desactivado (faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID)")

    def send(self, text: str) -> bool:
        if not self.enabled:
            log.info("[TG OFF] %s", text.replace("\n", " | ")[:200])
            return False
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        for intento in (1, 2):
            try:
                r = requests.post(url, json={
                    "chat_id": self.chat_id,
                    "text": text[:4000],
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                }, timeout=15)
                if r.ok:
                    return True
                if r.status_code == 429 and intento == 1:
                    retry = 3
                    try:
                        retry = int(r.json()["parameters"]["retry_after"])
                    except Exception:
                        pass
                    log.warning("Telegram 429; espero %ss", retry)
                    time.sleep(retry)
                    continue
                log.error("Telegram error %s: %s", r.status_code, r.text[:200])
                return False
            except requests.RequestException as exc:
                log.error("Error de conexión con Telegram: %s", exc)
                return False
        return False

    # ── Mensajes ────────────────────────────────────────────────────
    def notify_signal(self, sig: Signal, timeframe: str, scan_interval: int):
        emoji = "🟢" if sig.side == "LONG" else "🔴"
        fecha = datetime.fromtimestamp(sig.timestamp / 1000, tz=timezone.utc)
        rr = sig.reward_r
        pct_stop = sig.risk / sig.limit * 100 if sig.limit else 0
        lineas = [
            f"{emoji} <b>SEÑAL {sig.side}</b> — {sig.symbol}",
            "📈 Trampas SM v5 + Confirmador Pro 5m",
            f"🕐 Vela {timeframe} cerrada · {fecha:%Y-%m-%d %H:%M} UTC",
            "",
            f"📌 <b>ORDEN LÍMITE: <code>{sig.limit:.6g}</code></b>",
            f"   ⏳ Si no se llena en {sig.expiry_bars} velas, cancélala",
            f"🛑 Stop Loss: <code>{sig.stop:.6g}</code>  (-{pct_stop:.2f}%)",
            f"🎯 TP1 (+1R, cierra 50% → stop a entrada): <code>{sig.tp1:.6g}</code>",
            f"🎯 TP2 (+2R, cierra resto): <code>{sig.tp2:.6g}</code>",
            f"⚖️ Ratio B/R: <b>{rr:.2f} R</b>",
            "",
            f"✅ <b>Filtros v5:</b> {sig.filtros_txt}",
            f"⭐ <b>Volumen {sig.vol_stars}</b> · Δ {sig.delta_pct:+.0f}% · {sig.vol_ratio:.1f}x media",
            f"🎯 <b>Confluencias {sig.conf_pts}/6:</b> {sig.conf_txt}",
            "",
            "📋 <b>Por qué:</b>",
        ]
        lineas += [f"  • {r}" for r in sig.reasons]
        lineas.append(f"🔄 Próximo escaneo cada {scan_interval}s")
        self.send("\n".join(lineas))

    def notify_start(self, n_symbols: int, timeframe: str, min_vol: float,
                     min_conf: int, puntos_min: int):
        self.send(
            "🤖 <b>Escáner BingX iniciado</b>\n"
            f"Universo: hasta {n_symbols} perpetuos USDT\n"
            f"Volumen 24h mínimo: {min_vol:,.0f} USDT\n"
            f"Temporalidad: {timeframe}\n"
            f"Estrategia: Trampas SM v5 + Confirmador Pro 5m\n"
            f"Requisitos: ≥{puntos_min}/3 puntos de volumen y ≥{min_conf}/6 confluencias\n"
            "Modo: SEÑALES para trades manuales con orden límite"
        )

    def notify_error(self, texto: str):
        self.send(f"⚠️ <b>Error del escáner</b>\n{texto[:500]}")