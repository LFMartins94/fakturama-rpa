from __future__ import annotations

import logging
from pathlib import Path

import pytest

from mentoria_automacao_erp import cli, config
from mentoria_automacao_erp.excel_reader import SpreadsheetError
from mentoria_automacao_erp.models import (
    Product,
    ProductRecord,
    RunMode,
    RunSummary,
    Status,
)


def make_summary(**overrides) -> RunSummary:
    values = dict(
        mode=RunMode.DRY_RUN,
        total_found=2,
        total_success=0,
        total_already_exists=0,
        total_validation_error=0,
        total_image_not_found=0,
        total_failed=0,
        total_needs_review=0,
        total_pending=2,
        duration_seconds=0.1,
        report_path=None,
    )
    values.update(overrides)
    return RunSummary(**values)


def make_record(item: str, status: Status) -> ProductRecord:
    product = Product(
        item_number=item,
        name=f"Produto {item}",
        category=None,
        gtin=None,
        supplier=None,
        description=None,
        image_filename=None,
        price=1.0,
        cost=None,
        stock=1.0,
        source_row=2,
    )
    return ProductRecord(product=product, status=status)


class FakeController:
    instances: list["FakeController"] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        FakeController.instances.append(self)


def _patch_real_run(
    monkeypatch: pytest.MonkeyPatch,
    records: list[ProductRecord],
    mode: RunMode,
) -> None:
    monkeypatch.setattr(
        "mentoria_automacao_erp.fakturama_controller."
        "FakturamaDesktopController",
        FakeController,
    )
    monkeypatch.setattr(
        "mentoria_automacao_erp.registration.run",
        lambda *a, **k: (make_summary(mode=mode), records),
    )


def test_parser_preserva_modos_cli() -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["--dry-run"]).dry_run is True
    assert parser.parse_args(["--single", "4"]).single == "4"
    assert parser.parse_args(["--full"]).full is True
    assert parser.parse_args(["--resume"]).resume is True
    assert parser.parse_args(["--reprocess"]).reprocess is True
    assert parser.parse_args(["--log-level", "DEBUG"]).log_level == "DEBUG"
    assert parser.parse_args(["--dry-run"]).allow_discard_drafts is False
    assert (
        parser.parse_args(["--full", "--allow-discard-drafts"]).allow_discard_drafts
        is True
    )


def test_resolve_mode() -> None:
    parser = cli.build_parser()
    assert cli.resolve_mode(parser.parse_args(["--dry-run"])) == (
        RunMode.DRY_RUN,
        None,
    )
    assert cli.resolve_mode(parser.parse_args(["--single", "4"])) == (
        RunMode.SINGLE,
        "4",
    )
    assert cli.resolve_mode(parser.parse_args(["--full"])) == (
        RunMode.FULL,
        None,
    )
    assert cli.resolve_mode(parser.parse_args([])) == (RunMode.DRY_RUN, None)


def test_main_sem_args_abre_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "CONFIG_ERROR", None)
    monkeypatch.setattr(config, "setup_logging", lambda level: None)
    calls: list[str] = []

    def fake_menu() -> int:
        calls.append("menu")
        return 7

    monkeypatch.setattr("mentoria_automacao_erp.menu.run_menu", fake_menu)
    assert cli.main([]) == 7
    assert calls == ["menu"]


def test_main_erro_configuracao_retorna_dois(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(config, "CONFIG_ERROR", "config.toml inválido")
    assert cli.main([]) == 2
    assert "Erro de configuração" in capsys.readouterr().out


def test_main_cli_dry_run_chama_execute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "CONFIG_ERROR", None)
    monkeypatch.setattr(config, "setup_logging", lambda level: None)
    calls: list[tuple[RunMode, str | None, bool]] = []

    def fake_execute(
        mode: RunMode, single: str | None, **kwargs
    ) -> int:
        calls.append((mode, single, kwargs.get("allow_discard_drafts", False)))
        return 0

    monkeypatch.setattr(cli, "execute", fake_execute)
    assert cli.main(["--dry-run"]) == 0
    assert calls == [(RunMode.DRY_RUN, None, False)]
    assert cli.main(["--single", "4", "--allow-discard-drafts"]) == 0
    assert calls[-1] == (RunMode.SINGLE, "4", True)


