namespace StructAI.Core;

public sealed class EquilibriumCaseReport
{
    public string PatternId { get; set; } = string.Empty;
    public bool HasSelfWeight { get; set; }
    public double ExpectedAppliedFx { get; set; }
    public double ExpectedAppliedFy { get; set; }
    public double ExpectedAppliedFz { get; set; }
    public double ExpectedSelfWeightFz { get; set; }
    public double ActualReactionFx { get; set; }
    public double ActualReactionFy { get; set; }
    public double ActualReactionFz { get; set; }
    public double ResidualFx { get; set; }
    public double ResidualFy { get; set; }
    public double ResidualFz { get; set; }
    public double MaxRelativeError { get; set; }
    public double Tolerance { get; set; }
    public bool Passed { get; set; }
}

public sealed class EquilibriumReport
{
    public List<EquilibriumCaseReport> Cases { get; set; } = new();
    public bool AllPassed { get; set; }
    public string Summary { get; set; } = string.Empty;
}

/// <summary>
/// Verifies global static equilibrium (Sum(Reaction) + Sum(Applied + SelfWeight) = 0) across solved load patterns.
/// </summary>
public static class EquilibriumChecker
{
    public static EquilibriumReport Evaluate(
        UsmModel model,
        double nonSelfWeightTol = 0.001,
        double selfWeightTol = 0.05)
    {
        var report = new EquilibriumReport();
        if (model.Results == null || model.Results.BaseReactions.Count == 0)
        {
            report.AllPassed = false;
            report.Summary = "No base reactions available in USM results.";
            return report;
        }

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz, StringComparer.Ordinal);
        var matMap = model.Materials.ToDictionary(m => m.Id, StringComparer.Ordinal);
        var secMap = model.Sections.ToDictionary(s => s.Id, StringComparer.Ordinal);
        var memberMap = model.Members.ToDictionary(m => m.Id, StringComparer.Ordinal);
        var areaMap = model.Areas.ToDictionary(a => a.Id, StringComparer.Ordinal);

        double baseSelfWeightFz = ComputeTheoreticalSelfWeightFz(model, nodeMap, matMap, secMap);

        foreach (var pat in model.LoadPatterns)
        {
            if (!model.Results.BaseReactions.TryGetValue(pat.Id, out var reaction))
            {
                continue;
            }

            double fx = 0.0, fy = 0.0, fz = 0.0;

            foreach (var pl in model.Loads.Point.Where(p => p.Pattern.Equals(pat.Id, StringComparison.OrdinalIgnoreCase)))
            {
                fx += pl.Forces[0];
                fy += pl.Forces[1];
                fz += pl.Forces[2];
            }

            foreach (var ll in model.Loads.Line.Where(l => l.Pattern.Equals(pat.Id, StringComparison.OrdinalIgnoreCase)))
            {
                if (!memberMap.TryGetValue(ll.MemberId, out var mem))
                {
                    continue;
                }
                double length = MemberLength(mem, nodeMap);
                double span = Math.Max(0.0, ll.DistJ - ll.DistI);
                double totalForce = 0.5 * (ll.ValI + ll.ValJ) * length * span;
                var (dfx, dfy, dfz) = ProjectDirectionalForce(totalForce, ll.Direction, mem.LocalAxes);
                fx += dfx;
                fy += dfy;
                fz += dfz;
            }

            foreach (var al in model.Loads.Area.Where(a => a.Pattern.Equals(pat.Id, StringComparison.OrdinalIgnoreCase)))
            {
                if (!areaMap.TryGetValue(al.AreaId, out var area))
                {
                    continue;
                }
                double polyArea = ComputeArea3D(area, nodeMap);
                double totalForce = al.Value * polyArea;
                var (dfx, dfy, dfz) = ProjectDirectionalForce(totalForce, al.Direction, null);
                fx += dfx;
                fy += dfy;
                fz += dfz;
            }

            bool hasSw = pat.SelfWeightFactor > 0.0;
            double swFz = hasSw ? pat.SelfWeightFactor * baseSelfWeightFz : 0.0;
            double totalFx = fx;
            double totalFy = fy;
            double totalFz = fz + swFz;

            double resFx = reaction.Fx + totalFx;
            double resFy = reaction.Fy + totalFy;
            double resFz = reaction.Fz + totalFz;

            double totalMag = Math.Sqrt(totalFx * totalFx + totalFy * totalFy + totalFz * totalFz);
            double reactMag = Math.Sqrt(reaction.Fx * reaction.Fx + reaction.Fy * reaction.Fy + reaction.Fz * reaction.Fz);
            double resMag = Math.Sqrt(resFx * resFx + resFy * resFy + resFz * resFz);

            double relErr = (totalMag < 1.0e-6 && reactMag < 1.0e-6)
                ? 0.0
                : resMag / Math.Max(totalMag, 1.0e-6);

            // Pure thermal / self-equilibrating temperature load has zero external net force;
            // allow numerical noise residual up to 1e-3 kN without failing division-by-1.0.
            if (pat.Type.Equals("temperature", StringComparison.OrdinalIgnoreCase) && totalMag < 1.0e-6)
            {
                relErr = resMag < 1.0e-2 ? 0.0 : resMag;
            }

            double tol = hasSw ? selfWeightTol : nonSelfWeightTol;
            bool passed = relErr <= tol;

            report.Cases.Add(new EquilibriumCaseReport
            {
                PatternId = pat.Id,
                HasSelfWeight = hasSw,
                ExpectedAppliedFx = fx,
                ExpectedAppliedFy = fy,
                ExpectedAppliedFz = fz,
                ExpectedSelfWeightFz = swFz,
                ActualReactionFx = reaction.Fx,
                ActualReactionFy = reaction.Fy,
                ActualReactionFz = reaction.Fz,
                ResidualFx = resFx,
                ResidualFy = resFy,
                ResidualFz = resFz,
                MaxRelativeError = relErr,
                Tolerance = tol,
                Passed = passed,
            });
        }

