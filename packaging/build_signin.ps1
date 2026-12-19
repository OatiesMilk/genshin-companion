$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "build\signin"
$cache = Join-Path $root "build\webview-sdk"
$version = "1.0.3650.58"
$hash = "911A472128C82AC8BAA0C486C23342CC9DD6E7DC50D754E676726642CA065C60"
$package = Join-Path $cache "$version.zip"
$compiler = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
New-Item -ItemType Directory -Force -Path $out,$cache | Out-Null
if (!(Test-Path -LiteralPath $package)) {
    $uri = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
    Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $package
}
if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne $hash) {
    throw "Unexpected WebView2 SDK checksum. Check $package before retrying."
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($package)
try {
    foreach ($entry in @(
        "lib/net462/Microsoft.Web.WebView2.Core.dll",
        "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
        "runtimes/win-x64/native/WebView2Loader.dll",
        "LICENSE.txt"
    )) {
        $dest = Join-Path $out (Split-Path -Leaf $entry)
        [IO.Compression.ZipFileExtensions]::ExtractToFile($archive.GetEntry($entry), $dest, $true)
    }
} finally {
    $archive.Dispose()
}

$options = @(
    "/out:$out\CompanionSignIn.exe",
    "/win32icon:$root\frontend\public\favicon.ico",
    "/reference:$out\Microsoft.Web.WebView2.Core.dll",
    "/reference:$out\Microsoft.Web.WebView2.WinForms.dll",
    "$PSScriptRoot\CompanionSignIn.cs"
)
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /warnaserror @options
if ($LASTEXITCODE -ne 0) { throw "Could not compile the WebView2 sign-in window." }

$options[0] = "/out:$out\SignInTests.exe"
& $compiler /nologo /platform:x64 /main:SignInTests /warnaserror @options "$PSScriptRoot\tests\SignInTests.cs"
if ($LASTEXITCODE -ne 0) { throw "Could not compile WebView2 tests." }
& "$out\SignInTests.exe"
if ($LASTEXITCODE -ne 0) { throw "WebView2 tests failed." }
