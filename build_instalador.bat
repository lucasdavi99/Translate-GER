@echo off
rem Gera o "Instalar Traducao PT-BR.exe" do mod (PyInstaller, formato de pasta).
rem Uso: build_instalador.bat [ger|ge2rb]   (padrao: ger)
rem Antes: python main.py --jogo <jogo> export-mod "<pasta do jogo>" mod_dist\<PASTA> --versao X.Y
rem Depois: compacte a pasta mod_dist\<PASTA> (exe + _internal + dados + LEIA-ME) e publique.
setlocal
cd /d "%~dp0"

set DIST=GER-PTBR
set LEIAME=LEIA-ME_MOD.txt
if /i "%~1"=="ge2rb" (
  set DIST=GE2RB-PTBR
  set LEIAME=LEIA-ME_MOD_GE2RB.txt
)

.venv\Scripts\python.exe -m pip show pyinstaller >nul 2>&1 || .venv\Scripts\python.exe -m pip install pyinstaller

rem Formato de pasta (--onedir): o arquivo unico (--onefile) se descompacta ao
rem abrir e o Windows Defender o marcou como virus (falso positivo).
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --console ^
  --name "Instalar Traducao PT-BR" ^
  --distpath build\onedir ^
  --workpath build\pyinstaller --specpath build\pyinstaller ^
  --exclude-module PIL --exclude-module flask --exclude-module langdetect ^
  instalador_ptbr.py || exit /b 1

if not exist mod_dist\%DIST% mkdir mod_dist\%DIST%
if exist mod_dist\%DIST%\_internal rmdir /s /q mod_dist\%DIST%\_internal
xcopy "build\onedir\Instalar Traducao PT-BR" mod_dist\%DIST% /e /i /q /y >nul || exit /b 1
copy /y %LEIAME% "mod_dist\%DIST%\LEIA-ME.txt" >nul
echo.
echo Pronto: mod_dist\%DIST%
