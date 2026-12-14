from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest

# Заглушка для логгера
try:
    import core.global_vars as gv
    if gv.global_args is None:
        mock_args = MagicMock()
        mock_args.loglevel = "INFO"
        mock_args.logfile = "test.txt"
        gv.global_args = mock_args
except ImportError:
    pass

from core.risk_manager import RiskManager


class TestRiskManager:

    @pytest.fixture(autouse=True)
    def clean_singleton(self):
        """Очищает Singleton перед каждым тестом для полной изоляции."""
        RiskManager._instances = {}
        yield

    @pytest.fixture
    def manager(self):
        """Создает свежий экземпляр RiskManager с предсказуемыми лимитами."""
        rm = RiskManager(trade_risk=10.0, lost_risk=5.0, cache_ttl=0.2)
        rm.max_open_positions = 4
        rm.risk_per_trade_pct = 1.5
        rm.max_deposit_share = 0.25
        return rm

    @staticmethod
    def _setup_valid_account(mock_mt5, balance=10000.0, equity=10000.0, margin_free=9500.0):
        mock_mt5.terminal_info.return_value = SimpleNamespace(trade_allowed=True)
        mock_account = MagicMock()
        mock_account._asdict.return_value = {
            "balance": balance,
            "equity": equity,
            "margin_free": margin_free,
        }
        mock_mt5.account_info.return_value = mock_account

    # ==========================================
    # 1. Singleton, соединение и кэширование
    # ==========================================

    def test_singleton_pattern(self):
        rm1 = RiskManager(trade_risk=10.0)
        rm2 = RiskManager(trade_risk=20.0)

        assert rm1 is rm2
        assert rm2.trade_risk == 10.0

    @patch('core.risk_manager.logger')
    @patch('core.risk_manager.mt5')
    def test_ensure_mt5_connected_lost_and_failed(self, mock_mt5, mock_logger, manager):
        mock_mt5.terminal_info.return_value = None
        mock_mt5.initialize.return_value = False
        mock_mt5.last_error.return_value = "No connection"

        assert manager._ensure_mt5_connected() is False
        mock_logger.warning.assert_called_once_with("MT5 connection lost. Re-initializing...")
        mock_logger.error.assert_called_once_with("Initialize failed: No connection")

    @patch('core.risk_manager.mt5')
    @patch('core.risk_manager.time.time')
    def test_update_account_data_caching(self, mock_time, mock_mt5, manager):
        self._setup_valid_account(mock_mt5, balance=1000.0, equity=1000.0)

        mock_time.return_value = 100.0
        assert manager.update_account_data() is True
        assert mock_mt5.account_info.call_count == 1

        # Разница 0.1 < TTL 0.2 -> данные берутся из кэша
        mock_time.return_value = 100.1
        assert manager.update_account_data() is True
        assert mock_mt5.account_info.call_count == 1

        # Разница 0.4 > TTL 0.2 -> кэш устарел
        mock_time.return_value = 100.4
        assert manager.update_account_data() is True
        assert mock_mt5.account_info.call_count == 2

    # ==========================================
    # 2. Проверка маржи и Emergency Stop
    # ==========================================

    @patch('core.risk_manager.logger')
    @patch('core.risk_manager.mt5')
    def test_is_tradable_success_and_insufficient_margin(self, mock_mt5, mock_logger, manager):
        # Лимит свободной маржи при equity=1000 и trade_risk=10% -> 900.0
        self._setup_valid_account(mock_mt5, balance=1000.0, equity=1000.0, margin_free=950.0)
        assert manager.is_tradable(force_update=True) is True
        mock_logger.debug.assert_any_call("Проверка маржи для сделки: True (free_margin=950.0)")

        # Недостаточно маржи (850 < 900)
        self._setup_valid_account(mock_mt5, balance=1000.0, equity=1000.0, margin_free=850.0)
        assert manager.is_tradable(force_update=True) is False
        mock_logger.debug.assert_any_call("Проверка маржи для сделки: False (free_margin=850.0)")

    @patch('core.risk_manager.mt5')
    def test_is_tradable_blocked_by_emergency_event(self, mock_mt5, manager):
        manager.trading_allowed.clear()

        assert manager.is_tradable() is False
        mock_mt5.account_info.assert_not_called()

    @patch('core.risk_manager.logger')
    @patch('core.risk_manager.mt5')
    def test_emergency_stop_triggered_and_recovered(self, mock_mt5, mock_logger, manager):
        # Баланс 1000, lost_risk 5% -> порог 950
        self._setup_valid_account(mock_mt5, balance=1000.0, equity=1000.0)
        manager.update_account_data(force=True)
        assert manager.trading_allowed.is_set() is True

        # Просадка ниже порога (940 < 950) -> блокировка
        self._setup_valid_account(mock_mt5, balance=1000.0, equity=940.0)
        manager.update_account_data(force=True)
        assert manager.trading_allowed.is_set() is False
        mock_logger.critical.assert_called_with(
            "EMERGENCY STOP! Equity 940.0 < Limit 950.0 (Initial Balance: 1000.0)"
        )

        # Восстановление выше порога (960 >= 950) -> разблокировка
        self._setup_valid_account(mock_mt5, balance=1000.0, equity=960.0)
        manager.update_account_data(force=True)
        assert manager.trading_allowed.is_set() is True

    # ==========================================
    # 3. Проверка возможности открытия (can_open_position)
    # ==========================================

    @patch('core.risk_manager.mt5')
    def test_can_open_position_success(self, mock_mt5, manager):
        self._setup_valid_account(mock_mt5)
        # По текущему символу позиций нет, по другим символам — 2 позиции бота и 1 чужая
        mock_mt5.positions_get.side_effect = [
            [],  # positions_get(symbol="SBER")
            [
                SimpleNamespace(magic=7777),
                SimpleNamespace(magic=7777),
                SimpleNamespace(magic=9999),  # чужой magic не учитывается в лимите
            ],
        ]

        assert manager.can_open_position("SBER") is True

    @patch('core.risk_manager.mt5')
    def test_can_open_position_blocked_if_autotrade_disabled(self, mock_mt5, manager):
        self._setup_valid_account(mock_mt5)
        mock_mt5.terminal_info.return_value = SimpleNamespace(trade_allowed=False)

        assert manager.can_open_position("SBER") is False

    @patch('core.risk_manager.mt5')
    def test_can_open_position_blocked_if_symbol_already_open(self, mock_mt5, manager):
        self._setup_valid_account(mock_mt5)
        mock_mt5.positions_get.return_value = [SimpleNamespace(magic=7777)]

        assert manager.can_open_position("SBER") is False

    @patch('core.risk_manager.mt5')
    def test_can_open_position_blocked_by_portfolio_limit(self, mock_mt5, manager):
        self._setup_valid_account(mock_mt5)
        manager.max_open_positions = 2
        mock_mt5.positions_get.side_effect = [
            [],  # по текущему символу пусто
            [SimpleNamespace(magic=7777), SimpleNamespace(magic=7777)],  # лимит 2/2 исчерпан
        ]

        assert manager.can_open_position("SBER") is False

        # ==========================================
    # 4. Расчёт прогрессивного лота (calculate_lots)
    # ==========================================

    @patch('core.risk_manager.mt5')
    def test_calculate_lots_by_risk_limit(self, mock_mt5, manager):
        """Ограничителем выступает риск на сделку (risk_per_trade_pct), а не доля депозита."""
        # Капитал = 100 000. max_deposit_share = 25% (25 000 -> 25 лотов по 1000).
        # risk_per_trade_pct = 1.5% (1 500 руб). Стоп = 50 руб на акцию, contract_size = 10 -> риск на лот = 500 руб.
        # Ожидаем: 1500 / 500 = 3.0 лота.
        self._setup_valid_account(mock_mt5, balance=100000.0, equity=100000.0, margin_free=100000.0)
        mock_mt5.symbol_info.return_value = SimpleNamespace(
            trade_contract_size=10.0,
            volume_min=1.0,
            volume_max=100.0,
            volume_step=1.0,
        )

        lots = manager.calculate_lots(symbol="SBER", entry_price=100.0, stop_loss=50.0)

        assert lots == 3.0

    @patch('core.risk_manager.mt5')
    def test_calculate_lots_by_deposit_share_limit(self, mock_mt5, manager):
        """Ограничителем выступает максимальная доля депозита (max_deposit_share), так как стоп очень короткий."""
        # Капитал = 100 000. max_deposit_share = 25% -> 25 000 руб.
        # Цена = 100, contract_size = 10 -> 1 лот стоит 1 000 руб -> макс. по доле = 25 лотов.
        # Стоп = 1 руб (риск 10 руб на лот -> по риску вышло бы 150 лотов, но режется долей депозита).
        self._setup_valid_account(mock_mt5, balance=100000.0, equity=100000.0, margin_free=100000.0)
        mock_mt5.symbol_info.return_value = SimpleNamespace(
            trade_contract_size=10.0,
            volume_min=1.0,
            volume_max=100.0,
            volume_step=1.0,
        )

        lots = manager.calculate_lots(symbol="SBER", entry_price=100.0, stop_loss=99.0)

        assert lots == 25.0

    @patch('core.risk_manager.mt5')
    def test_calculate_lots_fallback_to_min_volume(self, mock_mt5, manager):
        """Если по риску получается 0 лотов, но на 1 минимальный лот хватает доли депозита -> берем volume_min."""
        # Капитал = 10 000. 1 лот стоит 1 000 руб (доля 25% = 2 500 руб -> max_affordable_lots = 2 >= vol_min=1).
        # Риск 1.5% = 150 руб, но стоп широкий (200 руб на лот) -> risk_lots = 0 -> должен выровняться до vol_min = 1.0.
        self._setup_valid_account(mock_mt5, balance=10000.0, equity=10000.0, margin_free=10000.0)
        mock_mt5.symbol_info.return_value = SimpleNamespace(
            trade_contract_size=1.0,
            volume_min=1.0,
            volume_max=50.0,
            volume_step=1.0,
        )

        lots = manager.calculate_lots(symbol="GAZP", entry_price=1000.0, stop_loss=800.0)

        assert lots == 1.0

    @patch('core.risk_manager.mt5')
    def test_calculate_lots_insufficient_capital_returns_zero(self, mock_mt5, manager):
        """Если рабочий капитал меньше стоимости 1 лота -> возвращает 0.0."""
        self._setup_valid_account(mock_mt5, balance=500.0, equity=500.0, margin_free=500.0)
        mock_mt5.symbol_info.return_value = SimpleNamespace(
            trade_contract_size=10.0,
            volume_min=1.0,
            volume_max=50.0,
            volume_step=1.0,
        )

        lots = manager.calculate_lots(symbol="LKOH", entry_price=7000.0, stop_loss=6800.0)

        assert lots == 0.0

    @patch('core.risk_manager.mt5')
    def test_calculate_lots_clamped_to_volume_max(self, mock_mt5, manager):
        """Если расчётный объём превышает volume_max брокера -> обрезается до volume_max."""
        self._setup_valid_account(mock_mt5, balance=1000000.0, equity=1000000.0, margin_free=1000000.0)
        mock_mt5.symbol_info.return_value = SimpleNamespace(
            trade_contract_size=1.0,
            volume_min=1.0,
            volume_max=10.0,
            volume_step=1.0,
        )

        lots = manager.calculate_lots(symbol="VTBR", entry_price=100.0, stop_loss=99.9)

        assert lots == 10.0

    @patch('core.risk_manager.mt5')
    def test_calculate_lots_missing_symbol_info(self, mock_mt5, manager):
        """Если MT5 не вернул symbol_info -> возвращает 0.0."""
        self._setup_valid_account(mock_mt5)
        mock_mt5.symbol_info.return_value = None

        lots = manager.calculate_lots(symbol="UNKNOWN", entry_price=100.0, stop_loss=95.0)

        assert lots == 0.0

