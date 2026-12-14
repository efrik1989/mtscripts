import sys
from types import ModuleType
import pytest
from unittest.mock import MagicMock, patch

# Заглушка для логгера приложений gv
try:
    import core.global_vars as gv
    if gv.global_args is None:
        mock_args = MagicMock()
        mock_args.loglevel = "INFO"
        mock_args.logfile = "test.txt"
        gv.global_args = mock_args
except ImportError:
    pass

# Имитируем базовый класс Mode до импорта Trade_mode
if 'models.mode' not in sys.modules:
    mode_module = ModuleType('models.mode')
    class FakeMode:
        def __init__(self, symbol, strategy, config=None):
            self.symbol = symbol
            self.strategy = strategy
            self.config = config
            self.is_frame_updated = True
            self.buy_sell = False
            self.dynamic_take_profit = False
            self.trailing_stop = 0
        def open_position_signal_checker(self, *args, **kwargs): pass
        def close_position_signal_checker(self, *args, **kwargs): pass
        def dynamic_tp_checker(self, *args, **kwargs): pass
        def trailing_stop_checker(self, *args, **kwargs): pass
        def signals_handler(self, *args, **kwargs): pass
    mode_module.Mode = FakeMode
    sys.modules['models.mode'] = mode_module

from core.modes.trade_mode import Trade_mode
from models.order import Order


