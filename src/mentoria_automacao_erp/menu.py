from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Callable

from . import config
from .models import RunMode, Status

MENU_TEXT = """====================================
          FAKTURAMA RPA
====================================

1. Validar planilha e imagens
2. Cadastrar um produto
3. Cadastrar produtos pendentes
4. Consultar resultados
5. Sair

Escolha uma opção: """


def show_results(
    print_fn: Callable[[str], None] = print,
    state_path: Path | None = None,
    reports_dir: Path | None = None,
) -> None:
    from .state import StateStore

    path = state_path or config.STATE_FILE
    reports = reports_dir or config.REPORTS_DIR

    try:
        store = StateStore(path)
    except RuntimeError as exc:
        print_fn(f"Erro ao ler o estado: {exc}")
        return

    statuses = store.statuses()
    if not statuses:
        print_fn(
            "Nenhum resultado registrado ainda "
            "(state/state.json vazio ou ausente)."
        )
    else:
        counts = Counter(status.value for status in statuses.values())
        print_fn("Resumo por status (state/state.json):")
        for status in Status:
            if status.value in counts:
                print_fn(f"  {status.value:<16} {counts[status.value]}")
        print_fn("Produtos:")
        for item in sorted(statuses, key=lambda v: (len(v), v)):
            entry = store.get_entry(item) or {}
            error = entry.get("error")
            suffix = f" — {error}" if error else ""
            print_fn(f"  {item:<6} {statuses[item].value}{suffix}")

    files = sorted(reports.glob("produtos_*.csv")) if reports.exists() else []
    if files:
        print_fn(f"Último relatório: {files[-1]}")
    else:
        print_fn("Nenhum relatório encontrado em reports/.")


def ask_confirmation(
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
    action: str,
    details: Sequence[str],
) -> bool:
    """Pergunta [s/N] ao usuário antes de ação destrutiva na UI."""
    if action == "discard_drafts":
        print_fn(
            "\nAtenção: há rascunho(s) aberto(s) no Fakturama que não "
            "pertencem a esta execução:"
        )
        for title in details:
            print_fn(f"  - {title}")
        prompt = "Descartar esses rascunhos e continuar? [s/N]: "
    else:
        title = details[0] if details else ""
        buttons = details[1] if len(details) > 1 else ""
        print_fn(f"\nDiálogo inesperado no Fakturama: {title!r}")
        print_fn(f"  Botões: {buttons}")
        prompt = (
            "Confirmar o diálogo (clicar no botão afirmativo) e continuar? [s/N]: "
        )
    try:
        answer = input_fn(prompt).strip().casefold()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in {"s", "sim", "y", "yes"}


def run_menu(
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    execute_fn: Callable[[RunMode, str | None], int] | None = None,
) -> int:
    if execute_fn is None:
        from .cli import execute

        def _interactive_execute(mode: RunMode, single: str | None) -> int:
            return execute(
                mode,
                single,
                confirm_user_action=lambda action, details: ask_confirmation(
                    input_fn, print_fn, action, details
                ),
            )

        execute_fn = _interactive_execute

    last_code = 0
    print_fn(MENU_TEXT)
    while True:
        try:
            choice = input_fn("").strip()
        except (EOFError, KeyboardInterrupt):
            print_fn("\nEncerrando.")
            return last_code

        if choice == "1":
            last_code = execute_fn(RunMode.DRY_RUN, None)
        elif choice == "2":
            try:
                item_id = input_fn("ID do produto: ").strip()
            except (EOFError, KeyboardInterrupt):
                print_fn("\nEncerrando.")
                return last_code
            if not item_id:
                print_fn("ID vazio; operação cancelada.")
            else:
                last_code = execute_fn(RunMode.SINGLE, item_id)
        elif choice == "3":
            last_code = execute_fn(RunMode.FULL, None)
        elif choice == "4":
            show_results(print_fn)
        elif choice == "5":
            print_fn("Até logo.")
            return 0
        else:
            print_fn("Opção inválida. Digite 1 a 5.")
        print_fn(MENU_TEXT)
