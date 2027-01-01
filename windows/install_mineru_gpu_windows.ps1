<#
.SYNOPSIS
  InkCraft - Optional Windows 12 GB NVIDIA GPU MinerU Pipeline GPU Installer
.DESCRIPTION
  Creates an isolated runtime\mineru-venv with PyTorch CUDA 12.4 and MinerU `pipeline` backend
  (strictly avoiding vLLM/sglang to stay <= 8.5GB VRAM on 12GB cards) and writes .env.
#>
param(
    [switch]$UseChinaMirror
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# 外部程序失败时 PowerShell 不会自己停下，须逐个核对退出码，否则装坏了也会显示「安装完成」
function Assert-LastExit([string]$What) {
    if ($LASTEXITCODE -ne 0) {
        throw "$What 失败（退出码 $LASTEXITCODE）。请检查上面的提示和网络，然后重新运行安装程序。"
    }
}
# 重新安装时替换原有虚拟环境；较新的 uv 否则会报错退出
$env:UV_VENV_CLEAR = "1"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  MinerU Pipeline GPU 环境安装 (适配 12 GB NVIDIA GPU)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvCmd) {
    $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
}
if (-not $uvCmd) {
    throw "请先运行「安装Windows环境.bat」以安装 uv 与基础环境。"
}

$mineruVenv = Join-Path $Root "runtime\mineru-venv"
$mineruPy = Join-Path $mineruVenv "Scripts\python.exe"
$mineruExe = Join-Path $mineruVenv "Scripts\mineru.exe"

Write-Host "`n[1/3] 创建隔离 MinerU 虚拟环境: $mineruVenv" -ForegroundColor Cyan
uv venv $mineruVenv --python 3.12
Assert-LastExit "创建虚拟环境"

Write-Host "`n[2/3] 安装 PyTorch CUDA 12.4 与 MinerU Pipeline（不含 vLLM）..." -ForegroundColor Cyan
uv pip install --python $mineruPy torch torchvision --index-url https://download.pytorch.org/whl/cu124
Assert-LastExit "安装 PyTorch"

# 程序按 2.x 的输出编写；4.x 已没有 pipeline 组件，输出格式也不同，装上也用不了
$mineruArgs = @("pip", "install", "--python", $mineruPy, "mineru[pipeline]>=2.5,<3")
if ($UseChinaMirror) {
    $mineruArgs += @("--index-url", "https://pypi.tuna.tsinghua.edu.cn/simple")
}
& uv @mineruArgs
Assert-LastExit "安装 MinerU"

Write-Host "`n[3/3] 写入根目录 .env 显存保护配置 (MINERU_VIRTUAL_VRAM_SIZE=8)..." -ForegroundColor Cyan
$envFile = Join-Path $Root ".env"
$settings = [ordered]@{
    "MINERU_DEVICE_MODE" = "cuda"
    "MINERU_VIRTUAL_VRAM_SIZE" = "8"
    "MINERU_MODEL_SOURCE" = "modelscope"
    "MINERU_CHUNK_PAGES" = "10"
    "MINERU_BIN" = $mineruExe
    "INKCRAFT_MINERU_PYTHON" = $mineruPy
}
# Replace only these keys and keep every other line of an existing .env
$envLines = @()
if (Test-Path -LiteralPath $envFile) {
    $envLines = @(Get-Content -LiteralPath $envFile -Encoding UTF8 | Where-Object {
        -not $settings.Contains(($_ -split "=", 2)[0].Trim())
    })
}
foreach ($key in $settings.Keys) { $envLines += "$key=$($settings[$key])" }
Set-Content -LiteralPath $envFile -Value $envLines -Encoding UTF8

& $mineruPy -c "import torch; print('[OK] CUDA available:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
Assert-LastExit "MinerU 环境自检"
Write-Host "`n[完成] MinerU Pipeline GPU 环境已就绪！重启「启动墨迹工坊.bat」即可自动启用。" -ForegroundColor Green
