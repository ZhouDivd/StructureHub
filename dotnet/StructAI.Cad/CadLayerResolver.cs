using System.Globalization;

namespace StructAI.Cad;

internal static class CadLayerResolver
{
    internal static CadLayerRule? ResolveLayerRule(string layerName, CadConversionMapping? mapping)
    {
        if (mapping?.Layers == null || mapping.Layers.Count == 0)
        {
            return null;
        }
        return mapping.Layers.TryGetValue(layerName, out var rule) ? rule : null;
    }

    internal static bool ShouldSkipLayer(string layerName, CadLayerRule? rule, CadConversionMapping? mapping)
    {
        if (rule != null)
        {
            return rule.Skip;
        }
        if (mapping?.IgnoreUnmappedLayers == true)
        {
            return true;
        }
        string lower = layerName.ToLowerInvariant();
        return lower is "defpoints" or "dim" or "dims" or "dimension" or "text" or "axis" or "grid" or "hatch"
            || lower.Contains("标注") || lower.Contains("轴线") || lower.Contains("轴网") || lower.Contains("填充") || lower.Contains("图框");
    }

    internal static Dictionary<string, string> BuildBaseUserText(CadLayerRule? rule, out string role)
    {
        var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        role = rule?.Role?.Trim().ToLowerInvariant() ?? string.Empty;
        if (!string.IsNullOrEmpty(role))
        {
            ut["str.role"] = role;
        }
        if (!string.IsNullOrWhiteSpace(rule?.Section))
        {
            ut["str.section"] = rule.Section.Trim();
        }
        if (!string.IsNullOrWhiteSpace(rule?.Material))
        {
            ut["str.material"] = rule.Material.Trim();
        }
        if (rule?.Beta is double beta && Math.Abs(beta) > 1.0e-6)
        {
            ut["str.beta"] = beta.ToString(CultureInfo.InvariantCulture);
        }
        if (!string.IsNullOrWhiteSpace(rule?.Release))
        {
            ut["str.release"] = rule.Release.Trim();
        }
        if (!string.IsNullOrWhiteSpace(rule?.Restraint))
        {
            ut["str.restraint"] = rule.Restraint.Trim();
        }
        return ut;
    }

    internal static string InferRoleFromLayerName(string layerName, string defaultRole)
    {
        string lower = layerName.ToLowerInvariant();
        if (lower.Contains("support") || lower.Contains("支座") || lower.Contains("柱脚"))
            return "support";
        if (lower.Contains("column") || lower.Contains("col") || lower.Contains("柱"))
            return "column";
        if (lower.Contains("brace") || lower.Contains("支撑") || lower.Contains("系杆"))
            return "brace";
        if (lower.Contains("truss") || lower.Contains("桁架") || lower.Contains("网架"))
            return "truss";
        if (lower.Contains("wall") || lower.Contains("墙"))
            return "wall";
        if (lower.Contains("slab") || lower.Contains("板"))
            return "slab";
        if (lower.Contains("beam") || lower.Contains("girder") || lower.Contains("purlin") || lower.Contains("梁") || lower.Contains("檩"))
            return "beam";
        return defaultRole;
    }

    internal static double[] OffsetZIfFlat(double[] pt, double zOffset)
        => pt[2] == 0.0 && zOffset != 0.0
            ? new[] { pt[0], pt[1], zOffset }
            : new[] { pt[0], pt[1], pt[2] };
}
