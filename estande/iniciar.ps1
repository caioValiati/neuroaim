# Abre o estande: Ollama, backend, jogo e os dois teloes.
# Uso, na pasta do projeto:
#   powershell -ExecutionPolicy Bypass -File estande\iniciar.ps1 [-Pin 1234] [-ZerarRanking] [-Rede]
# -ZerarRanking guarda o banco atual em data\backup\ e comeca o ranking do zero (use antes do evento, depois dos testes).
# -Rede abre o backend na rede local para OUTRO computador mostrar os teloes (ex.: um segundo notebook).
#       Fora deste notebook o backend so serve o telao (leitura); cadastro, partidas e contatos ficam so aqui.
param([string]$Pin = '', [switch]$ZerarRanking, [switch]$Rede)
$ErrorActionPreference = 'Continue'
$Repo = Split-Path $PSScriptRoot -Parent
$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User') + ';' + (Join-Path $env:LOCALAPPDATA 'Programs\Ollama')

if ($ZerarRanking) {
  $banco = Join-Path $Repo 'data\neuroaim.sqlite3'
  if (Test-Path $banco) {
    $pasta = Join-Path $Repo 'data\backup'
    New-Item -ItemType Directory -Force -Path $pasta | Out-Null
    $destino = Join-Path $pasta ("neuroaim_{0}.sqlite3" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
    Move-Item $banco $destino
    Write-Host "Ranking zerado. Banco anterior guardado em $destino"
  }
}
if (-not $Pin) { $Pin = Read-Host 'PIN da equipe (validar partidas e exportar contatos)' }

try { Invoke-RestMethod 'http://localhost:11434/api/version' -TimeoutSec 3 | Out-Null }
catch { Start-Process ollama -ArgumentList 'serve' -WindowStyle Hidden; Start-Sleep -Seconds 5 }

$hostBackend = '127.0.0.1'
if ($Rede) {
  $hostBackend = '0.0.0.0'
  if (-not (Get-NetFirewallRule -DisplayName 'NeuroAim telao (8000)' -ErrorAction SilentlyContinue)) {
    Write-Host 'Liberando a porta 8000 no firewall do Windows (vai pedir permissao de administrador uma vez)...'
    $regra = "New-NetFirewallRule -DisplayName 'NeuroAim telao (8000)' -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Any"
    try { Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', $regra } catch { Write-Host '[AVISO] sem permissao de administrador: aceite o aviso do firewall quando o Python abrir a porta.' }
  }
}
# o coach SLM precisa ter sido criado no Ollama pelo estande\instalar.ps1 (ou coach\instalar_coach.py)
try {
  $modelos = (Invoke-RestMethod 'http://localhost:11434/api/tags' -TimeoutSec 5).models.name
  if (-not ($modelos | Where-Object { $_ -like 'neuroaim-coach*' })) {
    Write-Host '[AVISO] O modelo neuroaim-coach nao existe no Ollama: o coach por regras vai responder.' -ForegroundColor Yellow
    Write-Host '        Coloque o .gguf em coach\neuroaim-coach-Q4_K_M.gguf e rode: server\.venv\Scripts\python.exe coach\instalar_coach.py' -ForegroundColor Yellow
  }
} catch { Write-Host '[AVISO] Ollama nao respondeu: o coach por regras vai responder.' -ForegroundColor Yellow }
$server = Join-Path $Repo 'server'
$game = Join-Path $Repo 'game'
Start-Process powershell -ArgumentList '-NoExit', '-Command', "`$host.UI.RawUI.WindowTitle='NeuroAim backend'; cd '$server'; `$env:NEUROAIM_STAFF_PIN='$Pin'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host $hostBackend --port 8000"
Start-Process powershell -ArgumentList '-NoExit', '-Command', "`$host.UI.RawUI.WindowTitle='NeuroAim jogo'; cd '$game'; npm run preview -- --port 5173"

Write-Host 'Esperando o backend e o jogo subirem...'
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try { Invoke-RestMethod 'http://localhost:8000/api/tco' -TimeoutSec 2 | Out-Null; Invoke-WebRequest 'http://localhost:5173' -UseBasicParsing -TimeoutSec 2 | Out-Null; $ok = $true; break } catch { Start-Sleep -Seconds 1 }
}
if (-not $ok) { Write-Host '[AVISO] backend ou jogo ainda nao responderam; confira as janelas abertas.' }
if (-not $Rede) {                 # com -Rede os teloes ficam no outro notebook
  Start-Process 'http://localhost:8000/telao/'
  Start-Process 'http://localhost:8000/telao/bastidores.html'
}
Start-Process 'http://localhost:5173'
Write-Host 'Pronto: jogo e teloes abertos no navegador. Arraste os teloes para o segundo monitor (F11 = tela cheia).'
if ($Rede) {
  $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -ExpandProperty IPAddress
  Write-Host ''
  Write-Host 'No OUTRO notebook (mesma rede), abra no navegador:' -ForegroundColor Cyan
  foreach ($ip in $ips) {
    Write-Host "  http://${ip}:8000/telao/                  ranking ao vivo"
    Write-Host "  http://${ip}:8000/telao/bastidores.html   bastidores"
  }
  Write-Host 'Se nao abrir: confira se os dois estao na mesma rede (Wi-Fi da faculdade costuma isolar aparelhos;'
  Write-Host 'nesse caso ligue o Hotspot movel deste notebook ou use o roteador do celular e conecte os dois nele).'
}
Write-Host 'O coach SLM carrega na GPU em segundo plano (1 a 2 min na primeira vez); ate la o coach por regras responde.'
