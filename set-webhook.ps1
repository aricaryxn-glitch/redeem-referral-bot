param(
    [Parameter(Mandatory=$true)]
    [string]$PublicUrl
)

$ErrorActionPreference = "Stop"

if (Test-Path ".env") {
    Get-Content ".env" | ForEach-Object {
        if ($_ -match "^\s*([^#][^=]+)=(.*)$") {
            [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
        }
    }
}

if (-not $env:BOT_TOKEN) {
    throw "BOT_TOKEN is missing. Put it in .env or Render environment variables."
}

$secret = if ($env:WEBHOOK_SECRET) { $env:WEBHOOK_SECRET.Trim("/") } else { "telegram-webhook" }
$url = $PublicUrl.TrimEnd("/") + "/webhook/" + $secret
$api = "https://api.telegram.org/bot$env:BOT_TOKEN/setWebhook"

Invoke-RestMethod -Method Post -Uri $api -ContentType "application/json" -Body (@{ url = $url } | ConvertTo-Json)
Write-Host "Webhook set to $url"
