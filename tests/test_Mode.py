import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pandas as pd
import pytest

# 1. Заглушка для глобальных переменных ДО импорта основных модулей
mock_global_args = MagicMock()
mock_global_args.loglevel = "INFO"
mock_global_args.logfile = "test.txt"
mock_global_args.range = 100
mock_global_args.timeframe = "M1"
mock_global_args.buy_sell = False
mock_global_args.trailing_stop = 0
mock_global_args.dynamic_take_profit = False
mock_global_args.logs_directory = Path("/tmp")
mock_global_args.strategy = "test_strategy"


class MockGlobalVars:
    global_args = mock_global_args


sys.modules["core.global_vars"] = MockGlobalVars

from models.mode import Mode
from models.order import Order
from models.strategy import Strategy
from core.trade_locker import Locker


class DummyMode(Mode):
    def close_position_signal_checker(self, *args, **kwargs): pass
    def sl_tp_checker(self, *args, **kwargs): pass
    def trailing_stop_checker(self, *args, **kwargs): pass
    def dynamic_tp_checker(self, *args, **kwargs): pass
    def signals_handler(self, *args, **kwargs): pass
    def open_position_signal_checker(self, *args, **kwargs): pass


@pytest.fixture
def mock_dependencies():
    """Изолирует внешние вызовы MT5, Tick, RiskManager и логгера."""
    with patch("models.mode.mt5_a") as mock_mt5, \
         patch("models.mode.tick") as mock_tick, \
         patch("models.mode.risk_m") as mock_risk, \
         patch("models.mode.logger") as mock_logger:

        init_frame = pd.DataFrame({
            "time":[1700000000, 1700000001],
            "signal": ["none", "none"],
            "ATR": [1.5, 1.5],
        })
        mock_mt5.get_rates_frame.return_value = init_frame
        mock_mt5.check_order.return_value = False

        yield {
            "mt5": mock_mt5,
            "tick": mock_tick,
            "risk": mock_risk,
            "logger": mock_logger,
        }


@pytest.fixture
def mock_strategy():
    return MagicMock(spec=Strategy)


@pytest.fixture
def mode_instance(mock_dependencies, mock_strategy):
    """Создает экземпляр DummyMode без запуска бесконечного цикла lets_trade."""
    with patch.object(DummyMode, "lets_trade"):
        return DummyMode(symbol="EURUSD", strategy=mock_strategy)


# ==========================================
# 1. Инициализация (с config и через gv)
# ==========================================

def test_mode_initialization_from_global_args(mock_dependencies, mock_strategy):
    """Без config параметры берутся из gv.global_args."""
    with patch.object(DummyMode, "lets_trade") as mock_lets_trade:
        inst = DummyMode(symbol="EURUSD", strategy=mock_strategy)

        assert inst.symbol == "EURUSD"
        assert inst.timeframe == "M1"
        assert inst.bars_range == 100
        assert inst.buy_sell is False
        assert inst.trailing_stop == 0
        assert inst.dynamic_take_profit is False
        assert inst.strategy_name == "MagicMock"
        assert isinstance(inst.locker, Locker)
        assert inst.is_frame_updated is False
        mock_lets_trade.assert_called_once_with("EURUSD")


def test_mode_initialization_from_config(mock_dependencies, mock_strategy):
    """При передаче config приоритет отдается его полям."""
    custom_config = SimpleNamespace(
        timeframe="H1",
        bars_range=250,
        buy_sell=True,
        trailing_stop=30,
        dynamic_take_profit=True,
        strategy_name="CustomATR",
    )
    with patch.object(DummyMode, "lets_trade"):
        inst = DummyMode(symbol="SBER", strategy=mock_strategy, config=custom_config)

        assert inst.timeframe == "H1"
        assert inst.bars_range == 250
        assert inst.buy_sell is True
        assert inst.trailing_stop == 30
        assert inst.dynamic_take_profit is True
        assert inst.strategy_name == "CustomATR"


# ==========================================
# 2. Вспомогательные методы и работа с DataFrame
# ==========================================

@pytest.mark.parametrize("input_len, expected_len", [
    (5000, 5000),
    (10001, 10000),
    (15000, 10000),
])
def test_check_frame_len(mode_instance, input_len, expected_len):
    df = pd.DataFrame({"data": range(input_len)})
    result_df = mode_instance.check_frame_len(df)
    assert len(result_df) == expected_len


def test_is_need_update_lst_bar(mode_instance):
    frame = pd.DataFrame({"time": [100, 200]})

    # Новый бар новее текущего -> True
    assert mode_instance.is_need_update_lst_bar("EURUSD", frame, pd.DataFrame({"time": [300]})) is True

    # Время совпадает -> False и is_frame_updated сбрасывается в False
    mode_instance.is_frame_updated = True
    assert mode_instance.is_need_update_lst_bar("EURUSD", frame, pd.DataFrame({"time": [200]})) is False
    assert mode_instance.is_frame_updated is False


def test_get_last_column_value(mode_instance, mock_dependencies):
    frame = pd.DataFrame({"signal": ["buy", "sell"]})
    assert mode_instance.get_last_column_value(frame, "signal") == "sell"

    assert mode_instance.get_last_column_value(frame, "missing_col") is None
    mock_dependencies["logger"].warning.assert_called_once()

# ==========================================
# 3. Обновление баров, Excel и SLTP
# ==========================================

