param(
    [string]$HostName = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$Reload
)

$ErrorActionPreference = "Stop"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
$env:PYTHONPATH = Join-Path $Root "src"

function Test-PortAvailable {
    param(
        [string]$HostName,
        [int]$Port
    )

    $listener = $null
    try {
        $address = [System.Net.IPAddress]::Parse($HostName)
        $listener = [System.Net.Sockets.TcpListener]::new($address, $Port)
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($null -ne $listener) {
            $listener.Stop()
        }
    }
}

$RequestedPort = $Port
if (-not (Test-PortAvailable -HostName $HostName -Port $Port)) {
    for ($Candidate = $Port + 1; $Candidate -le $Port + 80; $Candidate++) {
        if (Test-PortAvailable -HostName $HostName -Port $Candidate) {
            $Port = $Candidate
            break
        }
    }
    if ($Port -eq $RequestedPort) {
        throw "No available port found from $RequestedPort to $($RequestedPort + 80)."
    }
    Write-Host "Port $RequestedPort is occupied. Using http://${HostName}:$Port instead."
}

Write-Host "RetailMind will run at http://${HostName}:$Port"

python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('uvicorn') else 1)"
if ($LASTEXITCODE -eq 0) {
    if ($Reload) {
        python -m uvicorn retailmind.api_fastapi:app --host $HostName --port $Port --reload
    } else {
        python -m uvicorn retailmind.api_fastapi:app --host $HostName --port $Port
    }
} else {
    Write-Host "uvicorn is not installed. Falling back to the standard RetailMind server."
    python -B -m retailmind.server --host $HostName --port $Port
}
