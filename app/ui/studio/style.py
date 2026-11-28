"""The Studio's own look, layered over the app theme (theme.QSS) on the Studio window only.

The main app is a roomy settings app: 36 px fields, 10 px corners. An editor packs
far more onto the screen, so the Studio is denser — 26 px controls, 4 px corners,
thin dock headers — the way Photoshop, Krita or Resolve are. Colors stay the
app's, so both windows clearly belong together."""
from app.ui.theme import (
    ACCENT, BG, BORDER, BORDER_HOVER, BORDER_STRONG, DANGER, FAINT, FIELD, MUTED,
    SURFACE, SURFACE_2, SURFACE_3, TEXT, WARNING, rgba,
)

CHROME = "#121318"     # menu bar, tool strip, status bar
DOCK_HEAD = "#15171C"  # dock title bars
PANEL = SURFACE        # dock bodies

QSS = f"""
QMainWindow#studio {{ background: {BG}; }}
QMainWindow#studio::separator {{ background: {BG}; width: 4px; height: 4px; }}
QMainWindow#studio::separator:hover {{ background: {BORDER_HOVER}; }}

/* --- menu bar ------------------------------------------------------------------------ */
QMenuBar#studioMenu {{ background: {CHROME}; border-bottom: 1px solid {BORDER}; padding: 2px 6px; spacing: 2px; }}
QMenuBar#studioMenu::item {{ background: transparent; color: {TEXT}; padding: 5px 10px; border-radius: 4px; }}
QMenuBar#studioMenu::item:selected {{ background: {SURFACE_3}; }}
QMenuBar#studioMenu::item:pressed {{ background: {SURFACE_3}; color: {ACCENT}; }}
QMainWindow#studio QMenu {{ border-radius: 6px; padding: 4px; }}
QMainWindow#studio QMenu::item {{ padding: 5px 28px 5px 10px; border-radius: 4px; }}
QMainWindow#studio QMenu::item:checked {{ color: {ACCENT}; }}
QMainWindow#studio QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}
QMainWindow#studio QMenu::icon {{ padding-left: 6px; }}
QLabel#studioBrand {{ color: {TEXT}; font-weight: 700; padding: 0 6px 0 4px; }}
QPushButton#sceneTitle {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 10px;
    color: {TEXT}; min-height: 0; }}
QPushButton#sceneTitle:hover {{ background: {SURFACE_2}; border-color: {BORDER}; }}
QLabel#saveState {{ color: {FAINT}; padding: 0 6px; }}
QLabel#saveState[dirty="true"] {{ color: {WARNING}; }}
QToolButton#chromeButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px; }}
QToolButton#chromeButton:hover {{ background: {SURFACE_2}; border-color: {BORDER}; }}

/* --- tool strip and options bar ------------------------------------------------------------- */
QFrame#toolStrip {{ background: {CHROME}; border-right: 1px solid {BORDER}; }}
QToolButton#tool {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 5px; }}
QToolButton#tool:hover {{ background: {SURFACE_2}; border-color: {BORDER}; }}
QToolButton#tool:checked {{ background: {SURFACE_3}; border-color: {rgba(ACCENT, 0.55)}; }}
QToolButton#tool:disabled {{ background: transparent; border-color: transparent; }}
QFrame#toolSeparator {{ background: {BORDER_STRONG}; max-height: 1px; min-height: 1px; margin: 4px 6px; }}
QFrame#optionsBar {{ background: {CHROME}; border-bottom: 1px solid {BORDER}; }}
QFrame#optionsBar QComboBox, QFrame#optionsBar QSpinBox, QFrame#optionsBar QPushButton {{
    min-height: 24px; max-height: 24px; padding-top: 0; padding-bottom: 0; }}
QLabel#toolName {{ color: {TEXT}; font-weight: 600; padding-right: 6px; }}
QFrame#optionsSeparator {{ background: {BORDER_STRONG}; max-width: 1px; min-width: 1px; margin: 5px 4px; }}
QToolButton#option, QToolButton#keyAction, QToolButton#autoKey {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 8px;
    color: {MUTED}; }}
QToolButton#option:hover, QToolButton#keyAction:hover, QToolButton#autoKey:hover {{ background: {SURFACE_2}; border-color: {BORDER}; color: {TEXT}; }}
QToolButton#option:checked {{ background: {SURFACE_3}; border-color: {BORDER_STRONG}; color: {TEXT}; }}
QToolButton#option[iconOnly="true"], QToolButton#keyAction[iconOnly="true"], QToolButton#autoKey[iconOnly="true"] {{ padding: 0; }}
QToolButton#autoKey:checked {{ background: {rgba(DANGER, 0.12)}; border-color: {DANGER}; color: {DANGER}; }}

/* --- docks ------------------------------------------------------------------------------------ */
QDockWidget {{ color: {MUTED}; }}
QFrame#dockTitle {{ background: {DOCK_HEAD}; border: 1px solid {BORDER}; border-bottom: none;
    border-top-left-radius: 4px; border-top-right-radius: 4px; min-height: 24px; max-height: 24px; }}
QLabel#dockTitleText {{ color: {MUTED}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
QToolButton#dockButton {{ background: transparent; border: none; border-radius: 3px; padding: 1px; }}
QToolButton#dockButton:hover {{ background: {SURFACE_3}; }}
QFrame#dockBody {{ background: {PANEL}; border: 1px solid {BORDER}; border-bottom-left-radius: 4px; border-bottom-right-radius: 4px; }}
QMainWindow#studio QTabBar {{ background: {BG}; }}
QMainWindow#studio > QTabBar::tab {{ background: {DOCK_HEAD}; color: {MUTED}; border: 1px solid {BORDER}; border-top: none;
    padding: 4px 12px; margin-right: 2px; border-bottom-left-radius: 4px; border-bottom-right-radius: 4px; }}
QMainWindow#studio > QTabBar::tab:selected {{ color: {TEXT}; background: {SURFACE}; border-bottom: 2px solid {ACCENT}; }}
QMainWindow#studio > QTabBar::tab:hover {{ color: {TEXT}; }}
QLabel#dockEmpty {{ color: {FAINT}; padding: 16px; }}

/* --- workspaces bar and status bar --------------------------------------------------------- */
QToolBar#workspaces {{ background: {CHROME}; border: none; border-top: 1px solid {BORDER}; padding: 2px; spacing: 2px; }}
QPushButton#pageButton {{ background: transparent; border: none; border-radius: 4px; padding: 4px 16px; color: {MUTED};
    font-weight: 600; min-height: 0; }}
QPushButton#pageButton:hover {{ color: {TEXT}; background: {SURFACE}; }}
QPushButton#pageButton:checked {{ color: {ACCENT}; background: {SURFACE_2}; }}
QPushButton#pageButton:disabled {{ color: {FAINT}; }}
QStatusBar#studioStatus {{ background: {CHROME}; border-top: 1px solid {BORDER}; color: {MUTED}; min-height: 26px; max-height: 26px; }}
QStatusBar#studioStatus::item {{ border: none; }}
QStatusBar#studioStatus QLabel {{ color: {MUTED}; padding: 0 8px; }}
QLabel#statusCell {{ border-left: 1px solid {BORDER}; }}
QMainWindow#studio QComboBox#zoomBox {{ min-height: 20px; max-height: 20px; padding: 0 18px 0 6px; border-radius: 3px; min-width: 70px;
    margin: 2px 4px 2px 0;
    background: {FIELD}; border: 1px solid {BORDER}; }}
QMainWindow#studio QComboBox#zoomBox::drop-down {{ width: 16px; }}
QMainWindow#studio QComboBox#zoomBox QLineEdit {{ min-height: 0; padding: 0; border: none; background: transparent; }}

/* --- the viewer's frame ---------------------------------------------------------------------- */
QFrame#viewerFrame {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 4px; }}
#transport {{ background: {CHROME}; border-top: 1px solid {BORDER}; }}

/* --- denser controls inside the Studio ------------------------------------------------------- */
QMainWindow#studio QPushButton {{ border-radius: 4px; padding: 4px 10px; }}
QMainWindow#studio QPushButton#primary {{ padding: 4px 12px; }}
QMainWindow#studio QLineEdit, QMainWindow#studio QSpinBox, QMainWindow#studio QDoubleSpinBox {{
    min-height: 26px; border-radius: 4px; padding: 0 8px; }}
QMainWindow#studio QSpinBox QLineEdit, QMainWindow#studio QDoubleSpinBox QLineEdit {{ min-height: 0; padding: 0; }}
QMainWindow#studio QComboBox {{ min-height: 26px; border-radius: 4px; padding: 0 24px 0 8px; }}
QMainWindow#studio QTreeWidget, QMainWindow#studio QListWidget {{ background: {PANEL}; padding: 2px; }}
QMainWindow#studio QTreeWidget::item, QMainWindow#studio QListWidget::item {{ padding: 3px 2px; border-radius: 3px; }}
QMainWindow#studio #subcard {{ border-radius: 6px; }}
QDoubleSpinBox[pending="true"], QComboBox[pending="true"] {{ border-color: {WARNING}; color: {WARNING}; }}
QLabel#scenePreview {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 4px; }}
QLabel#sceneInfoTitle {{ color: {TEXT}; font-size: 11pt; font-weight: 600; }}
QUndoView#historyView {{ background: {PANEL}; border: none; padding: 2px; }}
QUndoView#historyView::item {{ padding: 4px 6px; border-radius: 3px; }}
QUndoView#historyView::item:selected {{ background: {SURFACE_3}; color: {ACCENT}; }}
"""

