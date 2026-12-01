"""Light and dark application styles."""

import pyqtgraph as pg

from config.app_config import resource_path


def style_plot(plot: pg.PlotWidget, dark_mode: bool) -> None:
    """Match a pyqtgraph plot's background and axes to the colour theme."""
    if dark_mode:
        background = "#222a35"
        foreground = "#edf2f7"
    else:
        background = "#ffffff"
        foreground = "#182331"
    plot.setBackground(background)
    for axis_name in ("bottom", "left"):
        axis = plot.getAxis(axis_name)
        axis.setTextPen(foreground)
        axis.setPen(foreground)


def application_stylesheet(dark_mode: bool = False) -> str:
    """Return a compact stylesheet for the selected color theme."""
    if dark_mode:
        window = "#171b22"
        sidebar = "#202630"
        surface = "#222a35"
        text = "#edf2f7"
        muted = "#9ca9b9"
        border = "#35404e"
        accent = "#68a7ff"
        selected = "#2d415d"
        box_fill = "#2a3341"           # unticked tick-box square
        tick_image = "check_dark.svg"  # dark tick on the light-blue accent
        # Results and calibration tables: the default highlight is too dark
        # to see on the dark table, so use clearly lighter colours.
        table_highlight = """
        QTableWidget#resultsTable::item:hover,
        QTableWidget#calibrationTable::item:hover {
            background: #3b506b;
        }
        QTableWidget#resultsTable::item:selected,
        QTableWidget#calibrationTable::item:selected {
            color: #ffffff;
            background: #4f86c9;
        }
        """
    else:
        table_highlight = ""  # the light theme's default highlight is fine
        window = "#f3f6f9"
        sidebar = "#ffffff"
        surface = "#ffffff"
        text = "#182331"
        muted = "#657487"
        border = "#e1e7ee"
        accent = "#1769aa"
        selected = "#eaf3fb"
        box_fill = "#ffffff"
        tick_image = "check_white.svg"

    tick_url = resource_path(f"assets/{tick_image}").as_posix()
    return f"""
        QMainWindow, QWidget#appRoot {{
            background: {window};
            color: {text};
            font-family: "Segoe UI";
            font-size: 14pt;
        }}
        QLabel {{
            color: {text};
        }}
        QScrollArea#settingsScroll, QWidget#settingsViewport,
        QWidget#settingsBody, QScrollArea#runScroll, QWidget#runViewport,
        QWidget#runBody, QScrollArea#explanationsScroll,
        QWidget#explanationsViewport, QWidget#explanationsBody {{
            background: transparent;
            border: none;
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 12px;
            margin: 0;
        }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 12px;
            margin: 0;
        }}
        QScrollBar::handle {{
            background: {border};
            border-radius: 5px;
            margin: 2px;
        }}
        QScrollBar::handle:vertical {{
            min-height: 30px;
        }}
        QScrollBar::handle:horizontal {{
            min-width: 30px;
        }}
        QScrollBar::handle:hover {{
            background: {muted};
        }}
        QScrollBar::add-line, QScrollBar::sub-line,
        QScrollBar::add-page, QScrollBar::sub-page {{
            background: none;
            border: none;
            width: 0;
            height: 0;
        }}
        QLabel#settingsGridHeader, QLabel#settingsRowLabel {{
            color: {text};
            font-size: 11pt;
            font-weight: 600;
        }}
        QFrame#readoutsPanel {{
            background: transparent;
            border: none;
        }}
        QFrame#readoutCard, QFrame#plotPanel, QFrame#runPanel {{
            background: {window};
            border: 1px solid {border};
            border-radius: 10px;
        }}
        QLabel#readoutLabel, QLabel#readoutUnit {{
            color: {muted};
            font-size: 10pt;
        }}
        QFrame#distanceIndicator {{
            background: {surface};
        }}
        QLabel#indicatorTitle {{
            color: {text};
            font-size: 14pt;
            font-weight: 650;
        }}
        QLabel#indicatorValue {{
            color: {text};
            font-size: 30pt;
            font-weight: 700;
        }}
        QLabel#indicatorDelta {{
            font-size: 15pt;
            font-weight: 650;
        }}
        QLabel#indicatorHint {{
            color: {text};
            font-size: 15pt;
        }}
        QLabel#dialogError {{
            color: #e5534b;
        }}
        QDialog {{
            background: {window};
            color: {text};
        }}
        QListWidget {{
            color: {text};
            background: {surface};
            border: 1px solid {border};
            border-radius: 6px;
        }}
        QListWidget::item {{
            padding: 8px;
        }}
        QListWidget::item:selected {{
            color: {text};
            background: {selected};
        }}
        QProgressBar {{
            background: {window};
            border: 1px solid {border};
            border-radius: 5px;
        }}
        QProgressBar::chunk {{
            background: #2ea043;
            border-radius: 4px;
        }}
        QLabel#readoutValue {{
            color: {text};
            font-size: 25pt;
            font-weight: 700;
        }}
        QLabel#readoutValue[notConnected="true"] {{
            color: {muted};
            font-size: 16pt;
            font-weight: 600;
        }}
        QStatusBar {{
            color: {text};
            background: {surface};
            border-top: 1px solid {border};
        }}
        QLabel#connectionStatusBar, QLabel#sampleRateStatusBar,
        QLabel#lastErrorStatusBar {{
            color: {text};
            padding: 3px 8px;
            font-size: 9pt;
        }}
        QFrame#sidebar {{
            background: {sidebar};
            border-right: 1px solid {border};
        }}
        QFrame#contentPanel {{
            background: {window};
        }}
        QLabel#brandTitle {{
            color: {text};
            font-size: 17pt;
            font-weight: 700;
        }}
        QLabel#brandSubtitle, QLabel#placeholderText, QLabel#sectionLabel {{
            color: {muted};
        }}
        QLabel#brandSubtitle, QLabel#sectionLabel {{
            font-size: 9pt;
            font-weight: 600;
        }}
        QLabel#pageTitle {{
            color: {text};
            font-size: 30pt;
            font-weight: 700;
        }}
        QLabel#appTitle {{
            color: {text};
            font-size: 19pt;
            font-weight: 650;
        }}
        QLabel#sourceBadge {{
            color: {accent};
            background: {selected};
            border: 1px solid {border};
            border-radius: 12px;
            font-size: 10pt;
            font-weight: 700;
            padding: 8px 14px;
        }}
        QPushButton#navButton {{
            color: {muted};
            background: transparent;
            border: none;
            border-radius: 9px;
            min-height: 48px;
            padding: 0 16px;
            text-align: left;
            font-size: 14pt;
            font-weight: 600;
        }}
        QPushButton#navButton:hover {{
            color: {text};
            background: {selected};
        }}
        QPushButton#navButton:checked {{
            color: {accent};
            background: {selected};
        }}
        QCheckBox {{
            color: {text};
            spacing: 8px;
        }}
        QCheckBox::indicator {{
            width: 16px;
            height: 16px;
            border: 2px solid {muted};
            border-radius: 4px;
            background: {box_fill};
        }}
        QCheckBox::indicator:hover {{
            border-color: {accent};
        }}
        QCheckBox::indicator:checked {{
            border-color: {accent};
            background: {accent};
            image: url("{tick_url}");
        }}
        QCheckBox::indicator:disabled {{
            border-color: {border};
        }}
        QCheckBox#themeToggle {{
            color: {text};
            spacing: 10px;
            padding: 8px 2px;
            font-size: 12pt;
        }}
        QCheckBox#themeToggle::indicator {{
            width: 18px;
            height: 18px;
        }}
        QStackedWidget#pageStack {{
            background: {surface};
            border: 1px solid {border};
            border-radius: 16px;
        }}
        QFrame#settingsCard {{
            background: {surface};
            border: 1px solid {border};
            border-radius: 12px;
        }}
        QLabel#sectionTitle {{
            color: {text};
            font-size: 15pt;
            font-weight: 650;
        }}
        QLabel#fitSummary {{
            color: {accent};
            font-size: 12pt;
            font-weight: 600;
        }}
        QLabel#settingsStatus, QLabel#connectionStatus {{
            color: {muted};
            font-size: 10pt;
        }}
        QLineEdit {{
            color: {text};
            background: {surface};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 8px 10px;
            min-height: 24px;
        }}
        QLineEdit:focus {{
            border: 1px solid {accent};
        }}
        QComboBox, QDoubleSpinBox {{
            color: {text};
            background: {surface};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 7px 10px;
            min-height: 24px;
        }}
        QComboBox QAbstractItemView {{
            color: {text};
            background: {surface};
            selection-background-color: {selected};
            border: 1px solid {border};
        }}
        QTableWidget {{
            color: {text};
            background: {surface};
            alternate-background-color: {window};
            gridline-color: {border};
            border: 1px solid {border};
            border-radius: 6px;
        }}
        QHeaderView::section {{
            color: {text};
            background: {window};
            border: none;
            border-bottom: 1px solid {border};
            padding: 8px;
            font-weight: 600;
        }}
        QHeaderView {{
            background: {window};
            border: none;
        }}
        QTableCornerButton::section {{
            background: {window};
            border: none;
            border-bottom: 1px solid {border};
        }}
        QPushButton {{
            color: {text};
            background: {window};
            border: 1px solid {border};
            border-radius: 7px;
            padding: 8px 12px;
        }}
        QPushButton:hover {{
            border-color: {accent};
        }}
        QPushButton#primaryButton {{
            color: #ffffff;
            background: {accent};
            border: none;
            font-weight: 700;
            padding: 10px 18px;
        }}
        QTabWidget::pane {{
            border: 1px solid {border};
            border-radius: 7px;
            top: -1px;
        }}
        QTabBar::tab {{
            color: {muted};
            background: {window};
            border: 1px solid {border};
            padding: 9px 16px;
            margin-right: 4px;
        }}
        QTabBar::tab:selected {{
            color: {accent};
            background: {surface};
            border-bottom-color: {surface};
            font-weight: 650;
        }}
        QLabel#equation {{
            color: {text};
            background: {window};
            border: 1px solid {border};
            border-radius: 8px;
            padding: 12px 18px;
            font-family: "Cambria Math", "Cambria", "Times New Roman";
            font-size: 17pt;
            font-weight: 400;
        }}
        QLabel#explanationText {{
            color: {text};
            font-size: 12pt;
        }}
    """ + table_highlight
