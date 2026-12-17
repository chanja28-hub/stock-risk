@echo off
chcp 65001 > nul
echo [1/2] 스탁론 RMS 대시보드 실행 중 (포트 8501)...
start "RMS_Server" cmd /c "python -m streamlit run app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true"
timeout /t 4 /nobreak > nul

echo [2/2] 모바일·외부 HTTPS 접속 주소 생성 중...
if not exist "cloudflared.exe" (
    curl -L -s -o cloudflared.exe https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
)
cloudflared.exe tunnel --url http://localhost:8501
pause