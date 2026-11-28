using System.Globalization;

namespace StructAI.Core;

/// <summary>
/// Parses StructAI UserText attributes (`str.*`) into typed structural fields.
/// </summary>
public static class UserTextParser
{
    public static Dictionary<string, string> NormalizeKeys(IReadOnlyDictionary<string, string>? raw)
    {
        var dict = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        if (raw == null)
        {
            return dict;
        }
        foreach (var kv in raw)
        {
            if (!string.IsNullOrWhiteSpace(kv.Key) && kv.Value != null)
            {
                dict[kv.Key.Trim()] = kv.Value.Trim();
            }
        }
        return dict;
    }

    public static (bool[] ReleasesI, bool[] ReleasesJ) ParseRelease(string? value)
    {
        var relI = new bool[6];
        var relJ = new bool[6];
        if (string.IsNullOrWhiteSpace(value))
        {
            return (relI, relJ);
        }

        string trimmed = value.Trim();
        if (trimmed.Equals("pin", StringComparison.OrdinalIgnoreCase)
            || trimmed.Equals("pinned", StringComparison.OrdinalIgnoreCase)
            || trimmed.Equals("hinge", StringComparison.OrdinalIgnoreCase))
        {
            relI[4] = true;
            relI[5] = true;
            relJ[4] = true;
            relJ[5] = true;
            return (relI, relJ);
        }

        foreach (string rawPart in trimmed.Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            int colonIdx = rawPart.IndexOf(':');
            if (colonIdx < 0)
            {
                ApplyReleaseTokens(rawPart, relI);
                ApplyReleaseTokens(rawPart, relJ);
                continue;
            }

            string endSpec = rawPart[..colonIdx].Trim().ToLowerInvariant();
            string dofSpec = rawPart[(colonIdx + 1)..].Trim();
            if (endSpec is "i" or "start")
            {
                ApplyReleaseTokens(dofSpec, relI);
            }
            else if (endSpec is "j" or "end")
            {
                ApplyReleaseTokens(dofSpec, relJ);
            }
            else if (endSpec is "both" or "ij" or "all")
            {
                ApplyReleaseTokens(dofSpec, relI);
                ApplyReleaseTokens(dofSpec, relJ);
            }
        }

        return (relI, relJ);
    }

