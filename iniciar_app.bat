@echo off
REM Abre la aplicacion de deslizamientos de Cotacachi en el navegador.
REM Uso: doble clic sobre este archivo. Para cerrarla, cierre esta ventana.
cd /d "%~dp0"
if not exist ".venv\Scripts\streamlit.exe" (
    echo No se encontro el entorno .venv. Siga la seccion "Instalacion" de GUIA_DE_USO.md
    pause
    exit /b 1
)
echo Iniciando la aplicacion (se abrira el navegador en http://localhost:8501)...
echo La primera carga tarda 1-2 minutos porque Earth Engine calcula la cobertura de datos.
".venv\Scripts\streamlit.exe" run app.py --server.headless false
pause
