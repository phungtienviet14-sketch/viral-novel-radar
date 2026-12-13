# Pester 5. Chạy: Invoke-Pester -Path deploy -Output Detailed  (CI chạy trên windows-latest)
# Dùng repo git tạm (origin trần + bản làm việc), giả lập phần gọi GitHub, pip và trang quản lý.

BeforeAll {
    . (Join-Path $PSScriptRoot 'cd-core.ps1')
    . (Join-Path $PSScriptRoot 'cd-radar.ps1')

    function New-Commit([string]$Repo, [string]$File, [string]$Text) {
        Set-Content -Path (Join-Path $Repo $File) -Value $Text
        git -C $Repo add -A | Out-Null
        git -C $Repo -c user.name=t -c user.email=t@example.invalid commit -q -m "edit $File" | Out-Null
        (git -C $Repo rev-parse HEAD).Trim()
    }

    function New-Fixture {
        $root = Join-Path ([IO.Path]::GetTempPath()) ("cdtest-" + [guid]::NewGuid().ToString('N'))
        $origin = Join-Path $root 'origin.git'
        $work = Join-Path $root 'work'
        $dev = Join-Path $root 'dev'
        New-Item -ItemType Directory -Force $root | Out-Null
        git init -q --bare -b main $origin | Out-Null
        git clone -q $origin $dev 2>$null | Out-Null
        git -C $dev checkout -q -b main 2>$null | Out-Null
        New-Commit $dev 'pyproject.toml' 'v1' | Out-Null
        New-Commit $dev 'app.py' 'v1' | Out-Null
        git -C $dev push -q origin main 2>$null | Out-Null
        git clone -q $origin $work 2>$null | Out-Null
        $ctx = Initialize-CdContext -RepoRoot $work -Name 'test' -RequiredChecks @('test') -StateDir (Join-Path $root 'state')
        [pscustomobject]@{ Root = $root; Dev = $dev; Work = $work; Ctx = $ctx }
    }

    function Push-Dev($F, [string]$File = 'app.py', [string]$Text = 'v2') {
        $sha = New-Commit $F.Dev $File $Text
        git -C $F.Dev push -q origin main 2>$null | Out-Null
        $sha
    }

    function Head($F) { (git -C $F.Work rev-parse HEAD).Trim() }
}

Describe 'Resolve-CiVerdict' {
    It 'xanh khi check bắt buộc thành công' {
        Resolve-CiVerdict @(@{ name = 'test'; status = 'completed'; conclusion = 'success' }) @('test') | Should -Be 'success'
    }
    It 'chờ khi chưa có check nào' {
        Resolve-CiVerdict @() @('test') | Should -Be 'pending'
    }
    It 'chờ khi check bắt buộc chưa xuất hiện' {
        Resolve-CiVerdict @(@{ name = 'lint'; status = 'completed'; conclusion = 'success' }) @('test') | Should -Be 'pending'
    }
    It 'chờ khi còn check đang chạy' {
        $runs = @(@{ name = 'test'; status = 'completed'; conclusion = 'success' }, @{ name = 'x'; status = 'in_progress'; conclusion = $null })
        Resolve-CiVerdict $runs @('test') | Should -Be 'pending'
    }
    It 'đỏ khi có check thất bại, kể cả check không bắt buộc' {
        $runs = @(@{ name = 'test'; status = 'completed'; conclusion = 'success' }, @{ name = 'x'; status = 'completed'; conclusion = 'failure' })
        Resolve-CiVerdict $runs @('test') | Should -Be 'failure'
    }
    It 'đỏ khi check bắt buộc bị bỏ qua' {
        Resolve-CiVerdict @(@{ name = 'test'; status = 'completed'; conclusion = 'skipped' }) @('test') | Should -Be 'failure'
    }
    It 'đỏ khi bị huỷ hoặc quá giờ' {
        Resolve-CiVerdict @(@{ name = 'test'; status = 'completed'; conclusion = 'cancelled' }) @('test') | Should -Be 'failure'
        Resolve-CiVerdict @(@{ name = 'test'; status = 'completed'; conclusion = 'timed_out' }) @('test') | Should -Be 'failure'
    }
}

Describe 'Get-GitHubSlug' {
    It 'đọc được <url>' -TestCases @(
        @{ url = 'https://github.com/a-b/c.d-e.git'; slug = 'a-b/c.d-e' }
        @{ url = 'https://github.com/a/b'; slug = 'a/b' }
        @{ url = 'git@github.com:a/b.git'; slug = 'a/b' }
        @{ url = 'https://example.com/a/b.git'; slug = $null }
    ) {
        Get-GitHubSlug $url | Should -Be $slug
    }
}

