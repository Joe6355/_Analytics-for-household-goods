@echo off
cd /d "%~dp0"
python -m PyInstaller --clean --noconfirm --onefile --windowed --icon "assets/icons/household.ico" --name HouseholdAnalytics --add-data "ui:ui" --add-data "assets:assets" --add-data "styles:styles" --collect-all uiautomation --hidden-import PyQt6.QtSvg --hidden-import gui.ui_widgets main.py
