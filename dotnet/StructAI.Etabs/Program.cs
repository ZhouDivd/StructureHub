using StructAI.Core;

namespace StructAI.Etabs;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 0 || args[0] is "-h" or "--help")
        {
            PrintUsage();
            return 0;
        }

        string cmd = args[0].ToLowerInvariant();
        try
        {
            switch (cmd)
            {
                case "sample-frame":
                    return HandleSampleFrame(args.Skip(1).ToArray());
                case "run":
                    return HandleRun(args.Skip(1).ToArray());
                default:
                    Console.Error.WriteLine($"Unknown subcommand: {args[0]}");
                    PrintUsage();
                    return 2;
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Error: {ex.Message}");
            return 1;
        }
    }

    private static int HandleSampleFrame(string[] args)
    {
        if (args.Length < 1)
        {
            Console.Error.WriteLine("Usage: structai-etabs sample-frame <output-usm.json>");
            return 2;
        }

        string outPath = args[0];
        var model = SampleBuilder.CreateThreeStoryRcFrame();
        UsmSerializer.Save(model, outPath);
        Console.WriteLine($"Saved canonical 3-story C30 frame USM ({model.Nodes.Count} nodes, {model.Members.Count} members, {model.Areas.Count} areas) -> {Path.GetFullPath(outPath)}");
        return 0;
    }

    private static int HandleRun(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("Usage: structai-etabs run <input-usm.json> <output-usm.json> [--edb <out.edb>] [--keep-open]");
            return 2;
        }

        string inputPath = args[0];
        string outputPath = args[1];
        string? edbPath = null;
        bool keepOpen = false;

        for (int i = 2; i < args.Length; i++)
        {
            if (args[i] == "--edb" && i + 1 < args.Length)
            {
                edbPath = args[++i];
            }
            else if (args[i] == "--keep-open")
            {
                keepOpen = true;
            }
        }

        var model = UsmSerializer.Load(inputPath);
        var resultModel = EtabsRunner.Run(model, saveEdbPath: edbPath, keepOpen: keepOpen);
        UsmSerializer.Save(resultModel, outputPath);

        if (resultModel.Results is { } res)
        {
            Console.WriteLine($"Analysis complete -> {Path.GetFullPath(outputPath)}");
            foreach (var m in res.Modal.Take(5))
            {
                Console.WriteLine($"  Mode {m.Mode}: T = {m.PeriodS:F4} s (f = {m.FrequencyHz:F4} Hz)");
            }
            foreach (var kv in res.BaseReactions.OrderBy(k => k.Key, StringComparer.Ordinal))
            {
                var r = kv.Value;
                Console.WriteLine($"  Reaction [{kv.Key}]: FX={r.Fx:F2} kN, FY={r.Fy:F2} kN, FZ={r.Fz:F2} kN");
            }
        }
        return 0;
    }

    private static void PrintUsage()
    {
        Console.WriteLine("structai-etabs - StructAI ETABS 22 OAPI CLI");
        Console.WriteLine("  sample-frame <output-usm.json>");
        Console.WriteLine("  run <input-usm.json> <output-usm.json> [--edb <out.edb>] [--keep-open]");
    }
}
