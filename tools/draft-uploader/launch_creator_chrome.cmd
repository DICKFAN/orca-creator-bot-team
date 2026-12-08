@echo off
chcp 65001 >nul
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9333 --remote-debugging-address=127.0.0.1 --user-data-dir="%USERPROFILE%\.cache\chrome-devtools-mcp\chrome-profile" "https://creator.xiaohongshu.com/publish/publish"