        report.AllPassed = report.Cases.Count > 0 && report.Cases.All(c => c.Passed);
        report.Summary = report.Cases.Count == 0
            ? "No matching load patterns found in BaseReactions."
            : string.Join("; ", report.Cases.Select(c =>
                $"{c.PatternId}: err={c.MaxRelativeError:P3} (tol={c.Tolerance:P1}) [{(c.Passed ? "PASS" : "FAIL")}]"));
        return report;
    }

    public static EquilibriumReport AssertBalanced(
        UsmModel model,
        double nonSelfWeightTol = 0.001,
        double selfWeightTol = 0.05)
    {
        var report = Evaluate(model, nonSelfWeightTol, selfWeightTol);
        if (!report.AllPassed)
        {
            throw new InvalidOperationException($"Global equilibrium check failed: {report.Summary}");
        }
        return report;
    }

    private static double ComputeTheoreticalSelfWeightFz(
        UsmModel model,
        Dictionary<string, double[]> nodeMap,
        Dictionary<string, UsmMaterial> matMap,
        Dictionary<string, UsmSection> secMap)
    {
        double weight = 0.0;

        foreach (var mem in model.Members)
        {
            if (!secMap.TryGetValue(mem.SectionId, out var sec) || !matMap.TryGetValue(sec.MaterialId, out var mat))
            {
                continue;
            }
            double len = MemberLength(mem, nodeMap);
            double areaM2 = SectionCatalog.ComputeAreaM2(sec);
            weight += len * areaM2 * mat.Density;
        }

        foreach (var area in model.Areas)
        {
            if (!matMap.TryGetValue(area.MaterialId, out var mat))
            {
                continue;
            }
            double polyArea = ComputeArea3D(area, nodeMap);
            weight += polyArea * area.Thickness * mat.Density;
        }

        return -weight;
    }

    private static double MemberLength(UsmMember mem, Dictionary<string, double[]> nodeMap)
    {
        if (!nodeMap.TryGetValue(mem.INode, out var p1) || !nodeMap.TryGetValue(mem.JNode, out var p2))
        {
            return 0.0;
        }
        double dx = p2[0] - p1[0];
        double dy = p2[1] - p1[1];
        double dz = p2[2] - p1[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static double ComputeArea3D(UsmArea area, Dictionary<string, double[]> nodeMap)
    {
        var pts = new List<double[]>(area.NodeIds.Count);
        foreach (string nid in area.NodeIds)
        {
            if (nodeMap.TryGetValue(nid, out var xyz))
            {
                pts.Add(xyz);
            }
        }
        if (pts.Count < 3)
        {
            return 0.0;
        }

        // Newell's method for 3D planar/near-planar polygon area
        double nx = 0, ny = 0, nz = 0;
        for (int i = 0; i < pts.Count; i++)
        {
            var a = pts[i];
            var b = pts[(i + 1) % pts.Count];
            nx += (a[1] - b[1]) * (a[2] + b[2]);
            ny += (a[2] - b[2]) * (a[0] + b[0]);
            nz += (a[0] - b[0]) * (a[1] + b[1]);
        }
        return 0.5 * Math.Sqrt(nx * nx + ny * ny + nz * nz);
    }

    private static (double Fx, double Fy, double Fz) ProjectDirectionalForce(
        double magnitude,
        string direction,
        LocalAxes? axes)
    {
        return direction.Trim().ToLowerInvariant() switch
        {
            "gravity" => (0.0, 0.0, -magnitude),
            "global_x" or "x" => (magnitude, 0.0, 0.0),
            "global_y" or "y" => (0.0, magnitude, 0.0),
            "global_z" or "z" => (0.0, 0.0, magnitude),
            "local_1" or "local1" when axes != null => (magnitude * axes.E1[0], magnitude * axes.E1[1], magnitude * axes.E1[2]),
            "local_2" or "local2" when axes != null => (magnitude * axes.E2[0], magnitude * axes.E2[1], magnitude * axes.E2[2]),
            "local_3" or "local3" when axes != null => (magnitude * axes.E3[0], magnitude * axes.E3[1], magnitude * axes.E3[2]),
            _ => (0.0, 0.0, -magnitude),
        };
    }
}
