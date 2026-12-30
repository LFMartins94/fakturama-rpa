from __future__ import annotations

from pathlib import Path

import pytest

from mentoria_automacao_erp.models import Product


@pytest.fixture
def sample_products() -> list[Product]:
    return [
        Product(
            item_number="101",
            name="Teclado",
            category="Acessorios",
            gtin="9882385",
            supplier="350",
            description="Teclado sem fio",
            image_filename="teclado.jpg",
            price=300.0,
            cost=33.3,
            stock=300.0,
            source_row=2,
        ),
        Product(
            item_number="102",
            name="Mouse",
            category="Acessorios",
            gtin="1234567",
            supplier="127",
            description="Mouse usb",
            image_filename="mouse_inexistente.jpg",
            price=50.0,
            cost=5.0,
            stock=10.0,
            source_row=3,
        ),
    ]


@pytest.fixture
def images_dir(tmp_path: Path) -> Path:
    d = tmp_path / "imagens"
    d.mkdir()
    (d / "teclado.jpg").write_bytes(b"\xff\xd8\xff")
    (d / "orfã.png").write_bytes(b"\x89PNG")
    return d
