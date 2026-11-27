[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$GameManagedDirectory
)

# This runs only the request/path checks against a legacy shared API.
$ErrorActionPreference = 'Stop'
$managedPath = (Resolve-Path -LiteralPath $GameManagedDirectory).Path
$previewRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$validationOutput = [IO.Path]::GetFullPath((Join-Path $previewRoot '../../build/unity6-preview-source-check'))
$sdkLine = @(& dotnet --list-sdks | Select-Object -Last 1)
if ($sdkLine.Count -eq 0 -or $sdkLine[0] -notmatch '^([^ ]+) \[(.+)\]$') { throw '.NET SDK not found.' }
$compilerPath = Join-Path $Matches[2] (Join-Path $Matches[1] 'Roslyn/bincore/csc.dll')
$frameworkPath = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319'
$references = @('mscorlib.dll', 'System.dll', 'System.Core.dll') | ForEach-Object { Join-Path $frameworkPath $_ }
$references += @(Get-ChildItem -LiteralPath $managedPath -Filter 'UnityEngine*.dll' -File | Select-Object -ExpandProperty FullName)
New-Item -ItemType Directory -Force -Path $validationOutput | Out-Null
$sources = @(Join-Path $previewRoot 'Assets/StarManagerPreview/Runtime/PreviewRequest.cs')
$compilerArgs = @('/nologo', '/noconfig', '/nostdlib+', '/target:library', '/langversion:latest',
    '/define:UNITY_STANDALONE_WIN', "/out:$validationOutput/StarManager.Unity6Preview.SourceCheck.dll")
$compilerArgs += @($references | ForEach-Object { "/reference:$_" })
$compilerArgs += $sources
& dotnet $compilerPath @compilerArgs
if ($LASTEXITCODE -ne 0) { throw 'Request source compile failed.' }
$checkExecutable = Join-Path $validationOutput 'PreviewRequestChecks.exe'
$checkArgs = @('/nologo', '/noconfig', '/nostdlib+', '/target:exe', '/langversion:latest',
    "/out:$checkExecutable", "/reference:$validationOutput/StarManager.Unity6Preview.SourceCheck.dll")
$checkArgs += @($references | ForEach-Object { "/reference:$_" })
$checkArgs += Join-Path $previewRoot 'Validation/PreviewRequestChecks.cs'
& dotnet $compilerPath @checkArgs
if ($LASTEXITCODE -ne 0) { throw 'Input/output path check compile failed.' }
& $checkExecutable
if ($LASTEXITCODE -ne 0) { throw 'Input/output path checks failed.' }
Write-Output 'Request/path checks passed. Use build.ps1 and the Player smoke scripts to verify the Unity 6 runtime.'
