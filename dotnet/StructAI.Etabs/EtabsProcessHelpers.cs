using System.Diagnostics;
using System.Text.RegularExpressions;
using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

internal sealed class EtabsSessionMapping
{
    public Dictionary<string, string> PatMap { get; } = new(StringComparer.OrdinalIgnoreCase);
    public Dictionary<string, string> NodeToEtabs { get; } = new(StringComparer.Ordinal);
    public Dictionary<string, string> MemberToEtabs { get; } = new(StringComparer.Ordinal);
    public HashSet<string> ReversedMembers { get; } = new(StringComparer.Ordinal);
    public Dictionary<string, string> AreaToEtabs { get; } = new(StringComparer.Ordinal);
    public List<string> ModalCases { get; } = new();
    public List<string> BucklingCases { get; } = new();
}

internal static class EtabsProcessHelpers
{
    internal const string StageRoot = @"C:\Temp\structai_run";

    internal static void CopyEdbWithSidecars(string sourceEdbPath, string stageEdbPath)
    {
        string? dstDir = Path.GetDirectoryName(stageEdbPath);
        if (!string.IsNullOrEmpty(dstDir))
        {
            Directory.CreateDirectory(dstDir);
        }
        if (!string.Equals(Path.GetFullPath(sourceEdbPath), Path.GetFullPath(stageEdbPath), StringComparison.OrdinalIgnoreCase))
        {
            File.Copy(sourceEdbPath, stageEdbPath, overwrite: true);
        }
        string? srcDir = Path.GetDirectoryName(sourceEdbPath);
        if (string.IsNullOrEmpty(srcDir) || string.IsNullOrEmpty(dstDir))
        {
            return;
        }

        string srcStem = Path.GetFileNameWithoutExtension(sourceEdbPath);
        string dstStem = Path.GetFileNameWithoutExtension(stageEdbPath);
        foreach (string sidecar in Directory.GetFiles(srcDir, $"{srcStem}.*"))
        {
            string ext = Path.GetExtension(sidecar);
            if (ext.Equals(".edb", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }
            string destSidecar = Path.Combine(dstDir, $"{dstStem}{ext}");
            if (string.Equals(Path.GetFullPath(sidecar), Path.GetFullPath(destSidecar), StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }
            try
            {
                File.Copy(sidecar, destSidecar, overwrite: true);
            }
            catch
            {
                // Ignore transient locks on secondary solver scratch sidecars.
            }
        }
    }

    internal static bool AreAllCasesFinished(cSapModel sap)
    {
        int n = 0;
        string[] caseNames = Array.Empty<string>();
        int[] statuses = Array.Empty<int>();
        if (sap.Analyze.GetCaseStatus(ref n, ref caseNames, ref statuses) != 0 || n == 0)
        {
            return false;
        }
        return statuses.Take(n).All(s => s == 4);
    }

    internal static Dictionary<string, List<string>> BuildReverseMap(Dictionary<string, string> usmToEtabs)
    {
        var reverse = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        foreach (KeyValuePair<string, string> kv in usmToEtabs)
        {
            if (!reverse.TryGetValue(kv.Value, out List<string>? ids))
            {
                ids = new List<string>(1);
                reverse[kv.Value] = ids;
            }
            ids.Add(kv.Key);
        }
        return reverse;
    }

    internal static string MapOutputCase(string etabsCase, Dictionary<string, string> etabsToUsm)
        => etabsToUsm.TryGetValue(etabsCase, out string? mapped) ? mapped : etabsCase;

    internal static int MapLoadDirection(string direction)
    {
        return direction.Trim().ToLowerInvariant() switch
        {
            "gravity" => 10,
            "local_1" or "local1" => 1,
            "local_2" or "local2" => 2,
            "local_3" or "local3" => 3,
            "global_x" or "x" => 4,
            "global_y" or "y" => 5,
            "global_z" or "z" => 6,
            _ => 10,
        };
    }

    internal static (long, long, long) Quantize(double x, double y, double z)
        => ((long)Math.Round(x * 1000.0), (long)Math.Round(y * 1000.0), (long)Math.Round(z * 1000.0));

    internal static string SanitizeAsciiName(string input)
    {
        string cleaned = Regex.Replace(input, @"[^A-Za-z0-9_\-]", "_").Trim('_');
        return string.IsNullOrEmpty(cleaned) ? "structai_model" : cleaned;
    }

    internal static void EnsureWindows()
    {
        if (!OperatingSystem.IsWindows())
        {
            throw new PlatformNotSupportedException("ETABS OAPI requires Windows.");
        }
    }

    internal static void CopyFileToDestination(string sourcePath, string destPath)
    {
        string? destDir = Path.GetDirectoryName(destPath);
        if (!string.IsNullOrEmpty(destDir))
        {
            Directory.CreateDirectory(destDir);
        }
        File.Copy(sourcePath, destPath, overwrite: true);
    }

    internal static void CheckRet(int ret, string apiCall)
    {
        if (ret != 0)
        {
            throw new InvalidOperationException($"ETABS OAPI call '{apiCall}' failed with return code {ret}.");
        }
    }

    internal static UsmModel CloneWithResults(UsmModel model, UsmResults results)
    {
        return new UsmModel
        {
            Meta = model.Meta,
            Materials = model.Materials,
            Sections = model.Sections,
            Nodes = model.Nodes,
            Members = model.Members,
            Areas = model.Areas,
            LoadPatterns = model.LoadPatterns,
            Loads = model.Loads,
            Combinations = model.Combinations,
            AnalysisOptions = model.AnalysisOptions,
            Results = results,
        };
    }

    internal static void TryDeleteDirectory(string path)
    {
        try
        {
            if (Directory.Exists(path))
            {
                Directory.Delete(path, recursive: true);
            }
        }
        catch
        {
            // Ignore cleanup locks on transient staging files.
        }
    }

    internal static HashSet<int> GetEtabsPids()
    {
        return Process.GetProcesses()
            .Where(p => p.ProcessName.StartsWith("ETABS", StringComparison.OrdinalIgnoreCase))
            .Select(p => p.Id)
            .ToHashSet();
    }

    internal static void WaitForProcessesToExit(IEnumerable<int> pids, int timeoutMs)
    {
        foreach (int pid in pids)
        {
            try
            {
                using Process proc = Process.GetProcessById(pid);
                proc.WaitForExit(timeoutMs);
            }
            catch
            {
                // Process already exited.
            }
        }
    }

    internal static bool RunWithAllSelected(cSapModel sap, Func<bool> action)
    {
        try
        {
            sap.SelectObj.ClearSelection();
            if (sap.SelectObj.All(false) != 0)
            {
                return false;
            }
            return action();
        }
        finally
        {
            try
            {
                sap.SelectObj.ClearSelection();
            }
            catch
            {
                // Ignore selection cleanup errors.
            }
        }
    }
}
