#Requires -Version 7.2
<#
.SYNOPSIS
    Tự động cập nhật viral-novel-radar trên máy này khi nhánh main có bản mới đã qua CI.
.DESCRIPTION
    run        Một vòng kiểm và cập nhật (tác vụ Task Scheduler gọi lệnh này).
    status     Trạng thái và log gần nhất.
    pause      Tạm dừng tự cập nhật (tạo file data\deploy\PAUSE).
    resume     Bật lại.
    install    Đăng ký tác vụ 'vnradar-cd' chạy mỗi -IntervalMinutes phút khi bạn đăng nhập.
               -WithWeb: đăng ký thêm tác vụ 'vnradar-web' mở trang quản lý khi đăng nhập,
               để CD tự khởi động lại trang sau mỗi lần cập nhật.
    uninstall  Gỡ các tác vụ trên (không xoá log, không đụng dữ liệu).
    Chi tiết: docs\CD.md
.EXAMPLE
    .\deploy\cd.ps1 install -WithWeb
    .\deploy\cd.ps1 status
#>
param(
    [Parameter(Position = 0)][ValidateSet('run', 'status', 'pause', 'resume', 'install', 'uninstall')][string]$Action = 'status',
    [int]$IntervalMinutes = 10,
    [switch]$WithWeb
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'cd-core.ps1')
. (Join-Path $PSScriptRoot 'cd-radar.ps1')

$repo = Split-Path -Parent $PSScriptRoot
$ctx = Initialize-CdContext -RepoRoot $repo -Name 'vnradar' -Branch 'main' -RequiredChecks @('test')

switch ($Action) {
    'run' {
        $lock = Enter-CdLock 'vnradar'
        if (-not $lock) { Write-Host 'Một vòng khác đang chạy.'; exit 0 }
        try {
            Invoke-RadarRound $ctx | Out-Null
        } catch {
            Write-CdLog $ctx "Vòng CD lỗi: $($_.Exception.Message)" 'ERROR'
            $state = Get-CdState $ctx
            Save-CdState $ctx $state -Status 'loi' -Message $_.Exception.Message
            exit 1
        } finally {
            Exit-CdLock $lock
        }
    }
    'status' { Show-CdStatus $ctx }
    'pause' {
        New-Item -ItemType File -Force -Path $ctx.PausePath | Out-Null
        Write-CdLog $ctx 'Bạn đã tạm dừng tự cập nhật.'
    }
    'resume' {
        Remove-Item -Force -ErrorAction SilentlyContinue $ctx.PausePath
        $state = Get-CdState $ctx
        $state.bad_shas = @()
        $state.last_notice = ''
        Save-CdState $ctx $state -Status 'cho_vong_sau' -Message 'Đã bật lại'
        Write-CdLog $ctx 'Bạn đã bật lại tự cập nhật (xoá danh sách bản hỏng).'
    }
    'install' {
        $script = Join-Path $PSScriptRoot 'cd.ps1'
        Register-CdTask -TaskName 'vnradar-cd' -ScriptPath $script -IntervalMinutes $IntervalMinutes `
            -Description 'Tự cập nhật viral-novel-radar từ GitHub khi main có bản mới đã qua CI.'
        Write-Host "Đã đăng ký tác vụ 'vnradar-cd' (mỗi $IntervalMinutes phút khi bạn đăng nhập)."
        if ($WithWeb) {
            $python = Get-RadarPython $ctx
            # pythonw: không bật cửa sổ đen mỗi lần đăng nhập.
            $pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
            if (Test-Path $pythonw) { $python = $pythonw }
            $action = New-ScheduledTaskAction -Execute $python -Argument '-m vnradar.cli web' -WorkingDirectory $repo
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User ([Security.Principal.WindowsIdentity]::GetCurrent().Name)
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
                -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskName 'vnradar-web' -Action $action -Trigger $trigger -Settings $settings `
                -Description 'Trang quản lý viral-novel-radar (chỉ 127.0.0.1:8765).' -Force | Out-Null
            Start-ScheduledTask -TaskName 'vnradar-web'
            Write-Host "Đã đăng ký tác vụ 'vnradar-web' và mở trang: http://127.0.0.1:8765"
        }
        Write-Host 'Xem tình hình: .\deploy\cd.ps1 status'
    }
    'uninstall' {
        foreach ($t in 'vnradar-cd', 'vnradar-web') {
            if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
                Unregister-ScheduledTask -TaskName $t -Confirm:$false
                Write-Host "Đã gỡ tác vụ '$t'."
            }
        }
    }
}
