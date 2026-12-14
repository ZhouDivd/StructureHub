using System.Globalization;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace StructAI.Cad;

public static class Program
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private static readonly JsonSerializerOptions CompactJsonOptions = new()
    {
        WriteIndented = false,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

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
                "inspect" => HandleInspect(subArgs),
                "convert" => HandleConvert(subArgs),
                "extract-3dm" => HandleExtract3dm(subArgs),
                _ => HandleUnknown(args[0]),
            };
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Error: {ex.Message}");
            return 1;
        }
    }

    private static int HandleUnknown(string command)
    {
        Console.Error.WriteLine($"Unknown subcommand: {command}");
        PrintUsage(Console.Error);
        return 2;
    }

    private static int HandleInspect(string[] args)
    {
        if (args.Length < 1 || args[0].StartsWith("--", StringComparison.Ordinal))
        {
            Console.Error.WriteLine("Usage: structai-cad inspect <input.dwg|dxf> [--unit auto|mm|m|cm] [--include-hidden] [--out <summary.json>] [--json]");
            return 2;
        }

        string inputPath = args[0];
        string unit = "auto";
        bool includeHidden = false;
        string? outPath = null;
        bool jsonMode = false;

        for (int i = 1; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--unit" when i + 1 < args.Length:
                    unit = args[++i];
                    break;
                case "--include-hidden":
                    includeHidden = true;
                    break;
                case "--out" when i + 1 < args.Length:
                    outPath = args[++i];
                    break;
                case "--json":
                    jsonMode = true;
                    break;
                default:
                    throw new ArgumentException($"Unknown argument '{args[i]}'.");
            }
        }

        CadInspectReport report = CadDocumentReader.Inspect(inputPath, unit, includeHidden);
        string jsonText = JsonSerializer.Serialize(report, JsonOptions);

        if (!string.IsNullOrWhiteSpace(outPath))
        {
            string? dir = Path.GetDirectoryName(Path.GetFullPath(outPath));
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }
            File.WriteAllText(outPath, jsonText);
        }

        if (jsonMode || string.IsNullOrWhiteSpace(outPath))
        {
            Console.WriteLine(jsonText);
        }
        else
        {
            Console.WriteLine($"Inspected '{report.SourceFile}': {report.Layers.Count} layers, {report.Lines.Count} lines, {report.ClosedPolygons.Count} closed polygons, {report.Texts.Count} texts -> {outPath}");
        }
        return 0;
    }

    private static int HandleConvert(string[] args)
    {
        if (args.Length < 1 || args[0].StartsWith("--", StringComparison.Ordinal))
        {
            Console.Error.WriteLine("Usage: structai-cad convert <input.dwg|dxf> [--out-3dm <out.3dm>] [--out-usm <out.json>] [--map <mapping.json>] [--unit auto|mm|m] [--elevation <m>] [--story-height <m>] [--project <name>] [--split-intersections] [--no-column-polygons] [--no-match-text] [--text-radius <m>] [--include-hidden] [--json]");
            return 2;
        }

        string inputPath = args[0];
        string? out3dm = null;
        string? outUsm = null;
        string? mapPath = null;
        bool jsonMode = false;
        var opts = new CadConvertOptions();

        for (int i = 1; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--out-3dm" when i + 1 < args.Length:
                    out3dm = args[++i];
                    break;
                case "--out-usm" when i + 1 < args.Length:
                    outUsm = args[++i];
                    break;
                case "--map" when i + 1 < args.Length:
                    mapPath = args[++i];
                    break;
                case "--unit" when i + 1 < args.Length:
                    opts.UnitOverride = args[++i];
                    break;
                case "--elevation" when i + 1 < args.Length:
                    opts.ElevationM = double.Parse(args[++i], CultureInfo.InvariantCulture);
                    break;
                case "--story-height" when i + 1 < args.Length:
                    opts.StoryHeightM = double.Parse(args[++i], CultureInfo.InvariantCulture);
                    break;
                case "--project" when i + 1 < args.Length:
                    opts.ProjectName = args[++i];
                    break;
                case "--split-intersections":
                    opts.SplitIntersections = true;
                    break;
                case "--no-column-polygons":
                    opts.DetectColumnPolygons = false;
                    break;
                case "--no-match-text":
                    opts.MatchNearestSectionText = false;
                    break;
                case "--text-radius" when i + 1 < args.Length:
                    opts.TextSearchRadiusM = double.Parse(args[++i], CultureInfo.InvariantCulture);
                    break;
                case "--extend-beams" when i + 1 < args.Length:
                    opts.ExtendBeamEndsToleranceM = double.Parse(args[++i], CultureInfo.InvariantCulture);
                    break;
                case "--include-hidden":
                    opts.IncludeHidden = true;
                    break;
                case "--json":
                    jsonMode = true;
                    break;
                default:
                    throw new ArgumentException($"Unknown argument '{args[i]}'.");
            }
        }

        if (!string.IsNullOrWhiteSpace(mapPath))
        {
            string mapText = File.ReadAllText(mapPath);
            opts.Mapping = JsonSerializer.Deserialize<CadConversionMapping>(mapText, JsonOptions)
                ?? throw new InvalidDataException($"Invalid mapping JSON in '{mapPath}'.");
        }

        CadConvertReport report = CadConverter.Convert(inputPath, out3dm, outUsm, opts);
        if (jsonMode)
        {
            Console.WriteLine(JsonSerializer.Serialize(report, JsonOptions));
        }
        else
        {
            Console.WriteLine($"Converted '{report.SourceFile}': nodes={report.NodeCount}, members={report.MemberCount}, areas={report.AreaCount}, 3dm={report.Output3dm ?? "-"}, usm={report.OutputUsm ?? "-"}");
        }
        return 0;
    }

    private static int HandleExtract3dm(string[] args)
    {
        string? inputPath = null;
        string? outputGlbPath = null;
        string? reportJsonPath = null;

        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--in" when i + 1 < args.Length:
                    inputPath = args[++i];
                    break;
                case "--out" when i + 1 < args.Length:
                    outputGlbPath = args[++i];
                    break;
                case "--json" when i + 1 < args.Length:
                    reportJsonPath = args[++i];
                    break;
                case "-h" or "--help":
                    Console.WriteLine("Usage: structai-cad extract-3dm --in <input.3dm> --out <output.glb> [--json <report.json>]");
                    return 0;
                default:
                    if (!args[i].StartsWith("--", StringComparison.Ordinal) && string.IsNullOrWhiteSpace(inputPath))
                    {
                        inputPath = args[i];
                        break;
                    }
                    throw new ArgumentException($"Unknown argument '{args[i]}'.");
            }
        }

        if (string.IsNullOrWhiteSpace(inputPath) || string.IsNullOrWhiteSpace(outputGlbPath))
        {
            Console.Error.WriteLine("Usage: structai-cad extract-3dm --in <input.3dm> --out <output.glb> [--json <report.json>]");
            return 2;
        }

        SceneExtractReport report = Rhino3dmSceneExtractor.ExtractToGlb(inputPath, outputGlbPath);
        string compactJson = JsonSerializer.Serialize(report, CompactJsonOptions);

        if (!string.IsNullOrWhiteSpace(reportJsonPath))
        {
            string? dir = Path.GetDirectoryName(Path.GetFullPath(reportJsonPath));
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }
            string prettyJson = JsonSerializer.Serialize(report, JsonOptions);
            File.WriteAllText(reportJsonPath, prettyJson, new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        }

        Console.WriteLine(compactJson);
        return report.Ok ? 0 : 2;
    }

    private static void PrintUsage(TextWriter? writer = null)
    {
        writer ??= Console.Out;
        writer.WriteLine("StructAI.Cad CLI (ACadSharp + Rhino3dm)");
        writer.WriteLine("Commands:");
        writer.WriteLine("  inspect <input.dwg|dxf> [--unit auto|mm|m] [--include-hidden] [--out <summary.json>] [--json]");
        writer.WriteLine("  convert <input.dwg|dxf> [--out-3dm <out.3dm>] [--out-usm <out.json>] [--map <mapping.json>] [--unit auto|mm|m] [--elevation <m>] [--story-height <m>] [--split-intersections] [--json]");
        writer.WriteLine("  extract-3dm --in <input.3dm> --out <output.glb> [--json <report.json>]");
    }
}
