@echo off
rem Measures how quick speech recognition is on this computer, for the time estimates of Audiothecary.
rem It downloads up to 2 GB into a folder of its own, and removes that at the end. Nothing is installed, and nothing is sent.
rem The result is a small file next to this one. It only has the hardware and the speeds in it.
setlocal
title Speed test for Audiothecary
set "MEASURE_ME=%~f0"
set "MEASURE_HERE=%~dp0"
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" if not defined PROCESSOR_ARCHITEW6432 goto old
powershell -NoProfile -Command "exit [int]($PSVersionTable.PSVersion.Major -lt 5)" >nul 2>nul || goto old
echo This measures how quick speech recognition is on this computer.
echo It downloads up to 2 GB and takes 10 to 60 minutes. Both are less on a slow computer without a graphics card for it.
echo Please plug in the charger. You can stop with Ctrl+C and start this again, and it keeps what was downloaded.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:MEASURE_ME); $p = Join-Path $env:TEMP 'audiothecary-speed-test.ps1'; [IO.File]::WriteAllText($p, $t.Substring($t.IndexOf('# ----' + ' the measurement') )); try { & $p } catch { Write-Host ''; Write-Host ('It stopped: ' + $_.Exception.Message); Write-Host $_.InvocationInfo.PositionMessage } finally { Remove-Item $p }"
echo.
pause
exit /b
:old
echo This needs a 64-bit Windows 10 or newer, or Windows PowerShell 5.1. It does not work on this computer.
echo The speech recognition of Audiothecary needs a 64-bit Windows too.
pause
exit /b

# ---- the measurement
# Measures how quick speech recognition is on this computer. It writes one small file with the hardware and the speeds.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072 } catch {}
$here = $env:MEASURE_HERE
$work = Join-Path $env:LOCALAPPDATA 'audiothecary-speed-test'
$null = New-Item -ItemType Directory -Force $work
$clock = [Diagnostics.Stopwatch]::StartNew()
$limit = 30 * 60        # seconds, without the downloads
$paused = 0.0
$result = [ordered]@{ version = 1; steps = @(); notes = @() }

function Say($text) { Write-Host $text }
function Note($text) { $script:result.notes += "$text"; Say "  $text" }
function Spent { $script:clock.Elapsed.TotalSeconds - $script:paused }
function Ask($what) { try { & $what } catch { $null } }

# ---- what this computer is

