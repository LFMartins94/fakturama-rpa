from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from mentoria_automacao_erp import config
from mentoria_automacao_erp.errors import ConfigError


def test_load_settings_defaults_sem_toml(tmp_path: Path) -> None:
    settings = config.load_settings(tmp_path)
    assert settings.base_dir == tmp_path
    assert settings.spreadsheet_path == tmp_path / "Produtos.xlsx"
    assert settings.images_dir == tmp_path / "Imagens Produtos"
    assert settings.logs_dir == tmp_path / "logs"
    assert settings.reports_dir == tmp_path / "reports"
    assert settings.state_dir == tmp_path / "state"
    assert settings.fakturama_exe == config.DEFAULT_FAKTURAMA_EXE
    assert settings.fakturama_db_dir == config.DEFAULT_FAKTURAMA_DB_DIR


def test_load_settings_toml_relativo_e_absoluto(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        "\n".join(
            [
                "[fakturama]",
                r"exe_path = 'C:\Apps\Fakturama2\Fakturama.exe'",
                r"db_dir = 'C:\Apps\Fakturama2\Database'",
                "",
                "[paths]",
                'spreadsheet = "dados/produtos.xlsx"',
                'images_dir = "fotos"',
                'logs_dir = "registros"',
                'reports_dir = "saidas"',
                'state_dir = "estado"',
            ]
        ),
        encoding="utf-8",
    )

    settings = config.load_settings(tmp_path)

    assert settings.fakturama_exe == Path(r"C:\Apps\Fakturama2\Fakturama.exe")
    assert settings.fakturama_db_dir == Path(r"C:\Apps\Fakturama2\Database")
    assert settings.spreadsheet_path == tmp_path / "dados" / "produtos.xlsx"
    assert settings.images_dir == tmp_path / "fotos"
    assert settings.logs_dir == tmp_path / "registros"
    assert settings.reports_dir == tmp_path / "saidas"
    assert settings.state_dir == tmp_path / "estado"


def test_load_settings_toml_invalido(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("[fakturama\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="falha ao ler"):
        config.load_settings(tmp_path)


def test_load_settings_secao_invalida(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        'fakturama = "caminho"\n', encoding="utf-8"
    )
    with pytest.raises(ConfigError, match=r"\[fakturama\]"):
        config.load_settings(tmp_path)


def test_load_settings_chave_invalida(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        "[paths]\nspreadsheet = 123\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match=r"paths\.spreadsheet"):
        config.load_settings(tmp_path)


def test_base_dir_frozen_usa_pasta_do_executavel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = tmp_path / "Fakturama-RPA.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert config._base_dir() == tmp_path


def test_base_dir_fonte_usa_raiz_do_projeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if hasattr(sys, "frozen"):
        monkeypatch.delattr(sys, "frozen")
    assert config._base_dir() == config.SETTINGS.base_dir


def test_environment_report_lista_caminhos() -> None:
    lines = config.environment_report()
    joined = "\n".join(lines)
    assert "Ambiente:" in joined
    assert "Pasta base:" in joined
    assert "Planilha:" in joined
    assert "Imagens:" in joined
    assert "Fakturama:" in joined
    assert "Banco:" in joined


def test_setup_logging_grava_arquivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs_dir = tmp_path / "logs"
    monkeypatch.setattr(config, "LOGS_DIR", logs_dir)
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level
    try:
        config.setup_logging(logging.INFO)
        config.setup_logging(logging.INFO)
        logging.getLogger("mentoria_teste").info("mensagem de teste")
        log_file = logs_dir / "execution.log"
        assert log_file.exists()
        assert "mensagem de teste" in log_file.read_text(encoding="utf-8")
    finally:
        for handler in list(root.handlers):
            if getattr(handler, "_mentoria_handler", False):
                root.removeHandler(handler)
                handler.close()
        root.level = original_level
        for handler in original_handlers:
            if handler not in root.handlers:
                root.addHandler(handler)
