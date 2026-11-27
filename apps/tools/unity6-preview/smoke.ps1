[CmdletBinding()]
param(
    [string]$PlayerDirectory = (Join-Path $PSScriptRoot '../../build/unity6-preview-builtin'),
    [int]$TimeoutSeconds = 90
)

$ErrorActionPreference = 'Stop'
$playerRoot = [IO.Path]::GetFullPath($PlayerDirectory)
$executable = Join-Path $playerRoot 'StarManager.Unity6Preview.exe'
$bundle = Join-Path $playerRoot 'fixtures/preview-smoke.unity3d'
if (-not (Test-Path -LiteralPath $executable) -or -not (Test-Path -LiteralPath $bundle)) {
    throw 'Build the Player with build.ps1 -WithSmokeFixture first.'
}
$sessionRoot = Join-Path ([IO.Path]::GetDirectoryName($playerRoot)) ('unity6-preview-smoke-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $sessionRoot | Out-Null
$requestFile = Join-Path $sessionRoot 'request.json'
$pngPath = Join-Path $sessionRoot 'preview.png'
$reportPath = Join-Path $sessionRoot 'result.json'
$request = @{
    schemaVersion = 1; bundlePath = $bundle; assetName = 'PreviewSmoke'; dependencies = @();
    screenshotPath = $pngPath; reportPath = $reportPath; quitAfterCapture = $true; useFallbackMaterials = $false
}
[IO.File]::WriteAllText($requestFile, ($request | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
$playerArgs = @('-force-d3d11', '-screen-fullscreen', '0', '-logFile', ('"' + (Join-Path $sessionRoot 'player.log') + '"'),
    '--request', ('"' + $requestFile + '"'))
$process = Start-Process -FilePath $executable -ArgumentList $playerArgs -WorkingDirectory $playerRoot -PassThru -WindowStyle Hidden
if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
    Stop-Process -Id $process.Id -Force
    throw "Preview timed out. Inspect $sessionRoot"
}
if ($process.ExitCode -ne 0) { throw "Preview failed with exit code $($process.ExitCode). Inspect $sessionRoot" }
$result = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
if ($result.status -ne 'captured' -or $result.graphicsApi -ne 'Direct3D11' -or -not $result.is64Bit -or
    $result.renderPipeline -ne 'Built-in' -or $result.rendererCount -ne 3 -or $result.drawableRendererCount -ne 2 -or
    $result.modelBoundsSize.x -gt 2 -or $result.modelBoundsSize.y -gt 3 -or $result.modelBoundsSize.z -gt 2 -or
    $result.triangleCount -le 0 -or $result.fallbackMaterials) {
    throw "Unexpected preview report. Inspect $reportPath"
}
if (@($result.materials | Where-Object { -not $_.renderedSupported }).Count -gt 0 -or
    $result.activeShaders -notcontains 'Standard') {
    throw "Fixture did not use the Built-in Standard shader. Inspect $reportPath"
}
$png = [IO.File]::ReadAllBytes($pngPath)
if ($png.Length -lt 100 -or [BitConverter]::ToString($png[0..7]) -ne '89-50-4E-47-0D-0A-1A-0A' -or
    [BitConverter]::ToString($png[16..23]) -ne '00-00-02-00-00-00-02-00') {
    throw "Screenshot is not a 512 x 512 PNG: $pngPath"
}
Write-Output "Smoke passed. Screenshot and report: $sessionRoot"
