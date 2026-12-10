import core.app_logger as app_logger
logger=app_logger.get_logger(__name__)

class Locker():
    def __init__(self):
        self.is_bar_locked = None

    def set_bar_locked(self, state: bool):
        self.is_bar_locked = state
        logger.info(f"Торговля заблокирована: {self.is_bar_locked}")