Describe 'Invoke-RadarRound' {
    BeforeEach {
        $script:F = New-Fixture
        Mock Get-CiVerdict { 'success' }
        Mock Get-RadarJobs { @() }
        Mock Get-RadarPython { 'python' }
        Mock Install-Radar { '.' }
        Mock Test-RadarSmoke { }
        Mock Restart-RadarWeb { $true }
    }
    AfterEach {
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $script:F.Root
    }

    It 'không làm gì khi đã mới nhất' {
        Invoke-RadarRound $F.Ctx | Should -Be 'moi_nhat'
        Should -Invoke Get-CiVerdict -Exactly -Times 0
    }

    It 'cập nhật khi có bản mới đã qua CI, không cài lại khi pyproject không đổi' {
        $new = Push-Dev $F
        Invoke-RadarRound $F.Ctx | Should -Be 'da_cap_nhat'
        Head $F | Should -Be $new
        (Get-CdState $F.Ctx).deployed_sha | Should -Be $new
        Should -Invoke Install-Radar -Exactly -Times 0
        Should -Invoke Restart-RadarWeb -Exactly -Times 1
    }

    It 'cài lại phụ thuộc khi pyproject.toml đổi' {
        Push-Dev $F 'pyproject.toml' 'v2' | Out-Null
        Invoke-RadarRound $F.Ctx | Should -Be 'da_cap_nhat'
        Should -Invoke Install-Radar -Exactly -Times 1
    }

    It 'chờ khi CI chưa xong' {
        $old = Head $F
        Mock Get-CiVerdict { 'pending' }
        Push-Dev $F | Out-Null
        Invoke-RadarRound $F.Ctx | Should -Be 'cho_ci'
        Head $F | Should -Be $old
    }

    It 'không cập nhật khi CI đỏ' {
        $old = Head $F
        Mock Get-CiVerdict { 'failure' }
        Push-Dev $F | Out-Null
        Invoke-RadarRound $F.Ctx | Should -Be 'ci_do'
        Head $F | Should -Be $old
    }

    It 'quay về bản cũ khi kiểm nhanh lỗi, và không thử lại bản hỏng' {
        $old = Head $F
        Mock Test-RadarSmoke { throw 'import lỗi' }
        $bad = Push-Dev $F
        Invoke-RadarRound $F.Ctx | Should -Be 'loi_da_quay_ve'
        Head $F | Should -Be $old
        (Get-CdState $F.Ctx).bad_shas | Should -Contain $bad
        Invoke-RadarRound $F.Ctx | Should -Be 'cho_ban_sua'
        Head $F | Should -Be $old
    }

    It 'nhận bản sửa mới hơn sau một bản hỏng' {
        Mock Test-RadarSmoke { throw 'import lỗi' }
        Push-Dev $F | Out-Null
        Invoke-RadarRound $F.Ctx | Out-Null
        Mock Test-RadarSmoke { }
        $fix = Push-Dev $F 'app.py' 'v3'
        Invoke-RadarRound $F.Ctx | Should -Be 'da_cap_nhat'
        Head $F | Should -Be $fix
    }

    It 'quay về khi trang quản lý không lên lại' {
        $old = Head $F
        Mock Restart-RadarWeb { $false }
        Push-Dev $F | Out-Null
        Invoke-RadarRound $F.Ctx | Should -Be 'loi_da_quay_ve'
        Head $F | Should -Be $old
    }

    It 'bỏ qua khi thư mục có sửa đổi chưa commit' {
        Push-Dev $F | Out-Null
        Set-Content (Join-Path $F.Work 'app.py') 'sửa tay'
        Invoke-RadarRound $F.Ctx | Should -Be 'bo_qua'
        Get-Content (Join-Path $F.Work 'app.py') | Should -Be 'sửa tay'
    }

    It 'bỏ qua khi thư mục đang ở nhánh khác' {
        Push-Dev $F | Out-Null
        git -C $F.Work checkout -q -b fix/x
        Invoke-RadarRound $F.Ctx | Should -Be 'bo_qua'
        (git -C $F.Work rev-parse --abbrev-ref HEAD).Trim() | Should -Be 'fix/x'
    }

    It 'bỏ qua khi máy có commit riêng chưa lên GitHub' {
        Push-Dev $F | Out-Null
        $mine = New-Commit $F.Work 'local.txt' 'x'
        Invoke-RadarRound $F.Ctx | Should -Be 'bo_qua'
        Head $F | Should -Be $mine
    }

    It 'không làm gì khi đang tạm dừng' {
        $old = Head $F
        Push-Dev $F | Out-Null
        New-Item -ItemType File -Force $F.Ctx.PausePath | Out-Null
        Invoke-RadarRound $F.Ctx | Should -Be 'tam_dung'
        Head $F | Should -Be $old
    }

    It 'hoãn khi có lệnh vnradar đang chạy' {
        $old = Head $F
        Mock Get-RadarJobs { @([pscustomobject]@{ CommandLine = 'python vnradar extract' }) }
        Push-Dev $F | Out-Null
        Invoke-RadarRound $F.Ctx | Should -Be 'hoan'
        Head $F | Should -Be $old
    }

    It 'ghi thông báo lặp lại chỉ một lần' {
        Mock Get-CiVerdict { 'pending' }
        Push-Dev $F | Out-Null
        1..3 | ForEach-Object { Invoke-RadarRound $F.Ctx | Out-Null }
        @(Get-Content $F.Ctx.LogPath | Where-Object { $_ -match 'đang chờ CI' }).Count | Should -Be 1
    }
}

Describe 'Khoá' {
    It 'vòng thứ hai không lấy được khoá khi vòng đầu đang giữ' {
        $a = Enter-CdLock 'pester-lock'
        $a | Should -Not -BeNullOrEmpty
        $job = Start-ThreadJob -ScriptBlock {
            param($core)
            . $core
            $m = Enter-CdLock 'pester-lock'
            $null -eq $m
        } -ArgumentList (Join-Path $PSScriptRoot 'cd-core.ps1')
        Receive-Job $job -Wait -AutoRemoveJob | Should -BeTrue
        Exit-CdLock $a
    }
}