    public static bool[] ParseRestraint(string? value)
    {
        var rest = new bool[6];
        if (string.IsNullOrWhiteSpace(value))
        {
            return rest;
        }

        string trimmed = value.Trim();
        string lower = trimmed.ToLowerInvariant();
        if (lower is "fixed" or "fix" or "rigid")
        {
            return new[] { true, true, true, true, true, true };
        }
        if (lower is "pinned" or "pin" or "hinge")
        {
            return new[] { true, true, true, false, false, false };
        }
        if (lower is "roller_z" or "roller")
        {
            return new[] { false, false, true, false, false, false };
        }

        if (trimmed.Length == 6 && trimmed.All(c => c is '0' or '1'))
        {
            for (int i = 0; i < 6; i++)
            {
                rest[i] = trimmed[i] == '1';
            }
            return rest;
        }

        string[] parts = trimmed.Split(new[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (parts.Length == 6 && parts.All(p => p is "0" or "1" or "true" or "false" or "True" or "False"))
        {
            for (int i = 0; i < 6; i++)
            {
                rest[i] = parts[i] == "1" || parts[i].Equals("true", StringComparison.OrdinalIgnoreCase);
            }
            return rest;
        }

        ApplyReleaseTokens(trimmed, rest);
        return rest;
    }

    public static IEnumerable<(string Pattern, string Spec)> EnumerateLoads(IReadOnlyDictionary<string, string> userText)
    {
        const string prefix = "str.load.";
        foreach (var kv in userText)
        {
            if (kv.Key.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            {
                string pat = kv.Key[prefix.Length..].Trim();
                if (!string.IsNullOrWhiteSpace(pat) && !string.IsNullOrWhiteSpace(kv.Value))
                {
                    yield return (pat, kv.Value.Trim());
                }
            }
        }
    }

    public static (double Value, string Direction) ParseAreaLoad(string spec)
    {
        string[] parts = spec.Split('@', 2, StringSplitOptions.TrimEntries);
        double val = double.Parse(parts[0], CultureInfo.InvariantCulture);
        string dir = parts.Length > 1 && !string.IsNullOrWhiteSpace(parts[1])
            ? parts[1].ToLowerInvariant()
            : "gravity";
        return (val, dir);
    }

    public static (double ValI, double ValJ, string Direction) ParseLineLoad(string spec)
    {
        string[] parts = spec.Split('@', 2, StringSplitOptions.TrimEntries);
        string dir = parts.Length > 1 && !string.IsNullOrWhiteSpace(parts[1])
            ? parts[1].ToLowerInvariant()
            : "gravity";
        string[] vals = parts[0].Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        double valI = double.Parse(vals[0], CultureInfo.InvariantCulture);
        double valJ = vals.Length > 1 ? double.Parse(vals[1], CultureInfo.InvariantCulture) : valI;
        return (valI, valJ, dir);
    }

    public static double[] ParsePointLoad(string spec)
    {
        var forces = new double[6];
        string[] parts = spec.Split('@', 2, StringSplitOptions.TrimEntries);
        string[] nums = parts[0].Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);

        if (parts.Length == 2 && nums.Length == 1)
        {
            double v = double.Parse(nums[0], CultureInfo.InvariantCulture);
            switch (parts[1].Trim().ToLowerInvariant())
            {
                case "global_x" or "x":
                    forces[0] = v;
                    return forces;
                case "global_y" or "y":
                    forces[1] = v;
                    return forces;
                case "global_z" or "z":
                    forces[2] = v;
                    return forces;
                case "gravity":
                    forces[2] = -v;
                    return forces;
            }
        }

        if (nums.Length is not (3 or 6))
        {
            throw new FormatException($"Point load '{spec}' must contain 3 or 6 numeric components.");
        }
        for (int i = 0; i < nums.Length; i++)
        {
            forces[i] = double.Parse(nums[i], CultureInfo.InvariantCulture);
        }
        return forces;
    }

    public static int ParseCardinalPoint(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return 10;
        }
        return int.TryParse(value.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out int cp)
            && cp >= 1 && cp <= 11
            ? cp
            : 10;
    }

    public static double[] ParseLocalOffset(string? value)
    {
        var offset = new double[3];
        if (string.IsNullOrWhiteSpace(value))
        {
            return offset;
        }
        string[] parts = value.Split(',', StringSplitOptions.TrimEntries);
        for (int i = 0; i < Math.Min(3, parts.Length); i++)
        {
            if (double.TryParse(parts[i], NumberStyles.Float, CultureInfo.InvariantCulture, out double v))
            {
                offset[i] = v;
            }
        }
        return offset;
    }

    private static void ApplyReleaseTokens(string dofSpec, bool[] target)
    {
        if (dofSpec.Length == 6 && dofSpec.All(c => c is '0' or '1'))
        {
            for (int i = 0; i < 6; i++)
            {
                if (dofSpec[i] == '1')
                {
                    target[i] = true;
                }
            }
            return;
        }

        string upper = dofSpec.ToUpperInvariant();
        if (upper.Contains("U1") || upper.Contains("FX") || System.Text.RegularExpressions.Regex.IsMatch(upper, @"(?<![A-Z0-9])P(?![A-Z0-9])"))
            target[0] = true;
        if (upper.Contains("U2") || upper.Contains("FY") || upper.Contains("V2"))
            target[1] = true;
        if (upper.Contains("U3") || upper.Contains("FZ") || upper.Contains("V3"))
            target[2] = true;
        if (upper.Contains("R1") || upper.Contains("MX") || System.Text.RegularExpressions.Regex.IsMatch(upper, @"(?<![A-Z0-9])T(?![A-Z0-9])"))
            target[3] = true;
        if (upper.Contains("R2") || upper.Contains("MY") || upper.Contains("M2"))
            target[4] = true;
        if (upper.Contains("R3") || upper.Contains("MZ") || upper.Contains("M3"))
            target[5] = true;
    }
}