Say 'Looking at the hardware...'
$cpu = @(Ask { Get-CimInstance Win32_Processor })[0]
$logical = [Environment]::ProcessorCount
$cores = if ($cpu -and $cpu.NumberOfCores) { [int]$cpu.NumberOfCores } else { $logical }
$result.processor = [ordered]@{ name = "$($cpu.Name)".Trim(); cores = $cores; threads = $logical; mhz = $cpu.MaxClockSpeed; l2 = $cpu.L2CacheSize; l3 = $cpu.L3CacheSize }
$sticks = @(Ask { Get-CimInstance Win32_PhysicalMemory })
$result.memory = [ordered]@{ gb = [math]::Round((Ask { (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory }) / 1GB, 1); sticks = @($sticks | Where-Object { $_ }).Count; mhz = @($sticks | Where-Object { $_ } | ForEach-Object { $_.ConfiguredClockSpeed }) }
$result.windows = "$(Ask { (Get-CimInstance Win32_OperatingSystem).Version })"
$result.cards = @(Ask { Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name)" } })
$result.winsat = Ask { $w = Get-CimInstance Win32_WinSAT; [ordered]@{ cpu = $w.CPUScore; memory = $w.MemoryScore; graphics = $w.GraphicsScore; d3d = $w.D3DScore } }
$battery = @(Ask { Get-CimInstance Win32_Battery } | Where-Object { $_ })
$result.battery = if ($battery.Count) { if ($battery[0].BatteryStatus -eq 1) { 'on battery' } else { 'plugged in' } } else { 'none' }
$plan = Ask { powercfg /getactivescheme | Select-Object -First 1 }
$result.power_plan = if ("$plan" -match '\(([^)]*)\)') { $Matches[1] } else { '' }
$code = @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class Facts {
    [DllImport("kernel32.dll")] public static extern bool IsProcessorFeaturePresent(uint one);
    [DllImport("nvcuda.dll")] static extern int cuInit(uint flags);
    [DllImport("nvcuda.dll")] static extern int cuDriverGetVersion(out int version);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetCount(out int count);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGet(out int device, int place);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetName(StringBuilder name, int size, int device);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetAttribute(out int value, int which, int device);
    public static string Nvidia() {
        int version, count, device;
        if (cuInit(0) != 0 || cuDriverGetVersion(out version) != 0 || cuDeviceGetCount(out count) != 0) return "no CUDA";
        string found = "driver " + version;
        for (int place = 0; place < count; place++) {
            StringBuilder name = new StringBuilder(200);
            cuDeviceGet(out device, place);
            cuDeviceGetName(name, 200, device);
            found += "; " + name;
            foreach (int which in new int[] { 13, 16, 36, 37, 75, 76 }) {   // clock, units, memory clock, memory width, generation
                int value;
                found += " " + which + "=" + (cuDeviceGetAttribute(out value, which, device) == 0 ? value : -1);
            }
        }
        return found;
    }
}
'@
$facts = $false
try { Add-Type -TypeDefinition $code; $facts = $true } catch { Note 'The details of the processor could not be read.' }
if ($facts) {
    $result.processor.avx2 = Ask { [Facts]::IsProcessorFeaturePresent(40) }
    $result.processor.avx512 = Ask { [Facts]::IsProcessorFeaturePresent(41) }
    $result.processor.avx = Ask { [Facts]::IsProcessorFeaturePresent(39) }
}
$nvidia = Test-Path "$env:SystemRoot\System32\nvcuda.dll"
if ($nvidia -and $facts) { $result.nvidia = Ask { [Facts]::Nvidia() } }
Say "  $($result.processor.name), $cores cores, $logical threads, $($result.memory.gb) GB of memory"
foreach ($card in $result.cards) { Say "  $card" }
if ($result.battery -eq 'on battery') {
    Say ''
    Say 'This laptop runs on its battery, and that makes it slower. Please plug it in.'
    $null = Read-Host 'Press Enter to go on'
    $again = @(Ask { Get-CimInstance Win32_Battery } | Where-Object { $_ })
    if ($again.Count -and $again[0].BatteryStatus -ne 1) { $result.battery = 'plugged in' }
}
$name = ("$($result.processor.name)" -replace '\(R\)|\(TM\)|CPU|Processor|with .*', '' -replace '@.*', '' -replace '[^A-Za-z0-9]+', '-').Trim('-')
if (-not $name) { $name = 'computer' }
$target = Join-Path $here "speed-$name.json"
function Save {
    $text = $script:result | ConvertTo-Json -Depth 8 -Compress
    try { [IO.File]::WriteAllText($script:target, $text) }
    catch {
        $script:target = Join-Path ([Environment]::GetFolderPath('Desktop')) "speed-$name.json"
        [IO.File]::WriteAllText($script:target, $text)
    }
}
Save

# ---- downloads and programs

function Get-File($address, $name, $kind, $check, $mb) {
    $file = Join-Path $work $name
    if (Test-Path $file) { return $file }
    Say "  Downloading $name, $mb MB..."
    $began = $clock.Elapsed.TotalSeconds
    try {
        (New-Object Net.WebClient).DownloadFile($address, "$file.part")
        if ((Get-FileHash "$file.part" -Algorithm $kind).Hash -ne $check) { throw 'It is not the right file.' }
        Move-Item -Force "$file.part" $file
        return $file
    } catch {
        Note "$name could not be downloaded: $($_.Exception.GetBaseException().Message)"
        return $null
    } finally { $script:paused += $clock.Elapsed.TotalSeconds - $began }
}
function Get-Program($address, $name, $check, $mb, $exe = 'whisper-cli.exe') {
    $folder = Join-Path $work $name
    if (-not (Test-Path $folder)) {
        $zip = Get-File $address "$name.zip" 'SHA256' $check $mb
        if (-not $zip) { return $null }
        $began = $clock.Elapsed.TotalSeconds
        Expand-Archive $zip "$folder-new" -Force
        Move-Item "$folder-new" $folder
        Remove-Item $zip
        $script:paused += $clock.Elapsed.TotalSeconds - $began
    }
    $found = @(Get-ChildItem $folder -Recurse -Filter $exe)
    if ($found.Count) { $found[0].FullName } else { $null }
}
$models = [ordered]@{
    'tiny' = @('ggml-tiny.en-q5_1.bin', 'SHA1', '3fb92ec865cbbc769f08137f22470d6b66e071b6', 31, 0.7, 'tiny.en')
    'base' = @('ggml-base.en-q5_1.bin', 'SHA1', 'd26d7ce5a1b6e57bea5d0431b9c20ae49423c94a', 57, 1, 'base.en')
    'small' = @('ggml-small.en-q5_1.bin', 'SHA1', '20f54878d608f94e4a8ee3ae56016571d47cba34', 181, 3, 'small.en')
    'parakeet' = @('ggml-parakeet-tdt-0.6b-v3-q4_k.bin', 'SHA256', '8b205b8b39c6535e153de6fb11c51db46125d45c4f16ba496fe41a0fe71b885e', 396, 0.65, '')
    'turbo' = @('ggml-large-v3-turbo-q5_0.bin', 'SHA1', 'e050f7970618a659205450ad97eb95a18d69c9ee', 547, 10.7, 'large.v3.turbo')
}
function Get-Model($model) {
    $m = $models[$model]
    $from = if ($model -eq 'parakeet') { 'ggml-org/parakeet-GGUF' } else { 'ggerganov/whisper.cpp' }
    Get-File "https://huggingface.co/$from/resolve/main/$($m[0])" $m[0] $m[1] $m[2] $m[3]
}

# ---- the sound: the example that comes with whisper.cpp, cut in pieces

$jfk = Get-File 'https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.9.2/samples/jfk.wav' 'jfk.wav' 'SHA256' '59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e' 1
$program = Get-Program 'https://github.com/ggml-org/whisper.cpp/releases/download/v1.9.2/whisper-bin-x64.zip' 'program' '49dcc16de826f20bd53d44f947a1ae49dfa81f86cad67a64d80820cb192d674a' 8
if (-not $jfk -or -not $program) { throw 'The first files could not be downloaded. Is there an internet connection?' }
$bytes = [IO.File]::ReadAllBytes($jfk)
$speech = New-Object byte[] (11 * 32000 * 4)
for ($n = 0; $n -lt 4; $n++) { [Array]::Copy($bytes, $bytes.Length - 11 * 32000, $speech, $n * 11 * 32000, 11 * 32000) }
function Piece($file, $start, $seconds) {
    $size = [int]($seconds * 32000)
    $writer = New-Object IO.BinaryWriter ([IO.File]::Create($file))
    $ascii = [Text.Encoding]::ASCII
    $writer.Write($ascii.GetBytes('RIFF')); $writer.Write([int](36 + $size)); $writer.Write($ascii.GetBytes('WAVEfmt '))
    $writer.Write([int]16); $writer.Write([int16]1); $writer.Write([int16]1); $writer.Write([int]16000); $writer.Write([int]32000)
    $writer.Write([int16]2); $writer.Write([int16]16); $writer.Write($ascii.GetBytes('data')); $writer.Write($size)
    $writer.Write($speech, [int]($start * 16000) * 2, $size)
    $writer.Close()
}
for ($n = 0; $n -lt 12; $n++) {
    Piece (Join-Path $work "8-$n.wav") ($n * 0.5) 8.4
    Piece (Join-Path $work "28-$n.wav") ($n * 0.5) 28.4
}

# ---- one step

function Run($exe, $given, $wait, $variables = @{}) {
    $out = Join-Path $work 'out.txt'; $err = Join-Path $work 'err.txt'
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = Join-Path $env:SystemRoot 'System32\cmd.exe'
    $start.Arguments = "/d /s /c `"`"$exe`" $given > `"$out`" 2> `"$err`"`""
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    foreach ($key in $variables.Keys) { $start.EnvironmentVariables[$key] = $variables[$key] }
    $began = [Diagnostics.Stopwatch]::StartNew()
    $process = [Diagnostics.Process]::Start($start)
    $ended = $process.WaitForExit([int]($wait * 1000))
    if (-not $ended) {
        try { $null = & taskkill.exe /T /F /PID $process.Id } catch {}
        $null = $process.WaitForExit(20000)
    }
    $took = $began.Elapsed.TotalSeconds
    Start-Sleep -Milliseconds 200
    $said = "$(Get-Content -Raw $err -ErrorAction SilentlyContinue)`n$(Get-Content -Raw $out -ErrorAction SilentlyContinue)"
    @{ seconds = [math]::Round($took, 2); code = $process.ExitCode; ended = $ended; said = $said }
}
# Lines that say what does the work, and what it took. Nothing of the paths on this computer goes into the result.
function Facts-In($said) {
    $found = [ordered]@{}
    foreach ($line in $said -split "`r?`n") {
        if ($line -notmatch 'time =|system_info|ggml_vulkan: \d|ggml_cuda|using \w+ backend|using device|Device \d|CUDA|backend from|ASSERT|error|failed') { continue }
        $line = ($line -replace '[A-Za-z]:[\\/].*[\\/]', '').Trim()
        # Parakeet says its times after every piece, and only the last ones are for all of them.
        $key = if ($line -match '^(.*?time) =') { $Matches[1] -replace '\s+', ' ' } else { $line }
        $found[$key] = $line
    }
    @($found.Values | Select-Object -First 40)
}
function Step($exe, $where, $model, $threads, $length, $places, $wait, $variables = @{}) {
    $m = $models[$model]
    if ($model -eq 'parakeet') {
        $exe = Join-Path (Split-Path $exe) 'parakeet-cli.exe'
        if (-not (Test-Path $exe)) { Note "There is no program for parakeet on $where."; return $null }
    }
    $file = Join-Path $work $m[0]
    $given = "-m `"$file`" -otxt -t $threads"
    if ($model -eq 'parakeet') { $given += ' -ps' }
    else {
        $given += ' -l en'
        if ($where -eq 'processor' -and $length -eq 8) { $given += ' -ac 768' }
    }
    if ($where -eq 'processor') { $given += ' -ng' }
    for ($n = 0; $n -lt $places; $n++) {
        $given += " -f `"$work\$length-$n.wav`""
        if ($model -ne 'parakeet') { $given += " -of `"$work\$length-$n`"" }
    }
    if ($model -ne 'parakeet') { $given += " -ojf -dtw $($m[5]) -nfa" }
    $got = Run $exe $given $wait $variables
    $step = [ordered]@{ where = $where; model = $model; threads = $threads; length = $length; places = $places; seconds = $got.seconds; code = ('0x{0:X8}' -f $got.code); ended = $got.ended; facts = @(Facts-In $got.said) }
    $script:result.steps += $step
    Save
    $worked = $got.ended -and $got.code -eq 0
    Say ('  [{6:0} min] {0}, {1}, {2} at once, {3} x {4} s: {5}' -f $where, $model, $threads, $places, $length, $(if ($worked) { "$($got.seconds) s" } elseif ($got.ended) { "failed, $($step.code)" } else { 'too slow, stopped' }), $clock.Elapsed.TotalMinutes)
    if ($got.code -eq -1073741515) { Say '  It needs the Microsoft Visual C++ Redistributable: https://aka.ms/vs/17/release/vc_redist.x64.exe'; Say '  Please install that and start this file again.' }
    if ($worked) { $got.seconds } else { $null }
}
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'      # as in the app, and what it starts gets the same

# ---- the processor

$small = [math]::Min([math]::Max(1, $logical - 1), [math]::Max(8, [math]::Floor($logical / 2)))      # as in the app
$large = [math]::Max(1, $logical - 1)
$each = 0.0         # seconds for the work 1, as far as it is known
Say ''
Say 'Measuring the processor. Please do not use the computer meanwhile.'
$models.Keys | ForEach-Object { $_ } | ForEach-Object {
    $model = $_
    $effort = $models[$model][4]
    $guess = $each * $effort        # seconds for one place
    if ($guess * 3 -gt 240) { Note "$model was left out on the processor, because it would take too long."; return }
    if ((Spent) -gt $limit) { Note "$model was left out, because the time is up."; return }
    if (-not (Get-Model $model)) { return }
    $places = if (-not $guess) { 12 } else { [math]::Max(3, [math]::Min(12, [math]::Floor(60 / $guess))) }
    $threads = if ($effort -ge 5) { $large } else { $small }
    $one = Step $program 'processor' $model $threads 8 1 400
    if ($null -eq $one) { return }
    $all = Step $program 'processor' $model $threads 8 $places 900
    if ($null -eq $all) { return }
    $pace = [math]::Max(0.01, ($all - $one) / ($places - 1))
    if ($model -ne 'parakeet') { $script:each = [math]::Max($each, $pace / $effort) }
    if ($model -in 'small', 'parakeet', 'turbo') {
        if ($pace * 8 -lt 200) { $null = Step $program 'processor' $model $threads 28 2 400 }
        $some = [math]::Max(2, [math]::Min(6, [math]::Floor(30 / $pace)))
        foreach ($count in @(1, 2, 4, 6, 8, $cores, 16, $large, $logical | Where-Object { $_ -le $logical } | Sort-Object -Unique)) {
            if ($count -eq 1 -and $pace * $threads -gt 60) { continue }
            if ((Spent) -gt $limit) { break }
            $null = Step $program 'processor' $model $count 8 $some 300
        }
    }
}
# The same as at the start, to see whether the computer gets slower when it is warm.
if ($each -and $each * 3 * 12 -lt 200) { $null = Step $program 'processor' 'small' $small 8 12 400 }
$bench = Join-Path (Split-Path $program) 'whisper-bench.exe'
if (Test-Path $bench) {
    Say '  A short calculation without a model...'
    $got = Run $bench "-w 2 -t $cores" 90
    $result.calculation = [ordered]@{ threads = $cores; seconds = $got.seconds; ended = $got.ended; code = ('0x{0:X8}' -f $got.code); lines = @($got.said -split "`r?`n" | Where-Object { $_ -match 'GFLOPS' } | ForEach-Object { $_.Trim() }) }
    Save
}

# ---- the graphics cards

function Card-Steps($exe, $where, $variables) {
    Say '  The first start prepares the card.'
    $null = Step $exe $where 'base' 4 8 1 180 $variables       # the first start prepares the card, which takes longer
    $quick = $true
    foreach ($model in 'base', 'small', 'parakeet', 'turbo') {
        if (-not $quick -or (Spent) -gt 1.5 * $limit) { Note "$model was left out on $where."; continue }
        if (-not (Get-Model $model)) { continue }
        $one = Step $exe $where $model 4 8 1 180 $variables
        if ($null -eq $one) { continue }
        $all = Step $exe $where $model 4 8 12 400 $variables
        $quick = $null -ne $all -and $all -lt 200
        if ($quick -and $model -ne 'base') { $null = Step $exe $where $model 4 28 4 300 $variables }
    }
}
if (Test-Path "$env:SystemRoot\System32\vulkan-1.dll") {
    Say ''
    Say 'Measuring the graphics card with Vulkan.'
    $vulkan = Join-Path $work 'program-vulkan'
    if (-not (Test-Path (Join-Path $vulkan 'ready'))) {
        $zip = Get-File 'https://github.com/ggml-org/llama.cpp/releases/download/b10259/llama-b10259-bin-win-vulkan-x64.zip' 'vulkan.zip' 'SHA256' 'c70f45e43742ce21e1f58cb3b616ced02468f3bffb3fd029e6c5bfb2589d7959' 33
        if ($zip) {
            Copy-Item (Split-Path $program) $vulkan -Recurse -Force
            Expand-Archive $zip (Join-Path $work 'vulkan-new') -Force
            Copy-Item (Get-ChildItem (Join-Path $work 'vulkan-new') -Recurse -Filter 'ggml-vulkan.dll')[0].FullName $vulkan
            Remove-Item (Join-Path $work 'vulkan-new') -Recurse; Remove-Item $zip
            $null = New-Item -ItemType File (Join-Path $vulkan 'ready')
        }
    }
    $exe = Join-Path $vulkan 'whisper-cli.exe'
    if ((Test-Path $exe) -and (Get-Model 'base')) {
        $null = Step $exe 'vulkan all' 'base' 4 8 1 180
        $count = 0
        foreach ($line in $result.steps[-1].facts) { if ($line -match 'ggml_vulkan: (\d+) = ') { $count = [math]::Max($count, 1 + [int]$Matches[1]) } }
        if (-not $count) { Note 'No graphics card that works with Vulkan was found.' }
        for ($place = 0; $place -lt $count; $place++) { Card-Steps $exe "vulkan $place" @{ GGML_VK_VISIBLE_DEVICES = "$place" } }
    }
} else { Note 'There is no Vulkan here.' }
if ($nvidia) {
    Say ''
    Say 'Measuring the NVIDIA card with CUDA.'
    $cuda = Get-Program 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-win-cuda-12.4.0-x64.zip' 'program-gpu' '34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039' 702
    # Not every copy of it has the program for Parakeet. It is the same as in the one for the processor.
    if ($cuda -and -not (Test-Path (Join-Path (Split-Path $cuda) 'parakeet-cli.exe'))) {
        $other = Get-Program 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip' 'program-parakeet' 'ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b' 9 'parakeet-cli.exe'
        if ($other) { foreach ($file in 'parakeet.dll', 'parakeet-cli.exe') { Copy-Item (Join-Path (Split-Path $other) $file) (Split-Path $cuda) } }
    }
    if ($cuda -and (Get-Model 'base')) { Card-Steps $cuda 'cuda' @{} }
}
$result.minutes = [math]::Round($clock.Elapsed.TotalMinutes, 1)
$result.complete = $true
Save
try { Remove-Item $work -Recurse -Force } catch { Say "You can delete the folder $work." }
Say ''
Say 'Done. Please send this file back:'
Say "  $target"
