using System.Globalization;

namespace StructAI.Core;

public sealed record ParametricRawGeometry(
    List<RawLineElement> Lines,
    List<RawAreaElement> Areas,
    List<RawPointElement> Points,
    Dictionary<string, string> DocumentMetadata);

public sealed class ParametricFrameSpec
{
    public string ProjectName { get; set; } = "Parametric_Frame";
    public double BayX { get; set; } = 6.0;
    public double BayY { get; set; } = 6.0;
    public int CountX { get; set; } = 2;
    public int CountY { get; set; } = 2;
    public int Stories { get; set; } = 3;
    public double StoryHeight { get; set; } = 3.6;
    public string ColSection { get; set; } = "COL_500x500";
    public string BeamSection { get; set; } = "BEAM_300x600";
    public double SlabThickness { get; set; } = 0.12;
    public string Material { get; set; } = "C30";
    public double DeadAreaLoad { get; set; } = 1.5;
    public double LiveAreaLoad { get; set; } = 2.0;
    public double WindXNodeLoad { get; set; } = 20.0;
}

public sealed class ParametricGridSpec
{
    public string ProjectName { get; set; } = "Parametric_Grid";
    public double SpanX { get; set; } = 20.0;
    public double SpanY { get; set; } = 20.0;
    public int Nx { get; set; } = 10;
    public int Ny { get; set; } = 10;
    public double Depth { get; set; } = 1.5;
    public string TopSection { get; set; } = "P108x8";
    public string BotSection { get; set; } = "P89x6";
    public string WebSection { get; set; } = "P76x5";
    public string Material { get; set; } = "Q355";
    public double DeadNodeLoad { get; set; } = 2.0;
    public double LiveNodeLoad { get; set; } = 2.0;
}

/// <summary>
/// Pure-C# parametric structural geometry generators emitting RawLine/Area/Point elements in SI meters.
/// </summary>
public static class ParametricBuilders
{
    public static ParametricRawGeometry BuildFrameRaw(ParametricFrameSpec spec)
    {
        ArgumentNullException.ThrowIfNull(spec);
        if (spec.CountX < 1 || spec.CountY < 1 || spec.Stories < 1)
        {
            throw new ArgumentOutOfRangeException(nameof(spec), "CountX, CountY, and Stories must all be >= 1.");
        }
        if (spec.BayX <= 0.0 || spec.BayY <= 0.0 || spec.StoryHeight <= 0.0 || spec.SlabThickness <= 0.0)
        {
            throw new ArgumentOutOfRangeException(nameof(spec), "BayX, BayY, StoryHeight, and SlabThickness must be > 0.");
        }

        string projectName = string.IsNullOrWhiteSpace(spec.ProjectName) ? "Parametric_Frame" : spec.ProjectName.Trim();
        string mat = string.IsNullOrWhiteSpace(spec.Material) ? "C30" : spec.Material.Trim();
        string colSec = string.IsNullOrWhiteSpace(spec.ColSection) ? "COL_500x500" : spec.ColSection.Trim();
        string beamSec = string.IsNullOrWhiteSpace(spec.BeamSection) ? "BEAM_300x600" : spec.BeamSection.Trim();
        string slabSec = $"SLAB_{Math.Round(spec.SlabThickness * 1000.0)}";

        var lines = new List<RawLineElement>();
        var areas = new List<RawAreaElement>();
        var points = new List<RawPointElement>();

        double[] P(int ix, int iy, int iz) => new[] { ix * spec.BayX, iy * spec.BayY, iz * spec.StoryHeight };

        // Columns
        for (int iz = 0; iz < spec.Stories; iz++)
        {
            for (int ix = 0; ix <= spec.CountX; ix++)
            {
                for (int iy = 0; iy <= spec.CountY; iy++)
                {
                    var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        ["str.id"] = $"C_{iz + 1}_{ix}_{iy}",
                        ["str.role"] = "column",
                        ["str.section"] = colSec,
                        ["str.material"] = mat,
                        ["str.group"] = $"STORY{iz + 1}",
                    };
                    lines.Add(new RawLineElement(P(ix, iy, iz), P(ix, iy, iz + 1), ut, "StructAI::Columns"));
                }
            }
        }

