param(
    [int]$Hours = 0,
    [int]$MaxEvents = 5
)
$filter = @{ LogName = 'Application'; ProviderName = 'Application Error' }
if ($Hours -gt 0) {
    $filter['StartTime'] = (Get-Date).AddHours(-$Hours)
}
Get-WinEvent -FilterHashtable $filter -MaxEvents $MaxEvents -ErrorAction SilentlyContinue |
    Select-Object TimeCreated, Message |
    Format-List
