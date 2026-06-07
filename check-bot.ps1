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

$api = "https://api.telegram.org/bot$env:BOT_TOKEN/getMe"
$result = Invoke-RestMethod -Method Post -Uri $api
$result.result | Format-List id, is_bot, first_name, username
