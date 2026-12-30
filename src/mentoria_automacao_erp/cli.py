from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence

from . import config
from .models import ProductRecord, RunMode, Status

logger = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, Sequence[str]], bool]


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
        "--allow-discard-drafts",
        action="store_true",
        help=(
            "permite fechar rascunhos abertos no Fakturama que não foram "
            "criados por esta execução (sem confirmação interativa)"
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


def exit_code_for(
    records: Sequence[ProductRecord],
    mode: RunMode,
    single_id: str | None,
) -> int:
    """Código de saída conforme o escopo do modo executado.

    - 0: tudo correto no escopo;
    - 1: ``FAILED``/``VALIDATION_ERROR``/``IMAGE_NOT_FOUND`` no escopo;
    - 3: ``NEEDS_REVIEW`` (inclui parada de segurança) no escopo.

    ``dry-run`` avalia validação e imagens de toda a planilha, ignorando
    estado histórico; ``single`` considera somente o produto escolhido;
    ``full``/``resume``/``reprocess`` consideram todos os registros.
    """
    if mode is RunMode.DRY_RUN:
        if any(
            record.status in (Status.VALIDATION_ERROR, Status.IMAGE_NOT_FOUND)
            for record in records
        ):
            return 1
        return 0
    if mode is RunMode.SINGLE:
        scope = [
            record
            for record in records
            if record.product.item_number == single_id
        ]
    else:
        scope = list(records)
    if any(
        record.status
        in (Status.FAILED, Status.VALIDATION_ERROR, Status.IMAGE_NOT_FOUND)
        for record in scope
    ):
        return 1
    if any(record.status is Status.NEEDS_REVIEW for record in scope):
        return 3
    return 0


def execute(
    mode: RunMode,
    single_id: str | None,
    *,
    confirm_user_action: ConfirmCallback | None = None,
    allow_discard_drafts: bool = False,
) -> int:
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

        controller = FakturamaDesktopController(
            confirm_user_action=confirm_user_action,
            allow_discard_drafts=allow_discard_drafts,
        )

    try:
        summary, records = run(mode, single_id=single_id, controller=controller)
    except FakturamaError as exc:
        logger.error("falha na automação (etapa %s): %s", exc.stage, exc)
        return 2
    except (ValueError, FileNotFoundError, SpreadsheetError) as exc:
        logger.error("%s", exc)
        return 2

    print(summary_as_text(summary))
    return exit_code_for(records, mode, single_id)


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
    return execute(
        mode,
        single_id,
        allow_discard_drafts=args.allow_discard_drafts,
    )


if __name__ == "__main__":
    sys.exit(main())
