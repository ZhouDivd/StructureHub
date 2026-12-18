namespace StructAI.Core;

/// <summary>
/// Structural integrity validator matching Python <c>structai.usm.validate</c>.
/// </summary>
public static class UsmValidator
{
    private static readonly HashSet<string> AllowedMaterialTypes = new() { "concrete", "steel", "other" };
    private static readonly HashSet<string> AllowedSectionShapes = new() { "rect", "i_section", "pipe", "box", "slab", "wall", "tapered", "user" };
    private static readonly HashSet<string> AllowedMemberRoles = new() { "column", "beam", "brace", "truss", "other" };
    private static readonly HashSet<string> AllowedAreaTypes = new() { "slab", "wall", "membrane" };
    private static readonly HashSet<string> AllowedPatternTypes = new() { "dead", "live", "wind", "seismic", "temperature", "other" };

    public static List<string> Validate(UsmModel model)
    {
        var errors = new List<string>();

        if (model.Meta.UsmVersion != "0.1")
        {
            errors.Add($"Unsupported usm_version: {model.Meta.UsmVersion}");
        }
        if (string.IsNullOrWhiteSpace(model.Meta.Project))
        {
            errors.Add("Meta.Project must be non-empty.");
        }
        if (model.Meta.Units != "kN_m_C")
        {
            errors.Add($"Unsupported Meta.Units: {model.Meta.Units}");
        }

        var matIds = CheckUniqueIds(model.Materials, m => m.Id, "material", errors);
        var secIds = CheckUniqueIds(model.Sections, s => s.Id, "section", errors);
        var nodeIds = CheckUniqueIds(model.Nodes, n => n.Id, "node", errors);
        var memberIds = CheckUniqueIds(model.Members, m => m.Id, "member", errors);
        var areaIds = CheckUniqueIds(model.Areas, a => a.Id, "area", errors);
        var patIds = CheckUniqueIds(model.LoadPatterns, p => p.Id, "load_pattern", errors);
        CheckUniqueIds(model.Combinations, c => c.Id, "combination", errors);

        foreach (var mat in model.Materials)
        {
            if (!AllowedMaterialTypes.Contains(mat.Type))
            {
                errors.Add($"Material {mat.Id} has unsupported type {mat.Type}");
            }
            if (mat.E <= 0.0)
            {
                errors.Add($"Material {mat.Id} must have E > 0");
            }
            if (mat.Nu < 0.0 || mat.Nu > 0.5)
            {
                errors.Add($"Material {mat.Id} nu must be in [0, 0.5]");
            }
            if (mat.Density < 0.0)
            {
                errors.Add($"Material {mat.Id} density must be >= 0");
            }
        }

        foreach (var sec in model.Sections)
        {
            if (!AllowedSectionShapes.Contains(sec.Shape))
            {
                errors.Add($"Section {sec.Id} has unsupported shape {sec.Shape}");
            }
            if (!matIds.Contains(sec.MaterialId))
            {
                errors.Add($"Section {sec.Id} references unknown material {sec.MaterialId}");
            }
        }

        var nodeMap = new Dictionary<string, double[]>();
        foreach (var node in model.Nodes)
        {
            if (node.Xyz.Length != 3)
            {
                errors.Add($"Node {node.Id} xyz must have 3 elements.");
            }
            if (node.Restraint.Length != 6)
            {
                errors.Add($"Node {node.Id} restraint must have 6 elements.");
            }
            nodeMap[node.Id] = node.Xyz;
        }

        foreach (var m in model.Members)
        {
            if (!AllowedMemberRoles.Contains(m.Role))
            {
                errors.Add($"Member {m.Id} has unsupported role {m.Role}");
            }
            if (!nodeIds.Contains(m.INode))
            {
                errors.Add($"Member {m.Id} references unknown i_node {m.INode}");
            }
            if (!nodeIds.Contains(m.JNode))
            {
                errors.Add($"Member {m.Id} references unknown j_node {m.JNode}");
            }
            if (!secIds.Contains(m.SectionId))
            {
                errors.Add($"Member {m.Id} references unknown section {m.SectionId}");
            }
            if (nodeMap.TryGetValue(m.INode, out var p1) && nodeMap.TryGetValue(m.JNode, out var p2)
                && p1.Length == 3 && p2.Length == 3)
            {
                double dx = p2[0] - p1[0];
                double dy = p2[1] - p1[1];
                double dz = p2[2] - p1[2];
                double len = Math.Sqrt(dx * dx + dy * dy + dz * dz);
                if (len < 1.0e-6)
                {
                    errors.Add($"Member {m.Id} has zero length ({len:E2} m)");
                }
            }
            if (m.ReleasesI.Length != 6 || m.ReleasesJ.Length != 6)
            {
                errors.Add($"Member {m.Id} releases_i/j must have 6 elements.");
            }
            if (m.CardinalPoint < 1 || m.CardinalPoint > 11)
            {
                errors.Add($"Member {m.Id} cardinal_point must be between 1 and 11.");
            }
            if (m.OffsetLocal.Length != 3)
            {
                errors.Add($"Member {m.Id} offset_local must have 3 elements.");
            }

            ValidateAxes(m.Id, m.LocalAxes, errors);
        }

        foreach (var area in model.Areas)
        {
            if (!AllowedAreaTypes.Contains(area.Type))
            {
                errors.Add($"Area {area.Id} has unsupported type {area.Type}");
            }
            if (area.NodeIds.Count < 3)
            {
                errors.Add($"Area {area.Id} must have at least 3 nodes");
            }
            if (area.Thickness <= 0.0)
            {
                errors.Add($"Area {area.Id} thickness must be > 0");
            }
            if (!matIds.Contains(area.MaterialId))
            {
                errors.Add($"Area {area.Id} references unknown material {area.MaterialId}");
            }
            foreach (var nid in area.NodeIds)
            {
                if (!nodeIds.Contains(nid))
                {
                    errors.Add($"Area {area.Id} references unknown node {nid}");
                }
            }
        }

        foreach (var pat in model.LoadPatterns)
        {
            if (!AllowedPatternTypes.Contains(pat.Type))
            {
                errors.Add($"LoadPattern {pat.Id} has unsupported type {pat.Type}");
            }
            if (pat.SelfWeightFactor < 0.0)
            {
                errors.Add($"LoadPattern {pat.Id} self_weight_factor must be >= 0");
            }
        }

        foreach (var pl in model.Loads.Point)
        {
            if (!nodeIds.Contains(pl.NodeId))
            {
                errors.Add($"PointLoad references unknown node {pl.NodeId}");
            }
            if (!patIds.Contains(pl.Pattern))
            {
                errors.Add($"PointLoad references unknown pattern {pl.Pattern}");
            }
            if (pl.Forces.Length != 6)
            {
                errors.Add($"PointLoad on {pl.NodeId} forces must have 6 elements.");
            }
        }

        foreach (var ll in model.Loads.Line)
        {
            if (!memberIds.Contains(ll.MemberId))
            {
                errors.Add($"LineLoad references unknown member {ll.MemberId}");
            }
            if (!patIds.Contains(ll.Pattern))
            {
                errors.Add($"LineLoad references unknown pattern {ll.Pattern}");
            }
        }

        foreach (var al in model.Loads.Area)
        {
            if (!areaIds.Contains(al.AreaId))
            {
                errors.Add($"AreaLoad references unknown area {al.AreaId}");
            }
            if (!patIds.Contains(al.Pattern))
            {
                errors.Add($"AreaLoad references unknown pattern {al.Pattern}");
            }
        }

        foreach (var sl in model.Loads.SlabLine)
        {
            if (!areaIds.Contains(sl.AreaId))
            {
                errors.Add($"SlabLineLoad references unknown area {sl.AreaId}");
            }
            if (!patIds.Contains(sl.Pattern))
            {
                errors.Add($"SlabLineLoad references unknown pattern {sl.Pattern}");
            }
            if (sl.P1.Length < 2 || sl.P2.Length < 2)
            {
                errors.Add($"SlabLineLoad on {sl.AreaId} p1 and p2 must have at least 2 elements.");
            }
            else
            {
                double dx = sl.P2[0] - sl.P1[0];
                double dy = sl.P2[1] - sl.P1[1];
                double span = Math.Sqrt(dx * dx + dy * dy);
                if (span <= 1e-4)
                {
                    errors.Add($"SlabLineLoad on {sl.AreaId} span must be > 1e-4.");
                }
            }
            if (sl.Width <= 0.0)
            {
                errors.Add($"SlabLineLoad on {sl.AreaId} width must be > 0.");
            }
        }

        foreach (var tl in model.Loads.Temperature)
        {
            if (tl.TargetType.Equals("member", StringComparison.OrdinalIgnoreCase))
            {
                if (!memberIds.Contains(tl.TargetId))
                {
                    errors.Add($"TemperatureLoad references unknown member {tl.TargetId}");
                }
            }
            else if (tl.TargetType.Equals("area", StringComparison.OrdinalIgnoreCase))
            {
                if (!areaIds.Contains(tl.TargetId))
                {
                    errors.Add($"TemperatureLoad references unknown area {tl.TargetId}");
                }
            }
            else
            {
                errors.Add($"TemperatureLoad has unsupported target_type {tl.TargetType}");
            }
            if (!patIds.Contains(tl.Pattern))
            {
                errors.Add($"TemperatureLoad references unknown pattern {tl.Pattern}");
            }
        }

        foreach (var comb in model.Combinations)
        {
            foreach (var pat in comb.Factors.Keys)
            {
                if (!patIds.Contains(pat))
                {
                    errors.Add($"Combination {comb.Id} references unknown pattern {pat}");
                }
            }
        }

        return errors;
    }