class TestTradeMode:

    @pytest.fixture
    def tm(self):
        """Фикстура для создания объекта Trade_mode с актуальными атрибутами."""
        fake_strategy = MagicMock()
        fake_strategy.take_profit = 1.1500
        fake_strategy.buy_sl = 1.0950
        fake_strategy.sell_sl = 1.1050

        trade_mode_instance = Trade_mode(symbol="EURUSD", strategy=fake_strategy)
        trade_mode_instance.order = None
        trade_mode_instance.is_frame_updated = True
        trade_mode_instance.buy_sell = False
        trade_mode_instance.dynamic_take_profit = False
        trade_mode_instance.trailing_stop = 0

        # Настройка риск-менеджера с контекстным менеджером order_lock
        trade_mode_instance.risk_manager = MagicMock()
        trade_mode_instance.risk_manager.order_lock = MagicMock()
        trade_mode_instance.risk_manager.magic_number = 7777
        trade_mode_instance.risk_manager.can_open_position.return_value = True
        trade_mode_instance.risk_manager.calculate_lots.return_value = 0.5

        trade_mode_instance.locker = MagicMock()
        trade_mode_instance.locker.is_bar_locked = False
        trade_mode_instance.get_current_price = MagicMock(return_value=1.1000)

        return trade_mode_instance

    # ==========================================
    # 1. Открытие позиций (open_position_signal_checker)
    # ==========================================

    @patch('core.modes.trade_mode.logger')
    @patch('core.modes.trade_mode.Order')
    def test_open_position_buy_success(self, mock_Order_cls, mock_logger, tm):
        """Сигнал Open_buy, риск-менеджер разрешил -> рассчитывается лот и открывается ордер."""
        mock_order_instance = MagicMock(spec=Order)
        mock_order_instance.position_check.return_value = False
        mock_order_instance.open_position.return_value = True
        mock_Order_cls.return_value = mock_order_instance

        tm.open_position_signal_checker("EURUSD", 1.1000, "Open_buy", 0.0010)

        tm.risk_manager.can_open_position.assert_called_once_with("EURUSD")
        tm.risk_manager.calculate_lots.assert_called_once_with("EURUSD", 1.1000, 1.0950)
        mock_Order_cls.assert_called_once_with(
            open_price=1.1000,
            symbol="EURUSD",
            strategy=tm.strategy,
            atr_value=0.0010,
            isBuy=True,
            lots=0.5,
            magic=7777,
        )
        mock_order_instance.open_position.assert_called_once()
        tm.locker.set_bar_locked.assert_called_once_with(True)
        assert tm.order == mock_order_instance

    @patch('core.modes.trade_mode.logger')
    @patch('core.modes.trade_mode.Order')
    def test_open_position_sell_when_allowed(self, mock_Order_cls, mock_logger, tm):
        """Сигнал Open_sell при buy_sell=True -> использует sell_sl и открывает SELL."""
        tm.buy_sell = True
        mock_order_instance = MagicMock(spec=Order)
        mock_order_instance.position_check.return_value = False
        mock_order_instance.open_position.return_value = True
        mock_Order_cls.return_value = mock_order_instance

        tm.open_position_signal_checker("EURUSD", 1.1000, "Open_sell", 0.0010)

        tm.risk_manager.calculate_lots.assert_called_once_with("EURUSD", 1.1000, 1.1050)
        assert mock_Order_cls.call_args.kwargs["isBuy"] is False
        assert tm.order == mock_order_instance

    @patch('core.modes.trade_mode.logger')
    @patch('core.modes.trade_mode.Order')
    def test_open_position_skipped_if_frame_not_updated(self, mock_Order_cls, mock_logger, tm):
        """Если бар не обновился (is_frame_updated=False), сигнал игнорируется."""
        tm.is_frame_updated = False

        tm.open_position_signal_checker("EURUSD", 1.1000, "Open_buy", 0.0010)

        mock_Order_cls.assert_not_called()
        assert tm.order is None

    @patch('core.modes.trade_mode.logger')
    @patch('core.modes.trade_mode.Order')
    def test_open_position_risk_manager_blocks(self, mock_Order_cls, mock_logger, tm):
        """Риск-менеджер запретил вход (can_open_position=False) -> ордер не создается."""
        tm.risk_manager.can_open_position.return_value = False

        tm.open_position_signal_checker("EURUSD", 1.1000, "Open_buy", 0.0010)

        mock_Order_cls.assert_not_called()
        assert tm.order is None

    @patch('core.modes.trade_mode.logger')
    @patch('core.modes.trade_mode.Order')
    def test_open_position_zero_lots_skipped(self, mock_Order_cls, mock_logger, tm):
        """Если рассчитанный объём <= 0, сделка пропускается."""
        tm.risk_manager.calculate_lots.return_value = 0.0

        tm.open_position_signal_checker("EURUSD", 1.1000, "Open_buy", 0.0010)

        mock_Order_cls.assert_not_called()
        assert tm.order is None

    @patch('core.modes.trade_mode.logger')
    @patch('core.modes.trade_mode.Order')
    def test_open_position_resets_order_if_exchange_rejects(self, mock_Order_cls, mock_logger, tm):
        """Если open_n_check() вернул False, self.order сбрасывается в None."""
        mock_order_instance = MagicMock(spec=Order)
        mock_order_instance.position_check.return_value = False
        mock_order_instance.open_position.return_value = False
        mock_Order_cls.return_value = mock_order_instance

        tm.open_position_signal_checker("EURUSD", 1.1000, "Open_buy", 0.0010)

        assert tm.order is None
        tm.locker.set_bar_locked.assert_not_called()

    # ==========================================
    # 2. Закрытие и сопровождение (close, TP, trailing)
    # ==========================================

    @patch('core.modes.trade_mode.logger')
    def test_close_position_buy_success(self, mock_logger, tm):
        """Сигнал Close_buy при открытом ордере -> позиция закрывается, self.order = None."""
        with patch.object(Order, '__init__', lambda self: None):
            mock_order = Order()
        mock_order.close_position = MagicMock()
        tm.order = mock_order

        tm.close_position_signal_checker("EURUSD", "Close_buy")

        mock_order.close_position.assert_called_once()
        assert tm.order is None

    @patch('core.modes.trade_mode.logger')
    def test_close_position_sell_requires_buy_sell_flag(self, mock_logger, tm):
        """Close_sell срабатывает только если self.buy_sell is True."""
        with patch.object(Order, '__init__', lambda self: None):
            mock_order = Order()
        mock_order.close_position = MagicMock()
        tm.order = mock_order

        # При buy_sell=False закрытия нет
        tm.buy_sell = False
        tm.close_position_signal_checker("EURUSD", "Close_sell")
        mock_order.close_position.assert_not_called()
        assert tm.order is mock_order

        # При buy_sell=True закрытие происходит
        tm.buy_sell = True
        tm.close_position_signal_checker("EURUSD", "Close_sell")
        mock_order.close_position.assert_called_once()
        assert tm.order is None

    @patch('core.modes.trade_mode.logger')
    def test_dynamic_tp_disabled_and_enabled(self, mock_logger, tm):
        """Динамический TP обновляется только при self.dynamic_take_profit=True."""
        with patch.object(Order, '__init__', lambda self: None):
            mock_order = Order()
        mock_order.id = 777
        mock_order.set_new_take_profit = MagicMock()
        tm.order = mock_order

        # Отключено
        tm.dynamic_take_profit = False
        tm.dynamic_tp_checker(1.1200)
        mock_order.set_new_take_profit.assert_not_called()

        # Включено
        tm.dynamic_take_profit = True
        tm.dynamic_tp_checker(1.1200)
        mock_order.set_new_take_profit.assert_called_once_with(1.1200)
        mock_logger.info.assert_any_call("Order to change TP: 777, значение: 1.12")

    def test_trailing_stop_checker(self, tm):
        """Трейлинг-стоп вызывается только если есть ордер и trailing_stop != 0."""
        mock_order = MagicMock()
        tm.order = mock_order

        tm.trailing_stop = 0
        tm.trailing_stop_checker(1.1050)
        mock_order.traling_stop.assert_not_called()

        tm.trailing_stop = 50
        tm.trailing_stop_checker(1.1050)
        mock_order.traling_stop.assert_called_once_with(1.1050, 50)

    # ==========================================
    # 3. Оркестратор signals_handler и синхронизация
    # ==========================================

    @patch('core.modes.trade_mode.mt5_a')
    def test_signals_handler_when_bar_is_locked(self, mock_mt5_a, tm):
        """При заблокированном баре сопровождение (TP, SL, закрытие) работает, а открытие — нет."""
        tm.locker.is_bar_locked = True
        tm.trailing_stop_checker = MagicMock()
        tm.dynamic_tp_checker = MagicMock()
        tm.close_position_signal_checker = MagicMock()
        tm.open_position_signal_checker = MagicMock()
        tm.check_opened_positions = MagicMock()

        tm.signals_handler("EURUSD", 1.1000, "Open_buy", 0.0010, "Close_buy")

        tm.trailing_stop_checker.assert_called_once_with(1.1000)
        tm.dynamic_tp_checker.assert_called_once_with(1.1500)
        tm.close_position_signal_checker.assert_called_once_with("EURUSD", "Close_buy")
        tm.open_position_signal_checker.assert_not_called()
        tm.check_opened_positions.assert_called_once_with("EURUSD")

    @patch('core.modes.trade_mode.mt5_a')
    def test_check_opened_positions_clears_order_when_empty(self, mock_mt5_a, tm):
        """Если в MT5 нет позиций по символу (None или []), self.order сбрасывается."""
        tm.order = MagicMock()
        mock_mt5_a.get_position_info.return_value = []

        tm.check_opened_positions("EURUSD")

        assert tm.order is None

