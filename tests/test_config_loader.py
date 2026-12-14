import json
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

from core.config_loader import ConfigLoader, InstrumentConfig, RiskConfig


@pytest.fixture
def default_cli_args():
    """Базовый набор аргументов CLI (значения по умолчанию)."""
    return SimpleNamespace(
        config=None,
        symbols=["EURUSD", "SBER"],
        strategy="AtrStrategy",
        timeframe="H1",
        buy_sell=False,
        trailing_stop=0,
        dynamic_take_profit=False,
        range=300,
        max_positions=4,
        trade_risk_pct=1.5,
        deposit_share=0.25,
        explicit_cli=set(),
    )


@pytest.fixture(autouse=True)
def mock_strategy_enum():
    """Подменяем доступные стратегии в Enum Strategy."""
    with patch("core.config_loader.Strategy") as mock_enum:
        mock_enum.__members__ = {"AtrStrategy": 1, "RsiStrategy": 2}
        yield mock_enum


class TestConfigLoader:

    # ==========================================
    # 1. Приоритет параметров (_resolve)
    # ==========================================

    def test_resolve_priority_order(self, default_cli_args):
        """Проверяет строгий приоритет: explicit CLI > JSON > default CLI."""
        default_cli_args.timeframe = "M15"

        # 1. Ничего не задано явно -> берётся default_val
        assert ConfigLoader._resolve("timeframe", default_cli_args, None, "H4") == "H4"

        # 2. Задано в JSON -> берётся json_val
        assert ConfigLoader._resolve("timeframe", default_cli_args, "D1", "H4") == "D1"

        # 3. Явно передано в CLI (есть в explicit_cli) -> перебивает JSON
        default_cli_args.explicit_cli = {"timeframe"}
        assert ConfigLoader._resolve("timeframe", default_cli_args, "D1", "H4") == "M15"

    # ==========================================
    # 2. Загрузка из JSON (load_from_json)
    # ==========================================

    def test_load_from_json_file_not_found(self, default_cli_args):
        with pytest.raises(FileNotFoundError, match="Файл конфигурации не найден"):
            ConfigLoader.load_from_json("non_existent_config.json", default_cli_args)

    def test_load_from_json_full_success_and_overrides(self, tmp_path, default_cli_args):
        """Загрузка валидного JSON с проверкой переопределения параметров через CLI."""
        config_data = {
            "risk_settings": {
                "max_open_positions": 6,
                "risk_per_trade_pct": 2.0,
                "max_deposit_share": 0.4,
            },
            "portfolio": [
                {
                    "symbol": " eurusd ",
                    "enabled": True,
                    "strategy": "RsiStrategy",
                    "timeframe": "H4",
                    "buy_sell": True,
                    "trailing_stop": "atr",
                    "dynamic_take_profit": True,
                    "range": 500,
                }
            ],
        }
        cfg_file = tmp_path / "config.json"
        cfg_file.write_text(json.dumps(config_data), encoding="utf-8")

        # Явно переопределяем max_positions и timeframe через CLI
        default_cli_args.max_positions = 2
        default_cli_args.timeframe = "M5"
        default_cli_args.explicit_cli = {"max_positions", "timeframe"}

        instruments, risk = ConfigLoader.load_from_json(cfg_file, default_cli_args)

        # Проверка RiskConfig (max_positions из CLI=2, остальное из JSON)
        assert risk == RiskConfig(max_open_positions=2, risk_per_trade_pct=2.0, max_deposit_share=0.4)

        # Проверка InstrumentConfig (timeframe из CLI="M5", остальное из JSON)
        assert len(instruments) == 1
        assert instruments[0] == InstrumentConfig(
            symbol="EURUSD",
            strategy_name="RsiStrategy",
            timeframe="M5",
            buy_sell=True,
            trailing_stop="atr",
            dynamic_take_profit=True,
            bars_range=500,
        )

    @patch("core.config_loader.logger")
    def test_load_from_json_skips_disabled_duplicates_and_unknown_strategy(
        self, mock_logger, tmp_path, default_cli_args
    ):
        """Пропускает отключённые, пустые, дубликаты тикеров и неизвестные стратегии."""
        config_data = {
            "portfolio": [
                {"symbol": "SBER", "enabled": False, "strategy": "AtrStrategy"},
                {"symbol": "   ", "enabled": True, "strategy": "AtrStrategy"},
                {"symbol": "GAZP", "enabled": True, "strategy": "AtrStrategy"},
                {"symbol": "gazp", "enabled": True, "strategy": "AtrStrategy"},  # дубликат
                {"symbol": "LKOH", "enabled": True, "strategy": "UnknownStrat"},  # нет в Enum
            ]
        }
        cfg_file = tmp_path / "filter_config.json"
        cfg_file.write_text(json.dumps(config_data), encoding="utf-8")

        instruments, _ = ConfigLoader.load_from_json(cfg_file, default_cli_args)

        assert [i.symbol for i in instruments] == ["GAZP"]
        mock_logger.warning.assert_called_once()
        mock_logger.error.assert_called_once()

    def test_load_from_json_cli_symbols_filter(self, tmp_path, default_cli_args):
        """Если в CLI явно передан -s (--symbols), из JSON берутся только указанные тикеры."""
        config_data = {
            "portfolio": [
                {"symbol": "EURUSD", "strategy": "AtrStrategy"},
                {"symbol": "SBER", "strategy": "AtrStrategy"},
                {"symbol": "GAZP", "strategy": "AtrStrategy"},
            ]
        }
        cfg_file = tmp_path / "symbols_filter.json"
        cfg_file.write_text(json.dumps(config_data), encoding="utf-8")

        default_cli_args.symbols = ["sber", "gazp"]
        default_cli_args.explicit_cli = {"symbols"}

        instruments, _ = ConfigLoader.load_from_json(cfg_file, default_cli_args)

        assert [i.symbol for i in instruments] == ["SBER", "GAZP"]

    # ==========================================
    # 3. Сборка только из аргументов CLI (build_from_args)
    # ==========================================

    def test_build_from_args_without_config_deduplicates_symbols(self, default_cli_args):
        """При config=None строит конфиг из CLI и убирает дубликаты тикеров с сохранением порядка."""
        default_cli_args.config = None
        default_cli_args.symbols = ["EURUSD", "SBER", "EURUSD"]
        default_cli_args.buy_sell = True
        default_cli_args.trailing_stop = 25

        instruments, risk = ConfigLoader.build_from_args(default_cli_args)

        assert risk == RiskConfig(max_open_positions=4, risk_per_trade_pct=1.5, max_deposit_share=0.25)
        assert len(instruments) == 2
        assert [i.symbol for i in instruments] == ["EURUSD", "SBER"]
        assert instruments[0].buy_sell is True
        assert instruments[0].trailing_stop == 25

    def test_build_from_args_delegates_to_load_from_json(self, default_cli_args):
        """Если указан cli_args.config, вызывается load_from_json."""
        default_cli_args.config = "path/to/config.json"

        with patch.object(ConfigLoader, "load_from_json", return_value=([], RiskConfig())) as mock_load:
            ConfigLoader.build_from_args(default_cli_args)
            mock_load.assert_called_once_with("path/to/config.json", default_cli_args)
