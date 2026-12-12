param([string]$Path)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$storage = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$stream = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$decoder = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$bitmap = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$ocr = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$ocrResult = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation'+[char]96+'1' } |
    Select-Object -First 1

function Get-WinRtOperationResult($Operation, [Type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}

$file = Get-WinRtOperationResult ($storage::GetFileFromPathAsync($Path)) $storage
$access = Get-WinRtOperationResult ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) $stream
try {
    $decoded = Get-WinRtOperationResult ($decoder::CreateAsync($access)) $decoder
    $pixels = Get-WinRtOperationResult ($decoded.GetSoftwareBitmapAsync()) $bitmap
    try {
        $engine = $ocr::TryCreateFromUserProfileLanguages()
        if ($null -eq $engine) { throw 'No hay un paquete de idioma OCR instalado en Windows.' }
        $recognized = Get-WinRtOperationResult ($engine.RecognizeAsync($pixels)) $ocrResult
        ConvertTo-Json -InputObject $recognized.Text -Compress
    } finally { $pixels.Dispose() }
} finally { $access.Dispose() }
