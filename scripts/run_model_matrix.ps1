# 用同一任务实测一家厂商模型，并把结果写进 docs/多模型验证记录.md
#
# 用法：
#   .\scripts\run_model_matrix.ps1 -Vendor deepseek -Key "sk-..."
#   .\scripts\run_model_matrix.ps1 -Vendor qwen     -Key "sk-..."
#
# Key 只在本进程环境变量里使用一次，不落盘、不入库。

param(
    [Parameter(Mandatory = $true)][string]$Vendor,
    [Parameter(Mandatory = $true)][string]$Key,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    if (-not $Python) {
        $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
        if (-not $Python) { throw "未找到 python，请用 -Python 指定解释器路径" }
    }

    $map = @{
        deepseek = @{ base = "https://api.deepseek.com"; model = "deepseek-chat" }
        qwen     = @{ base = "https://dashscope.aliyuncs.com/compatible-mode"; model = "qwen-plus" }
        glm      = @{ base = "https://open.bigmodel.cn/api/paas/v4"; model = "glm-4-plus" }
        kimi     = @{ base = "https://api.moonshot.cn/api/v3"; model = "moonshot-v1-8k" }
        doubao   = @{ base = "https://ark.cn-beijing.volces.com/api/v3"; model = "doubao-pro-32k" }
        minimax  = @{ base = "https://api.minimax.chat/v1"; model = "abab6.5s-chat" }
        openai   = @{ base = "https://api.openai.com"; model = "gpt-4o-mini" }
        gemini   = @{ base = "https://generativelanguage.googleapis.com/v1beta/openai"; model = "gemini-1.5-pro" }
    }
    if (-not $map.ContainsKey($Vendor)) { throw "暂不支持的厂商：$Vendor（可选：$($map.Keys -join ', ')）" }

    $env:WISHBOARD_MODEL_BASE = $map[$Vendor].base
    $env:WISHBOARD_MODEL_KEY = $Key
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUTF8 = "1"

    Write-Host "→ 厂商：$Vendor  模型：$($map[$Vendor].model)" -ForegroundColor Cyan
    & $Python tools\model_matrix.py --out "docs\多模型验证记录.md"
    if ($LASTEXITCODE -ne 0) { throw "实测脚本返回非零：$LASTEXITCODE" }

    Write-Host "`n→ 记录已写入 docs\多模型验证记录.md" -ForegroundColor Green
}
finally {
    Remove-Item Env:\WISHBOARD_MODEL_KEY -ErrorAction SilentlyContinue
    Pop-Location
}
