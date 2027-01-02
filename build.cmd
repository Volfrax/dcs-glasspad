@echo off
setlocal
cd /d "%~dp0"
set "TMP=%CD%"
set "TEMP=%CD%"
set "VC="
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VC=%%i"
if not defined VC exit /b 1
call "%VC%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
if not exist lab mkdir lab
cl /nologo /EHsc /utf-8 /O2 /MT /std:c++17 /W3 /I "%RESHADE_SDK_INCLUDE%" /LD native\reshade\capture.cpp dxguid.lib user32.lib /link /OUT:lab\Volfrax23.addon64 || exit /b 1
if exist fixture.cpp cl /nologo /EHsc /utf-8 /O2 /MT /std:c++17 /W3 fixture.cpp d3d11.lib dxguid.lib user32.lib /Fe:lab\InstrumentTest.exe || exit /b 1
