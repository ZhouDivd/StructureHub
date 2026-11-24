using System.Diagnostics;
using System.Drawing;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using StructAI.Core;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component invoking <c>structai-etabs.exe</c> to analyze a USM model in ETABS.
/// </summary>
public sealed class RunEtabsComponent : GH_Component
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    public RunEtabsComponent()
        : base(
            "StructAI Run ETABS",
            "RunETABS",
            "Run ETABS structural analysis on a USM model via structai-etabs.exe",
            "StructAI",
            "3. Model & Solve")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B303");

    protected override Bitmap Icon => IconFactory.Create("ETB", Color.FromArgb(185, 45, 50));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddGenericParameter("USM", "USM", "StructAI USM model or path to USM JSON file", GH_ParamAccess.item);
        pManager.AddBooleanParameter("Run", "Run", "Set True to execute ETABS analysis", GH_ParamAccess.item, false);
        pManager.AddTextParameter("SaveEdbPath", "SaveEdbPath", "Optional .edb path to save ETABS model", GH_ParamAccess.item, "");
        pManager.AddBooleanParameter("AssertEq", "AssertEq", "Pass --assert-equilibrium to structai-etabs", GH_ParamAccess.item, true);
        pManager.AddTextParameter("ExePath", "ExePath", "Optional explicit path to structai-etabs.exe", GH_ParamAccess.item, "");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("ResultsUSM", "ResultsUSM", "USM model populated with ETABS analysis results", GH_ParamAccess.item);
        pManager.AddNumberParameter("T1", "T1", "Fundamental modal period T1 (s)", GH_ParamAccess.item);
        pManager.AddNumberParameter("MaxDispMm", "MaxDispMm", "Maximum absolute vertical displacement |U3| (mm)", GH_ParamAccess.item);
        pManager.AddNumberParameter("BaseFz", "BaseFz", "Maximum base reaction Fz across cases (kN)", GH_ParamAccess.item);
        pManager.AddBooleanParameter("EquilibriumOK", "EquilibriumOK", "True when static equilibrium check passed", GH_ParamAccess.item);
        pManager.AddTextParameter("Summary", "Summary", "Execution summary and diagnostics", GH_ParamAccess.item);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        IGH_Goo? rawUsm = null;
        bool run = false;
        string saveEdbPath = string.Empty;
        bool assertEq = true;
        string exePathInput = string.Empty;

        DA.GetData(0, ref rawUsm);
        DA.GetData(1, ref run);
        DA.GetData(2, ref saveEdbPath);
        DA.GetData(3, ref assertEq);
        DA.GetData(4, ref exePathInput);

        if (!run)
        {
            DA.SetData(1, 0.0);
            DA.SetData(2, 0.0);
            DA.SetData(3, 0.0);
            DA.SetData(4, false);
            DA.SetData(5, "Idle (set Run=True to execute ETABS)");
            return;
        }

        if (rawUsm == null)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "No USM model or file path provided.");
            DA.SetData(4, false);
            DA.SetData(5, "Error: No USM input provided.");
            return;
        }

        string? exePath = ResolveEtabsExePath(exePathInput);
        if (string.IsNullOrEmpty(exePath))
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Could not locate structai-etabs.exe. Specify ExePath or set STRUCTAI_ETABS_EXE.");
            DA.SetData(4, false);
            DA.SetData(5, "Error: structai-etabs.exe not found.");
            return;
        }

        string workDir = Path.Combine(Path.GetTempPath(), $"structai_gh_{Guid.NewGuid():N}");
        Directory.CreateDirectory(workDir);

        try
        {
            if (!TryPrepareInputUsm(rawUsm, workDir, out string inputUsmPath, out string? inputError))
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, inputError ?? "Invalid USM input.");
                DA.SetData(4, false);
                DA.SetData(5, inputError ?? "Invalid USM input.");
                return;
            }

            string outputUsmPath = Path.Combine(workDir, "output.usm.json");
            var psi = new ProcessStartInfo
            {
                FileName = exePath,
                UseShellExecute = false,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            psi.ArgumentList.Add("run");
            psi.ArgumentList.Add(inputUsmPath);
            psi.ArgumentList.Add(outputUsmPath);
            if (!string.IsNullOrWhiteSpace(saveEdbPath))
            {
                psi.ArgumentList.Add("--edb");
                psi.ArgumentList.Add(Path.GetFullPath(saveEdbPath.Trim()));
            }
            if (assertEq)
            {
                psi.ArgumentList.Add("--assert-equilibrium");
            }
            psi.ArgumentList.Add("--json");

            using var process = new Process { StartInfo = psi };
            process.Start();
            process.StandardInput.Close();

            Task<string> stdoutTask = process.StandardOutput.ReadToEndAsync();
            Task<string> stderrTask = process.StandardError.ReadToEndAsync();
            process.WaitForExit();

            string stdout = stdoutTask.GetAwaiter().GetResult();
            string stderr = stderrTask.GetAwaiter().GetResult();

            if (process.ExitCode != 0)
            {
                string errMsg = string.IsNullOrWhiteSpace(stderr) ? stdout : stderr;
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, $"structai-etabs exited with code {process.ExitCode}: {errMsg}");
                DA.SetData(4, false);
                DA.SetData(5, $"ETABS failed (exit {process.ExitCode}): {errMsg.Trim()}");
                return;
            }

            if (!File.Exists(outputUsmPath))
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "ETABS completed without producing output USM file.");
                DA.SetData(4, false);
                DA.SetData(5, "Error: Output USM file missing.");
                return;
            }

            UsmModel resultModel = UsmSerializer.Load(outputUsmPath);
            EtabsCliSummary? cliSummary = ParseCliSummary(stdout);

            double t1 = ExtractT1(resultModel, cliSummary);
            double maxDispMm = ComputeMaxVerticalDispMm(resultModel);
            double baseFz = ComputeMaxBaseFz(resultModel, cliSummary);
            bool equilibriumOk = ResolveEquilibriumOk(resultModel, cliSummary);
            string summaryText = BuildSummaryText(resultModel, t1, maxDispMm, baseFz, equilibriumOk, cliSummary, saveEdbPath);

            DA.SetData(0, new StructAIModelGoo(resultModel));
            DA.SetData(1, t1);
            DA.SetData(2, maxDispMm);
            DA.SetData(3, baseFz);
            DA.SetData(4, equilibriumOk);
            DA.SetData(5, summaryText);
        }
        catch (Exception ex)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
            DA.SetData(4, false);
            DA.SetData(5, $"Execution error: {ex.Message}");
        }
        finally
        {
            try
            {
                if (Directory.Exists(workDir))
                {
                    Directory.Delete(workDir, recursive: true);
                }
            }
            catch
            {
                // Ignore best-effort temp cleanup failures.
            }
        }
    }

    private static bool TryPrepareInputUsm(
        IGH_Goo rawUsm,
        string workDir,
        out string inputPath,
        out string? error)
    {
        inputPath = string.Empty;
        error = null;

        if (rawUsm is StructAIModelGoo modelGoo && modelGoo.Value != null)
        {
            inputPath = Path.Combine(workDir, "input.usm.json");
            UsmSerializer.Save(modelGoo.Value, inputPath);
            return true;
        }

        if (rawUsm.CastTo(out UsmModel castModel) && castModel != null)
        {
            inputPath = Path.Combine(workDir, "input.usm.json");
            UsmSerializer.Save(castModel, inputPath);
            return true;
        }

        string? pathOrJson = null;
        if (rawUsm is GH_String ghStr)
        {
            pathOrJson = ghStr.Value;
        }
        else if (rawUsm.ScriptVariable() is string strVal)
        {
            pathOrJson = strVal;
        }
        else if (rawUsm.CastTo(out string castStr))
        {
            pathOrJson = castStr;
        }

        if (!string.IsNullOrWhiteSpace(pathOrJson))
        {
            string trimmed = pathOrJson.Trim();
            if (trimmed.StartsWith('{'))
            {
                UsmModel parsed = UsmSerializer.Deserialize(trimmed);
                inputPath = Path.Combine(workDir, "input.usm.json");
                UsmSerializer.Save(parsed, inputPath);
                return true;
            }

            string fullPath = Path.GetFullPath(trimmed);
            if (!File.Exists(fullPath))
            {
                error = $"USM file not found: {fullPath}";
                return false;
            }
            inputPath = fullPath;
            return true;
        }

        error = "USM input must be a StructAI USM object or a valid USM JSON file path.";
        return false;
    }

    private static string? ResolveEtabsExePath(string explicitPath)
    {
        if (!string.IsNullOrWhiteSpace(explicitPath))
        {
            string full = Path.GetFullPath(explicitPath.Trim());
            if (File.Exists(full))
            {
                return full;
            }
        }

        string? envPath = Environment.GetEnvironmentVariable("STRUCTAI_ETABS_EXE");
        if (!string.IsNullOrWhiteSpace(envPath) && File.Exists(envPath))
        {
            return Path.GetFullPath(envPath);
        }

        var searchRoots = new List<string>();
        string asmDir = Path.GetDirectoryName(typeof(RunEtabsComponent).Assembly.Location) ?? string.Empty;
        if (!string.IsNullOrEmpty(asmDir))
        {
            searchRoots.Add(asmDir);
        }
        if (!string.IsNullOrEmpty(AppContext.BaseDirectory))
        {
            searchRoots.Add(AppContext.BaseDirectory);
        }

        foreach (string root in searchRoots.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            var dir = new DirectoryInfo(root);
            for (int depth = 0; depth < 8 && dir != null; depth++, dir = dir.Parent)
            {
                string[] candidates =
                {
                    Path.Combine(dir.FullName, "structai-etabs.exe"),
                    Path.Combine(dir.FullName, "dotnet", "StructAI.Etabs", "bin", "Release", "net8.0-windows", "structai-etabs.exe"),
                    Path.Combine(dir.FullName, "dotnet", "StructAI.Etabs", "bin", "Debug", "net8.0-windows", "structai-etabs.exe"),
                };
                foreach (string candidate in candidates)
                {
                    if (File.Exists(candidate))
                    {
                        return candidate;
                    }
                }
            }
        }

        return null;
    }

    private static EtabsCliSummary? ParseCliSummary(string stdout)
    {
        if (string.IsNullOrWhiteSpace(stdout))
        {
            return null;
        }

        int jsonStart = stdout.IndexOf('{');
        if (jsonStart < 0)
        {
            return null;
        }

        try
        {
            return JsonSerializer.Deserialize<EtabsCliSummary>(stdout[jsonStart..], JsonOptions);
        }
        catch
        {
            return null;
        }
    }

    private static double ExtractT1(UsmModel model, EtabsCliSummary? cli)
    {
        if (cli?.Modal is { Length: > 0 })
        {
            ModalResult? first = cli.Modal.OrderBy(m => m.Mode).FirstOrDefault();
            if (first != null)
            {
                return first.PeriodS;
            }
        }

        ModalResult? modelMode1 = model.Results?.Modal.OrderBy(m => m.Mode).FirstOrDefault();
        return modelMode1?.PeriodS ?? 0.0;
    }

    private static double ComputeMaxVerticalDispMm(UsmModel model)
    {
        if (model.Results?.NodeDisplacements == null || model.Results.NodeDisplacements.Count == 0)
        {
            return 0.0;
        }

        double maxAbsMeters = 0.0;
        foreach (var caseDict in model.Results.NodeDisplacements.Values)
        {
            foreach (DisplacementResult disp in caseDict.Values)
            {
                double absU3 = Math.Abs(disp.U3);
                if (absU3 > maxAbsMeters)
                {
                    maxAbsMeters = absU3;
                }
            }
        }
        return maxAbsMeters * 1000.0;
    }

    private static double ComputeMaxBaseFz(UsmModel model, EtabsCliSummary? cli)
    {
        Dictionary<string, ReactionResult>? reactions = cli?.BaseReactions is { Count: > 0 }
            ? cli.BaseReactions
            : model.Results?.BaseReactions;

        if (reactions == null || reactions.Count == 0)
        {
            return 0.0;
        }

        return reactions.Values.Select(r => Math.Abs(r.Fz)).Max();
    }

    private static bool ResolveEquilibriumOk(UsmModel model, EtabsCliSummary? cli)
    {
        if (cli?.Equilibrium != null)
        {
            return cli.Equilibrium.AllPassed;
        }
        return model.Results != null && EquilibriumChecker.Evaluate(model).AllPassed;
    }

    private static string BuildSummaryText(
        UsmModel model,
        double t1,
        double maxDispMm,
        double baseFz,
        bool equilibriumOk,
        EtabsCliSummary? cli,
        string saveEdbPath)
    {
        var sb = new StringBuilder();
        sb.AppendLine($"Project: {model.Meta.Project}");
        sb.AppendLine($"T1 = {t1:F4} s | Max |U3| = {maxDispMm:F2} mm | Max |Base Fz| = {baseFz:F2} kN");
        sb.AppendLine($"EquilibriumOK = {equilibriumOk}");
        if (!string.IsNullOrWhiteSpace(cli?.Equilibrium?.Summary))
        {
            sb.AppendLine($"Equilibrium: {cli.Equilibrium.Summary}");
        }
        if (!string.IsNullOrWhiteSpace(saveEdbPath))
        {
            sb.AppendLine($"EDB: {Path.GetFullPath(saveEdbPath.Trim())}");
        }
        return sb.ToString().TrimEnd();
    }

    private sealed class EtabsCliSummary
    {
        [JsonPropertyName("modal")]
        public ModalResult[] Modal { get; set; } = Array.Empty<ModalResult>();

        [JsonPropertyName("base_reactions")]
        public Dictionary<string, ReactionResult> BaseReactions { get; set; } = new();

        [JsonPropertyName("equilibrium")]
        public EquilibriumSummary? Equilibrium { get; set; }
    }

    private sealed class EquilibriumSummary
    {
        [JsonPropertyName("all_passed")]
        public bool AllPassed { get; set; }

        [JsonPropertyName("summary")]
        public string Summary { get; set; } = string.Empty;
    }
}
