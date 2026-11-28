using System.Globalization;
using System.Text.RegularExpressions;

namespace StructAI.Core;

/// <summary>
/// Standardized Chinese GB and parametric structural section parser and geometric properties helper (SI: m).
/// </summary>
public static class SectionCatalog
{
    private static readonly Regex RectRegex = new(
        @"^(?:(?:COL|COLUMN|BEAM|RECT)[_\-]?)?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex TaperedHRegex = new(
        @"^(?:TH|H[WMN]?|I)[_\-]?\(?(\d+(?:\.\d+)?)[~\-](\d+(?:\.\d+)?)\)?[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex TaperedRectRegex = new(
        @"^(?:TB|TRECT|RECT|BEAM)[_\-]?(\d+(?:\.\d+)?)[xX×]\(?(\d+(?:\.\d+)?)[~\-](\d+(?:\.\d+)?)\)?$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex HSectionRegex = new(
        @"^(?:H[WMN]?|I)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex PipeRegex = new(
        @"^(?:PIPE|CHS|P|D)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex Box4Regex = new(
        @"^(?:BOX|RHS|SHS|B)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex Box3Regex = new(
        @"^(?:BOX|RHS|SHS|B)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex SlabRegex = new(
        @"^SLAB[_\-]?(\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static readonly Regex WallRegex = new(
        @"^WALL[_\-]?(\d+(?:\.\d+)?)$",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public static bool TryParseSection(string sectionId, string materialId, out UsmSection? section)
    {
        section = null;
        if (string.IsNullOrWhiteSpace(sectionId))
        {
            return false;
        }

        string trimmed = sectionId.Trim();
        if (trimmed.Length > 1 && (trimmed[0] == '\u25A1' || trimmed[0] == '\u53E3' || trimmed[0] == '\u25A0'))
        {
            trimmed = "BOX" + trimmed[1..].TrimStart();
        }

        var taperedHMatch = TaperedHRegex.Match(trimmed);
        if (taperedHMatch.Success)
        {
            double rawHi = double.Parse(taperedHMatch.Groups[1].Value, CultureInfo.InvariantCulture);
            double rawHj = double.Parse(taperedHMatch.Groups[2].Value, CultureInfo.InvariantCulture);
            double scale = Math.Max(rawHi, rawHj) > 10.0 ? 0.001 : 1.0;
            section = new UsmSection
            {
                Id = trimmed,
                Shape = "tapered",
                Dims = new Dictionary<string, double>
                {
                    ["h_i"] = rawHi * scale,
                    ["h_j"] = rawHj * scale,
                    ["bf"] = double.Parse(taperedHMatch.Groups[3].Value, CultureInfo.InvariantCulture) * scale,
                    ["tw"] = double.Parse(taperedHMatch.Groups[4].Value, CultureInfo.InvariantCulture) * scale,
                    ["tf"] = double.Parse(taperedHMatch.Groups[5].Value, CultureInfo.InvariantCulture) * scale,
                    ["ei33_var"] = 3.0,
                    ["ei22_var"] = 1.0,
                },
                MaterialId = materialId,
            };
            return true;
        }

        var taperedRectMatch = TaperedRectRegex.Match(trimmed);
        if (taperedRectMatch.Success)
        {
            double rawB = double.Parse(taperedRectMatch.Groups[1].Value, CultureInfo.InvariantCulture);
            double rawHi = double.Parse(taperedRectMatch.Groups[2].Value, CultureInfo.InvariantCulture);
            double rawHj = double.Parse(taperedRectMatch.Groups[3].Value, CultureInfo.InvariantCulture);
            double scale = Math.Max(rawB, Math.Max(rawHi, rawHj)) > 10.0 ? 0.001 : 1.0;
            section = new UsmSection
            {
                Id = trimmed,
                Shape = "tapered",
                Dims = new Dictionary<string, double>
                {
                    ["b"] = rawB * scale,
                    ["h_i"] = rawHi * scale,
                    ["h_j"] = rawHj * scale,
                    ["ei33_var"] = 3.0,
                    ["ei22_var"] = 1.0,
                },
                MaterialId = materialId,
            };
            return true;
        }

        var hMatch = HSectionRegex.Match(trimmed);
        if (hMatch.Success)
        {
            double h = ParseDimMeters(hMatch.Groups[1].Value, mmThreshold: 10.0);
            double scale = double.Parse(hMatch.Groups[1].Value, CultureInfo.InvariantCulture) > 10.0 ? 0.001 : 1.0;
            double bf = double.Parse(hMatch.Groups[2].Value, CultureInfo.InvariantCulture) * scale;
            double tw = double.Parse(hMatch.Groups[3].Value, CultureInfo.InvariantCulture) * scale;
            double tf = double.Parse(hMatch.Groups[4].Value, CultureInfo.InvariantCulture) * scale;

            section = new UsmSection
            {
                Id = trimmed,
                Shape = "i_section",
                Dims = new Dictionary<string, double>
                {
                    ["h"] = h,
                    ["bf"] = bf,
                    ["tw"] = tw,
                    ["tf"] = tf,
                },
                MaterialId = materialId,
            };
            return true;
        }

        var pipeMatch = PipeRegex.Match(trimmed);
        if (pipeMatch.Success)
        {
            double rawOd = double.Parse(pipeMatch.Groups[1].Value, CultureInfo.InvariantCulture);
            double scale = rawOd > 10.0 ? 0.001 : 1.0;
            double od = rawOd * scale;
            double tw = double.Parse(pipeMatch.Groups[2].Value, CultureInfo.InvariantCulture) * scale;

            section = new UsmSection
            {
                Id = trimmed,
                Shape = "pipe",
                Dims = new Dictionary<string, double>
                {
                    ["od"] = od,
                    ["tw"] = tw,
                },
                MaterialId = materialId,
            };
            return true;
        }

        var box4Match = Box4Regex.Match(trimmed);
        if (box4Match.Success)
        {
            double rawH = double.Parse(box4Match.Groups[1].Value, CultureInfo.InvariantCulture);
            double scale = rawH > 10.0 ? 0.001 : 1.0;
            double h = rawH * scale;
            double b = double.Parse(box4Match.Groups[2].Value, CultureInfo.InvariantCulture) * scale;
            double tw = double.Parse(box4Match.Groups[3].Value, CultureInfo.InvariantCulture) * scale;
            double tf = double.Parse(box4Match.Groups[4].Value, CultureInfo.InvariantCulture) * scale;

            section = new UsmSection
            {
                Id = trimmed,
                Shape = "box",
                Dims = new Dictionary<string, double>
                {
                    ["h"] = h,
                    ["b"] = b,
                    ["tw"] = tw,
                    ["tf"] = tf,
                },
                MaterialId = materialId,
            };
            return true;
        }

        var box3Match = Box3Regex.Match(trimmed);
        if (box3Match.Success)
        {
            double rawH = double.Parse(box3Match.Groups[1].Value, CultureInfo.InvariantCulture);
            double scale = rawH > 10.0 ? 0.001 : 1.0;
            double h = rawH * scale;
            double b = double.Parse(box3Match.Groups[2].Value, CultureInfo.InvariantCulture) * scale;
            double t = double.Parse(box3Match.Groups[3].Value, CultureInfo.InvariantCulture) * scale;

            section = new UsmSection
            {
                Id = trimmed,
                Shape = "box",
                Dims = new Dictionary<string, double>
                {
                    ["h"] = h,
                    ["b"] = b,
                    ["tf"] = t,
                    ["tw"] = t,
                },
                MaterialId = materialId,
            };
            return true;
        }

        var slabMatch = SlabRegex.Match(trimmed);
        if (slabMatch.Success)
        {
            double t = ParseDimMeters(slabMatch.Groups[1].Value, mmThreshold: 5.0);
            section = new UsmSection
            {
                Id = trimmed,
                Shape = "slab",
                Dims = new Dictionary<string, double> { ["thickness"] = t },
                MaterialId = materialId,
            };
            return true;
        }

        var wallMatch = WallRegex.Match(trimmed);
        if (wallMatch.Success)
        {
            double t = ParseDimMeters(wallMatch.Groups[1].Value, mmThreshold: 5.0);
            section = new UsmSection
            {
                Id = trimmed,
                Shape = "wall",
                Dims = new Dictionary<string, double> { ["thickness"] = t },
                MaterialId = materialId,
            };
            return true;
        }

        var rectMatch = RectRegex.Match(trimmed);
        if (rectMatch.Success)
        {
            double rawB = double.Parse(rectMatch.Groups[1].Value, CultureInfo.InvariantCulture);
            double rawH = double.Parse(rectMatch.Groups[2].Value, CultureInfo.InvariantCulture);
            double scale = Math.Max(rawB, rawH) > 10.0 ? 0.001 : 1.0;
            double b = rawB * scale;
            double h = rawH * scale;

            section = new UsmSection
            {
                Id = trimmed,
                Shape = "rect",
                Dims = new Dictionary<string, double>
                {
                    ["b"] = b,
                    ["h"] = h,
                },
                MaterialId = materialId,
            };
            return true;
        }

        return false;
    }

    public static UsmSection ParseSection(string sectionId, string materialId)
    {
        if (TryParseSection(sectionId, materialId, out var section) && section != null)
        {
            return section;
        }
        throw new ArgumentException($"Unsupported or unrecognized section specification: '{sectionId}'.");
    }

    public static double ComputeAreaM2(UsmSection section)
    {
        string shape = section.Shape.Trim().ToLowerInvariant();
        switch (shape)
        {
            case "rect":
            {
                double h = section.Dims.TryGetValue("h", out double hv) ? hv : section.Dims.GetValueOrDefault("t3", 0.0);
                double b = section.Dims.TryGetValue("b", out double bv) ? bv : section.Dims.GetValueOrDefault("t2", 0.0);
                return b * h;
            }
            case "i_section":
            {
                double h = section.Dims.GetValueOrDefault("h", 0.0);
                double bf = section.Dims.GetValueOrDefault("bf", 0.0);
                double tf = section.Dims.GetValueOrDefault("tf", 0.0);
                double tw = section.Dims.GetValueOrDefault("tw", 0.0);
                double bfb = section.Dims.GetValueOrDefault("bfb", bf);
                double tfb = section.Dims.GetValueOrDefault("tfb", tf);
                double webH = Math.Max(0.0, h - tf - tfb);
                return bf * tf + bfb * tfb + webH * tw;
            }
            case "pipe":
            {
                double od = section.Dims.GetValueOrDefault("od", section.Dims.GetValueOrDefault("d", 0.0));
                double tw = section.Dims.GetValueOrDefault("tw", section.Dims.GetValueOrDefault("t", 0.0));
                double id = Math.Max(0.0, od - 2.0 * tw);
                return Math.PI * 0.25 * (od * od - id * id);
            }
            case "box":
            {
                double h = section.Dims.GetValueOrDefault("h", 0.0);
                double b = section.Dims.GetValueOrDefault("b", 0.0);
                double tf = section.Dims.GetValueOrDefault("tf", 0.0);
                double tw = section.Dims.GetValueOrDefault("tw", tf);
                double innerW = Math.Max(0.0, b - 2.0 * tw);
                double innerH = Math.Max(0.0, h - 2.0 * tf);
                return b * h - innerW * innerH;
            }
            case "tapered":
            {
                double hi = section.Dims.GetValueOrDefault("h_i", section.Dims.GetValueOrDefault("h", 0.0));
                double hj = section.Dims.GetValueOrDefault("h_j", hi);
                double hMid = 0.5 * (hi + hj);
                double tf = section.Dims.GetValueOrDefault("tf", 0.0);
                double tw = section.Dims.GetValueOrDefault("tw", 0.0);
                if (tf > 0.0 && tw > 0.0)
                {
                    double bfi = section.Dims.GetValueOrDefault("bf_i", section.Dims.GetValueOrDefault("bf", section.Dims.GetValueOrDefault("b", 0.0)));
                    double bfj = section.Dims.GetValueOrDefault("bf_j", bfi);
                    double bfMid = 0.5 * (bfi + bfj);
                    double bfb = section.Dims.GetValueOrDefault("bfb", bfMid);
                    double tfb = section.Dims.GetValueOrDefault("tfb", tf);
                    double webH = Math.Max(0.0, hMid - tf - tfb);
                    return bfMid * tf + bfb * tfb + webH * tw;
                }
                double bi = section.Dims.GetValueOrDefault("b_i", section.Dims.GetValueOrDefault("b", section.Dims.GetValueOrDefault("bf", 0.0)));
                double bj = section.Dims.GetValueOrDefault("b_j", bi);
                return 0.5 * (bi + bj) * hMid;
            }
            case "slab":
            case "wall":
            case "user":
                return section.Dims.GetValueOrDefault("area", 0.0);
            default:
                throw new NotSupportedException($"Cannot compute cross-sectional area for shape '{section.Shape}'.");
        }
    }

    public static string InferDefaultSectionId(string role)
    {
        return role.Trim().ToLowerInvariant() switch
        {
            "column" => "COL_500x500",
            "beam" => "BEAM_300x600",
            "brace" or "truss" => "P108x8",
            "slab" or "membrane" => "SLAB_120",
            "wall" => "WALL_250",
            _ => "BEAM_300x600",
        };
    }

    public static UsmMaterial InferMaterialFromSectionOrRole(string? materialHint, string sectionId, string role)
    {
        if (!string.IsNullOrWhiteSpace(materialHint))
        {
            string key = materialHint.Trim().ToUpperInvariant();
            if (key.StartsWith("C", StringComparison.Ordinal))
            {
                return GbLibrary.Concrete(key);
            }
            if (key.StartsWith("Q", StringComparison.Ordinal))
            {
                return GbLibrary.Steel(key);
            }
            if (key.Length >= 4 && key[0] == 'S' && int.TryParse(key.AsSpan(1, 3), out int fyMpa))
            {
                string eqGb = fyMpa switch
                {
                    <= 250 => "Q235",
                    <= 370 => "Q355",
                    <= 405 => "Q390",
                    <= 440 => "Q420",
                    _ => "Q460",
                };
                var mat = GbLibrary.Steel(eqGb, materialId: key);
                mat.Fy = fyMpa * 1000.0;
                return mat;
            }
            throw new ArgumentException($"Unsupported GB material grade '{materialHint}'.");
        }

        string normalizedRole = role.Trim().ToLowerInvariant();
        if (normalizedRole is "brace" or "truss")
        {
            return GbLibrary.Steel("Q355");
        }

        if (TryParseSection(sectionId, "TMP", out var parsed) && parsed != null)
        {
            if (parsed.Shape is "i_section" or "pipe" or "box")
            {
                return GbLibrary.Steel("Q355");
            }
        }

        return GbLibrary.Concrete("C30");
    }

    private static double ParseDimMeters(string token, double mmThreshold)
    {
        double raw = double.Parse(token, CultureInfo.InvariantCulture);
        return raw > mmThreshold ? raw * 0.001 : raw;
    }
}
