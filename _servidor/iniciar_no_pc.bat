@echo off
rem Liga o Estudio de Reels neste computador, para testar antes do VPS.
rem Depois de ligado, abra http://localhost:8000 no navegador. Para desligar, feche esta janela.
chcp 65001 >nul
cd /d "%~dp0.."

rem --- acha o Python: primeiro o inicializador "py", depois "python", depois as pastas de instalacao comuns
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul && set "PY=python"
)
if not defined PY (
  for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY="%%D\python.exe""
)
if not defined PY (
  for /d %%D in ("C:\Program Files\Python3*") do if exist "%%D\python.exe" set "PY="%%D\python.exe""
)
if not defined PY (
  echo.
  echo Nao encontrei o Python neste computador.
  echo Instale pelo site python.org marcando a opcao "Add python.exe to PATH" e abra este arquivo de novo.
  echo.
  pause
  exit /b 1
)
echo Usando: %PY%
%PY% --version

rem --- confere se o motor tem o que precisa (as mesmas bibliotecas que o Claude Code ja usa)
%PY% -c "import faster_whisper, numpy, PIL" >nul 2>nul
if errorlevel 1 (
  echo.
  echo Este Python nao tem as bibliotecas do motor de edicao. Instalando agora...
  %PY% -m pip install faster-whisper numpy Pillow anthropic
)

rem --- primeira vez: cria a conta
%PY% _servidor\usuarios.py listar | findstr "@" >nul
if errorlevel 1 (
  echo.
  echo Primeiro acesso: vamos criar a sua conta.
  set /p EMAIL=Seu e-mail:
  set /p NOME=Seu nome:
  call %PY% _servidor\usuarios.py criar %%EMAIL%% "%%NOME%%" --admin
)

start "" http://localhost:8000
%PY% _servidor\servidor.py
pause
