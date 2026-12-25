param([switch]$DryRun)

$ErrorActionPreference = 'Continue'
$TargetBak = 'C:\Users\Fan-SJSS\.trae-cn\worktrees\20260817-Fan-Agent-Momory\feat-implement-plan-ZilBmv.migrated-bak'
$LogFile = 'D:\AIwork\_backups\memory-hub-migration-20261225\cleanup-report.log'
$HubRoot = 'D:\AIwork\20260817-Fan-Agent-Momory'
$HubData = Join-Path $HubRoot 'AgentMemoryHub'
$HubEngine = Join-Path $HubRoot 'hub-engine'
$HubPy = Join-Path $HubRoot '.venv\Scripts\python.exe'
$JobsJson = 'C:\Users\Fan-SJSS\AppData\Local\hermes\cron\jobs.json'

New-Item -ItemType Directory -Path (Split-Path $LogFile -Parent) -Force | Out-Null

$Today = (Get-Date).Date
$TodayStr = $Today.ToString('yyyy-MM-dd')
$NowStr = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
$Results = @()

function Add-Check([string]$Name, [bool]$Passed, [string]$Detail) {
    $script:Results += [PSCustomObject]@{
        Name   = $Name
        Passed = $Passed
        Detail = $Detail
    }
}

# 1. Date gate (skipped in -DryRun)
if ($DryRun) {
    Add-Check '日期门禁' $true "DryRun 跳过（当前日期 $TodayStr）"
} else {
    $dateOk = $Today -ge [datetime]'2026-12-26'
    Add-Check '日期门禁' $dateOk "当前日期 $TodayStr（要求 >= 2026-12-26）"
}

# 2. Windows Scheduled Tasks
$TaskNames = @('AgentHub-NightlyConsolidate', 'AgentHub-SecretSentry', 'AgentHub-DailyPatrol')
foreach ($tn in $TaskNames) {
    try {
        $info = Get-ScheduledTaskInfo -TaskName $tn -ErrorAction Stop
        $ranToday = $info.LastRunTime.Date -ge $Today
        $rcOk = $info.LastTaskResult -eq 0
        $ok = $ranToday -and $rcOk
        Add-Check "计划任务:$tn" $ok "LastRun=$($info.LastRunTime.ToString('yyyy-MM-dd HH:mm:ss')) LastResult=$($info.LastTaskResult)"
    } catch {
        Add-Check "计划任务:$tn" $false "读取失败: $($_.Exception.Message)"
    }
}

# 3. Hermes morning cron jobs
$HermesJobs = @(
    @{ Id = '461dd62b4da3'; Label = '中枢晨间日报' },
    @{ Id = 'cfd8cfe6f547'; Label = '飞轮·草稿自动提升' }
)
if (Test-Path -LiteralPath $JobsJson) {
    try {
        $jobsData = Get-Content -LiteralPath $JobsJson -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($hj in $HermesJobs) {
            $job = $jobsData.jobs | Where-Object { $_.id -eq $hj.Id } | Select-Object -First 1
            if ($null -eq $job) {
                Add-Check "Hermes:$($hj.Label)" $false "jobs.json 未找到 id=$($hj.Id)"
            } else {
                $rawRun = $job.last_run_at
                if ($rawRun -is [datetime]) {
                    $ranToday = $rawRun.Date -ge $Today
                    $lastRunAt = $rawRun.ToString('yyyy-MM-dd HH:mm:ss')
                } else {
                    $lastRunAt = [string]$rawRun
                    $ranToday = $false
                    if ($lastRunAt) {
                        $parsed = [datetime]::MinValue
                        if ([datetime]::TryParse($lastRunAt, [ref]$parsed)) {
                            $ranToday = $parsed.Date -ge $Today
                            $lastRunAt = $parsed.ToString('yyyy-MM-dd HH:mm:ss')
                        } else {
                            $ranToday = $lastRunAt.StartsWith($TodayStr)
                        }
                    }
                }
                $statusOk = ([string]$job.last_status) -eq 'ok'
                $streakOk = ([int]$job.failure_streak) -eq 0
                $ok = $ranToday -and $statusOk -and $streakOk
                Add-Check "Hermes:$($hj.Label)" $ok "last_run_at=$lastRunAt status=$($job.last_status) failure_streak=$($job.failure_streak)"
            }
        }
    } catch {
        Add-Check 'Hermes:jobs.json' $false "解析失败: $($_.Exception.Message)"
    }
} else {
    Add-Check 'Hermes:jobs.json' $false "文件不存在: $JobsJson"
}

