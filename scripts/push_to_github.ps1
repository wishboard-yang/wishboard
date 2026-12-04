# 把 WishBoard 推到 GitHub（在仓库根目录执行）
#
# 用法：
#   .\scripts\push_to_github.ps1 -RepoUrl https://github.com/<你的账号>/wishboard.git
#
# 说明：
#   * 本机没有 git 时会自动用 tools\MinGit\cmd\git.exe
#   * 按开发阶段分次提交，保持真实演进顺序；已提交过的阶段不会重复提交
#   * 远端必须是空仓库（网页建仓时不要勾 README/.gitignore/license）

param(
    [Parameter(Mandatory = $true)][string]$RepoUrl,
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $git = (Get-Command git -ErrorAction SilentlyContinue).Source
    if (-not $git) {
        $cand = Join-Path (Split-Path -Parent $root) "tools\MinGit\cmd\git.exe"
        if (Test-Path $cand) { $git = (Resolve-Path $cand).Path }
    }
    if (-not $git) { throw "未找到 git：请安装 Git for Windows，或把 MinGit 解压到 tools\MinGit" }
    Write-Host "使用 git：$git" -ForegroundColor DarkGray

    if ((& $git config user.name) -eq $null -or (& $git config user.email) -eq $null) {
        & $git config user.name "阳登宝"
        & $git config user.email "yangdengbao@users.noreply.github.com"
        Write-Host "已设置本仓库提交身份（可用 git config 修改）" -ForegroundColor Yellow
    }

    if (-not (Test-Path ".git")) { & $git init -b $Branch | Out-Null }

    function Commit-Stage {
        param([string[]]$Paths, [string]$Message)
        foreach ($p in $Paths) { if (Test-Path $p) { & $git add $p } }
        $staged = & $git diff --cached --name-only
        if (-not $staged) { Write-Host "跳过（无变更）：$Message" -ForegroundColor DarkGray; return }
        & $git commit -q -m $Message
        Write-Host "已提交：$Message" -ForegroundColor Green
    }

    Commit-Stage @(".gitignore", "LICENSE", "README.md") "chore: 初始化仓库骨架与项目说明"
    Commit-Stage @("wishboard/__init__.py", "wishboard/util.py", "wishboard/ir.py", "wishboard/spec.py", "wishboard/schema") "feat(ir): 电路中立表示、结构校验与中文需求解析"
    Commit-Stage @("wishboard/blocks.py", "wishboard/design.py", "wishboard/bom.py", "catalog/build_catalog.py", "catalog/parts.json", "catalog/providers.json") "feat(design): 功能块库、555 定时参数反解与器件目录"
    Commit-Stage @("wishboard/eda_cli.py", "wishboard/library.py", "wishboard/layout.py", "wishboard/generator.py") "feat(eda): 通过嘉立创EDA CLI 写原理图并回读真实引脚几何"
    Commit-Stage @("wishboard/verify.py", "wishboard/patch.py", "wishboard/cli.py", "wishboard/__main__.py", "wishboard/llm.py") "feat(verify): 逐引脚复验、增量改版引擎与命令行"
    Commit-Stage @("tools", "runs") "test(cases): 三个可运行案例及实测产物（工程快照/网表/BOM/复验报告）"
    Commit-Stage @("ACCEPTANCE.md", "skill", "docs", "scripts") "docs: 目标验收表、架构说明、库器件映射与操作指引"

    & $git remote remove origin 2>$null
    & $git remote add origin $RepoUrl
    Write-Host "`n开始推送（会提示输入 GitHub 用户名与 PAT）..." -ForegroundColor Cyan
    & $git push -u origin $Branch
    Write-Host "已推送：$RepoUrl（分支 $Branch）" -ForegroundColor Green
}
finally {
    Pop-Location
}
