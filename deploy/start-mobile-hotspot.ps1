<#
    Schaltet Windows' "Mobiler Hotspot" automatisch ein, falls er noch aus
    ist - gedacht fuer einen Start bei jeder Anmeldung (siehe KIOSK_SETUP.md,
    "Mobiler Hotspot automatisch starten"), damit die lokale Vor-Ort-Galerie
    (siehe CLAUDE.md) nach einem Neustart der Box nicht erst von Hand
    eingeschaltet werden muss.

    Nutzt die Windows-Runtime-Programmierschnittstelle fuer Tethering, da es
    dafuer keinen regulaeren PowerShell-Befehl gibt. Bewusst best-effort:
    schlaegt es fehl (z.B. weil gerade keine Netzwerkverbindung als
    "Internetverbindung" erkannt wird), bricht das Skript nur mit einer
    Meldung ab, blockiert aber nie den Fotobox-Start selbst.
#>

function Await-WinRtAction($WinRtTask, $ResultType) {
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime] | Out-Null
[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime] | Out-Null

try {
    $connectionProfile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if (-not $connectionProfile) {
        Write-Warning "Keine aktive Netzwerkverbindung gefunden - Hotspot kann so nicht automatisch gestartet werden."
        exit 1
    }

    $tetheringManager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($connectionProfile)

    if ($tetheringManager.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.TetheringOperationalState]::On) {
        Write-Host "Mobiler Hotspot ist bereits aktiv."
        exit 0
    }

    $result = Await-WinRtAction $tetheringManager.StartTetheringAsync() ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])

    if ($result.Status -eq [Windows.Networking.NetworkOperators.TetheringOperationStatus]::Success) {
        Write-Host "Mobiler Hotspot erfolgreich gestartet."
    } else {
        Write-Warning "Mobiler Hotspot konnte nicht gestartet werden (Status: $($result.Status))."
    }
} catch {
    Write-Warning "Fehler beim automatischen Starten des Mobilen Hotspots: $_"
}