    public static void AssertValid(UsmModel model)
    {
        var errs = Validate(model);
        if (errs.Count > 0)
        {
            throw new InvalidDataException("Invalid USM model:\n- " + string.Join("\n- ", errs));
        }
    }

    private static HashSet<string> CheckUniqueIds<T>(
        IEnumerable<T> items,
        Func<T, string> selector,
        string label,
        List<string> errors)
    {
        var seen = new HashSet<string>();
        foreach (var item in items)
        {
            string id = selector(item);
            if (string.IsNullOrWhiteSpace(id))
            {
                errors.Add($"Empty {label} id encountered.");
                continue;
            }
            if (!seen.Add(id))
            {
                errors.Add($"Duplicate {label} id: {id}");
            }
        }
        return seen;
    }

    private static void ValidateAxes(string memberId, LocalAxes axes, List<string> errors)
    {
        var e1 = axes.E1;
        var e2 = axes.E2;
        var e3 = axes.E3;
        if (e1.Length != 3 || e2.Length != 3 || e3.Length != 3)
        {
            errors.Add($"Member {memberId} local_axes vectors must have length 3.");
            return;
        }

        foreach (var (name, vec) in new[] { ("e1", e1), ("e2", e2), ("e3", e3) })
        {
            double norm = Math.Sqrt(vec[0] * vec[0] + vec[1] * vec[1] + vec[2] * vec[2]);
            if (Math.Abs(norm - 1.0) > 1.0e-4)
            {
                errors.Add($"Member {memberId} local_axes.{name} is not unit length ({norm})");
            }
        }

        double cx = e1[1] * e2[2] - e1[2] * e2[1];
        double cy = e1[2] * e2[0] - e1[0] * e2[2];
        double cz = e1[0] * e2[1] - e1[1] * e2[0];
        double dotC = cx * e3[0] + cy * e3[1] + cz * e3[2];
        if (Math.Abs(dotC - 1.0) > 1.0e-4)
        {
            errors.Add($"Member {memberId} local_axes are not orthonormal right-handed (e1 x e2 . e3 = {dotC})");
        }
    }
}
