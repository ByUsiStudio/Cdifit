$VERSION = "4.18.0"
$COMMIT_SHA = $(git rev-parse --short HEAD)

if (Test-Path "build") {
    Remove-Item -Path "build" -Recurse -Force
}
New-Item -Path "build" -ItemType Directory -Force | Out-Null

$targets = @(
    @{ OS = "windows"; ARCH = "amd64"; EXT = ".exe" },
    @{ OS = "windows"; ARCH = "386"; EXT = ".exe" },
    @{ OS = "windows"; ARCH = "arm64"; EXT = ".exe" },
    @{ OS = "linux"; ARCH = "amd64"; EXT = "" },
    @{ OS = "linux"; ARCH = "386"; EXT = "" },
    @{ OS = "linux"; ARCH = "arm64"; EXT = "" },
    @{ OS = "linux"; ARCH = "arm"; EXT = "" },
    @{ OS = "darwin"; ARCH = "amd64"; EXT = "" },
    @{ OS = "darwin"; ARCH = "arm64"; EXT = "" },
    @{ OS = "freebsd"; ARCH = "amd64"; EXT = "" },
    @{ OS = "openbsd"; ARCH = "amd64"; EXT = "" },
    @{ OS = "netbsd"; ARCH = "amd64"; EXT = "" }
)

$LDFLAGS_COMMON = "-X 'github.com/cloudreve/Cloudreve/v4/application/constants.BackendVersion=$VERSION' -X 'github.com/cloudreve/Cloudreve/v4/application/constants.LastCommit=$COMMIT_SHA'"

Write-Host "开始构建 Cloudreve v$VERSION (Commit: $COMMIT_SHA)" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

foreach ($target in $targets) {
    $GOOS = $target.OS
    $GOARCH = $target.ARCH
    $EXT = $target.EXT
    
    $armVersion = ""
    if ($GOARCH -eq "arm") {
        $armVersion = "7"
        $GOARM = $armVersion
    }
    
    $outputName = "cloudreve-${GOOS}-${GOARCH}"
    if ($GOARCH -eq "arm") {
        $outputName = "cloudreve-${GOOS}-${GOARCH}v${armVersion}"
    }
    $outputPath = "build/${outputName}${EXT}"
    
    $env:GOOS = $GOOS
    $env:GOARCH = $GOARCH
    if ($GOARCH -eq "arm") {
        $env:GOARM = $GOARM
    } else {
        Remove-Item Env:GOARM -ErrorAction SilentlyContinue
    }
    
    Write-Host "正在编译: $GOOS/$GOARCH" -ForegroundColor Yellow
    
    $buildCmd = "go build -a -o `"$outputPath`" -ldflags `"$LDFLAGS_COMMON`""
    
    try {
        Invoke-Expression $buildCmd
        if ($LASTEXITCODE -eq 0) {
            Write-Host "✓ 成功: $outputPath" -ForegroundColor Green
        } else {
            Write-Host "✗ 失败: $GOOS/$GOARCH (退出码: $LASTEXITCODE)" -ForegroundColor Red
        }
    } catch {
        Write-Host "✗ 异常: $GOOS/$GOARCH - $_" -ForegroundColor Red
    }
    
    Remove-Item Env:GOOS -ErrorAction SilentlyContinue
    Remove-Item Env:GOARCH -ErrorAction SilentlyContinue
    Remove-Item Env:GOARM -ErrorAction SilentlyContinue
}

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "所有构建任务完成！产物位于 build 目录" -ForegroundColor Cyan

Write-Host "`n构建产物列表:" -ForegroundColor Cyan
Get-ChildItem -Path "build" | ForEach-Object {
    $size = [math]::Round($_.Length / 1MB, 2)
    Write-Host "  $($_.Name) ($size MB)" -ForegroundColor White
}