from abc import ABCMeta, abstractmethod, abstractproperty
import time
import pandas as pd
from pandas.plotting import register_matplotlib_converters
import numpy as np

from metatrader5EasyT import tick
from core.trade_locker import Locker
import core.app_logger as app_logger
from models.order import Order
from models.strategy import Strategy
from mt5.mt5_actions import MT5_actions as mt5_a   

logger=app_logger.get_logger(__name__)

import core.global_vars as gv

import core.risk_manager as risk_m

# Абстрактный класс родитель для режимов запуска.
class Mode():
    __metaclass__=ABCMeta
    def __init__(self, symbol: str, strategy, config=None):
        self.symbol = symbol
        self.strategy = strategy
        self.config = config

        # Индивидуальные параметры потока (из JSON-конфига или глобальных аргументов)
        self.timeframe = config.timeframe if config else gv.global_args.timeframe
        self.bars_range = config.bars_range if config else gv.global_args.range
        self.buy_sell = config.buy_sell if config else gv.global_args.buy_sell
        self.trailing_stop = config.trailing_stop if config else gv.global_args.trailing_stop
        self.dynamic_take_profit = config.dynamic_take_profit if config else gv.global_args.dynamic_take_profit
        self.strategy_name = config.strategy_name if config else type(strategy).__name__

        mt5_a.selectSymbol(self.symbol)
        self.frame = mt5_a.get_rates_frame(self.symbol, 2, self.bars_range, self.timeframe)

        self.tick_obj = tick.Tick(self.symbol)
        self.is_order_open = mt5_a.check_order(self.symbol)
        self.order = None
        self.locker = Locker()
        self.locker.set_bar_locked(False)
        self.profit = 0
        self.efficiency = 0
        self.orders_count = 0
        self.profit_orders_count = 0
        self.is_frame_updated = False

        # Получаем уже инициализированный единый Singleton RiskManager
        self.risk_manager = risk_m.RiskManager()

        self.lets_trade(self.symbol)


    # Ограничитель в 5000 строк для DataFrame, для сбоерегания ресурсов
    def check_frame_len(self, frame: pd.DataFrame):
        if len(frame) > 10000:
            frame = frame.tail(10000)
            logger.info("Фрэйм обрезан до 5000 строк с конца.")
        return frame

    # Основная функция с логикой торговли
    def lets_trade(self, symbol):
        """Метод с основной логикой купли продажи по сигналам."""
        
        while True:
            time.sleep(1)
            # Проверяем флаг ПЕРЕД любыми действиями (очень быстро)
            if not self.risk_manager.trading_allowed.is_set():
                logger.critical(f"Поток {symbol}: Торговля заблокирована риск-менеджером.")
                time.sleep(1)
                continue
            
            self.frame = self.update_all_frame(symbol, self.frame, self.strategy, self.is_order_open, self.locker, self.order, index=np.array(self.frame.index)[-1] + 1)
            
            # TODO: Возможно стоит ATR записывать в 2 отдельныйх столбца SL и TP. 
            # А затем пост обработкой все значения кроме тех где сигнал на покупку\продажу выставлять NaN. Для более простого анализа.
            signal = self.get_last_column_value(self.frame, 'signal')
            close_signal = self.get_last_column_value(self.frame, 'close_signal')
            atr_value = float(self.get_last_column_value(self.frame, 'ATR'))    
            current_price = self.get_current_price()
            # Отладочный 
            # signal = "Open_buy"
            # close_signal = "Close_buy"
            logger.debug(f"Signal: {signal}, Close_signal: {close_signal}, ATR: {atr_value}, Current price: {current_price}")
           
            self.signals_handler(symbol, current_price, signal, atr_value, close_signal)

    def update_all_frame(self, symbol, frame, strategy, is_order_open, locker: Locker, order, index):
        """Метод обновления фрейма."""
        last_bar_frame = mt5_a.get_last_bar(symbol, self.timeframe, index)
        if self.is_need_update_lst_bar(symbol, frame, last_bar_frame):
            frame = self.update_frame_startegy(symbol, frame, last_bar_frame, strategy)
            self.is_frame_updated = True
            # TODO: До делать метод  а то получается он сейчас не делает ничего...
            # frame = self.position_id_in_frame(order, frame, is_order_open)
            if not 'order_id' in frame.columns:
                frame['order_id'] = None
                logger.info("Столбец 'order_id' не существует и будет создан.")
                
            self.write_in_excell(symbol, frame)
            locker.set_bar_locked(False)
            return self.check_frame_len(frame)
        return frame
        
        # Проверка нужно ли обновление фрэйма
    def is_need_update_lst_bar(self, symbol, frame: pd.DataFrame, last_bar_frame):
        """МЕтод проверки необходимости обновлять фрэйм."""
        try:
            if frame.empty:
                    logger.critical(str(symbol) + ": Frame is empty!")
            
            last_bar_time = np.array(last_bar_frame['time'])[-1]
            last_bar_time_frame = np.array(frame['time'].tail(1))[-1]
            if np.array(last_bar_time_frame < last_bar_time):
                return True
            else:
                self.is_frame_updated = False
                return False
        except(AttributeError):
            logger.critical(str(symbol) + ": 1 оr more objects become 'None/Null'")

    def update_frame_startegy(self, symbol, frame: pd.DataFrame, last_bar_frame, strategy: Strategy):
        """Метод обновления фрейма стратегиями"""
        try:    
                frame = pd.concat([frame, last_bar_frame], ignore_index=True)
                frame = frame.drop_duplicates(subset=['time'], keep='last').reset_index(drop=True)

                frame = strategy.update_values(symbol, frame, last_bar_frame)
                frame = strategy.update_strategy(frame)
                strategy.sltp_startegy(frame)
                return frame
        except(AttributeError):
            logger.critical(str(symbol) + ": 1 оr more objects become 'None/Null'")


    def isCondition(self, frame, index, order_id):
        # Выглядит как какое-то порно... Надо подумамть.
        val = "NaN"
        if index == len(frame['target']) - 1: 
            val = order_id
        return val

    def position_id_in_frame(self, order: Order, frame: pd.DataFrame, index):
        """Метод обновления фрейма id открытыми позициями"""
        value = None
        if order is not None:
            value = order.id
        if type(index) == int:
            frame.loc[frame.index[index],'order_id'] = value
        
        return frame
    
    def get_last_column_value(self, frame, column: str):
        try:
            signal = np.array(frame[column])[-1]
            return signal
        except(KeyError):
            logger.warning("Отсутствую сигналы на закрытие или открытие. Рекомендуется ожидание сигналов.")
            return None
        
    def write_in_excell(self, symbol, frame):
        # convert time in seconds into the 'datetime' format
        df = pd.DataFrame(frame)
        df['time']=pd.to_datetime(df['time'], unit='s')
        df.to_excel(f"{gv.global_args.logs_directory}\\frames\\out_{symbol}_{self.config.strategy_name}_frame_signal_test.xlsx")
        logger.info(f"{str(symbol)}: Frames update complete. Frame in: {gv.global_args.logs_directory}\\frames\\out_{symbol}_{self.config.strategy_name}_frame_signal_test.xlsx to manual analis.")
        
    def close_position_by_sltp(self, symbol, current_price):
        logger.info(str(symbol) + ": Signal to close position find: SLTP")
        self.profit += self.order.fake_buy_sell_close(current_price)
        self.order = None

    def get_current_price(self):
        current_price = mt5_a.get_price(self.tick_obj)
        return current_price
    
    @abstractmethod
    def close_position_signal_checker(self):
        logger.debug("Проверка закрытия сделки ")

    @abstractmethod
    def sl_tp_checker(self):   
        logger.debug("Проверка SLTP")
    
    @abstractmethod
    def trailing_stop_checker(self):
        logger.debug("Функция Trailing stop")

    @abstractmethod
    def dynamic_tp_checker(self):
        logger.debug("Функция Динамического TP")

    @abstractmethod
    def signals_handler(self):
        logger.debug("Функция Обработки сигналов")
    
    @abstractmethod
    def open_position_signal_checker(self):
        logger.debug("Функция Обработки сигнала на открытие сделки")