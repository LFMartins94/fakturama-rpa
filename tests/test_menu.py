from __future__ import annotations

from pathlib import Path

from mentoria_automacao_erp import menu
from mentoria_automacao_erp.models import RunMode, Status
from mentoria_automacao_erp.state import StateStore


def make_input(answers: list[str]):
    iterator = iter(answers)

    def fake_input(prompt: str = "") -> str:
        try:
            return next(iterator)
        except StopIteration:
            raise EOFError from None

    return fake_input


def test_menu_sair_retorna_zero() -> None:
    output: list[str] = []
    code = menu.run_menu(
        input_fn=make_input(["5"]),
        print_fn=output.append,
        execute_fn=lambda mode, single: 0,
    )
    assert code == 0
    assert "Até logo." in output


def test_menu_opcao_invalida_repergunta() -> None:
    output: list[str] = []
    code = menu.run_menu(
        input_fn=make_input(["xyz", "5"]),
        print_fn=output.append,
        execute_fn=lambda mode, single: 0,
    )
    assert code == 0
    assert any("Opção inválida" in line for line in output)


def test_menu_validar_planilha_executa_dry_run() -> None:
    calls: list[tuple[RunMode, str | None]] = []

    def fake_execute(mode: RunMode, single: str | None) -> int:
        calls.append((mode, single))
        return 0

    code = menu.run_menu(
        input_fn=make_input(["1", "5"]),
        print_fn=lambda _line: None,
        execute_fn=fake_execute,
    )
    assert code == 0
    assert calls == [(RunMode.DRY_RUN, None)]


def test_menu_cadastrar_produto_pede_id() -> None:
    calls: list[tuple[RunMode, str | None]] = []

    def fake_execute(mode: RunMode, single: str | None) -> int:
        calls.append((mode, single))
        return 0

    code = menu.run_menu(
        input_fn=make_input(["2", "4", "5"]),
        print_fn=lambda _line: None,
        execute_fn=fake_execute,
    )
    assert code == 0
    assert calls == [(RunMode.SINGLE, "4")]


def test_menu_cadastrar_produto_id_vazio_cancela() -> None:
    calls: list[tuple[RunMode, str | None]] = []
    output: list[str] = []

    def fake_execute(mode: RunMode, single: str | None) -> int:
        calls.append((mode, single))
        return 0

    code = menu.run_menu(
        input_fn=make_input(["2", "  ", "5"]),
        print_fn=output.append,
        execute_fn=fake_execute,
    )
    assert code == 0
    assert calls == []
    assert any("ID vazio" in line for line in output)


def test_menu_cadastrar_pendentes_executa_full() -> None:
    calls: list[tuple[RunMode, str | None]] = []

    def fake_execute(mode: RunMode, single: str | None) -> int:
        calls.append((mode, single))
        return 1

    code = menu.run_menu(
        input_fn=make_input(["3", "5"]),
        print_fn=lambda _line: None,
        execute_fn=fake_execute,
    )
    assert code == 0
    assert calls == [(RunMode.FULL, None)]


def test_menu_eof_encerra() -> None:
    output: list[str] = []
    code = menu.run_menu(
        input_fn=make_input([]),
        print_fn=output.append,
        execute_fn=lambda mode, single: 0,
    )
    assert code == 0
    assert any("Encerrando" in line for line in output)


def test_show_results_sem_estado(tmp_path: Path) -> None:
    output: list[str] = []
    menu.show_results(
        print_fn=output.append,
        state_path=tmp_path / "state.json",
        reports_dir=tmp_path / "reports",
    )
    joined = "\n".join(output)
    assert "Nenhum resultado registrado" in joined
    assert "Nenhum relatório encontrado" in joined


def test_show_results_com_estado_e_relatorio(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    store = StateStore(state_path)
    store.mark("2", Status.SUCCESS, stage="verify")
    store.mark("3", Status.FAILED, stage="fill", error="falha simulada")
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "produtos_20260101_000000.csv").write_text(
        "item_number\n", encoding="utf-8"
    )

    output: list[str] = []
    menu.show_results(
        print_fn=output.append,
        state_path=state_path,
        reports_dir=reports,
    )
    joined = "\n".join(output)
    assert "SUCCESS" in joined
    assert "FAILED" in joined
    assert "falha simulada" in joined
    assert "produtos_20260101_000000.csv" in joined


def test_show_results_estado_invalido(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text("{invalido", encoding="utf-8")
    output: list[str] = []
    menu.show_results(
        print_fn=output.append,
        state_path=state_path,
        reports_dir=tmp_path / "reports",
    )
    assert any("Erro ao ler o estado" in line for line in output)