# 4. Live healthcheck & autodebug memory status
try {
    Push-Location $HubEngine
    $hcOut = & $HubPy -m scripts.platform_healthcheck --root $HubData 2>&1
    $hcRc = $LASTEXITCODE
    Pop-Location
    Add-Check '实测:platform_healthcheck' ($hcRc -eq 0) "exit=$hcRc"
} catch {
    try { Pop-Location } catch {}
    Add-Check '实测:platform_healthcheck' $false "异常: $($_.Exception.Message)"
}

try {
    $adOut = (& autodebug memory status 2>&1 | Out-String).Trim()
    $adRc = $LASTEXITCODE
    $hasPath = $adOut -like "*$HubData*"
    Add-Check '实测:autodebug-memory' (($adRc -eq 0) -and $hasPath) "exit=$adRc has_d_path=$hasPath"
} catch {
    Add-Check '实测:autodebug-memory' $false "异常: $($_.Exception.Message)"
}

$AllPassed = (@($Results | Where-Object { -not $_.Passed }).Count -eq 0)

$Lines = @()
$Lines += "================================================================"
$Lines += "[$NowStr] AgentHub-CleanupMigratedBak (DryRun=$DryRun)"
foreach ($r in $Results) {
    $tag = if ($r.Passed) { '[PASS]' } else { '[FAIL]' }
    $Lines += "  $tag $($r.Name) | $($r.Detail)"
}

if ($DryRun) {
    $Lines += "结论: DryRun 完成，未执行删除（AllPassed=$AllPassed）。"
    $Text = ($Lines -join "`r`n") + "`r`n"
    Add-Content -LiteralPath $LogFile -Value $Text -Encoding UTF8
    Write-Output $Text
    exit 0
}

if ($AllPassed) {
    if (Test-Path -LiteralPath $TargetBak) {
        $bytes = (Get-ChildItem -LiteralPath $TargetBak -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
        $mb = [math]::Round(($bytes / 1MB), 1)
        Remove-Item -LiteralPath $TargetBak -Recurse -Force
        $Lines += "动作: 已删除 $TargetBak（释放 $mb MB）"

        # Clean up empty parent dirs up to .trae-cn
        $parents = @(
            'C:\Users\Fan-SJSS\.trae-cn\worktrees\20260817-Fan-Agent-Momory',
            'C:\Users\Fan-SJSS\.trae-cn\worktrees',
            'C:\Users\Fan-SJSS\.trae-cn'
        )
        foreach ($pd in $parents) {
            if ((Test-Path -LiteralPath $pd) -and (@(Get-ChildItem -LiteralPath $pd -Force).Count -eq 0)) {
                Remove-Item -LiteralPath $pd -Force
                $Lines += "动作: 已清理空目录 $pd"
            }
        }
    } else {
        $Lines += "动作: 目标目录已不存在（$TargetBak），跳过删除。"
    }

    try {
        Unregister-ScheduledTask -TaskName 'AgentHub-CleanupMigratedBak' -Confirm:$false -ErrorAction Stop
        $Lines += "动作: 已自动注销一次性计划任务 AgentHub-CleanupMigratedBak"
    } catch {
        $Lines += "警告: 注销计划任务失败: $($_.Exception.Message)"
    }

    $Lines += "结论: 全部门禁通过，清理完成。"
    $Text = ($Lines -join "`r`n") + "`r`n"
    Add-Content -LiteralPath $LogFile -Value $Text -Encoding UTF8
    Write-Output $Text
    exit 0
} else {
    $Lines += "结论: 存在未通过项，已中止删除，保留 $TargetBak。"
    $Text = ($Lines -join "`r`n") + "`r`n"
    Add-Content -LiteralPath $LogFile -Value $Text -Encoding UTF8
    Write-Output $Text
    exit 1
}
