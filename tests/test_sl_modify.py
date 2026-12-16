import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
import MetaTrader5 as mt5

# 1. Мокаем core.global_vars ДО импорта модулей проекта
mock_global_vars = MagicMock()
mock_global_vars.global_args = SimpleNamespace(
    loglevel="INFO",
    logfile="test_mt5.log",
)
mock_global_vars.loglevel = "INFO"
mock_global_vars.logfile = "test_mt5.log"
sys.modules["core.global_vars"] = mock_global_vars

# 2. Импортируем абстрактный класс Trade
from core.mt5.mt5_trade import Trade

SYMBOL = "SBER"  # Укажите актуальный ликвидный тикер из «Обзора рынка» вашего терминала


class DummyTrade(Trade):
    """Тестовый наследник с заданным self.symbol для вызова modify_position_sl."""

    def __init__(self, symbol: str):
        self.symbol = symbol

    def position_open(self, *args, **kwargs):
        pass


def get_filling_mode(symbol: str) -> int:
    """Определяет поддерживаемый брокером режим исполнения ордера."""
    mode = mt5.symbol_info(symbol).filling_mode
    if mode & 1:
        return mt5.ORDER_FILLING_FOK
    if mode & 2:
        return mt5.ORDER_FILLING_IOC
    return mt5.ORDER_FILLING_RETURN


def test_modify_position_sl_updates_sl_in_mt5():
    """Проверяет, что Trade.modify_position_sl реально изменяет Stop Loss в MT5."""
    assert mt5.initialize(), f"Ошибка инициализации MT5: {mt5.last_error()}"

    try:
        assert mt5.symbol_select(SYMBOL, True), f"Символ {SYMBOL} не найден в Обзоре рынка"
        info = mt5.symbol_info(SYMBOL)
        tick = mt5.symbol_info_tick(SYMBOL)
        assert info is not None and tick is not None, f"Нет данных по символу {SYMBOL}"
        assert tick.ask > 0 and tick.bid > 0, f"Нет активных котировок по {SYMBOL} (рынок закрыт)"

        digits = info.digits
        point = info.point
        lot = info.volume_min
        stops_level = getattr(info, "trade_stops_level", 0)

        # Безопасные уровни SL и TP (не меньше stops_level и ~0.5% от цены)
        step = max(stops_level * point, 20 * point, round(tick.ask * 0.005, digits))
        initial_sl = round(tick.ask - step * 2, digits)
        initial_tp = round(tick.ask + step * 2, digits)

        # 1. Открываем минимальную тестовую позицию BUY
        open_res = mt5.order_send({
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": SYMBOL,
            "volume": lot,
            "type": mt5.ORDER_TYPE_BUY,
            "price": tick.ask,
            "sl": initial_sl,
            "tp": initial_tp,
            "deviation": 20,
            "magic": 999999,
            "comment": "integration_test_sl",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": get_filling_mode(SYMBOL),
        })
        assert open_res is not None and open_res.retcode == mt5.TRADE_RETCODE_DONE, (
            f"Не удалось открыть позицию: {getattr(open_res, 'comment', mt5.last_error())}"
        )

        time.sleep(0.5)
        positions = [p for p in mt5.positions_get(symbol=SYMBOL) if p.magic == 999999]
        assert positions, "Открытая позиция не найдена в MT5"
        pos = positions[0]

        try:
            # 2. Вызываем ваш метод modify_position_sl с его реальной сигнатурой
            new_sl = round(tick.ask - step, digits)
            assert new_sl != pos.sl, "Новый SL совпадает со старым"

            DummyTrade.__abstractmethods__ = frozenset()
            trader = DummyTrade(symbol=SYMBOL)

            trader.modify_position_sl(
                position_ticket=pos.ticket,
                new_sl=new_sl,
                tp=pos.tp,
            )

            # 3. Запрашиваем позицию с сервера MT5 и проверяем SL и TP
            time.sleep(0.5)
            updated_positions = mt5.positions_get(ticket=pos.ticket)
            assert updated_positions, "Позиция пропала после модификации"
            updated_pos = updated_positions[0]

            assert updated_pos.sl == pytest.approx(new_sl, abs=point / 2), (
                f"SL не изменился! В MT5: {updated_pos.sl}, ожидалось: {new_sl}"
            )
            assert updated_pos.tp == pytest.approx(initial_tp, abs=point / 2), (
                f"TP слетел! В MT5: {updated_pos.tp}, ожидалось: {initial_tp}"
            )

        finally:
            # 4. Гарантированно закрываем тестовую позицию
            close_tick = mt5.symbol_info_tick(SYMBOL)
            close_res = mt5.order_send({
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": SYMBOL,
                "volume": lot,
                "type": mt5.ORDER_TYPE_SELL,
                "position": pos.ticket,
                "price": close_tick.bid,
                "deviation": 20,
                "magic": 999999,
                "comment": "close_integration_test",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": get_filling_mode(SYMBOL),
            })
            if close_res is None or close_res.retcode != mt5.TRADE_RETCODE_DONE:
                print(f"ВНИМАНИЕ: Не удалось автоматически закрыть позицию #{pos.ticket}!")
    finally:
        mt5.shutdown()
