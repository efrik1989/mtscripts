from enum import Enum
from strategies.str_bollingers_band import Strategy_BB as BB
from strategies.str_trend import Strategy_Trend as Trend
from strategies.str_ma_50 import Strategy_MA_50 as MA_50
from strategies.str_macd import Strategy_MACD as MACD
from strategies.str_intraday import Strategy_Intraday as Intraday
from strategies.str_volatility import Strategy_Volatility as Volatility

class Strategy(Enum):
    BB_RSI_45_18_close_BBM = BB(20, 45, 18, 'close', 'BBM')
    BB_RSI_40_18_close_BBM = BB(20, 40, 18, 'close', 'BBM')
    BB_RSI_35_18_close_BBM = BB(20, 35, 18, 'close', 'BBM')
    BB_RSI_30_18_close_BBM = BB(20, 30, 18, 'close', 'BBM')
    BB_RSI_45_15_close_BBM = BB(20, 45, 15, 'close', 'BBM')
    BB_RSI_40_15_close_BBM = BB(20, 40, 15, 'close', 'BBM')
    BB_RSI_35_15_close_BBM = BB(20, 35, 15, 'close', 'BBM')
    BB_RSI_30_15_close_BBM = BB(20, 30, 15, 'close', 'BBM')
    BB_RSI_30_25_close_BBM = BB(20, 30, 25, 'close', 'BBM')
    BB_RSI_45_18_close_BBU = BB(20, 45, 18, 'close', 'BBU')
    BB_RSI_40_18_close_BBU = BB(20, 40, 18, 'close', 'BBU')
    BB_RSI_35_18_close_BBU = BB(20, 35, 18, 'close', 'BBU')
    BB_RSI_30_18_close_BBU = BB(20, 30, 18, 'close', 'BBU')
    BB_RSI_45_15_close_BBU = BB(20, 45, 15, 'close', 'BBU')
    BB_RSI_40_15_close_BBU = BB(20, 40, 15, 'close', 'BBU')
    BB_RSI_35_15_close_BBU = BB(20, 35, 15, 'close', 'BBU')
    BB_RSI_30_15_close_BBU = BB(20, 30, 15, 'close', 'BBU')
    BB_RSI_30_25_close_BBU = BB(20, 30, 25, 'close', 'BBU')
    BB_RSI_30_25_low_BBM = BB(20, 30, 25, 'low', 'BBM')
    BB_RSI_30_25_low_BBU = BB(20, 30, 25, 'low', 'BBU')
    BB_RSI_45_18_low_BBM = BB(20, 45, 18, 'low', 'BBM')
    BB_RSI_40_18_low_BBM = BB(20, 40, 18, 'low', 'BBM')
    BB_RSI_35_18_low_BBM = BB(20, 35, 18, 'low', 'BBM')
    BB_RSI_30_18_low_BBM = BB(20, 30, 18, 'low', 'BBM')
    BB_RSI_45_15_low_BBM = BB(20, 45, 15, 'low', 'BBM')
    BB_RSI_40_15_low_BBM = BB(20, 40, 15, 'low', 'BBM')
    BB_RSI_35_15_low_BBM = BB(20, 35, 15, 'low', 'BBM')
    BB_RSI_30_15_low_BBM = BB(20, 30, 15, 'low', 'BBM')
    BB_RSI_45_18_low_BBU = BB(20, 45, 18, 'low', 'BBU')
    BB_RSI_40_18_low_BBU = BB(20, 40, 18, 'low', 'BBU')
    BB_RSI_35_18_low_BBU = BB(20, 35, 18, 'low', 'BBU')
    BB_RSI_30_18_low_BBU = BB(20, 30, 18, 'low', 'BBU')
    BB_RSI_45_15_low_BBU = BB(20, 45, 15, 'low', 'BBU')
    BB_RSI_40_15_low_BBU = BB(20, 40, 15, 'low', 'BBU')
    BB_RSI_35_15_low_BBU = BB(20, 35, 15, 'low', 'BBU')
    BB_RSI_30_15_low_BBU = BB(20, 30, 15, 'low', 'BBU')
    # Параметры получены через скрипт param_research_optuna.py
    # TODO: Стоит проверить вариант с закрытием сделки на BBM 
    BB_RSI_36_17_close_BBU = BB(16, 36, 17, 'close', 'BBU')
    TREND_48_55_24_close_close = Trend(48, 55, 24, 'close', 'close')
    TREND_20_52_22_close_close = Trend(20, 52, 22, 'close', 'close')
    TREND_20_52_20_close_close = Trend(20, 52, 20, 'close', 'close')
    INTRADAY_12_45_22 = Intraday(12, 45, 22, 'close', 'close')
    VOL_20_18_35 = Volatility(20, 1.8, 0.0035, 'close', 'close')
    MA_50_RSI = MA_50(50)
    #MACD_RSI = MACD()
