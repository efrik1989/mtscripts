import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest

if "core.global_vars" not in sys.modules:
    mock_gv = MagicMock()
    mock_gv.global_args = SimpleNamespace(
        loglevel="INFO",
        logfile="pytest_test.log"
    )
    sys.modules["core.global_vars"] = mock_gv
else:
    # Если модуль уже загружен, просто задаем global_args
    import core.global_vars as gv
    if getattr(gv, "global_args", None) is None:
        gv.global_args = SimpleNamespace( 
            loglevel="INFO",
            logfile="pytest_test.log"
        )

from core.mt5.mt5_trade import Trade

# --- Мокаем внешние зависимости до импорта тестируемого модуля ---
mock_mt5 = MagicMock()
mock_mt5.TRADE_ACTION_DEAL = 1
mock_mt5.TRADE_ACTION_SLTP = 2
mock_mt5.ORDER_TYPE_BUY = 0
mock_mt5.ORDER_TYPE_SELL = 1
mock_mt5.POSITION_TYPE_BUY = 0
mock_mt5.POSITION_TYPE_SELL = 1
mock_mt5.ORDER_TIME_GTC = 0
mock_mt5.ORDER_FILLING_RETURN = 2
mock_mt5.TRADE_RETCODE_DONE = 10009

sys.modules["MetaTrader5"] = mock_mt5
sys.modules["mt5"] = MagicMock()
sys.modules["mt5.mt5_actions"] = MagicMock()

mock_abstract = MagicMock()
mock_abstract.trade.Trade = object  # Базовый класс-заглушка
sys.modules["abstractEasyT"] = mock_abstract

sys.modules["core"] = MagicMock()
sys.modules["core.app_logger"] = MagicMock()

mock_pos_math_module = MagicMock()
sys.modules["position_math"] = mock_pos_math_module




@pytest.fixture(autouse=True)
def mock_mt5_in_module():
    """Подменяет Mt5 и PositionMath непосредственно внутри core.mt5.mt5_trade."""
    with patch("core.mt5.mt5_trade.Mt5", mock_mt5), \
         patch("core.mt5.mt5_trade.PositionMath", mock_pos_math_module.PositionMath):
        mock_mt5.reset_mock()
        mock_pos_math_module.PositionMath.reset_mock()

        mock_mt5.symbol_info.return_value = SimpleNamespace(
            trade_tick_size=0.01,
            point=0.01,
            digits=2,
            trade_stops_level=5,
        )
        mock_mt5.positions_get.return_value = []
        yield


@pytest.fixture
def trade_instance():
    """Создает базовый экземпляр Trade без открытых позиций."""
    return Trade(symbol="eurusd", lot=1.0, stop_loss=2.0, take_profit=4.0)


# ==========================================
# 1. Инициализация и базовые утилиты
# ==========================================

def test_init_sets_attributes_and_checks_position(trade_instance):
    assert trade_instance.symbol == "EURUSD"
    assert trade_instance.lot == 1.0
    assert trade_instance.stop_loss == 2.0
    assert trade_instance.take_profit == 4.0
    assert trade_instance.points == 0.01
    assert trade_instance._trade_allowed is True
    assert trade_instance.trade_direction is None
    mock_mt5.positions_get.assert_called_once_with(symbol="EURUSD")


def test_normalize(trade_instance):
    assert trade_instance.normalize(12.3456789) == 12.35
    assert trade_instance.normalize(10.121) == 10.12


# ==========================================
# 2. Проверка позиций (position_check)
# ==========================================

@pytest.mark.parametrize("pos_type, expected_dir", [
    (0, "buy"),
    (1, "sell"),
])
def test_position_check_open_positions(trade_instance, pos_type, expected_dir):
    mock_mt5.positions_get.return_value = [SimpleNamespace(type=pos_type)]
    is_open = trade_instance.position_check()

    assert is_open is True
    assert trade_instance.trade_direction == expected_dir


def test_position_check_no_positions(trade_instance):
    trade_instance.trade_direction = "buy"
    mock_mt5.positions_get.return_value = []

    is_open = trade_instance.position_check()

    assert is_open is False
    assert trade_instance.trade_direction is None


# ==========================================
# 3. Открытие BUY / SELL (open_buy, open_sell)
# ==========================================

