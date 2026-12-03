import numpy as np
import pandas as pd
from models.strategy import Strategy

from indicators.bollinger_bands import Bollinger
from indicators.atr import ATR
from indicators.rsi import RSI
from indicators.ma import MA

import core.app_logger as app_logger
logger = app_logger.get_logger(__name__)


class Strategy_Volatility(Strategy):
    def __init__(
        self,
        period: int = 20,
        vol_mult: float = 1.8,
        min_candle_pct: float = 0.0035,
        open_triger: str = 'close',
        close_triger: str = 'close'
    ):
        super().__init__(period)
        self.period = period
        self.vol_mult = vol_mult
        self.min_candle_pct = min_candle_pct
        self.open_triger = open_triger
        self.close_triger = close_triger

        # Быстрый трал 1.8 ATR и безубыток 1.2 ATR для фиксации импульсного выстрела
        self.breakeven_atr_mult = 1.8
        self.atr_trailing_mult = 2.2

        self.indicators = [
            Bollinger("BB", period, 2.0),
            ATR("ATR", 14),
            RSI("RSI", 14, True),
            MA("EMA_TREND", 50, "ema")
        ]

    def _get_bar_minutes(self, frame: pd.DataFrame) -> pd.Series:
        if 'time' not in frame.columns:
            return pd.Series(720, index=frame.index)
        dt = pd.to_datetime(frame['time'], unit='s') if pd.api.types.is_numeric_dtype(frame['time']) else pd.to_datetime(frame['time'])
        return dt.dt.hour * 60 + dt.dt.minute

    def open_strategy(self, frame: pd.DataFrame) -> pd.DataFrame:
        bbu_col = f'BBU_{self.period}_2.0_2.0' if f'BBU_{self.period}_2.0_2.0' in frame.columns else f'BBU_{self.period}_2.0'
        bbl_col = f'BBL_{self.period}_2.0_2.0' if f'BBL_{self.period}_2.0_2.0' in frame.columns else f'BBL_{self.period}_2.0'
        trend_col = 'EMA_TREND' if 'EMA_TREND' in frame.columns else 'EMA_50'

        # 1. Активные часы сессии (10:15 - 22:30 МСК, исключаем первые 15 минут открытия)
        mins = self._get_bar_minutes(frame)
        is_active_time = (mins >= 10 * 60 + 15) & (mins <= 22 * 60 + 30)

        # 2. Предварительное сжатие волатильности перед выстрелом (на предыдущем баре ATR был ниже среднего)
        atr_avg = frame['ATR'].rolling(20).mean()
        was_squeezed = frame['ATR'].shift(1) <= (atr_avg.shift(1) * 1.05)

        # 3. Всплеск объёма (пришёл крупный игрок) и сильный размер самой свечи (защита от комиссии)
        vol_col = 'real_volume' if ('real_volume' in frame.columns and frame['real_volume'].sum() > 0) else 'tick_volume'
        vol_avg = frame[vol_col].rolling(20).mean()
        volume_spike = frame[vol_col] >= (vol_avg * self.vol_mult)

        candle_range = frame['high'] - frame['low']
        strong_candle_size = (candle_range / frame['close']) >= self.min_candle_pct

        # 4. Уверенное закрытие у границы свечи (верхняя/нижняя треть) + направление по EMA 50
        bull_close = (frame['close'] > frame['open']) & ((frame['close'] - frame['low']) >= candle_range * 0.65)
        bear_close = (frame['close'] < frame['open']) & ((frame['high'] - frame['close']) >= candle_range * 0.65)

        breakout_up = (
            (frame['close'] > frame[bbu_col]) &
            (frame['close'].shift(1) <= frame[bbu_col].shift(1)) &
            (frame['close'] > frame[trend_col]) &
            bull_close
        )
        breakout_down = (
            (frame['close'] < frame[bbl_col]) &
            (frame['close'].shift(1) >= frame[bbl_col].shift(1)) &
            (frame['close'] < frame[trend_col]) &
            bear_close
        )

        buy_cond = is_active_time & was_squeezed & volume_spike & strong_candle_size & breakout_up
        sell_cond = is_active_time & was_squeezed & volume_spike & strong_candle_size & breakout_down

        # 5. Стоп за середину импульсной свечи (1.2 ATR) и цель на продолжение импульса (4.5 ATR)
        candle_mid = (frame['high'] + frame['low']) / 2.0
                # В open_strategy (замена блока стоп-лосса и трала):
        frame['calc_buy_sl'] = np.minimum(frame['low'] - frame['ATR'] * 0.2, frame['close'] - frame['ATR'] * 1.5)
        frame['calc_sell_sl'] = np.maximum(frame['high'] + frame['ATR'] * 0.2, frame['close'] + frame['ATR'] * 1.5)

        frame['calc_buy_tp'] = frame['close'] + (frame['ATR'] * 5.0)
        frame['calc_sell_tp'] = frame['close'] - (frame['ATR'] * 5.0)

        frame['calc_be_dist'] = frame['ATR'] * self.breakeven_atr_mult
        frame['calc_trail_dist'] = frame['ATR'] * self.atr_trailing_mult


        frame['signal'] = np.select([buy_cond, sell_cond], ["Open_buy", "Open_sell"], default="NaN")
        return frame

    def close_strategy(self, frame: pd.DataFrame) -> pd.DataFrame:
        # Выход осуществляется по импульсному тейку (4.5 ATR), безубытку или тралу
        frame['close_signal'] = "NaN"
        return frame

    def sltp_startegy(self, frame: pd.DataFrame, atr_mult: float = 1.4):
        super().sltp_startegy(frame)
        if frame.empty:
            return

        df = frame.iloc[-1]
        try:
            close_p = float(df['close'])
            atr = float(df['ATR'])

            self.buy_sl = float(df.get('calc_buy_sl', close_p - atr * atr_mult))
            self.buy_tp = float(df.get('calc_buy_tp', close_p + atr * 4.5))

            self.sell_sl = float(df.get('calc_sell_sl', close_p + atr * atr_mult))
            self.sell_tp = float(df.get('calc_sell_tp', close_p - atr * 4.5))

            signal = df.get('signal', "NaN")
            self.stop_loss = self.sell_sl if signal == "Open_sell" else self.buy_sl
            self.take_profit = self.sell_tp if signal == "Open_sell" else self.buy_tp
        except (KeyError, ValueError, TypeError) as e:
            logger.warning(f"Ошибка расчёта SL/TP в Strategy_Volatility: {e}")
