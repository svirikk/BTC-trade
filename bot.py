import time
from datetime import datetime, timezone
import pandas as pd
# Видалили get_georgia_time звідси:
from utils import BinanceClient, TelegramNotifier, logger 

SYMBOL = "BTC/USDT"

class SMCStrategy:
    def __init__(self):
        self.client = BinanceClient()
        self.notifier = TelegramNotifier()
        self.session_high = 0.0
        self.session_low = float('inf')
        self.bias = "NEUTRAL"
        self.active_setup = None

    def calculate_h4_bias(self) -> str:
        """Визначає тренд по H4 (базова логіка через EMA50)"""
        df = self.client.get_ohlcv(SYMBOL, '4h', limit=100)
        df['ema50'] = df['close'].ewm(span=50, adjust=False).mean()
        last_close = df.iloc[-1]['close']
        last_ema = df.iloc[-1]['ema50']
        
        bias = "BULLISH" if last_close > last_ema else "BEARISH"
        return bias

    # bot.py -> всередині класу SMCStrategy

    def map_liquidity(self):
        """Знаходить ліквідність з 00:00 UTC до 14:00 UTC (початок активності)"""
        df = self.client.get_ohlcv(SYMBOL, '30m', limit=100)
        
        # Використовуємо чистий UTC
        now_utc = datetime.now(timezone.utc)
        today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        
        # Фільтруємо свічки від 00:00 до 14:00 UTC
        mask = (df['datetime'] >= today_start) & (df['datetime'].dt.hour < 14)
        session_df = df.loc[mask]

        if not session_df.empty:
            self.session_high = session_df['high'].max()
            self.session_low = session_df['low'].min()
            logger.info(f"📊 Рівні UTC оновлено | High: {self.session_high} | Low: {self.session_low}")

    def detect_setup(self):
        """Викликає нову логіку з utils"""
        df = self.client.get_ohlcv(SYMBOL, '5m', limit=50)
        
        # Викликаємо функцію, яку ми додали в utils
        import utils 
        setup = utils.detect_sweep_and_mss(df, self.session_high, self.session_low, self.bias)
        
        if setup:
            entry = df.iloc[-1]['close']
            sl = setup['sl']
            # Розрахунок TP з мінімальним RR 1:2
            tp = entry + (abs(entry - sl) * 2) if setup['dir'] == "LONG" else entry - (abs(entry - sl) * 2)
            
            msg = (f"🔥 <b>{setup['dir']} СИГНАЛ BTC (UTC)</b>\n"
                   f"Bias: {self.bias}\n"
                   f"Вхід: {entry:.2f}\n"
                   f"SL: {sl:.2f}\n"
                   f"TP: {tp:.2f}")
            self.notifier.send(msg)
            return True
        return False

# bot.py

def main():
    logger.info("🚀 Запуск BTC UTC Bot (NY Session Strategy)...")
    bot = SMCStrategy()
    
    while True:
        try:
            # Працюємо тільки з UTC
            now_utc = datetime.now(timezone.utc)
            hour = now_utc.hour

            # 1. ПІДГОТОВКА: 13:50 - 14:00 UTC (оновлюємо рівні перед відкриттям)
            if hour == 13 and 50 <= now_utc.minute <= 59:
                bot.bias = bot.calculate_h4_bias()
                bot.map_liquidity()
                time.sleep(600) # Спимо до 14:00
                continue

            # 2. АКТИВНА ФАЗА: 14:00 - 20:00 UTC (Нью-Йоркська сесія)
            elif 14 <= hour < 20:
                if now_utc.minute % 5 == 0:
                    bot.detect_setup()
                    time.sleep(60) 
                else:
                    time.sleep(10)
            
            # 3. ПЕРЕРВА
            else:
                if now_utc.minute % 30 == 0:
                    logger.info(f"💤 UTC {now_utc.strftime('%H:%M')} — очікування сесії (14:00 UTC)")
                time.sleep(60)

        except Exception as e:
            logger.error(f"Помилка: {e}")
            time.sleep(60)

if __name__ == "__main__":
    main()