        // Beams along X
        for (int iz = 1; iz <= spec.Stories; iz++)
        {
            for (int iy = 0; iy <= spec.CountY; iy++)
            {
                for (int ix = 0; ix < spec.CountX; ix++)
                {
                    var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        ["str.id"] = $"BX_{iz}_{ix}_{iy}",
                        ["str.role"] = "beam",
                        ["str.section"] = beamSec,
                        ["str.material"] = mat,
                        ["str.group"] = $"STORY{iz}",
                    };
                    lines.Add(new RawLineElement(P(ix, iy, iz), P(ix + 1, iy, iz), ut, "StructAI::Beams"));
                }
            }
        }

        // Beams along Y
        for (int iz = 1; iz <= spec.Stories; iz++)
        {
            for (int ix = 0; ix <= spec.CountX; ix++)
            {
                for (int iy = 0; iy < spec.CountY; iy++)
                {
                    var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        ["str.id"] = $"BY_{iz}_{ix}_{iy}",
                        ["str.role"] = "beam",
                        ["str.section"] = beamSec,
                        ["str.material"] = mat,
                        ["str.group"] = $"STORY{iz}",
                    };
                    lines.Add(new RawLineElement(P(ix, iy, iz), P(ix, iy + 1, iz), ut, "StructAI::Beams"));
                }
            }
        }

        // Slabs
        for (int iz = 1; iz <= spec.Stories; iz++)
        {
            for (int ix = 0; ix < spec.CountX; ix++)
            {
                for (int iy = 0; iy < spec.CountY; iy++)
                {
                    var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        ["str.id"] = $"S_{iz}_{ix}_{iy}",
                        ["str.role"] = "slab",
                        ["str.section"] = slabSec,
                        ["str.material"] = mat,
                        ["str.thickness"] = spec.SlabThickness.ToString(CultureInfo.InvariantCulture),
                    };
                    if (Math.Abs(spec.DeadAreaLoad) > 1e-12)
                    {
                        ut["str.load.DEAD"] = spec.DeadAreaLoad.ToString(CultureInfo.InvariantCulture);
                    }
                    if (Math.Abs(spec.LiveAreaLoad) > 1e-12)
                    {
                        ut["str.load.LIVE"] = spec.LiveAreaLoad.ToString(CultureInfo.InvariantCulture);
                    }

                    var verts = new List<double[]>
                    {
                        P(ix, iy, iz),
                        P(ix + 1, iy, iz),
                        P(ix + 1, iy + 1, iz),
                        P(ix, iy + 1, iz),
                    };
                    areas.Add(new RawAreaElement(verts, ut, "StructAI::Slabs"));
                }
            }
        }

        // Base supports
        for (int ix = 0; ix <= spec.CountX; ix++)
        {
            for (int iy = 0; iy <= spec.CountY; iy++)
            {
                var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                {
                    ["str.id"] = $"N_0_{ix}_{iy}",
                    ["str.role"] = "support",
                    ["str.restraint"] = "111111",
                };
                points.Add(new RawPointElement(P(ix, iy, 0), ut, "StructAI::Supports"));
            }
        }

        // Windward lateral nodal loads on X = 0 across elevated levels
        bool hasWind = Math.Abs(spec.WindXNodeLoad) > 1e-12;
        if (hasWind)
        {
            string windSpec = $"{spec.WindXNodeLoad.ToString(CultureInfo.InvariantCulture)},0,0,0,0,0";
            for (int iz = 1; iz <= spec.Stories; iz++)
            {
                for (int iy = 0; iy <= spec.CountY; iy++)
                {
                    var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        ["str.id"] = $"N_{iz}_0_{iy}",
                        ["str.role"] = "node_load",
                        ["str.load.WIND_X"] = windSpec,
                    };
                    points.Add(new RawPointElement(P(0, iy, iz), ut, "StructAI::NodeLoads"));
                }
            }
        }

        var meta = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["str.project"] = projectName,
            ["str.units_already_meters"] = "true",
            ["str.pattern.DEAD"] = "dead:1.0",
            ["str.pattern.LIVE"] = "live:0.0",
        };
        if (hasWind)
        {
            meta["str.pattern.WIND_X"] = "wind:0.0";
        }

        return new ParametricRawGeometry(lines, areas, points, meta);
    }

    public static ParametricRawGeometry BuildGridRaw(ParametricGridSpec spec)
    {
        ArgumentNullException.ThrowIfNull(spec);
        if (spec.Nx < 2 || spec.Ny < 2)
        {
            throw new ArgumentOutOfRangeException(nameof(spec), "Nx and Ny must both be >= 2.");
        }
        if (spec.SpanX <= 0.0 || spec.SpanY <= 0.0 || spec.Depth <= 0.0)
        {
            throw new ArgumentOutOfRangeException(nameof(spec), "SpanX, SpanY, and Depth must be > 0.");
        }

        string projectName = string.IsNullOrWhiteSpace(spec.ProjectName) ? "Parametric_Grid" : spec.ProjectName.Trim();
        string mat = string.IsNullOrWhiteSpace(spec.Material) ? "Q355" : spec.Material.Trim();
        string topSec = string.IsNullOrWhiteSpace(spec.TopSection) ? "P108x8" : spec.TopSection.Trim();
        string botSec = string.IsNullOrWhiteSpace(spec.BotSection) ? "P89x6" : spec.BotSection.Trim();
        string webSec = string.IsNullOrWhiteSpace(spec.WebSection) ? "P76x5" : spec.WebSection.Trim();

        double dx = spec.SpanX / spec.Nx;
        double dy = spec.SpanY / spec.Ny;

        double[] TopPt(int ix, int iy) => new[] { ix * dx, iy * dy, spec.Depth };
        double[] BotPt(int ix, int iy) => new[] { (ix + 0.5) * dx, (iy + 0.5) * dy, 0.0 };

        var lines = new List<RawLineElement>();
        var areas = new List<RawAreaElement>();
        var points = new List<RawPointElement>();

        Dictionary<string, string> MakeMemberUt(string id, string sec, string group) => new(StringComparer.OrdinalIgnoreCase)
        {
            ["str.id"] = id,
            ["str.role"] = "truss",
            ["str.section"] = sec,
            ["str.material"] = mat,
            ["str.release"] = "i:M2M3;j:M2M3",
            ["str.group"] = group,
        };

        // Top chords X
        for (int iy = 0; iy <= spec.Ny; iy++)
        {
            for (int ix = 0; ix < spec.Nx; ix++)
            {
                lines.Add(new RawLineElement(TopPt(ix, iy), TopPt(ix + 1, iy), MakeMemberUt($"TX_{ix}_{iy}", topSec, "TOP_CHORD"), "StructAI::Truss"));
            }
        }

        // Top chords Y
        for (int ix = 0; ix <= spec.Nx; ix++)
        {
            for (int iy = 0; iy < spec.Ny; iy++)
            {
                lines.Add(new RawLineElement(TopPt(ix, iy), TopPt(ix, iy + 1), MakeMemberUt($"TY_{ix}_{iy}", topSec, "TOP_CHORD"), "StructAI::Truss"));
            }
        }

        // Bottom chords X
        for (int iy = 0; iy < spec.Ny; iy++)
        {
            for (int ix = 0; ix < spec.Nx - 1; ix++)
            {
                lines.Add(new RawLineElement(BotPt(ix, iy), BotPt(ix + 1, iy), MakeMemberUt($"BX_{ix}_{iy}", botSec, "BOT_CHORD"), "StructAI::Truss"));
            }
        }

        // Bottom chords Y
        for (int ix = 0; ix < spec.Nx; ix++)
        {
            for (int iy = 0; iy < spec.Ny - 1; iy++)
            {
                lines.Add(new RawLineElement(BotPt(ix, iy), BotPt(ix, iy + 1), MakeMemberUt($"BY_{ix}_{iy}", botSec, "BOT_CHORD"), "StructAI::Truss"));
            }
        }

        // Web diagonals
        for (int ix = 0; ix < spec.Nx; ix++)
        {
            for (int iy = 0; iy < spec.Ny; iy++)
            {
                double[] bPt = BotPt(ix, iy);
                (int tx, int ty)[] corners =
                {
                    (ix, iy),
                    (ix + 1, iy),
                    (ix + 1, iy + 1),
                    (ix, iy + 1),
                };
                for (int k = 0; k < corners.Length; k++)
                {
                    lines.Add(new RawLineElement(
                        bPt,
                        TopPt(corners[k].tx, corners[k].ty),
                        MakeMemberUt($"W_{ix}_{iy}_{k}", webSec, "WEB"),
                        "StructAI::Truss"));
                }
            }
        }

        // Top chord supports & roof nodal loads
        for (int ix = 0; ix <= spec.Nx; ix++)
        {
            for (int iy = 0; iy <= spec.Ny; iy++)
            {
                bool isPerimeter = ix == 0 || ix == spec.Nx || iy == 0 || iy == spec.Ny;
                var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                {
                    ["str.id"] = $"NT_{ix}_{iy}",
                    ["str.role"] = isPerimeter ? "support" : "node_load",
                };
                if (isPerimeter)
                {
                    ut["str.restraint"] = "111000";
                }
                if (Math.Abs(spec.DeadNodeLoad) > 1e-12)
                {
                    ut["str.load.DEAD"] = $"0,0,{(-spec.DeadNodeLoad).ToString(CultureInfo.InvariantCulture)},0,0,0";
                }
                if (Math.Abs(spec.LiveNodeLoad) > 1e-12)
                {
                    ut["str.load.LIVE"] = $"0,0,{(-spec.LiveNodeLoad).ToString(CultureInfo.InvariantCulture)},0,0,0";
                }
                points.Add(new RawPointElement(TopPt(ix, iy), ut, isPerimeter ? "StructAI::Supports" : "StructAI::NodeLoads"));
            }
        }

        var meta = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["str.project"] = projectName,
            ["str.units_already_meters"] = "true",
            ["str.pattern.DEAD"] = "dead:1.0",
            ["str.pattern.LIVE"] = "live:0.0",
        };

        return new ParametricRawGeometry(lines, areas, points, meta);
    }

    public static void ApplyMultiLoadString(Dictionary<string, string> userText, string? multiLoadSpec)
    {
        ArgumentNullException.ThrowIfNull(userText);
        if (string.IsNullOrWhiteSpace(multiLoadSpec))
        {
            return;
        }

        string[] entries = multiLoadSpec.Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        foreach (string entry in entries)
        {
            int colonIdx = entry.IndexOf(':');
            if (colonIdx <= 0 || colonIdx >= entry.Length - 1)
            {
                continue;
            }
            string pattern = entry[..colonIdx].Trim();
            string val = entry[(colonIdx + 1)..].Trim();
            if (!string.IsNullOrWhiteSpace(pattern) && !string.IsNullOrWhiteSpace(val))
            {
                userText[$"str.load.{pattern}"] = val;
            }
        }
    }
}
