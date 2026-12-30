from __future__ import annotations

import argparse
import logging
import sys

from . import config
from .models import RunMode

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mentoria-automacao-erp",
        description=(
            "Automação de cadastro de produtos no Fakturama "
            "a partir de Produtos.xlsx."
        ),
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--dry-run",
        action="store_true",
        help="valida planilha e imagens sem cadastrar",
    )
    modes.add_argument(
        "--single",
        metavar="ID",
        help="cadastra somente o produto com o ID informado",
    )
    modes.add_argument(
        "--full",
        action="store_true",
        help="processa todos os produtos pendentes",
    )
    modes.add_argument(
        "--resume",
        action="store_true",
        help="continua execução interrompida sem duplicar cadastros",
    )
    modes.add_argument(
        "--reprocess",
        action="store_true",
        help="reprocessa registros com falha após validação no sistema",
    )
    modes.add_argument(
        "--check",
        action="store_true",
        help=(
            "verifica ambiente, dependências e janela do Fakturama "
            "sem cadastrar"
        ),
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="nível de log (padrão: INFO)",
    )
    return parser


def resolve_mode(args: argparse.Namespace) -> tuple[RunMode, str | None]:
    if args.single:
        return RunMode.SINGLE, str(args.single)
    if args.full:
        return RunMode.FULL, None
    if args.resume:
        return RunMode.RESUME, None
    if args.reprocess:
        return RunMode.REPROCESS, None
    return RunMode.DRY_RUN, None


def check_environment() -> int:
    for line in config.environment_report():
        print(line)

    from .fakturama_controller import FakturamaDesktopController

    controller = FakturamaDesktopController()
    try:
        title = controller.probe_window()
    except Exception as exc:  # noqa: BLE001 - diagnóstico deve reportar
        print(
            "Janela do Fakturama: falha ao consultar "
            f"({type(exc).__name__}: {exc})"
        )
        return 2
    if title:
        print(f"Janela do Fakturama: aberta — {title}")
    else:
        print("Janela do Fakturama: fechada (será iniciada no cadastro)")

    required = (
        config.SPREADSHEET_PATH,
        config.PRODUCT_IMAGES_DIR,
        config.FAKTURAMA_EXE,
        config.FAKTURAMA_DB_DIR,
    )
    if not all(path.exists() for path in required):
        print("Verificação concluída com pendências: corrija os itens AUSENTE.")
        return 2
    print("Verificação concluída com sucesso.")
    return 0


def execute(mode: RunMode, single_id: str | None) -> int:
    from .errors import FakturamaError
    from .excel_reader import SpreadsheetError
    from .registration import run
    from .reporting import summary_as_text

    if mode is RunMode.DRY_RUN:
        for line in config.environment_report():
            logger.info("%s", line)

    controller = None
    if mode is not RunMode.DRY_RUN:
        from .fakturama_controller import FakturamaDesktopController

        controller = FakturamaDesktopController()

    try:
        summary, _records = run(mode, single_id=single_id, controller=controller)
    except FakturamaError as exc:
        logger.error("falha na automação (etapa %s): %s", exc.stage, exc)
        return 2
    except (ValueError, FileNotFoundError, SpreadsheetError) as exc:
        logger.error("%s", exc)
        return 2

    print(summary_as_text(summary))

    if summary.total_failed > 0:
        return 1
    if summary.total_needs_review > 0:
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else list(argv)

    if not args_list:
        if config.CONFIG_ERROR:
            print(f"Erro de configuração: {config.CONFIG_ERROR}")
            return 2
        try:
            config.setup_logging(logging.INFO)
        except OSError as exc:
            print(
                f"Não foi possível criar a pasta de logs em "
                f"{config.LOGS_DIR}: {exc}"
            )
            return 2
        from .menu import run_menu

        return run_menu()

    parser = build_parser()
    args = parser.parse_args(args_list)
    if config.CONFIG_ERROR:
        print(f"Erro de configuração: {config.CONFIG_ERROR}")
        return 2
    try:
        config.setup_logging(getattr(logging, args.log_level))
    except OSError as exc:
        print(
            f"Não foi possível criar a pasta de logs em "
            f"{config.LOGS_DIR}: {exc}"
        )
        return 2

    if args.check:
        return check_environment()

    mode, single_id = resolve_mode(args)
    return execute(mode, single_id)


if __name__ == "__main__":
    sys.exit(main())
