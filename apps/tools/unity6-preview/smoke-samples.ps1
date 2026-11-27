[CmdletBinding()]
param(
    [string]$PlayerDirectory = (Join-Path $PSScriptRoot '../../build/unity6-preview-builtin'),
    [string]$SampleDirectory = (Join-Path $PSScriptRoot '../../build/unity6-preview-sessions/renderable-samples-20261117'),
    [ValidateRange(5, 60)][int]$TimeoutSeconds = 45
)

$ErrorActionPreference = 'Stop'
$playerRoot = [IO.Path]::GetFullPath($PlayerDirectory)
$sampleRoot = [IO.Path]::GetFullPath($SampleDirectory)
$executable = Join-Path $playerRoot 'StarManager.Unity6Preview.exe'
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) { throw 'Build the Player first.' }
$runRoot = Join-Path ([IO.Path]::GetDirectoryName($playerRoot)) ('unity6-preview-samples-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $runRoot | Out-Null
$results = @()
foreach ($category in @('clothing', 'hair', 'studio')) {
    $requestFile = Join-Path $sampleRoot "$category/request.json"
    $request = Get-Content -LiteralPath $requestFile -Raw | ConvertFrom-Json
    $bundle = [IO.Path]::GetFullPath([IO.Path]::Combine((Split-Path $requestFile), $request.bundlePath))
    $sourceHash = (Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash
    foreach ($mode in @('original', 'fallback')) {
        $session = Join-Path $runRoot "$category-$mode"
        New-Item -ItemType Directory -Path $session | Out-Null
        $reportPath = Join-Path $session 'result.json'
        $pngPath = Join-Path $session 'preview.png'
        $playerArgs = @('-force-d3d11', '-screen-fullscreen', '0', '-logFile', ('"' + (Join-Path $session 'player.log') + '"'),
            '--request', ('"' + $requestFile + '"'), '--report', ('"' + $reportPath + '"'),
            '--screenshot', ('"' + $pngPath + '"'), '--quit-after-capture')
        if ($mode -eq 'fallback') { $playerArgs += '--fallback-materials' }
        $process = Start-Process -FilePath $executable -ArgumentList $playerArgs -WorkingDirectory $playerRoot -PassThru -WindowStyle Hidden
        $timedOut = -not $process.WaitForExit($TimeoutSeconds * 1000)
        if ($timedOut) { Stop-Process -Id $process.Id -Force; $process.WaitForExit() }
        $report = $null
        if (Test-Path -LiteralPath $reportPath) { $report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json }
        $validPng = $false
        if (Test-Path -LiteralPath $pngPath) {
            $png = [IO.File]::ReadAllBytes($pngPath)
            $validPng = $png.Length -ge 100 -and [BitConverter]::ToString($png[0..7]) -eq '89-50-4E-47-0D-0A-1A-0A' -and
                [BitConverter]::ToString($png[16..23]) -eq '00-00-02-00-00-00-02-00'
        }
        $unchanged = (Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash -eq $sourceHash
        if (-not $unchanged) { throw "Input bundle changed: $bundle" }
        $passed = -not $timedOut -and $process.ExitCode -eq 0 -and $validPng -and $null -ne $report -and
            $report.status -eq 'captured' -and $report.graphicsApi -eq 'Direct3D11' -and $report.is64Bit -and
            $report.renderPipeline -eq 'Built-in' -and $report.rendererCount -gt 0 -and $report.triangleCount -gt 0 -and
            $report.fallbackMaterials -eq ($mode -eq 'fallback')
        if ($report -and @($report.materials | Where-Object { -not $_.renderedSupported }).Count -gt 0) { $passed = $false }
        if ($category -eq 'clothing' -and $mode -eq 'original' -and @($report.materials | Where-Object { $_.renderedShader -ne $_.shader }).Count -gt 0) { $passed = $false }
        if ($request.hs2 -and $category -eq 'hair' -and -not $report.hairParametersApplied) { $passed = $false }
        $result = [PSCustomObject]@{
            category = $category; mode = $mode; passed = $passed; exitCode = $process.ExitCode; timedOut = $timedOut
            status = $report.status; error = $report.error; rendererCount = $report.rendererCount; triangleCount = $report.triangleCount
            sourceSha256 = $sourceHash; sourceUnchanged = $unchanged; session = $session
            pipeline = $report.renderPipeline; materialMode = $report.materialMode; activeShaders = $report.activeShaders
            compatibilityComponents = $report.compatibilityComponents
            hairParametersApplied = $report.hairParametersApplied; materialWarnings = $report.materialWarnings
        }
        $results += $result
        [IO.File]::WriteAllText((Join-Path $runRoot 'summary.json'), (ConvertTo-Json -InputObject $results -Depth 8), [Text.UTF8Encoding]::new($false))
        $result | ConvertTo-Json -Compress
    }
}
Write-Output "Sample results: $runRoot"
if (@($results | Where-Object { -not $_.passed }).Count -gt 0) { throw "Some sample checks failed. Inspect $runRoot" }
