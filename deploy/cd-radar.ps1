# Các bước riêng của viral-novel-radar trong một vòng CD. Dot-source sau cd-core.ps1.
# Radar là các lệnh `vnradar ...` cài kiểu editable (pip install -e), cộng trang quản lý `vnradar web`.
# Cơ sở dữ liệu SQLite nằm trong data/ (git bỏ qua) và tự tạo bảng khi mở, nên không có migration.

$script:RadarWebTask = 'vnradar-web'
$script:RadarWebPort = 8765

function Get-RadarPython {
    <# Python dùng để cài và chạy radar: $env:VNR_CD_PYTHON, rồi .venv của repo, rồi python trên PATH. #>
    param([Parameter(Mandatory)]$Ctx)
    if ($env:VNR_CD_PYTHON) { return $env:VNR_CD_PYTHON }
    foreach ($rel in @('.venv\Scripts\python.exe', '.venv/bin/python')) {
        $p = Join-Path $Ctx.RepoRoot $rel
        if (Test-Path $p) { return $p }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw 'Không tìm thấy Python cho radar (đặt VNR_CD_PYTHON hoặc tạo .venv trong thư mục repo).'
}

function Get-RadarExtras {
    <# Nhóm phụ thuộc tuỳ chọn đang cài trên máy, để cài lại đúng như cũ (vd. asr, tts). #>
    param([Parameter(Mandatory)][string]$Python)
    $probe = @'
import importlib.util as u
groups = {"dev": ["pytest"], "asr": ["faster_whisper", "yt_dlp"], "tts": ["piper", "vieneu"]}
print(",".join(g for g, mods in groups.items() if any(u.find_spec(m) for m in mods)))
'@
    $out = (Invoke-Native $Python @('-c', $probe)).Output
    @($out -split ',' | Where-Object { $_ })
}

function Install-Radar {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Python)
    $extras = @(Get-RadarExtras $Python)
    $target = if ($extras.Count) { ".[$($extras -join ',')]" } else { '.' }
    Push-Location $Ctx.RepoRoot
    try {
        Invoke-Native $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-e', $target) | Out-Null
    } finally { Pop-Location }
    $target
}

function Test-RadarSmoke {
    <# Kiểm nhanh bản vừa kéo về: nạp được mọi module chính và lệnh vnradar trả lời. Không gọi API nào. #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Python)
    Push-Location $Ctx.RepoRoot
    try {
        Invoke-Native $Python @('-c', 'import vnradar.cli, vnradar.web, vnradar.pipeline, vnradar.store') | Out-Null
        Invoke-Native $Python @('-m', 'vnradar.cli', '--help') | Out-Null
    } finally { Pop-Location }
}

function Get-RadarJobs {
    <# Các lệnh vnradar đang chạy (trừ trang quản lý). Đang có việc thì hoãn để không đổi code giữa chừng. #>
    @(Get-CimInstance Win32_Process -Filter "Name like 'python%' or Name = 'vnradar.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match 'vnradar' -and $_.CommandLine -notmatch '\bweb\b' })
}

function Get-RadarWebTask {
    Get-ScheduledTask -TaskName $script:RadarWebTask -ErrorAction SilentlyContinue
}

function Restart-RadarWeb {
    <#
    Trang quản lý chạy qua tác vụ 'vnradar-web' (cài bằng `cd.ps1 install -WithWeb`) thì tắt mở lại và kiểm
    trang trả lời. Bạn tự mở bằng tay thì chỉ nhắc trong log. Trả $true nếu ổn (hoặc không có gì phải làm).
    #>
    param([Parameter(Mandatory)]$Ctx)
    $task = Get-RadarWebTask
    if (-not $task) {
        $manual = @(Get-CimInstance Win32_Process -Filter "Name like 'python%' or Name = 'vnradar.exe'" -ErrorAction SilentlyContinue |
                Where-Object { $_.CommandLine -match 'vnradar' -and $_.CommandLine -match '\bweb\b' })
        if ($manual.Count) {
            Write-CdLog $Ctx 'Trang quản lý đang mở bằng tay và vẫn chạy bản cũ: tắt (Ctrl+C) rồi mở lại `vnradar web`.' 'WARN'
        }
        return $true
    }
    if ($task.State -eq 'Running') { Stop-ScheduledTask -TaskName $script:RadarWebTask }
    Start-ScheduledTask -TaskName $script:RadarWebTask
    Wait-HttpOk "http://127.0.0.1:$($script:RadarWebPort)/" 60
}

function Invoke-RadarRound {
    <# Một vòng CD cho radar. Trả trạng thái cuối (chuỗi). #>
    param([Parameter(Mandatory)]$Ctx)
    $state = Get-CdState $Ctx
    $c = Get-UpdateCandidate $Ctx $state
    if (-not $c.Proceed) { return $state.status }

    $jobs = @(Get-RadarJobs)
    if ($jobs.Count) {
        Write-CdNotice $Ctx $state "Có $($jobs.Count) lệnh vnradar đang chạy: hoãn cập nhật $(Short $c.To) tới vòng sau."
        Save-CdState $Ctx $state -Status 'hoan' -Message 'Đang có lệnh vnradar chạy'
        return $state.status
    }

    $python = Get-RadarPython $Ctx
    $changed = @(Get-ChangedFiles $Ctx $c.From $c.To)
    $depsChanged = [bool]($changed | Where-Object { $_ -eq 'pyproject.toml' })
    Write-CdLog $Ctx "Cập nhật $(Short $c.From) -> $(Short $c.To) ($($changed.Count) file đổi)."
    try {
        Update-Checkout $Ctx $c.To
        if ($depsChanged) {
            $t = Install-Radar $Ctx $python
            Write-CdLog $Ctx "Đã cài lại phụ thuộc: pip install -e $t"
        }
        Test-RadarSmoke $Ctx $python
        if (-not (Restart-RadarWeb $Ctx)) { throw 'Trang quản lý không trả lời sau khi khởi động lại.' }
    } catch {
        $err = $_.Exception.Message
        Write-CdLog $Ctx "Bản $(Short $c.To) hỏng: $err" 'ERROR'
        try {
            Reset-Checkout $Ctx $c.From
            if ($depsChanged) { Install-Radar $Ctx $python | Out-Null }
            Restart-RadarWeb $Ctx | Out-Null
            Write-CdLog $Ctx "Đã quay về bản $(Short $c.From)." 'WARN'
        } catch {
            Write-CdLog $Ctx "Quay về bản cũ cũng lỗi: $($_.Exception.Message). Tạm dừng CD, cần xem tay." 'ERROR'
            New-Item -ItemType File -Force -Path $Ctx.PausePath | Out-Null
        }
        Add-BadSha $state $c.To
        Save-CdState $Ctx $state -Status 'loi_da_quay_ve' -Message "Bản $(Short $c.To) hỏng: $err"
        return $state.status
    }
    $state.deployed_sha = $c.To
    $state.last_notice = ''
    Write-CdLog $Ctx "Đã cập nhật lên $(Short $c.To)."
    Save-CdState $Ctx $state -Status 'da_cap_nhat' -Message "Đã cập nhật lên $(Short $c.To)"
    $state.status
}
