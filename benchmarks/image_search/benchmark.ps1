# Prepare once, capture both modes with the same fixtures, then run compare.
# Each query is a transformed catalog image. Its original image ID is the expected hit.
param(
    [Parameter(Mandatory)]
    [ValidateSet('prepare', 'baseline', 'v2', 'compare')]
    [string]$Mode,
    [string]$Api = 'http://127.0.0.1:8080/visual-search/v1',
    [string]$FixtureDirectory = (Join-Path $env:TEMP 'datn-image-search-ab')
)

$ErrorActionPreference = 'Stop'
$casePath = Join-Path $PSScriptRoot 'cases.tsv'
$cases = Import-Csv -LiteralPath $casePath -Delimiter "`t" -Encoding UTF8

function Write-Report($Name, $Data) {
    $json = $Data | ConvertTo-Json -Depth 12
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot $Name), $json, [Text.UTF8Encoding]::new($false))
}

function New-Fixture($Case, $Client) {
    $bytes = $Client.DownloadData("$Api/images/$($Case.image_id)")
    $stream = [IO.MemoryStream]::new($bytes, $false)
    $source = [Drawing.Image]::FromStream($stream)
    $canvas = [Drawing.Bitmap]::new(600, 620)
    $draw = [Drawing.Graphics]::FromImage($canvas)
    try {
        $draw.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $draw.Clear([Drawing.Color]::WhiteSmoke)
        $frame = [Drawing.Rectangle]::new(0, 0, $source.Width, $source.Height)
        $output = [Drawing.Rectangle]::new(10, 10, 580, 600)
        if ($Case.group -eq 'crop') {
            $frame.Inflate((-0.08 * $source.Width), (-0.08 * $source.Height))
        } elseif ($Case.group -eq 'background') {
            $draw.Clear([Drawing.Color]::SlateGray)
            $draw.FillRectangle([Drawing.Brushes]::BurlyWood, 0, 400, 600, 220)
            $draw.FillRectangle([Drawing.Brushes]::LightSlateGray, 0, 120, 600, 60)
            $draw.FillEllipse([Drawing.Brushes]::OliveDrab, 0, 190, 190, 220)
            $draw.FillEllipse([Drawing.Brushes]::RosyBrown, 460, 70, 140, 280)
            $output = [Drawing.Rectangle]::new(145, 80, 310, 455)
        } else {
            $output = [Drawing.Rectangle]::new(110, 125, 380, 370)
        }
        $scale = [Math]::Min($output.Width / $frame.Width, $output.Height / $frame.Height)
        $width = [int]($frame.Width * $scale)
        $height = [int]($frame.Height * $scale)
        $left = [int]($output.X + ($output.Width - $width) / 2)
        $top = [int]($output.Y + ($output.Height - $height) / 2)
        $destination = [Drawing.Rectangle]::new($left, $top, $width, $height)
        $draw.DrawImage($source, $destination, $frame, [Drawing.GraphicsUnit]::Pixel)
        $canvas.Save((Join-Path $FixtureDirectory "$($Case.case_id).jpg"), [Drawing.Imaging.ImageFormat]::Jpeg)
    } finally {
        $draw.Dispose()
        $canvas.Dispose()
        $source.Dispose()
        $stream.Dispose()
    }
}

if ($Mode -eq 'prepare') {
    Add-Type -AssemblyName System.Drawing
    $null = New-Item -ItemType Directory -Path $FixtureDirectory -Force
    $client = [Net.WebClient]::new()
    try { foreach ($case in $cases) { New-Fixture $case $client } }
    finally { $client.Dispose() }
    return
}

function Search-Image($Path) {
    $reply = & curl.exe --silent --show-error --fail --max-time 30 --write-out '\n%{time_total}' `
        --form "image=@$Path;type=image/jpeg" "$Api/search/image?limit=100&page=1&pageSize=10"
    if ($LASTEXITCODE -ne 0) { throw "Image search failed for $Path" }
    $body = ($reply[0..($reply.Count - 2)] -join "`n") | ConvertFrom-Json
    if ($null -eq $body.data) { throw "Missing response data for $Path" }
    [ordered]@{
        elapsed_ms = [Math]::Round(1000 * [double]::Parse($reply[-1], [Globalization.CultureInfo]::InvariantCulture), 2)
        ids = @($body.data.results | ForEach-Object { [int]$_.imageId })
    }
}

