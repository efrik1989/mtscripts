from types import SimpleNamespace
from unittest.mock import MagicMock, patch, mock_open
import pytest

# Настройка глобальных переменных gv перед импортом
try:
    import core.global_vars as gv
    if gv.global_args is None:
        mock_args = MagicMock()
        mock_args.loglevel = "INFO"
        mock_args.logfile = "test.txt"
        mock_args.logs_directory = "C:\\logs"
        mock_args.monney_mode = "sim"
        mock_args.strategy = "AtrStrategy"
        gv.global_args = mock_args
except ImportError:
    pass

from models.order import Order


class TestOrder:

    @pytest.fixture
    def setup_gv(self):
        """Фикстура для сброса конфигураций gv."""
        gv.global_args.logs_directory = "C:\\logs"
        gv.global_args.monney_mode = "sim"
        gv.global_args.strategy = "AtrStrategy"
        return gv.global_args

    @pytest.fixture
    def mock_strategy(self):
        """Стратегия без жестко заданных уровней SL/TP (используется fallback по ATR)."""
        strat = MagicMock()
        strat.atr_trailing_mult = 2.5
        strat.breakeven_atr_mult = 1.8
        strat.buy_sl = None
        strat.sell_sl = None
        strat.buy_tp = None
        strat.sell_tp = None
        return strat

    @pytest.fixture
    @patch('models.order.trade.Trade')
    def order_buy(self, mock_trade_cls, setup_gv, mock_strategy):
        """Фикстура для создания BUY ордера."""
        mock_trade_cls.return_value = MagicMock()
        return Order(
            open_price=1.1000,
            symbol="EURUSD",
            strategy=mock_strategy,
            atr_value=0.0020,
            isBuy=True,
            lots=0.5,
            magic=8888,
        )

    @pytest.fixture
    @patch('models.order.trade.Trade')
    def order_sell(self, mock_trade_cls, setup_gv, mock_strategy):
        """Фикстура для создания SELL ордера."""
        mock_trade_cls.return_value = MagicMock()
        return Order(
            open_price=1.1000,
            symbol="EURUSD",
            strategy=mock_strategy,
            atr_value=0.0020,
            isBuy=False,
            lots=0.5,
            magic=8888,
        )

    # ==========================================
    # 1. Инициализация и расчёт дистанций SL/TP
    # ==========================================

    def test_order_initialization_defaults(self, order_buy):
        """Проверяет инициализацию с fallback-множителями ATR (1.5 для SL, 4.5 для TP)."""
        assert order_buy.open_price == 1.1000
        assert order_buy.symbol == "EURUSD"
        assert order_buy.atr == 0.0020
        assert order_buy.lots == 0.5
        assert order_buy.magic == 8888
        assert order_buy.stop_atr == pytest.approx(0.0050)   # 0.0020 * 2.5
        assert order_buy.be_atr == pytest.approx(0.0036)     # 0.0020 * 1.8
        assert order_buy.take_atr == pytest.approx(0.0090)   # 0.0020 * 4.5
        assert order_buy.isBuy is True
        assert order_buy.direction == "buy"
        assert order_buy.is_opened is False

    @patch('models.order.trade.Trade')
    def test_order_initialization_with_strategy_levels(self, mock_trade_cls, setup_gv):
        """Если в стратегии заданы buy_sl и buy_tp, дистанции считаются от них."""
        strat = MagicMock()
        strat.atr_trailing_mult = 2.5
        strat.breakeven_atr_mult = 1.8
        strat.buy_sl = 1.0920   # дистанция 0.0080
        strat.buy_tp = 1.1250   # дистанция 0.0250

        order = Order(open_price=1.1000, symbol="EURUSD", strategy=strat, atr_value=0.0020, isBuy=True)

        assert order.take_atr == pytest.approx(0.0250)
        mock_trade_cls.assert_called_once_with("EURUSD", 1.0, pytest.approx(0.0080), pytest.approx(0.0250))

    # ==========================================
    # 2. Методы симуляции (fake_*)
    # ==========================================

    def test_fake_buy_and_sell_levels(self, order_buy, order_sell):
        order_buy.fake_buy()
        assert order_buy.stop_loss == pytest.approx(1.0950)
        assert order_buy.take_profit == pytest.approx(1.1090)

        order_sell.fake_sell()
        assert order_sell.stop_loss == pytest.approx(1.1050)
        assert order_sell.take_profit == pytest.approx(1.0910)

    @patch('models.order.logger')
    def test_open_fake_position_file_write(self, mock_logger, order_buy):
        m_open = mock_open()
        with patch('builtins.open', m_open):
            order_buy.open_fake_position()

        m_open.assert_called_once_with(order_buy.sim_log_path, "a")
        m_open().write.assert_called_once()

    @patch('models.order.logger')
    def test_fake_close_profit_buy_and_sell(self, mock_logger, order_buy, order_sell):
        m_open = mock_open()
        with patch('builtins.open', m_open):
            assert order_buy.fake_buy_sell_close(1.1020) == pytest.approx(0.0020)
            assert order_sell.fake_buy_sell_close(1.0950) == pytest.approx(0.0050)

    @patch('models.order.mt5')
    def test_fake_trailing_stop_buy_triggered(self, mock_mt5, order_buy):
        mock_mt5.symbol_info.return_value = SimpleNamespace(point=0.00001)
        order_buy.stop_loss = 1.0950

        m_open = mock_open()
        with patch('builtins.open', m_open):
            order_buy.fake_traling_stop(current_price=1.1200, indent="atr")

        assert order_buy.stop_loss == pytest.approx(1.1150)

    def test_fake_set_new_take_profit(self, order_buy):
        order_buy.take_profit = 1.1100
        order_buy.fake_set_new_take_profit(1.1150)
        assert order_buy.take_profit == 1.1150

        for invalid_tp in (None, ""):
            order_buy.fake_set_new_take_profit(invalid_tp)
            assert order_buy.take_profit == 1.1150

        # ==========================================
    # 3. Реальная торговля через MT5 и trade_obj
    # ==========================================

    @patch('models.order.mt5')
    def test_open_position_success(self, mock_mt5, order_buy):
        """Позиция открывается, тикет и реальная цена входа обновляются из MT5."""
        mock_mt5.positions_get.return_value = [
            SimpleNamespace(ticket=987654, price_open=1.1005)
        ]

        result = order_buy.open_position()

        assert result is True
        assert order_buy.is_opened is True
        assert order_buy.id == 987654
        assert order_buy.open_price == 1.1005
        order_buy.trade_obj.position_open.assert_called_once_with(True, False)

    @patch('models.order.mt5')
    def test_open_position_not_found_in_mt5_returns_false(self, mock_mt5, order_buy):
        """Если position_open отработал, но позиция в MT5 не появилась -> возвращает False."""
        mock_mt5.positions_get.return_value = []

        result = order_buy.open_position()

        assert result is False
        assert order_buy.is_opened is False

    @patch('models.order.mt5')
    def test_open_position_handles_exception(self, mock_mt5, order_buy):
        """При исключении внутри trade_obj.position_open возвращает False без падения."""
        order_buy.trade_obj.position_open.side_effect = RuntimeError("MT5 timeout")

        result = order_buy.open_position()

        assert result is False
        mock_mt5.positions_get.assert_not_called()

    @patch('models.order.mt5')
    def test_position_check_delegates_and_fallbacks(self, mock_mt5, order_buy):
        """Сначала проверяет через trade_obj.position_check(), при None — через mt5.positions_get()."""
        order_buy.trade_obj.position_check.return_value = True
        assert order_buy.position_check() is True
        mock_mt5.positions_get.assert_not_called()

        # Если trade_obj вернул None -> fallback на mt5.positions_get
        order_buy.trade_obj.position_check.return_value = None
        mock_mt5.positions_get.return_value = [SimpleNamespace(ticket=111)]
        assert order_buy.position_check() is True

    def test_close_position_success(self, order_buy):
        order_buy.is_opened = True
        order_buy.close_position()

        order_buy.trade_obj.position_close.assert_called_once()
        assert order_buy.is_opened is False

    @patch('models.order.mt5')
    def test_traling_stop_atr_mode(self, mock_mt5, order_buy):
        """Проверяет перевод дистанций ATR (stop_atr=0.0050, be_atr=0.0036) в пункты при point=0.0001."""
        mock_mt5.symbol_info.return_value = SimpleNamespace(point=0.0001)

        order_buy.traling_stop(current_price=1.1100, indent="atr")

        order_buy.trade_obj.check_and_update_trailing.assert_called_once_with(
            symbol="EURUSD",
            trailing_points=pytest.approx(50.0),
            min_profit_points=pytest.approx(50.0),
            breakeven_trigger_pts=pytest.approx(36.0),
        )

    @patch('models.order.mt5')
    def test_traling_stop_numeric_indent_mode(self, mock_mt5, order_buy):
        """Если indent передан числом (в пунктах), он используется напрямую."""
        mock_mt5.symbol_info.return_value = SimpleNamespace(point=0.0001)

        order_buy.traling_stop(current_price=1.1100, indent=25)

        order_buy.trade_obj.check_and_update_trailing.assert_called_once_with(
            symbol="EURUSD",
            trailing_points=25.0,
            min_profit_points=25.0,
            breakeven_trigger_pts=pytest.approx(36.0),
        )

    def test_set_new_take_profit_valid_and_invalid(self, order_buy):
        """Вызывает change_take_profit на self.trade_obj только при валидном значении."""
        order_buy.set_new_take_profit("1.1150")
        order_buy.trade_obj.change_take_profit.assert_called_once_with("EURUSD", 1.1150)

        order_buy.trade_obj.change_take_profit.reset_mock()
        for invalid_tp in (None, ""):
            order_buy.set_new_take_profit(invalid_tp)
            order_buy.trade_obj.change_take_profit.assert_not_called()

