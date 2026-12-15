# Builds bridge/ (s100bridge.dll) and puts it in plugin/opens100_qgis/bin.
#
#   .\build.ps1                              configure and build
#   .\build.ps1 -OpenS100 D:\src\OpenS100    the OpenS100 checkout, when it is not found
#   .\build.ps1 -Vcpkg D:\vcpkg              vcpkg somewhere else than C:\vcpkg
#
# The ports "opens100" and "skia" are taken from the ports directory of an OpenS100 checkout. It
# is looked for next to this repository and one directory further up, or in the environment
# variable OPENS100_ROOT.
#
# vcpkg does not see edits of that checkout: after changing OpenS100, raise "port-version" in its
# ports/opens100/vcpkg.json and build again.
param(
    [string]$OpenS100 = $env:OPENS100_ROOT,
    [string]$Vcpkg = "C:\vcpkg",
    # The C++ runtime is linked into the DLL too (a static triplet, /MT): QGIS has its own
    # msvcp140.dll in the process, and the one of QGIS 3 is older than the compiler allows.
    [string]$Triplet = "x64-windows-static-release"
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$build = Join-Path $root "build\bridge"

if (-not $OpenS100) {
    $OpenS100 = @("..\OpenS100", "..\..\OpenS100") | ForEach-Object { Join-Path $root $_ } |
        Where-Object { Test-Path (Join-Path $_ "ports\opens100\portfile.cmake") } | Select-Object -First 1
}
if (-not $OpenS100 -or -not (Test-Path (Join-Path $OpenS100 "ports\opens100\portfile.cmake"))) {
    throw "the OpenS100 checkout was not found: give it with -OpenS100 or OPENS100_ROOT"
}
$ports = ((Resolve-Path (Join-Path $OpenS100 "ports")).Path) -replace "\\", "/"

$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -prerelease -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw "Visual Studio with the C++ tools was not found" }
$vcvars = Join-Path $vs "VC\Auxiliary\Build\vcvars64.bat"

$configure = "cmake --fresh -S `"$root\bridge`" -B `"$build`" -G Ninja -DCMAKE_BUILD_TYPE=Release " +
    "-DCMAKE_TOOLCHAIN_FILE=`"$Vcpkg\scripts\buildsystems\vcpkg.cmake`" " +
    "-DVCPKG_TARGET_TRIPLET=$Triplet -DVCPKG_HOST_TRIPLET=x64-windows-release " +
    "-DVCPKG_OVERLAY_PORTS=`"$ports`" -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"
cmd /c "`"$vcvars`" >nul && $configure && cmake --build `"$build`""
if ($LASTEXITCODE -ne 0) { throw "the build failed ($LASTEXITCODE)" }
Write-Host "built: $root\plugin\opens100_qgis\bin\s100bridge.dll"
