@echo off
:: Arranca llama-server con el modelo único del proyecto CuradorAI
:: Configuración obligatoria del plan (Sección 1.4):
::   temperature=0, num_ctx=4096, -np 1, -ngl 99, API en 127.0.0.1:8080

set MODEL="D:\ai-workstation\models\Qwen2.5-Coder-7B-Instruct-Q5_K_M.gguf"
set SERVER="D:\ai-workstation\llama.cpp\build\bin\Release\llama-server.exe"

echo Arrancando llama-server con Qwen2.5-Coder-7B-Instruct-Q5_K_M.gguf...
echo Modelo: %MODEL%
echo Servidor: %SERVER%
echo.

%SERVER% -m %MODEL% -c 4096 -ngl 99 -t 8 -fa -np 1 --jinja --host 127.0.0.1 --port 8080

pause
