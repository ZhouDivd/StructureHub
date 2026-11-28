using System.Globalization;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using StructAI.Core;

namespace StructAI.Yjk;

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
                "export" => HandleExport(subArgs),
                _ => HandleUnknown(args[0]),
            };
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Error: {ex.Message}");
            return 1;
        }
    }

    private static int HandleUnknown(string cmd)
    {
        Console.Error.WriteLine($"Unknown subcommand: {cmd}");
        PrintUsage(Console.Error);
        return 2;
    }

    private static int HandleExport(string[] args)
    {
        string? inputUsm = null;
        string? outYdb = null;
        double storyHeight = 3.6;
        bool jsonOutput = false;

        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (a == "--ydb" && i + 1 < args.Length)
            {
                outYdb = args[++i];
            }
            else if (a == "--story-height" && i + 1 < args.Length)
            {
                storyHeight = double.Parse(args[++i], CultureInfo.InvariantCulture);
            }
            else if (a == "--json")
            {
                jsonOutput = true;
            }
            else if (!a.StartsWith("--", StringComparison.Ordinal) && inputUsm == null)
            {
                inputUsm = a;
            }
            else
            {
                Console.Error.WriteLine($"Invalid argument '{a}'.");
                PrintUsage(Console.Error);
                return 2;
            }
        }

        if (string.IsNullOrWhiteSpace(inputUsm) || string.IsNullOrWhiteSpace(outYdb))
        {
            Console.Error.WriteLine("Usage: structai-yjk export <input-usm.json> --ydb <output.ydb> [--story-height 3.6] [--json]");
            return 2;
        }

        string fullIn = Path.GetFullPath(inputUsm);
        UsmModel model = UsmSerializer.Load(fullIn);
        var report = YjkExporter.Export(
            model,
            outYdb,
            new YdbExportOptions { DefaultStoryHeightM = storyHeight },
            inputUsmPath: fullIn);

        if (jsonOutput)
        {
            Console.WriteLine(JsonSerializer.Serialize(report, JsonOptions));
        }
        else
        {
            Console.WriteLine(
                $"Exported YDB -> {report.OutputYdb} (stories={report.StoryCount}, joints={report.JointCount}, cols={report.ColumnCount}, beams={report.BeamCount}, braces={report.BraceCount}, walls={report.WallCount}, slabs={report.SlabCount}, releases={report.ReleaseCount})");
        }
        return 0;
    }

    private static void PrintUsage(TextWriter? writer = null)
    {
        TextWriter target = writer ?? Console.Out;
        target.WriteLine("StructAI.Yjk CLI - USM to YJK (.ydb) exporter");
        target.WriteLine("Usage:");
        target.WriteLine("  structai-yjk export <input-usm.json> --ydb <output.ydb> [--story-height 3.6] [--json]");
    }
}
