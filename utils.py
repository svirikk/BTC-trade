import os
import time
import logging
from datetime import datetime, timezone, timedelta
import ccxt
import pandas as pd
import requests
from dotenv import load_dotenv
from tenacity import retry, wait_fixed, stop_after_attempt

load_dotenv()

# Налаштування логування
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

# Телеграм сповіщення
class TelegramNotifier:
    def __init__(self):
        self.token = os.getenv("TELEGRAM_BOT_TOKEN")
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID")

    def send(self, message: str):
        if not self.token or not self.chat_id:
            logger.warning("Telegram не налаштовано. Повідомлення: " + message)
            return
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {"chat_id": self.chat_id, "text": message, "parse_mode": "HTML"}
        try:
            requests.post(url, json=payload, timeout=5)
        except Exception as e:
            logger.error(f"Помилка відправки в Telegram: {e}")

# Клієнт Binance з Retry-логікою
class BinanceClient:
    def __init__(self):
        self.exchange = ccxt.binance({'enableRateLimit': True})

    @retry(wait=wait_fixed(2), stop=stop_after_attempt(5))
    def get_ohlcv(self, symbol: str, timeframe: str, limit: int = 200) -> pd.DataFrame:
        try:
            ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms', utc=True)
            return df
        except Exception as e:
            logger.warning(f"Помилка з'єднання з Binance ({timeframe}): {e}. Повторна спроба...")
            raise

# utils.py

# ... (твої існуючі TelegramNotifier та BinanceClient) ...

def is_swing_high(df: pd.DataFrame, i: int, order: int = 3) -> bool:
    if i < order or i >= len(df) - order: return False
    pivot = df.iloc[i]['high']
    return (all(df.iloc[j]['high'] < pivot for j in range(i - order, i)) and
            all(df.iloc[j + 1]['high'] < pivot for j in range(i, i + order)))

def is_swing_low(df: pd.DataFrame, i: int, order: int = 3) -> bool:
    if i < order or i >= len(df) - order: return False
    pivot = df.iloc[i]['low']
    return (all(df.iloc[j]['low'] > pivot for j in range(i - order, i)) and
            all(df.iloc[j + 1]['low'] > pivot for j in range(i, i + order)))

def find_fvgs(df: pd.DataFrame) -> list:
    fvgs = []
    for i in range(2, len(df)):
        # Bullish FVG
        if df.iloc[i-2]['high'] < df.iloc[i]['low']:
            fvgs.append({'type': 'bullish', 'top': df.iloc[i]['low'], 'bottom': df.iloc[i-2]['high']})
        # Bearish FVG
        if df.iloc[i-2]['low'] > df.iloc[i]['high']:
            fvgs.append({'type': 'bearish', 'top': df.iloc[i-2]['low'], 'bottom': df.iloc[i]['high']})
    return fvgs

def detect_sweep_and_mss(df: pd.DataFrame, s_high: float, s_low: float, bias: str):
    """Ядро стратегії: Sweep -> MSS -> FVG"""
    if len(df) < 15: return None
    
    last = df.iloc[-1]
    # 1. Перевірка на Sweep (останні 5 свічок)
    recent = df.tail(5)
    swept_low = any(recent['low'] < s_low)
    swept_high = any(recent['high'] > s_high)

    # 2. Пошук MSS (Market Structure Shift)
    if swept_low and bias == "BULLISH":
        for i in range(len(df)-2, len(df)-15, -1):
            if is_swing_high(df, i):
                if last['close'] > df.iloc[i]['high']: # MSS
                    fvgs = find_fvgs(df.tail(6))
                    if any(f['type'] == 'bullish' for f in fvgs):
                        return {"dir": "LONG", "sl": recent['low'].min(), "tp_target": s_high}

    if swept_high and bias == "BEARISH":
        for i in range(len(df)-2, len(df)-15, -1):
            if is_swing_low(df, i):
                if last['close'] < df.iloc[i]['low']: # MSS
                    fvgs = find_fvgs(df.tail(6))
                    if any(f['type'] == 'bearish' for f in fvgs):
                        return {"dir": "SHORT", "sl": recent['high'].max(), "tp_target": s_low}
    return None