if ($Mode -in 'baseline', 'v2') {
    $startedAt = [DateTimeOffset]::UtcNow.ToString('o')
    $null = Search-Image (Join-Path $FixtureDirectory "$($cases[0].case_id).jpg")
    $null = Search-Image (Join-Path $FixtureDirectory "$($cases[-1].case_id).jpg")
    $results = @(foreach ($case in $cases) {
        $path = Join-Path $FixtureDirectory "$($case.case_id).jpg"
        $response = Search-Image $path
        $rank = [Array]::IndexOf($response.ids, [int]$case.image_id) + 1
        Write-Host "$Mode $($case.case_id) rank=$rank $($response.elapsed_ms) ms"
        [ordered]@{
            case_id = $case.case_id; group = $case.group; expected_image_id = [int]$case.image_id
            fixture_sha256 = (Get-FileHash -LiteralPath $path).Hash.ToLowerInvariant()
            target_rank = $rank; elapsed_ms = $response.elapsed_ms; ranked_ids = $response.ids
        }
    })
    Write-Report "$Mode.json" ([ordered]@{
        mode = $Mode; started_at = $startedAt
        cases_sha256 = (Get-FileHash -LiteralPath $casePath).Hash.ToLowerInvariant()
        rows = $results
    })
    return
}

function Summarize($Rows) {
    $n = $Rows.Count
    $durations = @($Rows.elapsed_ms | Sort-Object)
    [ordered]@{
        queries = $n
        recall_at_1 = @($Rows | Where-Object target_rank -eq 1).Count / $n
        recall_at_5 = @($Rows | Where-Object { $_.target_rank -in (1..5) }).Count / $n
        recall_at_10 = @($Rows | Where-Object target_rank -gt 0).Count / $n
        p50_ms = $durations[[int][Math]::Ceiling($n * 0.5) - 1]
        p95_ms = $durations[[int][Math]::Ceiling($n * 0.95) - 1]
    }
}

$baselineCapture = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'baseline.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$v2Capture = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'v2.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$caseHash = (Get-FileHash -LiteralPath $casePath).Hash.ToLowerInvariant()
if ($baselineCapture.cases_sha256 -ne $caseHash -or $v2Capture.cases_sha256 -ne $caseHash) {
    throw 'Case manifest changed after capture'
}
$baseline = $baselineCapture.rows
$v2 = $v2Capture.rows
if ($baseline.Count -ne $cases.Count -or $v2.Count -ne $cases.Count) { throw 'Missing benchmark results' }
for ($i = 0; $i -lt $cases.Count; $i++) {
    if ($baseline[$i].case_id -ne $cases[$i].case_id -or $v2[$i].case_id -ne $cases[$i].case_id -or
        $baseline[$i].fixture_sha256 -ne $v2[$i].fixture_sha256 -or
        $baseline[$i].expected_image_id -ne $v2[$i].expected_image_id) {
        throw "Mismatched fixtures or labels at row $i"
    }
}
$summary = [ordered]@{
    protocol = 'Comparison on transformed images from the same catalog, with labeled original image IDs.'
    cases_sha256 = $caseHash
    baseline = (Summarize $baseline)
    v2 = (Summarize $v2)
}
$summary.groups = [ordered]@{}
foreach ($group in ($cases.group | Select-Object -Unique)) {
    $summary.groups[$group] = [ordered]@{
        baseline = (Summarize @($baseline | Where-Object group -eq $group))
        v2 = (Summarize @($v2 | Where-Object group -eq $group))
    }
}
Write-Report 'summary.json' $summary
$summary | ConvertTo-Json -Depth 8
