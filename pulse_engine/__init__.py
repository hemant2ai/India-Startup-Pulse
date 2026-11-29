"""India-Startup-Pulse: Multi-signal open intelligence, hiring/layoff forecasting, and backtesting engine."""

from .forecaster import build_predictions_payload
from .backtester import compute_backtest_accuracy
from .rss_alerts import write_alerts_rss

__all__ = ["build_predictions_payload", "compute_backtest_accuracy", "write_alerts_rss"]
