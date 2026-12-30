from __future__ import annotations


class ConfigError(Exception):
    """Erro de configuração (config.toml inválido)."""


class FakturamaError(Exception):
    """Erro de automação com a etapa onde ocorreu."""

    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage


class WindowNotFoundError(FakturamaError):
    def __init__(self, message: str) -> None:
        super().__init__("window", message)


class ElementNotFoundError(FakturamaError):
    def __init__(self, message: str) -> None:
        super().__init__("element", message)
