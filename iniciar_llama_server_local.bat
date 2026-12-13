@echo off
:: Arranca llama-server con el modelo local del proyecto CuradorAI
:: Todo contenido en la misma carpeta del proyecto

set MODEL=models\Qwen2.5-Coder-7B-Instruct-Q5_K_M.gguf
set SERVER=llama-server\llama-server.exe

echo ============================================
echo  CuradorAI - Servidor LLM Local (llama.cpp)
echo ============================================
echo Modelo: %MODEL%
echo Servidor: %SERVER%
echo Puerto: 8080
echo Contexto: 4096 tokens
echo GPU layers: 99 (offload máximo)
echo ============================================
echo.

if not exist %MODEL% (
    echo ERROR: No se encuentra el modelo %MODEL%
    pause
    exit /b 1
)

if not exist %SERVER% (
    echo ERROR: No se encuentra llama-server %SERVER%
    pause
    exit /b 1
)

echo Iniciando servidor en http://127.0.0.1:8080/v1 ...
echo Presiona Ctrl+C para detener.
echo.

%SERVER% -m %MODEL% -c 4096 -ngl 99 -t 8 -fa -np 1 --jinja --host 127.0.0.1 --port 8080

pause