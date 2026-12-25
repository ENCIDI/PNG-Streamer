import subprocess
import sys

BLOCK_QT = (
    "import sys\n"
    "class _Block:\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        if name.split('.')[0] in ('PySide6', 'shiboken6'):\n"
    "            raise ImportError('blocked ' + name)\n"
    "sys.meta_path.insert(0, _Block())\n"
)


def test_string_layer_imports_without_qt():
    code = BLOCK_QT + (
        "import app.i18n\n"
        "import app.modules.web.panel\n"
        "import app.modules.plugins.host\n"
        "assert app.i18n.t('nav.launch')\n"
        "assert not [m for m in sys.modules if m.split('.')[0] == 'PySide6']\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=".")
    assert result.returncode == 0, result.stderr


def test_ui_i18n_reexports_the_string_layer():
    from app import i18n as core
    from app.ui import i18n as ui

    assert ui.t is core.t
    assert ui.LANGUAGES == core.LANGUAGES
    assert ui._TRANSLATIONS is core.TRANSLATIONS
