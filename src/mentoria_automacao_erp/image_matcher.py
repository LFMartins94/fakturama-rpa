from __future__ import annotations

import logging
from pathlib import Path

from .config import IMAGE_EXTENSIONS, PRODUCT_IMAGES_DIR
from .models import Product

logger = logging.getLogger(__name__)


def build_image_index(directory: Path | None = None) -> dict[str, Path]:
    base = directory or PRODUCT_IMAGES_DIR
    if not base.exists():
        raise FileNotFoundError(f"diretório de imagens não encontrado: {base}")

    index: dict[str, Path] = {}
    for path in sorted(base.iterdir()):
        if not path.is_file():
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            logger.debug("arquivo ignorado (extensão): %s", path.name)
            continue
        index[path.name.lower()] = path
    return index


def match_images(
    products: list[Product], directory: Path | None = None
) -> tuple[dict[str, Path], list[str], list[str]]:
    """Retorna (mapa item_number->imagem, órfãs, itens sem imagem)."""
    index = build_image_index(directory)
    matched: dict[str, Path] = {}
    missing: list[str] = []
    referenced: set[str] = set()

    for product in products:
        filename = product.image_filename
        if not filename:
            missing.append(product.item_number)
            continue
        path = index.get(filename.lower())
        if path is None:
            missing.append(product.item_number)
            logger.warning(
                "imagem '%s' não encontrada para o produto %s",
                filename,
                product.item_number,
            )
            continue
        matched[product.item_number] = path
        referenced.add(path.name.lower())

    orphans = sorted(
        name for name in index if name not in referenced
    )
    if orphans:
        logger.warning("imagens órfãs (sem produto): %s", ", ".join(orphans))

    return matched, orphans, missing
