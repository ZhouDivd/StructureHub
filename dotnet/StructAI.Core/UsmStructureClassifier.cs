using System.Text.RegularExpressions;

namespace StructAI.Core;

public static partial class UsmStructureClassifier
{
    [GeneratedRegex(@"^(?:story\s*\d+|\d+\s*f|level\s*\d+)$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ExplicitStoryGroupRegex();

    public static bool HasStoryConcept(UsmModel model)
    {
        if (model.Stories.Count > 0)
        {
            return true;
        }

        if (model.Members.Count == 0 && model.Areas.Count == 0)
        {
            return false;
        }

        if (model.Members.Any(m => string.Equals(m.Role?.Trim(), "column", StringComparison.OrdinalIgnoreCase)))
        {
            return true;
        }

        if (model.Areas.Any(a =>
                string.Equals(a.Type?.Trim(), "wall", StringComparison.OrdinalIgnoreCase)
                || string.Equals(a.Type?.Trim(), "slab", StringComparison.OrdinalIgnoreCase)))
        {
            return true;
        }

        if (model.Members.Any(m => !string.IsNullOrWhiteSpace(m.Group) && ExplicitStoryGroupRegex().IsMatch(m.Group.Trim())))
        {
            return true;
        }

        return false;
    }
}
