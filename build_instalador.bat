@echo off
rem Gera o "Instalar Traducao PT-BR.exe" do mod com Nuitka (formato de pasta).
rem Uso: build_instalador.bat [ger|ge2rb]   (padrao: ger)
rem Antes: python main.py --jogo <jogo> export-mod "<pasta do jogo>" mod_dist\<PASTA> --versao X.Y
rem Depois: compacte a pasta mod_dist\<PASTA> (exe + DLLs + dados + LEIA-ME) e publique.
rem Requer o Visual Studio (MSVC): o Nuitka nao aceita MinGW no Python 3.13+.
setlocal
cd /d "%~dp0"

set DIST=GER-PTBR
set LEIAME=LEIA-ME_MOD.txt
if /i "%~1"=="ge2rb" (
  set DIST=GE2RB-PTBR
  set LEIAME=LEIA-ME_MOD_GE2RB.txt
)

.venv\Scripts\python.exe -m pip show nuitka >nul 2>&1 || .venv\Scripts\python.exe -m pip install nuitka

rem Nuitka em vez de PyInstaller: o bootloader padrao do PyInstaller gera
rem falso positivo em antivirus e o Nexus Mods barrava o arquivo.
.venv\Scripts\python.exe -m nuitka --standalone --msvc=latest --assume-yes-for-downloads ^
  --output-dir=build\nuitka --output-filename="Instalar Traducao PT-BR.exe" --remove-output ^
  --nofollow-import-to=PIL,flask,langdetect --windows-icon-from-ico=assets\icone.ico ^
  --company-name="Traducao PT-BR God Eater" --product-name="Instalador da Traducao PT-BR" ^
  --file-description="Instalador da traducao PT-BR (God Eater)" --file-version=1.0.0.0 --product-version=1.0.0.0 ^
  instalador_ptbr.py || exit /b 1

if not exist mod_dist\%DIST% mkdir mod_dist\%DIST%
if exist mod_dist\%DIST%\_internal rmdir /s /q mod_dist\%DIST%\_internal
xcopy "build\nuitka\instalador_ptbr.dist" mod_dist\%DIST% /e /i /q /y >nul || exit /b 1
copy /y %LEIAME% "mod_dist\%DIST%\LEIA-ME.txt" >nul
echo.
echo Pronto: mod_dist\%DIST%
