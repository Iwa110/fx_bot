@echo off
chcp 65001 > nul
echo ====================================================
echo タスクスケジューラ登録: fx_sentiment_collect
echo 毎日 08:10 / 18:10 JST (2トリガー / 管理者ログオフ中も実行)
echo ====================================================

set TASK_NAME=fx_sentiment_collect

rem --- 同名タスクが既に存在するか確認 ---
schtasks /Query /TN "%TASK_NAME%" > nul 2>&1
if %ERRORLEVEL% == 0 (
    echo [STOP] タスク "%TASK_NAME%" が既に存在します。上書きしません。
    echo        削除して再登録する場合:
    echo          schtasks /Delete /TN "%TASK_NAME%" /F
    echo          その後このスクリプトを再実行してください。
    pause
    exit /b 1
)

rem --- PowerShell で2トリガーの単一タスクを作成 ---
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
"$action  = New-ScheduledTaskAction -Execute 'C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe' -Argument 'C:\Users\Administrator\fx_bot\vps\sentiment_collect.py' -WorkingDirectory 'C:\Users\Administrator\fx_bot'; ^
$t1 = New-ScheduledTaskTrigger -Daily -At '08:10'; ^
$t2 = New-ScheduledTaskTrigger -Daily -At '18:10'; ^
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew; ^
$principal = New-ScheduledTaskPrincipal -UserId 'Administrator' -LogonType Password -RunLevel Highest; ^
Register-ScheduledTask -TaskName 'fx_sentiment_collect' -Action $action -Trigger $t1,$t2 -Settings $settings -Principal $principal -Force | Out-Null; ^
Write-Host 'タスク登録完了'"

echo.
echo 登録確認:
schtasks /Query /TN "%TASK_NAME%" /FO LIST | findstr /i "次回\|Next Run\|Status\|状態\|Trigger"
pause
