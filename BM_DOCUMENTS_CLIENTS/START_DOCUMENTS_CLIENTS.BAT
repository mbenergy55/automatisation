@echo off
cd /d "%~dp0"
echo Installation / verification des dependances...
python -m pip install -r requirements_documents.txt
if errorlevel 1 (
  echo.
  echo ERREUR: installation des dependances impossible.
  echo Essayez: py -m pip install -r requirements_documents.txt
  pause
  exit /b 1
)
echo.
echo Lancement du programme...
python LANCER_DOCUMENTS_CLIENTS.py
pause
