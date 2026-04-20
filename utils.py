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

def get_georgia_time():
    """Повертає поточний час у часовому поясі Батумі/Тбілісі (UTC+4)"""
    return datetime.now(timezone.utc) + timedelta(hours=4)