def test_execute_dry_run_imprime_resumo(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[tuple[RunMode, str | None]] = []

    def fake_run(mode, *, single_id=None, **kwargs):
        calls.append((mode, single_id))
        return make_summary(), []

    monkeypatch.setattr("mentoria_automacao_erp.registration.run", fake_run)
    assert cli.execute(RunMode.DRY_RUN, None) == 0
    assert calls == [(RunMode.DRY_RUN, None)]
    assert "Resumo da execução" in capsys.readouterr().out


def test_execute_dry_run_validacao_retorna_um(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [make_record("1", Status.VALIDATION_ERROR)]
    monkeypatch.setattr(
        "mentoria_automacao_erp.registration.run",
        lambda *a, **k: (make_summary(total_validation_error=1), records),
    )
    assert cli.execute(RunMode.DRY_RUN, None) == 1


def test_execute_dry_run_imagem_ausente_retorna_um(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [make_record("1", Status.IMAGE_NOT_FOUND)]
    monkeypatch.setattr(
        "mentoria_automacao_erp.registration.run",
        lambda *a, **k: (make_summary(total_image_not_found=1), records),
    )
    assert cli.execute(RunMode.DRY_RUN, None) == 1


def test_execute_dry_run_ignora_estado_historico(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [
        make_record("1", Status.FAILED),
        make_record("2", Status.NEEDS_REVIEW),
    ]
    monkeypatch.setattr(
        "mentoria_automacao_erp.registration.run",
        lambda *a, **k: (
            make_summary(total_failed=1, total_needs_review=1),
            records,
        ),
    )
    assert cli.execute(RunMode.DRY_RUN, None) == 0


def test_execute_full_falha_retorna_um(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_real_run(
        monkeypatch, [make_record("1", Status.FAILED)], RunMode.FULL
    )
    assert cli.execute(RunMode.FULL, None) == 1


def test_execute_full_revisao_retorna_tres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_real_run(
        monkeypatch, [make_record("1", Status.NEEDS_REVIEW)], RunMode.FULL
    )
    assert cli.execute(RunMode.FULL, None) == 3


def test_execute_precedencia_falha_sobre_revisao(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_real_run(
        monkeypatch,
        [
            make_record("1", Status.NEEDS_REVIEW),
            make_record("2", Status.FAILED),
        ],
        RunMode.FULL,
    )
    assert cli.execute(RunMode.FULL, None) == 1


def test_execute_single_considera_somente_o_produto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [
        make_record("1", Status.SUCCESS),
        make_record("2", Status.NEEDS_REVIEW),
        make_record("3", Status.FAILED),
    ]
    _patch_real_run(monkeypatch, records, RunMode.SINGLE)
    assert cli.execute(RunMode.SINGLE, "1") == 0
    assert cli.execute(RunMode.SINGLE, "2") == 3
    assert cli.execute(RunMode.SINGLE, "3") == 1


def test_execute_repassa_opcoes_ao_controller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeController.instances.clear()
    _patch_real_run(
        monkeypatch, [make_record("1", Status.SUCCESS)], RunMode.FULL
    )

    def confirm(action, details) -> bool:
        return True

    assert (
        cli.execute(
            RunMode.FULL,
            None,
            confirm_user_action=confirm,
            allow_discard_drafts=True,
        )
        == 0
    )
    assert FakeController.instances
    instance = FakeController.instances[-1]
    assert instance.kwargs["confirm_user_action"] is confirm
    assert instance.kwargs["allow_discard_drafts"] is True


def test_execute_planilha_ausente_retorna_dois(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake_run(*args, **kwargs):
        raise SpreadsheetError("planilha não encontrada: X")

    monkeypatch.setattr("mentoria_automacao_erp.registration.run", fake_run)
    with caplog.at_level(logging.ERROR):
        assert cli.execute(RunMode.DRY_RUN, None) == 2
    assert "planilha não encontrada" in caplog.text


def test_execute_valor_invalido_retorna_dois(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake_run(*args, **kwargs):
        raise ValueError("produto '999' não encontrado na planilha")

    monkeypatch.setattr("mentoria_automacao_erp.registration.run", fake_run)
    with caplog.at_level(logging.ERROR):
        assert cli.execute(RunMode.DRY_RUN, None) == 2
    assert "não encontrado na planilha" in caplog.text


def test_parser_inclui_check() -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["--check"]).check is True


def test_main_check_chama_diagnostico(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "CONFIG_ERROR", None)
    monkeypatch.setattr(config, "setup_logging", lambda level: None)
    monkeypatch.setattr(cli, "check_environment", lambda: 0)
    assert cli.main(["--check"]) == 0


def test_check_environment_sucesso(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    spreadsheet = tmp_path / "Produtos.xlsx"
    spreadsheet.write_bytes(b"")
    images = tmp_path / "Imagens"
    images.mkdir()
    exe = tmp_path / "Fakturama.exe"
    exe.write_bytes(b"")
    db = tmp_path / "Database"
    db.mkdir()
    monkeypatch.setattr(config, "SPREADSHEET_PATH", spreadsheet)
    monkeypatch.setattr(config, "PRODUCT_IMAGES_DIR", images)
    monkeypatch.setattr(config, "FAKTURAMA_EXE", exe)
    monkeypatch.setattr(config, "FAKTURAMA_DB_DIR", db)

    class FakeController:
        def probe_window(self) -> str:
            return "Fakturama - C:\\Program Files\\Fakturama2"

    monkeypatch.setattr(
        "mentoria_automacao_erp.fakturama_controller."
        "FakturamaDesktopController",
        FakeController,
    )
    assert cli.check_environment() == 0
    output = capsys.readouterr().out
    assert "Janela do Fakturama: aberta" in output
    assert "sucesso" in output


def test_check_environment_pendencia_regressao(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(config, "SPREADSHEET_PATH", tmp_path / "ausente.xlsx")
    monkeypatch.setattr(config, "PRODUCT_IMAGES_DIR", tmp_path / "Imagens")
    monkeypatch.setattr(config, "FAKTURAMA_EXE", tmp_path / "Fakturama.exe")
    monkeypatch.setattr(config, "FAKTURAMA_DB_DIR", tmp_path / "Database")

    class FakeController:
        def probe_window(self) -> None:
            return None

    monkeypatch.setattr(
        "mentoria_automacao_erp.fakturama_controller."
        "FakturamaDesktopController",
        FakeController,
    )
    assert cli.check_environment() == 2
    output = capsys.readouterr().out
    assert "Janela do Fakturama: fechada" in output
    assert "pendências" in output


def test_main_logs_dir_sem_permissao_retorna_dois(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(config, "CONFIG_ERROR", None)

    def broken_logging(level: int) -> None:
        raise OSError("acesso negado")

    monkeypatch.setattr(config, "setup_logging", broken_logging)
    assert cli.main(["--dry-run"]) == 2
    assert "pasta de logs" in capsys.readouterr().out
