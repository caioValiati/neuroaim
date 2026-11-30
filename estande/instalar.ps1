# Prepara o NeuroAim no notebook do estande (rodar uma vez, depois do git clone).
# Uso, na pasta do projeto:
#   powershell -ExecutionPolicy Bypass -File estande\instalar.ps1 [-Gguf C:\caminho\modelo.gguf] [-Avaliar]
# Instala o que faltar (Git, Python, Node, Ollama), prepara backend e jogo, roda os testes e instala o coach SLM.
# Tudo fica gravado em estande\instalar.log.
param([string]$Gguf = '', [switch]$Avaliar)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$Repo = Split-Path $PSScriptRoot -Parent
$Log = Join-Path $PSScriptRoot 'instalar.log'
Start-Transcript -Path $Log -Force | Out-Null

function Passo($m) { Write-Host ""; Write-Host "==> $m" -ForegroundColor Cyan }
function Rodar([scriptblock]$b) { & $b 2>&1 | ForEach-Object { Write-Host "$_" } }
function Atualizar-Path {
  $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
  $o = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
  if ((Test-Path $o) -and ($env:Path -notlike "*$o*")) { $env:Path += ";$o" }
}
function Tem($c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
# O onnxruntime do backend so tem pacote para Python 3.11 a 3.13: procura um desses (pelo launcher py primeiro),
# mesmo que o "python" padrao da maquina seja mais novo.
function Achar-Python {
  if (Tem 'py') {
    foreach ($v in '3.12', '3.13', '3.11') {
      $p = (& py "-$v" -c 'import sys; print(sys.executable)' 2>$null | Out-String).Trim()
      if ($LASTEXITCODE -eq 0 -and $p -and (Test-Path $p)) { return $p }
    }
  }
  if (Tem 'python') {
    $v = (& python --version 2>&1 | Out-String)
    if ($v -match 'Python 3\.1[1-3]\.') { return (Get-Command python).Source }
  }
  return $null
}

Passo 'Maquina'
$c = Get-PSDrive C
Write-Host ("Disco C: livre {0:N1} GB" -f ($c.Free/1GB))
if (Tem 'nvidia-smi') { Rodar { nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv } } else { Write-Host '[AVISO] nvidia-smi nao encontrado: sem GPU NVIDIA o coach SLM fica lento e o coach por regras assume' }

Passo 'Ferramentas (instala com winget o que faltar)'
$pacotes = [ordered]@{ git = 'Git.Git'; python = 'Python.Python.3.12'; node = 'OpenJS.NodeJS.LTS'; ollama = 'Ollama.Ollama' }
foreach ($cmd in $pacotes.Keys) {
  Atualizar-Path
  if ($cmd -eq 'python') { $ok = [bool](Achar-Python) } else { $ok = Tem $cmd }
  if (-not $ok) {
    Write-Host "$cmd ausente: instalando $($pacotes[$cmd])"
    Rodar { winget install -e --id $pacotes[$cmd] --accept-source-agreements --accept-package-agreements --silent }
    Atualizar-Path
  }
  if ($cmd -eq 'python') {
    $PyBase = Achar-Python
    if ($PyBase) { Write-Host ("python: {0} ({1})" -f (& $PyBase --version 2>&1 | Select-Object -First 1), $PyBase) }
    else { Write-Host '[ERRO] nenhum Python 3.11 a 3.13 disponivel (o onnxruntime do backend nao instala em versoes mais novas)' }
  }
  elseif (Tem $cmd) { Write-Host ("{0}: {1}" -f $cmd, (& $cmd --version 2>&1 | Select-Object -First 1)) } else { Write-Host "[ERRO] $cmd continua indisponivel" }
}

Passo 'Modelo do coach (.gguf)'
$Destino = Join-Path $Repo 'coach\neuroaim-coach-Q4_K_M.gguf'
if (-not $Gguf) {
  $achado = @(Get-ChildItem -Path $Repo -Filter '*.gguf' -ErrorAction SilentlyContinue) +
    @(Get-ChildItem -Path (Join-Path $env:USERPROFILE 'Downloads'), (Join-Path $env:USERPROFILE 'Documents'), (Join-Path $env:USERPROFILE 'Desktop') -Filter '*.gguf' -Recurse -Depth 2 -ErrorAction SilentlyContinue) |
    Where-Object { $_.FullName -ne $Destino } | Sort-Object Length -Descending | Select-Object -First 1
  if ($achado) { $Gguf = $achado.FullName }
}
$TemCoach = Test-Path $Destino
if (-not $TemCoach -and $Gguf -and (Test-Path $Gguf)) {
  try { New-Item -ItemType HardLink -Path $Destino -Target $Gguf -ErrorAction Stop | Out-Null; Write-Host "ligado a $Gguf (hard link)" }
  catch { Copy-Item $Gguf $Destino; Write-Host "copiado de $Gguf" }
  $TemCoach = $true
}
if ($TemCoach) { Write-Host ("{0} ({1:N2} GB)" -f $Destino, ((Get-Item $Destino).Length/1GB)) }
else { Write-Host '[AVISO] .gguf do coach nao encontrado. Rode de novo com -Gguf <caminho>. Sem ele, o coach por regras responde.' }

Passo 'Backend: ambiente Python e testes'
Set-Location (Join-Path $Repo 'server')
$Py = Join-Path $Repo 'server\.venv\Scripts\python.exe'
if (Test-Path $Py) {
  $vv = (& $Py --version 2>&1 | Out-String)
  if ($vv -notmatch 'Python 3\.1[1-3]\.') { Write-Host "[AVISO] .venv com $($vv.Trim()): recriando com Python 3.11 a 3.13"; Remove-Item -Recurse -Force '.venv' }
}
elseif (Test-Path '.venv') { Remove-Item -Recurse -Force '.venv' }
if (-not (Test-Path '.venv')) { if ($PyBase) { Rodar { & $PyBase -m venv .venv } } else { Write-Host '[ERRO] sem Python compativel, o backend nao foi preparado' } }
Rodar { & $Py -m pip install -q --disable-pip-version-check -r requirements.txt }
Rodar { & $Py -m pytest -q -p no:cacheprovider }

Passo 'Jogo: npm install e build'
Set-Location (Join-Path $Repo 'game')
Rodar { npm install --no-audit --no-fund }
Rodar { npm run build }

Passo 'Ollama'
Atualizar-Path
try { Invoke-RestMethod 'http://localhost:11434/api/version' -TimeoutSec 3 | Out-Null; Write-Host 'Ollama respondendo' }
catch { Write-Host 'Ollama nao respondia: iniciando'; Start-Process ollama -ArgumentList 'serve' -WindowStyle Hidden; Start-Sleep -Seconds 6 }

if ($TemCoach) {
  Passo 'Coach: instalar no Ollama e testar'
  Set-Location $Repo
  $env:PYTHONIOENCODING = 'utf-8'
  Rodar { & $Py coach\instalar_coach.py }
  if ($Avaliar) {
    Passo 'Avaliacao do coach (9 partidas)'
    Rodar { & $Py coach\avaliar_coach.py --modelos neuroaim-coach --n 8 --timeout 90 }
  }
}

Passo 'Fim'
Write-Host "Pronto. Para abrir o estande: powershell -ExecutionPolicy Bypass -File estande\iniciar.ps1"
Write-Host "Log completo em $Log"
Stop-Transcript | Out-Null
