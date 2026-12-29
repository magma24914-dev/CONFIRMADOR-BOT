# 🤖 Escáner BingX → Telegram: Trampas SM v5 + Confirmador Pro 5m

Bot en Python que escanea **TODOS los perpetuos USDT de BingX** y envía a
Telegram señales para abrir trades **manuales con órdenes límite**, aplicando
a la vez las dos estrategias de tus Pine Scripts de TradingView:

- **Trampas Smart Money v5** (5m): barrido de liquidez + recuperación +
  filtros de bloque (tendencia 1H, ADX, cierre fuerte, vela no explosiva)
  y puntos de volumen (mínimo 2 de 3).
- **Confirmador Pro 5m**: puntaje de confluencias (mínimo 4 de 6):
  pila de EMAs 1H (Goedtel), ADX, delta de volumen, horas líquidas
  Londres/NY (Lien/Askar), BTC a favor hoy (Lien) y ROC 50 días.

**No opera tu cuenta**: no necesita API key de BingX (solo datos públicos).

## 📈 Cadencia de una señal

```
trampa (barre extremo de 20 velas + recupera + volumen 1.8x)
   → confirmación en ≤3 velas (cierre sobre el extremo de la trampa)
   → filtros de bloque v5 (tendencia, ADX, cierre, vela)
   → ≥2/3 puntos de volumen (RVOL, clímax/absorción, delta)
   → ≥4/6 confluencias del Confirmador
   → SEÑAL a Telegram con orden límite
```

## 📌 La señal incluye

- **Orden límite** = cierre ∓ 0.1×ATR (retroceso suave), caducidad sugerida
- **Stop** tras el extremo de la trampa ± 0.2×ATR
- **TP1** = +1R → cierra 50% y mueve el stop a la entrada
- **TP2** = +2R → cierra el resto
- **Ratio B/R**, checklist ✔/✘ de filtros y confluencias, volumen y delta

## 🚀 Despliegue en Railway

1. **GitHub**: sube estos archivos a un repositorio (sin `.env`).
   ```bash
   git init
   git add .
   git commit -m "Escáner Trampas v5 + Confirmador 5m"
   git remote add origin https://github.com/TU_USUARIO/TU_REPO.git
   git push -u origin main
   ```
2. **Railway**: [railway.app](https://railway.app) → *New Project* →
   *Deploy from GitHub repo*.
3. Variables mínimas: `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`
   (plantilla completa en `.env.example`).
4. Al arrancar recibirás "🤖 Escáner BingX iniciado" en Telegram.

## ⚙️ Variables principales

| Variable | Default | Descripción |
|---|---|---|
| `TOP_N` | `150` | Símbolos escaneados (los más líquidos) |
| `MIN_QUOTE_VOLUME` | `1000000` | Volumen 24h mínimo (USDT) |
| `SCAN_INTERVAL` | `60` | Segundos entre barridos |
| `MIN_CONFLUENCIAS` | `4` | Puntos del Confirmador para operar (de 6) |
| `PUNTOS_MIN` | `2` | Puntos de volumen para entrar (de 3) |
| `ADX_MIN` | `20` | ADX mínimo (filtro y confluencia) |
| `TF_HTF` | `1h` | Temporalidad de tendencia/pila de EMAs |
| `USE_BTC` | `true` | Confluencia BTC a favor hoy |
| `TRADING_HOURS_UTC` | vacío | Ventanas globales, ej. `07:00-10:00,13:30-16:00` |

## 🧠 Eficiencia (rate limits)

- El contexto 1H (tendencia/pila) se cachea 15 min por símbolo.
- El ROC 50 días (velas diarias) se cachea 1 h por símbolo.
- BTC se consulta una vez por barrido.
- Esas peticiones extra solo se hacen **cuando una trampa se confirma**,
  no en cada símbolo de cada barrido.
- Con `TOP_N=150` y `REQUEST_DELAY=0.2` un barrido tarda ~40-60 s.

## 🧪 Prueba local

```bash
pip install -r requirements.txt
python main.py   # sin .env arranca; las señales salen por consola
```

## ⚠️ Avisos

- Las señales **no son asesoramiento financiero**; gestiona tu riesgo.
- Si subes `TOP_N` o lowers `SCAN_INTERVAL`, vigila los logs de rate limit.
- El bot no gestiona posiciones (es manual): tú pones la orden límite,
  el stop y los TP en BingX según la señal recibida.