from __future__ import annotations

import logging
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError

CONFIG_FILENAME = "config.toml"

DEFAULT_FAKTURAMA_EXE = Path(r"C:\Program Files\Fakturama2\Fakturama.exe")
DEFAULT_FAKTURAMA_DB_DIR = Path(r"C:\Program Files\Fakturama2\Database")
DEFAULT_SPREADSHEET_NAME = "Produtos.xlsx"
DEFAULT_IMAGES_DIR_NAME = "Imagens Produtos"
DEFAULT_LOGS_DIR_NAME = "logs"
DEFAULT_REPORTS_DIR_NAME = "reports"
DEFAULT_STATE_DIR_NAME = "state"

FAKTURAMA_WINDOW_TITLE = "Fakturama"
FAKTURAMA_WINDOW_CLASS = "SWT_Window0"

SHEET_NAME = "Planilha1"

EXPECTED_HEADERS = (
    "ID",
    "Nome",
    "Categoria",
    "GTIN",
    "Supplier",
    "Descrição",
    "Imagem",
    "Preço",
    "Custo",
    "Estoque",
)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif"}

TIMEOUT_WINDOW_S = 60.0
TIMEOUT_ELEMENT_S = 10.0
TIMEOUT_DIALOG_S = 15.0
TIMEOUT_SAVE_S = 20.0

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    spreadsheet_path: Path
    images_dir: Path
    fakturama_exe: Path
    fakturama_db_dir: Path
    logs_dir: Path
    reports_dir: Path
    state_dir: Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base / path
    return path


def _section(data: dict, name: str) -> dict:
    section = data.get(name, {})
    if not isinstance(section, dict):
        raise ConfigError(
            f"seção '[{name}]' inválida em {CONFIG_FILENAME}"
        )
    return section


def _string(
    section: dict, key: str, default: str, section_name: str
) -> str:
    value = section.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(
            f"chave '{section_name}.{key}' deve ser um texto não vazio"
        )
    return value


def _make_settings(
    base_dir: Path, fakturama: dict, paths: dict
) -> Settings:
    return Settings(
        base_dir=base_dir,
        spreadsheet_path=_resolve(
            base_dir,
            _string(
                paths,
                "spreadsheet",
                DEFAULT_SPREADSHEET_NAME,
                "paths",
            ),
        ),
        images_dir=_resolve(
            base_dir,
            _string(
                paths, "images_dir", DEFAULT_IMAGES_DIR_NAME, "paths"
            ),
        ),
        fakturama_exe=_resolve(
            base_dir,
            _string(
                fakturama,
                "exe_path",
                str(DEFAULT_FAKTURAMA_EXE),
                "fakturama",
            ),
        ),
        fakturama_db_dir=_resolve(
            base_dir,
            _string(
                fakturama,
                "db_dir",
                str(DEFAULT_FAKTURAMA_DB_DIR),
                "fakturama",
            ),
        ),
        logs_dir=_resolve(
            base_dir,
            _string(paths, "logs_dir", DEFAULT_LOGS_DIR_NAME, "paths"),
        ),
        reports_dir=_resolve(
            base_dir,
            _string(
                paths, "reports_dir", DEFAULT_REPORTS_DIR_NAME, "paths"
            ),
        ),
        state_dir=_resolve(
            base_dir,
            _string(paths, "state_dir", DEFAULT_STATE_DIR_NAME, "paths"),
        ),
    )


def load_settings(base_dir: Path) -> Settings:
    config_path = base_dir / CONFIG_FILENAME
    data: dict = {}
    if config_path.exists():
        try:
            with config_path.open("rb") as fh:
                data = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(
                f"falha ao ler {config_path}: {exc}"
            ) from exc
    return _make_settings(
        base_dir, _section(data, "fakturama"), _section(data, "paths")
    )


BASE_DIR = _base_dir()

CONFIG_ERROR: str | None = None
try:
    SETTINGS = load_settings(BASE_DIR)
except ConfigError as exc:
    CONFIG_ERROR = str(exc)
    SETTINGS = _make_settings(BASE_DIR, {}, {})

SPREADSHEET_PATH = SETTINGS.spreadsheet_path
PRODUCT_IMAGES_DIR = SETTINGS.images_dir
FAKTURAMA_EXE = SETTINGS.fakturama_exe
FAKTURAMA_DB_DIR = SETTINGS.fakturama_db_dir
LOGS_DIR = SETTINGS.logs_dir
REPORTS_DIR = SETTINGS.reports_dir
STATE_DIR = SETTINGS.state_dir
STATE_FILE = STATE_DIR / "state.json"


def environment_report() -> list[str]:
    def status(path: Path) -> str:
        return "ok" if path.exists() else "AUSENTE"

    return [
        "Ambiente:",
        f"  Pasta base:  {BASE_DIR}",
        f"  Planilha:    {SPREADSHEET_PATH} ({status(SPREADSHEET_PATH)})",
        f"  Imagens:     {PRODUCT_IMAGES_DIR} ({status(PRODUCT_IMAGES_DIR)})",
        f"  Fakturama:   {FAKTURAMA_EXE} ({status(FAKTURAMA_EXE)})",
        f"  Banco:       {FAKTURAMA_DB_DIR} ({status(FAKTURAMA_DB_DIR)})",
    ]


def setup_logging(level: int = logging.INFO) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    for existing in root.handlers:
        if getattr(existing, "_mentoria_handler", False):
            root.setLevel(level)
            return
    root.setLevel(level)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(LOG_FORMAT))
    setattr(console, "_mentoria_handler", True)
    file_handler = logging.FileHandler(
        LOGS_DIR / "execution.log", encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    setattr(file_handler, "_mentoria_handler", True)
    root.addHandler(console)
    root.addHandler(file_handler)
