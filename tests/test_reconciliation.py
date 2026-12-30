from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from mentoria_automacao_erp.fakturama_db import ProductRow
from mentoria_automacao_erp.models import Product
from mentoria_automacao_erp.reconciliation import (
    NUMBER_TOLERANCE,
    compare_product,
)

_IMAGE_BYTES = b"\xff\xd8\xff\xe0imagem"


def _product(**overrides) -> Product:
    values = dict(
        item_number="2",
        name="Câmera",
        category="Acessorios",
        gtin="6620916",
        supplier="127",
        description="Câmera 1080p",
        image_filename="foto.jpg",
        price=500.0,
        cost=55.6,
        stock=3.0,
        source_row=2,
    )
    values.update(overrides)
    return Product(**values)


def _row(**overrides) -> ProductRow:
    values = dict(
        item_number="2",
        name="Câmera",
        gtin="6620916",
        description=None,
        description_text="Câmera 1080p",
        cost_price=55.6,
        price=500.0,
        stock=3.0,
        category="Acessorios",
        supplier="127",
        picture_bytes=len(_IMAGE_BYTES),
        picture_sha256=hashlib.sha256(_IMAGE_BYTES).hexdigest(),
    )
    values.update(overrides)
    return ProductRow(**values)


@pytest.fixture
def image(tmp_path: Path) -> Path:
    path = tmp_path / "foto.jpg"
    path.write_bytes(_IMAGE_BYTES)
    return path


def test_produto_ausente(image: Path) -> None:
    assert compare_product(_product(), [], image) == [
        "produto não encontrado no banco"
    ]


def test_banco_indeterminado(image: Path) -> None:
    issues = compare_product(_product(), None, image)
    assert issues and "indeterminado" in issues[0]


def test_produto_conferente_sem_issues(image: Path) -> None:
    assert compare_product(_product(), [_row()], image) == []


def test_duplicidade_e_reportada(image: Path) -> None:
    issues = compare_product(_product(), [_row(), _row()], image)
    assert issues == ["item_number duplicado no banco (2 registros)"]


def test_divergencia_de_campos_texto(image: Path) -> None:
    row = _row(
        name="Outra",
        gtin="000",
        supplier="999",
        description_text="Outra descrição",
    )
    issues = compare_product(_product(), [row], image)
    joined = "\n".join(issues)
    assert "name:" in joined
    assert "gtin:" in joined
    assert "supplier:" in joined
    assert "description:" in joined


def test_categoria_comparada_sem_caixa(image: Path) -> None:
    row = _row(category="acessorios")
    assert compare_product(_product(), [row], image) == []


def test_descricao_inline_fallback(image: Path) -> None:
    row = _row(description="Câmera 1080p", description_text=None)
    assert compare_product(_product(), [row], image) == []


def test_descricao_lob_indisponivel_e_issue(image: Path) -> None:
    row = _row(description=None, description_text=None, description_chars=11)
    issues = compare_product(_product(), [row], image)
    assert issues == [
        "description: conteúdo do LOB indisponível (banco reporta 11 chars)"
    ]


def test_descricao_ausente_e_issue(image: Path) -> None:
    row = _row(description=None, description_text=None)
    issues = compare_product(_product(), [row], image)
    assert issues == ["description: banco sem valor"]


def test_numeros_dentro_e_fora_da_tolerancia(image: Path) -> None:
    ok = _row(price=500.0 + NUMBER_TOLERANCE * 0.8)
    assert compare_product(_product(), [ok], image) == []
    bad = _row(price=500.0 + NUMBER_TOLERANCE * 1.2, cost_price=None, stock=9.0)
    issues = compare_product(_product(), [bad], image)
    joined = "\n".join(issues)
    assert "price:" in joined
    assert "cost:" in joined
    assert "stock:" in joined


def test_imagem_diferente_mesmo_tamanho_e_issue(image: Path) -> None:
    other_hash = hashlib.sha256(b"outra imagem").hexdigest()
    row = _row(picture_sha256=other_hash)
    issues = compare_product(_product(), [row], image)
    assert issues == ["picture: conteúdo da imagem difere do arquivo"]


def test_imagem_tamanho_diferente_e_issue(image: Path) -> None:
    row = _row(picture_bytes=999)
    issues = compare_product(_product(), [row], image)
    assert issues == [
        f"picture: arquivo={len(_IMAGE_BYTES)} bytes banco=999 bytes"
    ]


def test_imagem_blob_indisponivel_e_issue(image: Path) -> None:
    row = _row(picture_sha256=None, picture_bytes=10)
    issues = compare_product(_product(), [row], image)
    assert issues == [
        "picture: conteúdo do BLOB indisponível (banco reporta 10 bytes)"
    ]


def test_imagem_ausente_no_banco_e_issue(image: Path) -> None:
    row = _row(picture_bytes=None, picture_sha256=None)
    issues = compare_product(_product(), [row], image)
    assert issues == ["picture: banco sem BLOB parseável"]


def test_arquivo_de_imagem_ausente_e_issue(tmp_path: Path) -> None:
    issues = compare_product(_product(), [_row()], tmp_path / "sem.jpg")
    assert any("arquivo de imagem não encontrado" in issue for issue in issues)
