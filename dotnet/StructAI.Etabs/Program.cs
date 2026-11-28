using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;
using StructAI.Core;

namespace StructAI.Etabs;

public static class Program
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    [STAThread]
    public static int Main(string[] args)
    {
        var utf8NoBom = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
        Console.InputEncoding = utf8NoBom;
        Console.OutputEncoding = utf8NoBom;
        if (args.Length == 0 || args[0] is "-h" or "--help")
        {
            PrintUsage();
            return 0;
        }

        string cmd = args[0].ToLowerInvariant();
        string[] subArgs = args.Skip(1).ToArray();
        try
        {
            return cmd switch
            {
                "sample-frame" => HandleSample(
                    subArgs,
                    "sample-frame",
                    "3-story C30 RC frame",
                    () => SampleBuilder.CreateThreeStoryRcFrame()),
                "sample-wall-frame" => HandleSample(
                    subArgs,
                    "sample-wall-frame",
                    "6-story C35/C30 shear-wall frame",
                    () => SampleBuilder.CreateSixStoryWallFrame()),
                "sample-grid" => HandleSample(
                    subArgs,
                    "sample-grid",
                    "10x10 Q355 space truss grid",
                    () => SampleBuilder.CreateTenByTenSpaceGrid()),
                "push" => HandlePush(subArgs),
                "run" => HandleRun(subArgs),
                "pull" => HandlePull(subArgs),
                _ => HandleUnknownCommand(args[0]),
            };
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Error: {ex.Message}");
            return 1;
        }
    }

    private static int HandleUnknownCommand(string command)
    {
        Console.Error.WriteLine($"Unknown subcommand: {command}");
        PrintUsage(Console.Error);
        return 2;
    }

    private static int HandleSample(
        string[] args,
        string subcommand,
        string description,
        Func<UsmModel> builder)
    {
        if (args.Length != 1 || args[0].StartsWith("--", StringComparison.Ordinal))
        {
            Console.Error.WriteLine($"Usage: structai-etabs {subcommand} <output-usm.json>");
            return 2;
        }

        string outPath = args[0];
        UsmModel model = builder();
        UsmSerializer.Save(model, outPath);
        Console.WriteLine(
            $"Saved canonical {description} USM ({model.Nodes.Count} nodes, {model.Members.Count} members, {model.Areas.Count} areas) -> {Path.GetFullPath(outPath)}");
        return 0;
    }

    private static int HandlePush(string[] args)
    {
        if (!TryParseCommandArgs(
                args,
                allowEdbFlag: true,
                allowAssertEquilibrium: false,
                out List<string> positionals,
                out string? edbPath,
                out bool keepOpen,
                out _,
                out bool jsonOutput,
                out string? error)
            || positionals.Count != 1
            || string.IsNullOrWhiteSpace(edbPath))
        {
            if (!string.IsNullOrEmpty(error))
            {
                Console.Error.WriteLine(error);
            }
            Console.Error.WriteLine("Usage: structai-etabs push <input-usm.json> --edb <out.edb> [--keep-open] [--json]");
            return 2;
        }

        string inputPath = Path.GetFullPath(positionals[0]);
        UsmModel model = UsmSerializer.Load(inputPath);
        ICsiAdapter runner = new EtabsRunner();
        string savedEdb = runner.Push(model, edbPath, keepOpen: keepOpen);

        if (jsonOutput)
        {
            var dto = new CliResultJson
            {
                Ok = true,
                Command = "push",
                InputUsm = inputPath,
                OutputUsm = null,
                Edb = savedEdb,
            };
            Console.WriteLine(JsonSerializer.Serialize(dto, JsonOptions));
        }
        else
        {
            Console.WriteLine($"Pushed USM model -> {savedEdb}");
        }
        return 0;
    }

    private static int HandleRun(string[] args)
    {
        if (!TryParseCommandArgs(
                args,
                allowEdbFlag: true,
                allowAssertEquilibrium: true,
                out List<string> positionals,
                out string? edbPath,
                out bool keepOpen,
                out bool assertEquilibrium,
                out bool jsonOutput,
                out string? error)
            || positionals.Count != 2)
        {
            if (!string.IsNullOrEmpty(error))
            {
                Console.Error.WriteLine(error);
            }
            Console.Error.WriteLine(
                "Usage: structai-etabs run <input-usm.json> <output-usm.json> [--edb <out.edb>] [--keep-open] [--assert-equilibrium] [--json]");
            return 2;
        }

        string inputPath = Path.GetFullPath(positionals[0]);
        string outputPath = Path.GetFullPath(positionals[1]);
        string? fullEdbPath = string.IsNullOrWhiteSpace(edbPath) ? null : Path.GetFullPath(edbPath);

        UsmModel model = UsmSerializer.Load(inputPath);
        ICsiAdapter runner = new EtabsRunner();
        UsmModel resultModel = runner.Run(model, saveEdbPath: fullEdbPath, keepOpen: keepOpen);
        UsmSerializer.Save(resultModel, outputPath);

        return EmitAnalysisSummary(
            command: "run",
            inputPath: inputPath,
            outputPath: outputPath,
            edbPath: fullEdbPath,
            resultModel: resultModel,
            assertEquilibrium: assertEquilibrium,
            jsonOutput: jsonOutput);
    }

    private static int HandlePull(string[] args)
    {
        if (!TryParseCommandArgs(
                args,
                allowEdbFlag: false,
                allowAssertEquilibrium: true,
                out List<string> positionals,
                out _,
                out bool keepOpen,
                out bool assertEquilibrium,
                out bool jsonOutput,
                out string? error)
            || positionals.Count != 3)
        {
            if (!string.IsNullOrEmpty(error))
            {
                Console.Error.WriteLine(error);
            }
            Console.Error.WriteLine(
                "Usage: structai-etabs pull <input-usm.json> <input.edb> <output-usm.json> [--keep-open] [--assert-equilibrium] [--json]");
            return 2;
        }

        string inputPath = Path.GetFullPath(positionals[0]);
        string edbPath = Path.GetFullPath(positionals[1]);
        string outputPath = Path.GetFullPath(positionals[2]);

        UsmModel baseModel = UsmSerializer.Load(inputPath);
        ICsiAdapter runner = new EtabsRunner();
        UsmModel resultModel = runner.Pull(baseModel, edbPath, keepOpen: keepOpen);
        UsmSerializer.Save(resultModel, outputPath);

        return EmitAnalysisSummary(
            command: "pull",
            inputPath: inputPath,
            outputPath: outputPath,
            edbPath: edbPath,
            resultModel: resultModel,
            assertEquilibrium: assertEquilibrium,
            jsonOutput: jsonOutput);
    }

    private static int EmitAnalysisSummary(
        string command,
        string inputPath,
        string outputPath,
        string? edbPath,
        UsmModel resultModel,
        bool assertEquilibrium,
        bool jsonOutput)
    {
        EquilibriumReport? equilibriumReport = null;
        if (assertEquilibrium)
        {
            equilibriumReport = EquilibriumChecker.AssertBalanced(resultModel);
        }
        else if (resultModel.Results != null)
        {
            equilibriumReport = EquilibriumChecker.Evaluate(resultModel);
        }

        if (jsonOutput)
        {
            ModalResult[] modal = resultModel.Results?.Modal.ToArray() ?? Array.Empty<ModalResult>();
            Dictionary<string, ReactionResult> baseReactions = resultModel.Results != null
                ? resultModel.Results.BaseReactions
                    .OrderBy(kv => kv.Key, StringComparer.Ordinal)
                    .ToDictionary(kv => kv.Key, kv => kv.Value, StringComparer.Ordinal)
                : new Dictionary<string, ReactionResult>(StringComparer.Ordinal);

            var dto = new CliResultJson
            {
                Ok = true,
                Command = command,
                InputUsm = inputPath,
                OutputUsm = outputPath,
                Edb = edbPath,
                Modal = modal,
                BaseReactions = baseReactions,
                Equilibrium = equilibriumReport != null ? EquilibriumReportJson.FromReport(equilibriumReport) : null,
            };
            Console.WriteLine(JsonSerializer.Serialize(dto, JsonOptions));
            return 0;
        }

        if (resultModel.Results is { } res)
        {
            string actionWord = command == "pull" ? "Pull" : "Analysis";
            Console.WriteLine($"{actionWord} complete -> {outputPath}");
            foreach (ModalResult m in res.Modal.Take(5))
            {
                Console.WriteLine($"  Mode {m.Mode}: T = {m.PeriodS:F4} s (f = {m.FrequencyHz:F4} Hz)");
            }
            foreach (KeyValuePair<string, ReactionResult> kv in res.BaseReactions.OrderBy(k => k.Key, StringComparer.Ordinal))
            {
                ReactionResult r = kv.Value;
                Console.WriteLine($"  Reaction [{kv.Key}]: FX={r.Fx:F2} kN, FY={r.Fy:F2} kN, FZ={r.Fz:F2} kN");
            }
        }
        if (equilibriumReport != null)
        {
            Console.WriteLine($"  Equilibrium: {equilibriumReport.Summary}");
        }
        return 0;
    }

    private static bool TryParseCommandArgs(
        string[] args,
        bool allowEdbFlag,
        bool allowAssertEquilibrium,
        out List<string> positionals,
        out string? edbPath,
        out bool keepOpen,
        out bool assertEquilibrium,
        out bool jsonOutput,
        out string? error)
    {
        positionals = new List<string>();
        edbPath = null;
        keepOpen = false;
        assertEquilibrium = false;
        jsonOutput = false;
        error = null;

        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            if (arg == "--edb" && allowEdbFlag)
            {
                if (i + 1 >= args.Length)
                {
                    error = "Option --edb requires a file path argument.";
                    return false;
                }
                edbPath = args[++i];
            }
            else if (arg == "--keep-open")
            {
                keepOpen = true;
            }
            else if (arg == "--assert-equilibrium" && allowAssertEquilibrium)
            {
                assertEquilibrium = true;
            }
            else if (arg == "--json")
            {
                jsonOutput = true;
            }
            else if (arg.StartsWith("--", StringComparison.Ordinal))
            {
                error = $"Unknown or unsupported option: {arg}";
                return false;
            }
            else
            {
                positionals.Add(arg);
            }
        }

        return true;
    }

    private static void PrintUsage(TextWriter? writer = null)
    {
        TextWriter target = writer ?? Console.Out;
        target.WriteLine("structai-etabs - StructAI ETABS 22 OAPI CLI");
        target.WriteLine("  sample-frame <output-usm.json>");
        target.WriteLine("  sample-wall-frame <output-usm.json>");
        target.WriteLine("  sample-grid <output-usm.json>");
        target.WriteLine("  push <input-usm.json> --edb <out.edb> [--keep-open] [--json]");
        target.WriteLine("  run <input-usm.json> <output-usm.json> [--edb <out.edb>] [--keep-open] [--assert-equilibrium] [--json]");
        target.WriteLine("  pull <input-usm.json> <input.edb> <output-usm.json> [--keep-open] [--assert-equilibrium] [--json]");
    }

    public sealed class CliResultJson
    {
        [JsonPropertyName("ok")]
        public bool Ok { get; set; }

        [JsonPropertyName("command")]
        public string Command { get; set; } = string.Empty;

        [JsonPropertyName("input_usm")]
        public string? InputUsm { get; set; }

        [JsonPropertyName("output_usm")]
        public string? OutputUsm { get; set; }

        [JsonPropertyName("edb")]
        public string? Edb { get; set; }

        [JsonPropertyName("modal")]
        public ModalResult[] Modal { get; set; } = Array.Empty<ModalResult>();

        [JsonPropertyName("base_reactions")]
        public Dictionary<string, ReactionResult> BaseReactions { get; set; } = new();

        [JsonPropertyName("equilibrium")]
        public EquilibriumReportJson? Equilibrium { get; set; }
    }

    public sealed class EquilibriumReportJson
    {
        [JsonPropertyName("all_passed")]
        public bool AllPassed { get; set; }

        [JsonPropertyName("summary")]
        public string Summary { get; set; } = string.Empty;

        [JsonPropertyName("cases")]
        public List<EquilibriumCaseReportJson> Cases { get; set; } = new();

        public static EquilibriumReportJson FromReport(EquilibriumReport report)
        {
            return new EquilibriumReportJson
            {
                AllPassed = report.AllPassed,
                Summary = report.Summary,
                Cases = report.Cases.Select(EquilibriumCaseReportJson.FromCase).ToList(),
            };
        }
    }

    public sealed class EquilibriumCaseReportJson
    {
        [JsonPropertyName("pattern_id")]
        public string PatternId { get; set; } = string.Empty;

        [JsonPropertyName("has_self_weight")]
        public bool HasSelfWeight { get; set; }

        [JsonPropertyName("expected_applied_fx")]
        public double ExpectedAppliedFx { get; set; }

        [JsonPropertyName("expected_applied_fy")]
        public double ExpectedAppliedFy { get; set; }

        [JsonPropertyName("expected_applied_fz")]
        public double ExpectedAppliedFz { get; set; }

        [JsonPropertyName("expected_self_weight_fz")]
        public double ExpectedSelfWeightFz { get; set; }

        [JsonPropertyName("actual_reaction_fx")]
        public double ActualReactionFx { get; set; }

        [JsonPropertyName("actual_reaction_fy")]
        public double ActualReactionFy { get; set; }

        [JsonPropertyName("actual_reaction_fz")]
        public double ActualReactionFz { get; set; }

        [JsonPropertyName("residual_fx")]
        public double ResidualFx { get; set; }

        [JsonPropertyName("residual_fy")]
        public double ResidualFy { get; set; }

        [JsonPropertyName("residual_fz")]
        public double ResidualFz { get; set; }

        [JsonPropertyName("max_relative_error")]
        public double MaxRelativeError { get; set; }

        [JsonPropertyName("tolerance")]
        public double Tolerance { get; set; }

        [JsonPropertyName("passed")]
        public bool Passed { get; set; }

        public static EquilibriumCaseReportJson FromCase(EquilibriumCaseReport item)
        {
            return new EquilibriumCaseReportJson
            {
                PatternId = item.PatternId,
                HasSelfWeight = item.HasSelfWeight,
                ExpectedAppliedFx = item.ExpectedAppliedFx,
                ExpectedAppliedFy = item.ExpectedAppliedFy,
                ExpectedAppliedFz = item.ExpectedAppliedFz,
                ExpectedSelfWeightFz = item.ExpectedSelfWeightFz,
                ActualReactionFx = item.ActualReactionFx,
                ActualReactionFy = item.ActualReactionFy,
                ActualReactionFz = item.ActualReactionFz,
                ResidualFx = item.ResidualFx,
                ResidualFy = item.ResidualFy,
                ResidualFz = item.ResidualFz,
                MaxRelativeError = item.MaxRelativeError,
                Tolerance = item.Tolerance,
                Passed = item.Passed,
            };
        }
    }
}