def test_open_buy_success(trade_instance):
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(ask=100.0, bid=99.9)
    mock_mt5.order_send.return_value = SimpleNamespace(
        retcode=mock_mt5.TRADE_RETCODE_DONE, order=12345, comment="Done"
    )

    result = trade_instance.open_buy()

    assert result is True
    assert trade_instance.trade_direction == "buy"
    sent_request = mock_mt5.order_send.call_args[0][0]
    assert sent_request["type"] == mock_mt5.ORDER_TYPE_BUY
    assert sent_request["price"] == 100.0
    assert sent_request["sl"] == 98.0  # 100.0 - 2.0
    assert sent_request["tp"] == 104.0  # 100.0 + 4.0


@pytest.mark.parametrize("tick_value", [None, SimpleNamespace(ask=0.0, bid=0.0)])
def test_open_buy_invalid_tick(trade_instance, tick_value):
    mock_mt5.symbol_info_tick.return_value = tick_value

    result = trade_instance.open_buy()

    assert result is False
    mock_mt5.order_send.assert_not_called()


def test_open_buy_order_rejected(trade_instance):
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(ask=100.0, bid=99.9)
    mock_mt5.order_send.return_value = SimpleNamespace(retcode=10013, comment="Invalid request")

    result = trade_instance.open_buy()

    assert result is False
    assert trade_instance.trade_direction is None


def test_open_sell_success(trade_instance):
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(ask=100.1, bid=100.0)
    mock_mt5.order_send.return_value = SimpleNamespace(
        retcode=mock_mt5.TRADE_RETCODE_DONE, order=54321, comment="Done"
    )

    result = trade_instance.open_sell()

    assert result is True
    assert trade_instance.trade_direction == "sell"
    sent_request = mock_mt5.order_send.call_args[0][0]
    assert sent_request["type"] == mock_mt5.ORDER_TYPE_SELL
    assert sent_request["price"] == 100.0
    assert sent_request["sl"] == 102.0  # 100.0 + 2.0 (выше цены входа)
    assert sent_request["tp"] == 96.0   # 100.0 - 4.0 (ниже цены входа)


@pytest.mark.parametrize("tick_value", [None, SimpleNamespace(ask=100.0, bid=-1.0)])
def test_open_sell_invalid_tick(trade_instance, tick_value):
    mock_mt5.symbol_info_tick.return_value = tick_value

    result = trade_instance.open_sell()

    assert result is False
    mock_mt5.order_send.assert_not_called()


def test_open_sell_order_send_returns_none(trade_instance):
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(ask=100.1, bid=100.0)
    mock_mt5.order_send.return_value = None
    mock_mt5.last_error.return_value = (-1, "Terminal disconnected")

    result = trade_instance.open_sell()

    assert result is False
    assert trade_instance.trade_direction is None


# ==========================================
# 4. Логика position_open и position_close
# ==========================================

def test_position_open_buy_and_sell(trade_instance):
    with patch.object(trade_instance, "open_buy") as mock_buy, \
         patch.object(trade_instance, "open_sell") as mock_sell, \
         patch.object(trade_instance, "position_check") as mock_check:

        # Открываем BUY
        trade_instance.position_open(buy=True, sell=False)
        mock_buy.assert_called_once()
        mock_sell.assert_not_called()
        mock_check.assert_called_once()

        mock_buy.reset_mock()
        mock_check.reset_mock()

        # Открываем SELL
        trade_instance.position_open(buy=False, sell=True)
        mock_sell.assert_called_once()
        mock_buy.assert_not_called()
        mock_check.assert_called_once()


def test_position_open_blocked_when_not_allowed_or_already_open(trade_instance):
    with patch.object(trade_instance, "open_buy") as mock_buy, \
         patch.object(trade_instance, "open_sell") as mock_sell:

        # Запрещена торговля
        trade_instance._trade_allowed = False
        trade_instance.position_open(buy=True, sell=False)

        # Уже есть позиция
        trade_instance._trade_allowed = True
        trade_instance.trade_direction = "buy"
        trade_instance.position_open(buy=False, sell=True)

        # Противоречивые сигналы
        trade_instance.trade_direction = None
        trade_instance.position_open(buy=True, sell=True)

        mock_buy.assert_not_called()
        mock_sell.assert_not_called()


def test_position_close_buy(trade_instance):
    mock_mt5.positions_get.return_value = [SimpleNamespace(type=0)]  # BUY открыта
    with patch.object(trade_instance, "open_sell") as mock_sell:
        trade_instance.position_close()
        mock_sell.assert_called_once()


def test_position_close_sell(trade_instance):
    mock_mt5.positions_get.return_value = [SimpleNamespace(type=1)]  # SELL открыта
    with patch.object(trade_instance, "open_buy") as mock_buy:
        trade_instance.position_close()
        mock_buy.assert_called_once()


