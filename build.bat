@echo off
cd /d "%~dp0"
python -m PyInstaller --clean --noconfirm --onefile --windowed --icon "assets/icons/household.ico" --name HouseholdAnalytics --add-data "household_goods.ui:." --add-data "household-goods-sidebar.png:." --add-data "ui:ui" --add-data "assets:assets" --add-data "styles:styles" --collect-all uiautomation --hidden-import PyQt6.QtSvg --hidden-import ui_widgets main.py
