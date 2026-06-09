param(
    [string]$BaseUrl = "http://127.0.0.1:8001",
    [ValidateSet("health", "products", "knowledge", "eval", "tools", "business", "audit", "usage", "config", "sources")]
    [string]$View = "health"
)

$ErrorActionPreference = "Stop"

$PathMap = @{
    health = "/api/health"
    products = "/api/products"
    knowledge = "/api/knowledge"
    eval = "/api/eval"
    tools = "/api/tools"
    business = "/api/business"
    audit = "/api/admin/audit"
    usage = "/api/admin/usage"
    config = "/api/admin/config"
    sources = "/api/public/sources"
}

$Path = $PathMap[$View]
$Url = "$BaseUrl$Path"
Write-Host "Viewing $View at $Url"

Invoke-RestMethod -Uri $Url | ConvertTo-Json -Depth 12