def test_position_close_when_no_position(trade_instance):
    mock_mt5.positions_get.return_value = []
    with patch.object(trade_instance, "open_buy") as mock_buy, \
         patch.object(trade_instance, "open_sell") as mock_sell:
        trade_instance.position_close()
        mock_buy.assert_not_called()
        mock_sell.assert_not_called()


# ==========================================
# 5. Трейлинг-стоп и модификация SL/TP
# ==========================================

def test_modify_position_sl_success(trade_instance):
    mock_mt5.order_send.return_value = SimpleNamespace(retcode=mock_mt5.TRADE_RETCODE_DONE)

    trade_instance.modify_position_sl(position_ticket=999, new_sl=101.5, tp=110.0)

    mock_mt5.order_send.assert_called_once_with({
        "action": mock_mt5.TRADE_ACTION_SLTP,
        "position": 999,
        "sl": 101.5,
        "tp": 110.0,
    })


def test_check_and_update_trailing_updates_sl(trade_instance):
    # stops_level = 5 * 0.01 = 0.05; текущая bid = 105.0; новый SL = 104.0 (отступ 1.0 >= 0.05)
    pos = SimpleNamespace(
        ticket=777,
        type=mock_mt5.POSITION_TYPE_BUY,
        price_open=100.0,
        sl=101.0,
        tp=110.0,
    )
    mock_mt5.positions_get.return_value = [pos]
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(bid=105.0, ask=105.1)
    mock_pos_math_module.PositionMath.calculate_trailing_sl.return_value = 104.0

    with patch.object(trade_instance, "modify_position_sl") as mock_mod_sl:
        trade_instance.check_and_update_trailing(
            symbol="EURUSD",
            trailing_points=100,
            breakeven_trigger_pts=180
        )
        mock_mod_sl.assert_called_once_with(777, 104.0, 110.0)

def test_check_and_update_trailing_ignores_broker_stops_level_violation(trade_instance):
    # stops_level = 5 * 0.01 = 0.05. Если bid = 105.0, то SL = 104.98 слишком близко (0.02 < 0.05)
    pos = SimpleNamespace(
        ticket=777,
        type=mock_mt5.POSITION_TYPE_BUY,
        price_open=100.0,
        sl=101.0,
        tp=110.0,
    )
    mock_mt5.positions_get.return_value = [pos]
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(bid=105.0, ask=105.1)
    mock_pos_math_module.PositionMath.calculate_trailing_sl.return_value = 104.98

    with patch.object(trade_instance, "modify_position_sl") as mock_mod_sl:
        trade_instance.check_and_update_trailing(symbol="EURUSD", trailing_points=2)
        mock_mod_sl.assert_not_called()


def test_change_take_profit_success(trade_instance):
    trade_instance.atr = 1.0  # Атрибут используется в расчете min_step
    pos = SimpleNamespace(
        ticket=888,
        type=mock_mt5.POSITION_TYPE_BUY,
        price_open=100.0,
        sl=98.0,
        tp=104.0,
    )
    mock_mt5.positions_get.return_value = [pos]
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(bid=102.0, ask=102.1)
    mock_pos_math_module.PositionMath.calculate_dynamic_tp.return_value = 106.5
    mock_mt5.order_send.return_value = SimpleNamespace(retcode=mock_mt5.TRADE_RETCODE_DONE)

    trade_instance.change_take_profit(symbol="EURUSD", proposed_tp=106.5)

    assert trade_instance.take_profit == 106.5
    sent_request = mock_mt5.order_send.call_args[0][0]
    assert sent_request["action"] == mock_mt5.TRADE_ACTION_SLTP
    assert sent_request["position"] == 888
    assert sent_request["sl"] == 98.0
    assert sent_request["tp"] == 106.5


def test_change_take_profit_too_close_to_market(trade_instance):
    trade_instance.atr = 1.0
    pos = SimpleNamespace(
        ticket=888,
        type=mock_mt5.POSITION_TYPE_BUY,
        price_open=100.0,
        sl=98.0,
        tp=104.0,
    )
    mock_mt5.positions_get.return_value = [pos]
    # Текущая цена 102.0, stops_level = 0.05 -> минимальный TP = 102.05
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(bid=102.0, ask=102.1)
    mock_pos_math_module.PositionMath.calculate_dynamic_tp.return_value = 102.02

    trade_instance.change_take_profit(symbol="EURUSD", proposed_tp=102.02)

    mock_mt5.order_send.assert_not_called()
