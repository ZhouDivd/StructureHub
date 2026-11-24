namespace StructAI.Core;

/// <summary>
/// Chinese GB 50010 / GB 50017 / GB 50009 materials and load combination presets in USM units (kN-m-C).
/// </summary>
public static class GbLibrary
{
    private static readonly IReadOnlyDictionary<string, (double E, double Fc)> GbConcrete =
        new Dictionary<string, (double, double)>(StringComparer.OrdinalIgnoreCase)
        {
            ["C20"] = (2.55e7, 9.6e3),
            ["C25"] = (2.80e7, 11.9e3),
            ["C30"] = (3.00e7, 14.3e3),
            ["C35"] = (3.15e7, 16.7e3),
            ["C40"] = (3.25e7, 19.1e3),
            ["C45"] = (3.35e7, 21.1e3),
            ["C50"] = (3.45e7, 23.1e3),
            ["C55"] = (3.55e7, 25.3e3),
            ["C60"] = (3.60e7, 27.5e3),
        };

    private static readonly IReadOnlyDictionary<string, double> GbSteel =
        new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase)
        {
            ["Q235"] = 235.0e3,
            ["Q355"] = 355.0e3,
            ["Q390"] = 390.0e3,
            ["Q420"] = 420.0e3,
            ["Q460"] = 460.0e3,
        };

    public static UsmMaterial Concrete(string grade, string? materialId = null)
    {
        string key = grade.Trim().ToUpperInvariant();
        if (!GbConcrete.TryGetValue(key, out var spec))
        {
            throw new ArgumentException($"Unsupported GB concrete grade: {grade}");
        }

        return new UsmMaterial
        {
            Id = materialId ?? key,
            Type = "concrete",
            Grade = key,
            E = spec.E,
            Nu = 0.2,
            Density = 25.0,
            Fc = spec.Fc,
        };
    }

    public static UsmMaterial Steel(string grade, string? materialId = null)
    {
        string key = grade.Trim().ToUpperInvariant();
        if (!GbSteel.TryGetValue(key, out double fy))
        {
            throw new ArgumentException($"Unsupported GB steel grade: {grade}");
        }

        return new UsmMaterial
        {
            Id = materialId ?? key,
            Type = "steel",
            Grade = key,
            E = 2.06e8,
            Nu = 0.3,
            Density = 78.5,
            Fy = fy,
        };
    }

    public static List<UsmCombination> GenerateGb50009Combos(
        string deadId = "DEAD",
        string liveId = "LIVE",
        string? windId = null)
    {
        var combos = new List<UsmCombination>
        {
            new()
            {
                Id = "ULS_1.3D_1.5L",
                Factors = new Dictionary<string, double> { [deadId] = 1.3, [liveId] = 1.5 },
                Code = "GB50009",
            },
            new()
            {
                Id = "SLS_1.0D_1.0L",
                Factors = new Dictionary<string, double> { [deadId] = 1.0, [liveId] = 1.0 },
                Code = "GB50009",
            },
        };

        if (!string.IsNullOrEmpty(windId))
        {
            combos.AddRange(new[]
            {
                new UsmCombination
                {
                    Id = "ULS_1.3D_1.5W",
                    Factors = new Dictionary<string, double> { [deadId] = 1.3, [windId] = 1.5 },
                    Code = "GB50009",
                },
                new UsmCombination
                {
                    Id = "ULS_1.3D_1.5L_0.9W",
                    Factors = new Dictionary<string, double>
                    {
                        [deadId] = 1.3,
                        [liveId] = 1.5,
                        [windId] = 0.9,
                    },
                    Code = "GB50009",
                },
                new UsmCombination
                {
                    Id = "ULS_1.3D_1.05L_1.5W",
                    Factors = new Dictionary<string, double>
                    {
                        [deadId] = 1.3,
                        [liveId] = 1.05,
                        [windId] = 1.5,
                    },
                    Code = "GB50009",
                },
                new UsmCombination
                {
                    Id = "SLS_1.0D_1.0W",
                    Factors = new Dictionary<string, double> { [deadId] = 1.0, [windId] = 1.0 },
                    Code = "GB50009",
                },
                new UsmCombination
                {
                    Id = "SLS_1.0D_1.0L_0.6W",
                    Factors = new Dictionary<string, double>
                    {
                        [deadId] = 1.0,
                        [liveId] = 1.0,
                        [windId] = 0.6,
                    },
                    Code = "GB50009",
                },
            });
        }

        return combos;
    }
}
