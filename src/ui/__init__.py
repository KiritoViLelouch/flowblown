"""Application UI and the source-tree bridge contract."""

from pathlib import Path
from pkgutil import extend_path

__path__ = extend_path(__path__, __name__)

# The bridge contract lives in <root>/ui/contract next to <root>/src/ui. The app is launched
# from src/ (launch.vbs), so <root> is not on sys.path: add <root>/ui to this package's path.
_contract_ui = Path(__file__).resolve().parents[2] / "ui"
if (_contract_ui / "contract").is_dir() and str(_contract_ui) not in __path__:
    __path__.append(str(_contract_ui))
