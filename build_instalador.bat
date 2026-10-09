@echo off
rem Gera o "Instalar Traducao PT-BR.exe" do mod (PyInstaller, arquivo unico).
rem Antes: python main.py export-mod "<pasta do jogo>" mod_dist\GER-PTBR --versao X.Y
rem Depois: compacte a pasta mod_dist\GER-PTBR (exe + dados + LEIA-ME) e publique.
setlocal
cd /d "%~dp0"

.venv\Scripts\python.exe -m pip show pyinstaller >nul 2>&1 || .venv\Scripts\python.exe -m pip install pyinstaller

.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --console ^
  --name "Instalar Traducao PT-BR" ^
  --distpath mod_dist\GER-PTBR ^
  --workpath build\pyinstaller --specpath build\pyinstaller ^
  --exclude-module PIL --exclude-module flask --exclude-module langdetect ^
  instalador_ptbr.py || exit /b 1

copy /y LEIA-ME_MOD.txt "mod_dist\GER-PTBR\LEIA-ME.txt" >nul
echo.
echo Pronto: mod_dist\GER-PTBR
