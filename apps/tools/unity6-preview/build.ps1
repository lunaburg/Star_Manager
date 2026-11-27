[CmdletBinding()]
param(
    [string]$UnityEditorPath = $env:STAR_MANAGER_UNITY6_EDITOR,
    [string]$OutputDirectory,
    [switch]$WithSmokeFixture
)

$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath($PSScriptRoot)
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $projectRoot '../../build/unity6-preview-builtin'
}
$previewOutput = [IO.Path]::GetFullPath($OutputDirectory)
if (-not $UnityEditorPath) {
    $editorRoot = Join-Path $env:ProgramFiles 'Unity/Hub/Editor'
    if (Test-Path -LiteralPath $editorRoot) {
        $candidates = @(Get-ChildItem -LiteralPath $editorRoot -Directory |
            Where-Object { $_.Name -match '^6000\.' } |
            Sort-Object { [version]($_.Name -replace '[abfp].*$', '') } -Descending)
        foreach ($candidate in $candidates) {
            $editorCandidate = Join-Path $candidate.FullName 'Editor/Unity.exe'
            if (Test-Path -LiteralPath $editorCandidate) { $UnityEditorPath = $editorCandidate; break }
        }
    }
}
if (-not $UnityEditorPath -or -not (Test-Path -LiteralPath $UnityEditorPath -PathType Leaf)) {
    throw 'Unity 6 editor not found. Install a Unity 6 Windows editor, then pass -UnityEditorPath or set STAR_MANAGER_UNITY6_EDITOR. This project uses the Mono Windows Player backend.'
}
$editorPath = (Resolve-Path -LiteralPath $UnityEditorPath).Path
$editorVersion = [Diagnostics.FileVersionInfo]::GetVersionInfo($editorPath).ProductVersion
if ($editorVersion -notmatch '^6000\.') { throw "Expected Unity 6 (6000.x), found: $editorVersion" }
$buildLog = Join-Path ([IO.Path]::GetDirectoryName($previewOutput)) 'unity6-preview-build.log'
New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($buildLog)) | Out-Null
$editorArgs = @('-batchmode', '-nographics', '-quit', '-projectPath', $projectRoot,
    '-buildTarget', 'Win64', '-executeMethod', 'StarManager.Unity6Preview.Editor.PreviewBuild.BuildWindows64',
    '-previewOutput', $previewOutput, '-logFile', $buildLog)
if ($WithSmokeFixture) { $editorArgs += '-previewSmokeFixture' }
Write-Output "Building with Unity $editorVersion. Log: $buildLog"
function Quote-PreviewArgument([string]$Value) {
    # Windows command-line quoting, including trailing backslashes before a quote.
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}
$quotedArgs = @($editorArgs | ForEach-Object { Quote-PreviewArgument $_ })
$buildProcess = Start-Process -FilePath $editorPath -ArgumentList $quotedArgs -WindowStyle Hidden -Wait -PassThru
if ($buildProcess.ExitCode -ne 0) { throw "Unity build failed ($($buildProcess.ExitCode)). Read $buildLog" }
$playerPath = Join-Path $previewOutput 'StarManager.Unity6Preview.exe'
$infoPath = Join-Path $previewOutput 'build-info.json'
if (-not (Test-Path -LiteralPath $playerPath) -or -not (Test-Path -LiteralPath $infoPath)) {
    throw "Unity did not produce the expected Player and build-info.json. Read $buildLog"
}
Write-Output "Player: $playerPath"
Write-Output "Build info: $infoPath"