def test_update_frame_startegy_deduplicates_and_calls_strategy(mode_instance, mock_strategy):
    """Объединяет фреймы, удаляет дубликаты по 'time' (keep='last') и вызывает методы стратегии."""
    frame = pd.DataFrame({"time":[100, 200], "close": [1.10, 1.11]})
    last_bar = pd.DataFrame({"time":[200, 300], "close": [1.12, 1.13]})

    mock_strategy.update_values.side_effect = lambda sym, df, lb: df
    mock_strategy.update_strategy.side_effect = lambda df: df

    res = mode_instance.update_frame_startegy("EURUSD", frame, last_bar, mock_strategy)

    assert list(res["time"]) == [100, 200, 300]
    assert list(res["close"]) == [1.10, 1.12, 1.13]
    mock_strategy.update_values.assert_called_once()
    mock_strategy.update_strategy.assert_called_once()
    mock_strategy.sltp_startegy.assert_called_once()


def test_update_all_frame_new_bar_workflow(mode_instance, mock_dependencies, mock_strategy):
    """При новом баре: обновляет фрейм, создает 'order_id', пишет Excel и снимает блокировку бара."""
    frame = pd.DataFrame({"time":[100], "close": [1.10]})
    new_bar = pd.DataFrame({"time":[200], "close": [1.12]})
    mock_dependencies["mt5"].get_last_bar.return_value = new_bar

    mock_strategy.update_values.side_effect = lambda sym, df, lb: df
    mock_strategy.update_strategy.side_effect = lambda df: df

    mock_locker = MagicMock(spec=Locker)

    with patch.object(mode_instance, "write_in_excell") as mock_write_excel:
        updated_df = mode_instance.update_all_frame(
            symbol="EURUSD",
            frame=frame,
            strategy=mock_strategy,
            is_order_open=False,
            locker=mock_locker,
            order=None,
            index=1,
        )

    assert mode_instance.is_frame_updated is True
    assert "order_id" in updated_df.columns
    assert len(updated_df) == 2
    mock_write_excel.assert_called_once()
    mock_locker.set_bar_locked.assert_called_once_with(False)


def test_write_in_excell_path_and_call(mode_instance):
    """Проверяет формирование пути с учетом config.strategy_name и вызов to_excel."""
    mode_instance.config = SimpleNamespace(strategy_name="MyStrat")
    frame = pd.DataFrame({"time":[1700000000], "close": [1.10]})

    with patch.object(pd.DataFrame, "to_excel") as mock_to_excel:
        mode_instance.write_in_excell("EURUSD", frame)

        expected_path = Path("/tmp") / "frames" / "out_EURUSD_MyStrat_frame_signal_test.xlsx"
        mock_to_excel.assert_called_once_with(expected_path)


def test_position_id_in_frame(mode_instance):
    frame = pd.DataFrame({"order_id": [None, None, None]})
    mock_order = MagicMock(spec=Order)
    mock_order.id = 777

    updated_frame = mode_instance.position_id_in_frame(mock_order, frame, index=1)
    assert updated_frame.loc[1, "order_id"] == 777


def test_close_position_by_sltp(mode_instance):
    mock_order = MagicMock(spec=Order)
    mock_order.fake_buy_sell_close.return_value = 150.0
    mode_instance.order = mock_order
    mode_instance.profit = 50.0

    mode_instance.close_position_by_sltp("EURUSD", current_price=1.1200)

    assert mode_instance.profit == 200.0
    assert mode_instance.order is None
    mock_order.fake_buy_sell_close.assert_called_once_with(1.1200)


# ==========================================
# 4. Основной цикл lets_trade
# ==========================================

@patch("models.mode.time.sleep", return_value=None)
def test_lets_trade_continues_on_risk_block(mock_sleep, mock_dependencies):
    """Если торговля заблокирована риск-менеджером, цикл пропускает торговлю и пишет critical."""
    with patch.object(DummyMode, "__init__", return_value=None):
        inst = DummyMode()
        inst.symbol = "EURUSD"

        mock_rm = MagicMock()
        mock_rm.trading_allowed.is_set.side_effect = [False, False, RuntimeError("Break loop")]
        inst.risk_manager = mock_rm

        with pytest.raises(RuntimeError, match="Break loop"):
            inst.lets_trade("EURUSD")

        assert mock_dependencies["logger"].critical.call_count == 2


@patch("models.mode.time.sleep", return_value=None)
def test_lets_trade_executes_signals_handler(mock_sleep, mode_instance):
    """В штатном режиме lets_trade обновляет фрейм, извлекает сигналы и вызывает signals_handler."""
    mode_instance.risk_manager.trading_allowed.is_set.side_effect = [True, RuntimeError("Break loop")]
    mode_instance.frame = pd.DataFrame({
        "time":[1700000000],
        "signal": ["Open_buy"],
        "close_signal": ["None"],
        "ATR": [0.0025],
    })
    mode_instance.update_all_frame = MagicMock(return_value=mode_instance.frame)
    mode_instance.get_current_price = MagicMock(return_value=1.1050)
    mode_instance.signals_handler = MagicMock()

    with pytest.raises(RuntimeError, match="Break loop"):
        mode_instance.lets_trade("EURUSD")

    mode_instance.signals_handler.assert_called_once_with(
        "EURUSD", 1.1050, "Open_buy", 0.0025, "None"
    )
