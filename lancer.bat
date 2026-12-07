@echo off
REM Lance l interface de planification des tournees (double-clic).
cd /d "%~dp0"
if exist "%USERPROFILE%\anaconda3\Scripts\activate.bat" call "%USERPROFILE%\anaconda3\Scripts\activate.bat"

REM Seules ces bibliotheques sont necessaires a l interface (petits telechargements).
python -c "import streamlit, folium, openpyxl, scipy, pandas" 2>nul
if errorlevel 1 (
  echo.
  echo Installation des bibliotheques manquantes, patientez...
  python -m pip install --timeout 120 --retries 10 streamlit folium openpyxl
  python -c "import streamlit, folium, openpyxl, scipy, pandas" 2>nul
  if errorlevel 1 (
    echo.
    echo  L installation n a pas abouti, souvent a cause de la connexion internet.
    echo  Fermez cette fenetre et relancez lancer.bat dans un moment.
    pause
    exit /b 1
  )
)

echo.
echo  La page va s ouvrir dans le navigateur. Laissez cette fenetre ouverte pendant l utilisation.
python -m streamlit run app.py
pause
