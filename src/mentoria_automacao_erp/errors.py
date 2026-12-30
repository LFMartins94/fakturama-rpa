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


class UserDraftConflictError(FakturamaError):
    """Rascunho aberto no Fakturama não pertence a esta execução."""

    def __init__(self, message: str) -> None:
        super().__init__("drafts", message)


class UnexpectedDialogError(FakturamaError):
    """Diálogo desconhecido ou fora do contexto autorizado."""

    def __init__(self, message: str) -> None:
        super().__init__("dialog", message)


SAFETY_STOP_STAGES = frozenset({"drafts", "dialog"})
