import time
import pandas as pd
from utils import BinanceClient, TelegramNotifier, logger, get_georgia_time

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

    def map_liquidity(self):
        """Знаходить максимуми та мінімуми з 00:00 до 18:00 (GET) поточного дня"""
        df = self.client.get_ohlcv(SYMBOL, '30m', limit=100)
        
        # Переводимо час датафрейму в UTC+4 для зручності фільтрації
        df['get_time'] = df['datetime'] + pd.Timedelta(hours=4)
        
        # Беремо свічки тільки за сьогоднішній день до 18:00
        today_date = get_georgia_time().date()
        mask = (df['get_time'].dt.date == today_date) & (df['get_time'].dt.hour < 18)
        session_df = df.loc[mask]

        if not session_df.empty:
            self.session_high = session_df['high'].max()
            self.session_low = session_df['low'].min()
            logger.info(f"📊 Ліквідність оновлено | High: {self.session_high:.2f} | Low: {self.session_low:.2f}")

    def detect_setup(self):
        """Шукає Sweep -> MSS -> FVG на M5"""
        df = self.client.get_ohlcv(SYMBOL, '5m', limit=20)
        
        last = df.iloc[-1]
        prev1 = df.iloc[-2]
        prev2 = df.iloc[-3]
        prev3 = df.iloc[-4]

        # 1. Пошук маніпуляції (Sweep)
        swept_low = prev2['low'] < self.session_low and prev2['close'] > self.session_low
        swept_high = prev2['high'] > self.session_high and prev2['close'] < self.session_high

        # 2. Пошук FVG (Imbalance) між prev3 та prev1
        bullish_fvg = prev3['high'] < prev1['low']
        bearish_fvg = prev3['low'] > prev1['high']

        # Сетап LONG (Після зняття лоу і формування бичачого FVG)
        if swept_low and bullish_fvg and self.bias == "BULLISH":
            entry = prev1['low'] # Вхід на тесті FVG
            sl = prev2['low']    # Стоп за локальний мінімум маніпуляції
            tp = entry + ((entry - sl) * 2) # Мінімальний RR 1:2
            
            msg = (f"🟢 <b>LONG СИГНАЛ: {SYMBOL}</b>\n"
                   f"Сценарій: Sweep Session Low + M5 MSS + FVG\n"
                   f"Entry: {entry:.2f}\n"
                   f"Stop Loss: {sl:.2f}\n"
                   f"Take Profit: {tp:.2f}")
            self.notifier.send(msg)
            logger.info(f"Знайдено LONG сетап. Entry: {entry}")
            return True

        # Сетап SHORT (Після зняття хаю і формування ведмежого FVG)
        if swept_high and bearish_fvg and self.bias == "BEARISH":
            entry = prev1['high']
            sl = prev2['high']
            tp = entry - ((sl - entry) * 2)
            
            msg = (f"🔴 <b>SHORT СИГНАЛ: {SYMBOL}</b>\n"
                   f"Сценарій: Sweep Session High + M5 MSS + FVG\n"
                   f"Entry: {entry:.2f}\n"
                   f"Stop Loss: {sl:.2f}\n"
                   f"Take Profit: {tp:.2f}")
            self.notifier.send(msg)
            logger.info(f"Знайдено SHORT сетап. Entry: {entry}")
            return True

        return False

def main():
    logger.info("🚀 Запуск BTC NY-Session Bot...")
    bot = SMCStrategy()
    bot.notifier.send("✅ Бот успішно запущено. Очікування торгової сесії...")

    while True:
        try:
            now_get = get_georgia_time()
            hour = now_get.hour

            # ФАЗА 1: Підготовка (17:00 - 18:00 GET)
            if hour == 17:
                logger.info("⏳ Підготовка до сесії. Розрахунок Bias та ліквідності...")
                bot.bias = bot.calculate_h4_bias()
                bot.map_liquidity()
                logger.info(f"Глобальний тренд H4: {bot.bias}")
                
                # Спимо до наступної 5-хвилинки
                time.sleep(300) 
                continue

            # ФАЗА 2: Активна торгівля (18:00 - 00:00 GET)
            elif 18 <= hour <= 23:
                # Виконуємо аналіз лише якщо M5 свічка щойно закрилася
                current_minute = now_get.minute
                if current_minute % 5 == 0:
                    logger.info(f"🔎 Аналіз ринку... Ціна перевіряється відносно H: {bot.session_high} / L: {bot.session_low}")
                    bot.detect_setup()
                    
                    # Спимо хвилину, щоб не дублювати запити на тій самій 5-хвилинці
                    time.sleep(60) 
                else:
                    time.sleep(10) # Коротка перевірка часу
            
            # ФАЗА 3: Сон (00:00 - 17:00 GET)
            else:
                logger.info(f"💤 Поза сесією. Поточний час: {now_get.strftime('%H:%M')}. Очікування 17:00...")
                time.sleep(1800) # Спимо по 30 хвилин вночі/вранці

        except Exception as e:
            logger.error(f"Критична помилка в циклі: {e}", exc_info=True)
            bot.notifier.send(f"⚠️ Помилка бота: {e}")
            time.sleep(60)

if __name__ == "__main__":
    main()