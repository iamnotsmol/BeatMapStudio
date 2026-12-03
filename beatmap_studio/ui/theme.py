"""Design tokens and the dark Qt stylesheet."""
from __future__ import annotations

BG = "#111316"
BG_ALT = "#16191d"
SURFACE = "#1c2026"
SURFACE_2 = "#232830"
BORDER = "#2c323b"
TEXT = "#e6e9ee"
TEXT_DIM = "#9aa3ad"
TEXT_FAINT = "#6b7480"
BLUE = "#2f8cff"
BLUE_DIM = "#1d5fb0"
RED = "#ff3d5a"
RED_DIM = "#b3283e"
GREEN = "#3ecf8e"
AMBER = "#f0b429"

NOTE_RED = (255, 61, 90)
NOTE_BLUE = (47, 140, 255)

QSS = f"""
* {{ font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QWidget#Page, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QWidget#Sidebar {{ background: {BG_ALT}; border-right: 1px solid {BORDER}; }}
QLabel#AppTitle {{ font-size: 13pt; font-weight: 600; padding: 14px 16px 4px 16px; }}
QLabel#AppSub {{ color: {TEXT_FAINT}; padding: 0 16px 12px 16px; font-size: 8.5pt; }}
QListWidget#Nav {{ background: transparent; border: none; outline: none; }}
QListWidget#Nav::item {{ padding: 9px 16px; color: {TEXT_DIM}; border-left: 3px solid transparent; }}
QListWidget#Nav::item:hover {{ background: {SURFACE}; color: {TEXT}; }}
QListWidget#Nav::item:selected {{ background: {SURFACE_2}; color: {TEXT}; border-left: 3px solid {BLUE}; }}
QLabel#PageTitle {{ font-size: 16pt; font-weight: 600; }}
QLabel#PageSub {{ color: {TEXT_DIM}; }}
QLabel#Dim {{ color: {TEXT_DIM}; }}
QLabel#Faint {{ color: {TEXT_FAINT}; font-size: 8.5pt; }}
QLabel#Big {{ font-size: 20pt; font-weight: 600; }}
QLabel#Warn {{ color: {AMBER}; }}
QLabel#Ok {{ color: {GREEN}; }}
QLabel#Err {{ color: {RED}; }}
QFrame#Card, QGroupBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
QGroupBox {{ margin-top: 14px; padding: 12px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {TEXT_DIM}; font-weight: 600; }}
QFrame#DropZone {{ background: {SURFACE}; border: 2px dashed {BORDER}; border-radius: 10px; }}
QFrame#DropZone[hover="true"] {{ border-color: {BLUE}; background: {SURFACE_2}; }}
QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {TEXT_FAINT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: {TEXT_FAINT}; background: {SURFACE}; }}
QPushButton#Primary {{ background: {BLUE}; border: 1px solid {BLUE}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: #4a9cff; }}
QPushButton#Primary:disabled {{ background: {BLUE_DIM}; color: #c8d6ea; }}
QPushButton#Danger {{ background: {RED_DIM}; border-color: {RED_DIM}; color: white; }}
QPushButton#Hero {{ background: {BLUE}; border: none; color: white; font-size: 12pt; font-weight: 600; padding: 12px 22px; border-radius: 8px; }}
QPushButton#Hero:hover {{ background: #4a9cff; }}
QPushButton:checked {{ background: {BLUE_DIM}; border-color: {BLUE}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
  background: {BG_ALT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 4px 6px; selection-background-color: {BLUE_DIM}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {BLUE}; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: {BLUE_DIM}; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {BLUE}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {TEXT_FAINT}; border-radius: 3px; background: {BG_ALT}; }}
QCheckBox::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; }}
QTableWidget, QTreeWidget, QListWidget {{ background: {BG_ALT}; border: 1px solid {BORDER}; border-radius: 6px; gridline-color: {BORDER}; alternate-background-color: {SURFACE}; }}
QHeaderView::section {{ background: {SURFACE}; color: {TEXT_DIM}; border: none; border-bottom: 1px solid {BORDER}; padding: 5px; }}
QHeaderView {{ background: {SURFACE}; border: none; }}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {BLUE_DIM}; }}
QProgressBar {{ background: {BG_ALT}; border: 1px solid {BORDER}; border-radius: 4px; text-align: center; height: 14px; font-size: 8pt; }}
QProgressBar::chunk {{ background: {BLUE}; border-radius: 3px; }}
QStatusBar {{ background: {BG_ALT}; border-top: 1px solid {BORDER}; color: {TEXT_DIM}; }}
QMenuBar {{ background: {BG_ALT}; }} QMenuBar::item:selected {{ background: {SURFACE_2}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; }} QMenu::item:selected {{ background: {BLUE_DIM}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; }} QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: {BG}; height: 10px; }} QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; }}
QTabBar::tab {{ background: {SURFACE}; padding: 6px 14px; border: 1px solid {BORDER}; border-bottom: none; }}
QTabBar::tab:selected {{ background: {SURFACE_2}; color: {TEXT}; }}
"""
