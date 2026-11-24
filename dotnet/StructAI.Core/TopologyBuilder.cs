using System.Globalization;

namespace StructAI.Core;

public interface ISpatialIndex
{
    void Insert(int id, double x, double y, double z);
    int? FindNearestWithin(double x, double y, double z, double tolerance);
}

/// <summary>
/// Pure-C# 3D spatial hash bucket index for tolerance-based node merging.
/// </summary>
public sealed class GridSpatialIndex : ISpatialIndex
{
    private readonly double _cellSize;
    private readonly List<(double X, double Y, double Z)> _points = new();
    private readonly Dictionary<(long, long, long), List<int>> _buckets = new();

    public GridSpatialIndex(double cellSize = 1.0e-3)
    {
        _cellSize = Math.Max(cellSize, 1.0e-6);
    }

    public void Insert(int id, double x, double y, double z)
    {
        while (_points.Count <= id)
        {
            _points.Add((0, 0, 0));
        }
        _points[id] = (x, y, z);

        var cell = GetCell(x, y, z);
        if (!_buckets.TryGetValue(cell, out var list))
        {
            list = new List<int>();
            _buckets[cell] = list;
        }
        list.Add(id);
    }

    public int? FindNearestWithin(double x, double y, double z, double tolerance)
    {
        double tolSq = tolerance * tolerance;
        var (cx, cy, cz) = GetCell(x, y, z);
        int range = (int)Math.Ceiling(tolerance / _cellSize);

        int? bestId = null;
        double bestDistSq = double.MaxValue;

        for (long dx = -range; dx <= range; dx++)
        {
            for (long dy = -range; dy <= range; dy++)
            {
                for (long dz = -range; dz <= range; dz++)
                {
                    if (!_buckets.TryGetValue((cx + dx, cy + dy, cz + dz), out var ids))
                    {
                        continue;
                    }
                    foreach (int id in ids)
                    {
                        var pt = _points[id];
                        double ddx = pt.X - x;
                        double ddy = pt.Y - y;
                        double ddz = pt.Z - z;
                        double distSq = ddx * ddx + ddy * ddy + ddz * ddz;
                        if (distSq <= tolSq && distSq < bestDistSq)
                        {
                            bestDistSq = distSq;
                            bestId = id;
                        }
                    }
                }
            }
        }

        return bestId;
    }

    private (long, long, long) GetCell(double x, double y, double z)
        => ((long)Math.Floor(x / _cellSize), (long)Math.Floor(y / _cellSize), (long)Math.Floor(z / _cellSize));
}

public sealed record RawLineElement(
    double[] Start,
    double[] End,
    Dictionary<string, string> UserText,
    string LayerName,
    string? ObjectName = null);

public sealed record RawAreaElement(
    List<double[]> Vertices,
    Dictionary<string, string> UserText,
    string LayerName,
    string? ObjectName = null);

public sealed record RawPointElement(
    double[] Point,
    Dictionary<string, string> UserText,
    string LayerName,
    string? ObjectName = null);

public sealed class TopologyBuildOptions
{
    public string ProjectName { get; set; } = "Rhino_Model";
    public string Source { get; set; } = "rhino";
    public string CreatedBy { get; set; } = "StructAI.Rhino";
    public double NodeMergeToleranceM { get; set; } = 1.0e-3;
    public double MinMemberLengthM { get; set; } = 1.0e-3;
    public bool SplitIntersections { get; set; } = false;
    public bool AutoGenerateGb50009Combos { get; set; } = true;
    public double UnitScaleToMeters { get; set; } = 1.0;
    public Dictionary<string, string>? DocumentMetadata { get; set; }
}

public sealed class TopologyDiagnostics
{
    public int InputLineCount { get; set; }
    public int InputAreaCount { get; set; }
    public int InputPointCount { get; set; }
    public int MergedNodeCount { get; set; }
    public int SplitMemberCount { get; set; }
    public int SkippedZeroLengthMembers { get; set; }
    public int SkippedDuplicateMembers { get; set; }
    public int SkippedDegenerateAreas { get; set; }
    public List<string> HangingNodeIds { get; set; } = new();
    public List<string> Warnings { get; set; } = new();
}

public sealed record TopologyBuildResult(UsmModel Model, TopologyDiagnostics Diagnostics);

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

/// <summary>
/// Converts raw line/area/point geometry + UserText into a validated USM model with topology cleaning.
/// </summary>
public static class TopologyBuilder
{
    public static TopologyBuildResult Build(
        IEnumerable<RawLineElement> lines,
        IEnumerable<RawAreaElement> areas,
        IEnumerable<RawPointElement> points,
        TopologyBuildOptions? options = null,
        ISpatialIndex? spatialIndex = null)
    {
        options ??= new TopologyBuildOptions();
        double scale = options.UnitScaleToMeters > 0.0 ? options.UnitScaleToMeters : 1.0;
        double tol = Math.Max(options.NodeMergeToleranceM, 1.0e-7);
        double minLen = Math.Max(options.MinMemberLengthM, 1.0e-6);
        spatialIndex ??= new GridSpatialIndex(tol);

        var docMeta = UserTextParser.NormalizeKeys(options.DocumentMetadata);
        string projectName = options.ProjectName;
        if (projectName == "Rhino_Model"
            && docMeta.TryGetValue("str.project", out string? metaProj)
            && !string.IsNullOrWhiteSpace(metaProj))
        {
            projectName = metaProj;
        }

        var rawLines = lines
            .Select(l => new RawLineElement(
                ScalePoint(l.Start, scale),
                ScalePoint(l.End, scale),
                UserTextParser.NormalizeKeys(l.UserText),
                l.LayerName,
                l.ObjectName))
            .ToList();

        var rawAreas = areas
            .Select(a => new RawAreaElement(
                a.Vertices.Select(v => ScalePoint(v, scale)).ToList(),
                UserTextParser.NormalizeKeys(a.UserText),
                a.LayerName,
                a.ObjectName))
            .ToList();

        var rawPoints = points
            .Select(p => new RawPointElement(
                ScalePoint(p.Point, scale),
                UserTextParser.NormalizeKeys(p.UserText),
                p.LayerName,
                p.ObjectName))
            .ToList();

        var diagnostics = new TopologyDiagnostics
        {
            InputLineCount = rawLines.Count,
            InputAreaCount = rawAreas.Count,
            InputPointCount = rawPoints.Count,
        };

        if (options.SplitIntersections && rawLines.Count > 1)
        {
            int beforeCount = rawLines.Count;
            rawLines = SplitIntersectingLines(rawLines, tol, minLen);
            diagnostics.SplitMemberCount = Math.Max(0, rawLines.Count - beforeCount);
        }

        var model = new UsmModel
        {
            Meta = new UsmMeta
            {
                UsmVersion = "0.1",
                Project = string.IsNullOrWhiteSpace(projectName) ? "Rhino_Model" : projectName,
                Units = "kN_m_C",
                Source = options.Source,
                CreatedBy = options.CreatedBy,
            },
        };

        var nodes = new List<UsmNode>();
        var usedNodeIds = new HashSet<string>(StringComparer.Ordinal);
        int nodeSeq = 1;
        int rawVertexRequests = 0;

        string GetOrCreateNode(double[] xyz, string? preferredId = null)
        {
            rawVertexRequests++;
            int? existingIdx = spatialIndex.FindNearestWithin(xyz[0], xyz[1], xyz[2], tol);
            if (existingIdx.HasValue)
            {
                return nodes[existingIdx.Value].Id;
            }

            string nodeId = !string.IsNullOrWhiteSpace(preferredId) && usedNodeIds.Add(preferredId)
                ? preferredId
                : NextUniqueId("N", ref nodeSeq, usedNodeIds);

            int newIdx = nodes.Count;
            nodes.Add(new UsmNode
            {
                Id = nodeId,
                Xyz = new[] { xyz[0], xyz[1], xyz[2] },
                Restraint = new bool[6],
                Tags = new List<string>(),
            });
            spatialIndex.Insert(newIdx, xyz[0], xyz[1], xyz[2]);
            return nodeId;
        }

        var nodeLookup = new Dictionary<string, UsmNode>(StringComparer.Ordinal);
        string RegisterPointNode(double[] xyz, string? preferredId = null)
        {
            string nid = GetOrCreateNode(xyz, preferredId);
            if (!nodeLookup.ContainsKey(nid))
            {
                nodeLookup[nid] = nodes.First(n => n.Id == nid);
            }
            return nid;
        }

        var materials = new Dictionary<string, UsmMaterial>(StringComparer.OrdinalIgnoreCase);
        var sections = new Dictionary<string, UsmSection>(StringComparer.Ordinal);

        void EnsureMaterialAndSection(string sectionId, string? matHint, string role, double? thicknessOverride = null)
        {
            UsmMaterial mat = SectionCatalog.InferMaterialFromSectionOrRole(matHint, sectionId, role);
            if (!materials.ContainsKey(mat.Id))
            {
                materials[mat.Id] = mat;
            }

            if (!sections.ContainsKey(sectionId))
            {
                if (SectionCatalog.TryParseSection(sectionId, mat.Id, out var sec) && sec != null)
                {
                    sections[sectionId] = sec;
                }
                else if (thicknessOverride.HasValue && role is "slab" or "wall" or "membrane")
                {
                    sections[sectionId] = new UsmSection
                    {
                        Id = sectionId,
                        Shape = role == "wall" ? "wall" : "slab",
                        Dims = new Dictionary<string, double> { ["thickness"] = thicknessOverride.Value },
                        MaterialId = mat.Id,
                    };
                }
                else
                {
                    throw new ArgumentException($"Unknown section '{sectionId}' (cannot parse dimensions).");
                }
            }
        }

        var referencedPatterns = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        // 1. Points (restraints & point loads)
        var pointLoads = new List<PointLoad>();
        foreach (var pt in rawPoints)
        {
            if (pt.Point.Length != 3)
            {
                continue;
            }

            pt.UserText.TryGetValue("str.id", out string? prefId);
            string nodeId = RegisterPointNode(pt.Point, prefId);
            var node = nodeLookup[nodeId];

            if (pt.UserText.TryGetValue("str.restraint", out string? restStr))
            {
                bool[] rest = UserTextParser.ParseRestraint(restStr);
                for (int i = 0; i < 6; i++)
                {
                    node.Restraint[i] = node.Restraint[i] || rest[i];
                }
            }
            else if (pt.LayerName.Contains("support", StringComparison.OrdinalIgnoreCase)
                || pt.LayerName.Contains("支座", StringComparison.OrdinalIgnoreCase))
            {
                node.Restraint[0] = true;
                node.Restraint[1] = true;
                node.Restraint[2] = true;
            }

            foreach (var (pat, spec) in UserTextParser.EnumerateLoads(pt.UserText))
            {
                double[] forces = UserTextParser.ParsePointLoad(spec);
                pointLoads.Add(new PointLoad
                {
                    NodeId = nodeId,
                    Pattern = pat,
                    Forces = forces,
                });
                referencedPatterns.TryAdd(pat, pat);
            }
        }

        // 2. Members
        var usedMemberIds = new HashSet<string>(StringComparer.Ordinal);
        var undirectedEdges = new HashSet<(string, string)>();
        var referencedNodes = new HashSet<string>(StringComparer.Ordinal);
        var lineLoads = new List<LineLoad>();
        int memberSeq = 1;

        foreach (var line in rawLines)
        {
            if (line.Start.Length != 3 || line.End.Length != 3)
            {
                continue;
            }

            double rawDist = Distance3D(line.Start, line.End);
            if (rawDist < minLen)
            {
                diagnostics.SkippedZeroLengthMembers++;
                diagnostics.Warnings.Add($"Skipped zero-length line (L={rawDist:E2} m) on layer '{line.LayerName}'.");
                continue;
            }

            string iNodeId = RegisterPointNode(line.Start);
            string jNodeId = RegisterPointNode(line.End);
            if (iNodeId == jNodeId)
            {
                diagnostics.SkippedZeroLengthMembers++;
                diagnostics.Warnings.Add($"Skipped line whose endpoints merged to same node '{iNodeId}'.");
                continue;
            }

            var edgeKey = string.CompareOrdinal(iNodeId, jNodeId) < 0 ? (iNodeId, jNodeId) : (jNodeId, iNodeId);
            if (!undirectedEdges.Add(edgeKey))
            {
                diagnostics.SkippedDuplicateMembers++;
                diagnostics.Warnings.Add($"Skipped duplicate member between '{edgeKey.Item1}' and '{edgeKey.Item2}'.");
                continue;
            }

            string role = ResolveMemberRole(line);
            string sectionId = line.UserText.TryGetValue("str.section", out string? secVal) && !string.IsNullOrWhiteSpace(secVal)
                ? secVal
                : SectionCatalog.InferDefaultSectionId(role);
            line.UserText.TryGetValue("str.material", out string? matHint);
            EnsureMaterialAndSection(sectionId, matHint, role);

            double beta = line.UserText.TryGetValue("str.beta", out string? betaStr)
                ? double.Parse(betaStr, CultureInfo.InvariantCulture)
                : 0.0;

            var (relI, relJ) = line.UserText.TryGetValue("str.release", out string? relStr)
                ? UserTextParser.ParseRelease(relStr)
                : (new bool[6], new bool[6]);

            string memberId = line.UserText.TryGetValue("str.id", out string? memIdVal)
                && !string.IsNullOrWhiteSpace(memIdVal)
                && usedMemberIds.Add(memIdVal)
                ? memIdVal
                : NextUniqueId("M", ref memberSeq, usedMemberIds);

            string? group = line.UserText.TryGetValue("str.group", out string? grpVal) && !string.IsNullOrWhiteSpace(grpVal)
                ? grpVal
                : (string.IsNullOrWhiteSpace(line.LayerName) ? null : line.LayerName);

            var pI = nodeLookup[iNodeId].Xyz;
            var pJ = nodeLookup[jNodeId].Xyz;
            var axes = LocalAxesCalculator.ComputeCsiAxes(pI, pJ, beta);

            model.Members.Add(new UsmMember
            {
                Id = memberId,
                INode = iNodeId,
                JNode = jNodeId,
                SectionId = sectionId,
                Role = role,
                LocalAxes = axes,
                Beta = beta,
                ReleasesI = relI,
                ReleasesJ = relJ,
                Group = group,
            });
            referencedNodes.Add(iNodeId);
            referencedNodes.Add(jNodeId);

            foreach (var (pat, spec) in UserTextParser.EnumerateLoads(line.UserText))
            {
                var (valI, valJ, dir) = UserTextParser.ParseLineLoad(spec);
                lineLoads.Add(new LineLoad
                {
                    MemberId = memberId,
                    Pattern = pat,
                    Direction = dir,
                    ValI = valI,
                    ValJ = valJ,
                    DistI = 0.0,
                    DistJ = 1.0,
                });
                referencedPatterns.TryAdd(pat, pat);
            }
        }

        // 3. Areas
        var usedAreaIds = new HashSet<string>(StringComparer.Ordinal);
        var areaLoads = new List<AreaLoad>();
        int areaSeq = 1;

        foreach (var area in rawAreas)
        {
            if (area.Vertices.Count < 3)
            {
                diagnostics.SkippedDegenerateAreas++;
                continue;
            }

            var mergedIds = new List<string>();
            foreach (var v in area.Vertices)
            {
                if (v.Length != 3)
                {
                    continue;
                }
                string nid = RegisterPointNode(v);
                if (mergedIds.Count == 0 || mergedIds[^1] != nid)
                {
                    mergedIds.Add(nid);
                }
            }
            if (mergedIds.Count > 1 && mergedIds[^1] == mergedIds[0])
            {
                mergedIds.RemoveAt(mergedIds.Count - 1);
            }

            if (mergedIds.Distinct(StringComparer.Ordinal).Count() < 3)
            {
                diagnostics.SkippedDegenerateAreas++;
                diagnostics.Warnings.Add($"Skipped degenerate area on layer '{area.LayerName}' with < 3 distinct nodes.");
                continue;
            }

            string areaType = ResolveAreaType(area);
            string sectionId = area.UserText.TryGetValue("str.section", out string? secVal) && !string.IsNullOrWhiteSpace(secVal)
                ? secVal
                : SectionCatalog.InferDefaultSectionId(areaType);

            double thickness = ResolveAreaThickness(area, areaType, sectionId);
            area.UserText.TryGetValue("str.material", out string? matHint);
            EnsureMaterialAndSection(sectionId, matHint, areaType, thicknessOverride: thickness);
            string materialId = sections[sectionId].MaterialId;

            string areaId = area.UserText.TryGetValue("str.id", out string? areaIdVal)
                && !string.IsNullOrWhiteSpace(areaIdVal)
                && usedAreaIds.Add(areaIdVal)
                ? areaIdVal
                : NextUniqueId("A", ref areaSeq, usedAreaIds);

            model.Areas.Add(new UsmArea
            {
                Id = areaId,
                NodeIds = mergedIds,
                Type = areaType,
                Thickness = thickness,
                MaterialId = materialId,
                SectionId = sectionId,
            });
            foreach (string nid in mergedIds)
            {
                referencedNodes.Add(nid);
            }

            foreach (var (pat, spec) in UserTextParser.EnumerateLoads(area.UserText))
            {
                var (val, dir) = UserTextParser.ParseAreaLoad(spec);
                areaLoads.Add(new AreaLoad
                {
                    AreaId = areaId,
                    Pattern = pat,
                    Direction = dir,
                    Value = val,
                });
                referencedPatterns.TryAdd(pat, pat);
            }
        }

        // 4. Hanging node detection
        foreach (var node in nodes)
        {
            bool hasRestraint = node.Restraint.Any(r => r);
            bool hasPtLoad = pointLoads.Any(p => p.NodeId == node.Id);
            if (!referencedNodes.Contains(node.Id) && !hasRestraint && !hasPtLoad)
            {
                diagnostics.HangingNodeIds.Add(node.Id);
                diagnostics.Warnings.Add($"Hanging node detected: {node.Id} at ({node.Xyz[0]:F3}, {node.Xyz[1]:F3}, {node.Xyz[2]:F3}).");
            }
        }

        diagnostics.MergedNodeCount = Math.Max(0, rawVertexRequests - nodes.Count);

        model.Nodes.AddRange(nodes);
        model.Materials.AddRange(materials.Values);
        model.Sections.AddRange(sections.Values);
        model.Loads.Point.AddRange(pointLoads);
        model.Loads.Line.AddRange(lineLoads);
        model.Loads.Area.AddRange(areaLoads);

        // 5. Load patterns (metadata + inferred from loads)
        var patternDict = new Dictionary<string, UsmLoadPattern>(StringComparer.OrdinalIgnoreCase);
        const string patMetaPrefix = "str.pattern.";
        foreach (var kv in docMeta)
        {
            if (kv.Key.StartsWith(patMetaPrefix, StringComparison.OrdinalIgnoreCase))
            {
                string patId = kv.Key[patMetaPrefix.Length..].Trim();
                if (!string.IsNullOrWhiteSpace(patId))
                {
                    patternDict[patId] = ParsePatternMetadata(patId, kv.Value);
                }
            }
        }
        foreach (string patId in referencedPatterns.Keys)
        {
            if (!patternDict.ContainsKey(patId))
            {
                patternDict[patId] = InferLoadPattern(patId);
            }
        }
        if (patternDict.Count == 0 && (model.Members.Count > 0 || model.Areas.Count > 0))
        {
            patternDict["DEAD"] = new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 };
        }
        model.LoadPatterns.AddRange(patternDict.Values);

        // 6. Auto-generate GB 50009 combinations if requested
        if (options.AutoGenerateGb50009Combos)
        {
            string? deadId = model.LoadPatterns.FirstOrDefault(p => p.Type == "dead")?.Id;
            string? liveId = model.LoadPatterns.FirstOrDefault(p => p.Type == "live")?.Id;
            string? windId = model.LoadPatterns.FirstOrDefault(p => p.Type == "wind")?.Id;
            if (!string.IsNullOrWhiteSpace(deadId) && !string.IsNullOrWhiteSpace(liveId))
            {
                model.Combinations.AddRange(GbLibrary.GenerateGb50009Combos(deadId, liveId, windId));
            }
        }

        UsmValidator.AssertValid(model);
        return new TopologyBuildResult(model, diagnostics);
    }

    private static List<RawLineElement> SplitIntersectingLines(
        List<RawLineElement> lines,
        double tol,
        double minLen)
    {
        var splitParams = lines.Select(_ => new List<double> { 0.0, 1.0 }).ToArray();

        for (int i = 0; i < lines.Count; i++)
        {
            double lenA = Distance3D(lines[i].Start, lines[i].End);
            if (lenA < minLen)
            {
                continue;
            }
            for (int j = i + 1; j < lines.Count; j++)
            {
                double lenB = Distance3D(lines[j].Start, lines[j].End);
                if (lenB < minLen)
                {
                    continue;
                }

                if (TrySegmentIntersection(lines[i].Start, lines[i].End, lines[j].Start, lines[j].End, tol, out double s, out double t))
                {
                    double dsTol = tol / lenA;
                    double dtTol = tol / lenB;
                    if (s > dsTol && s < 1.0 - dsTol)
                    {
                        splitParams[i].Add(s);
                    }
                    if (t > dtTol && t < 1.0 - dtTol)
                    {
                        splitParams[j].Add(t);
                    }
                }
            }
        }

        var result = new List<RawLineElement>();
        for (int i = 0; i < lines.Count; i++)
        {
            var line = lines[i];
            double len = Distance3D(line.Start, line.End);
            var sorted = splitParams[i].OrderBy(v => v).ToList();
            var dedup = new List<double> { 0.0 };
            double minParamDelta = Math.Max(tol / Math.Max(len, minLen), 1.0e-6);

            foreach (double val in sorted)
            {
                if (val - dedup[^1] > minParamDelta && 1.0 - val > minParamDelta)
                {
                    dedup.Add(val);
                }
            }
            dedup.Add(1.0);

            if (dedup.Count == 2)
            {
                result.Add(line);
                continue;
            }

            line.UserText.TryGetValue("str.id", out string? baseId);
            line.UserText.TryGetValue("str.release", out string? rawRel);
            var (relI, relJ) = UserTextParser.ParseRelease(rawRel);

            for (int k = 0; k < dedup.Count - 1; k++)
            {
                double t0 = dedup[k];
                double t1 = dedup[k + 1];
                double[] p0 = Lerp(line.Start, line.End, t0);
                double[] p1 = Lerp(line.Start, line.End, t1);
                var subUt = new Dictionary<string, string>(line.UserText, StringComparer.OrdinalIgnoreCase);

                if (!string.IsNullOrWhiteSpace(baseId))
                {
                    subUt["str.id"] = $"{baseId}_{k + 1}";
                }
                if (subUt.ContainsKey("str.release"))
                {
                    subUt.Remove("str.release");
                    string? segRel = FormatSubsegmentRelease(
                        k == 0 ? relI : new bool[6],
                        k == dedup.Count - 2 ? relJ : new bool[6]);
                    if (!string.IsNullOrEmpty(segRel))
                    {
                        subUt["str.release"] = segRel;
                    }
                }

                result.Add(new RawLineElement(p0, p1, subUt, line.LayerName, line.ObjectName));
            }
        }

        return result;
    }

    private static string? FormatSubsegmentRelease(bool[] relI, bool[] relJ)
    {
        var parts = new List<string>();
        if (relI.Any(b => b))
        {
            parts.Add("i:" + string.Concat(relI.Select(b => b ? '1' : '0')));
        }
        if (relJ.Any(b => b))
        {
            parts.Add("j:" + string.Concat(relJ.Select(b => b ? '1' : '0')));
        }
        return parts.Count > 0 ? string.Join(';', parts) : null;
    }

    private static bool TrySegmentIntersection(
        double[] p1, double[] q1,
        double[] p2, double[] q2,
        double tol,
        out double s,
        out double t)
    {
        double d1x = q1[0] - p1[0], d1y = q1[1] - p1[1], d1z = q1[2] - p1[2];
        double d2x = q2[0] - p2[0], d2y = q2[1] - p2[1], d2z = q2[2] - p2[2];
        double rx = p1[0] - p2[0], ry = p1[1] - p2[1], rz = p1[2] - p2[2];

        double a = d1x * d1x + d1y * d1y + d1z * d1z;
        double e = d2x * d2x + d2y * d2y + d2z * d2z;
        double f = d2x * rx + d2y * ry + d2z * rz;

        if (a <= 1e-18 || e <= 1e-18)
        {
            s = 0.0;
            t = 0.0;
            return false;
        }

        double c = d1x * rx + d1y * ry + d1z * rz;
        double b = d1x * d2x + d1y * d2y + d1z * d2z;
        double denom = a * e - b * b;

        if (Math.Abs(denom) < 1e-12 * a * e)
        {
            // Parallel segments: do not invent arbitrary split points unless endpoint touches interior (handled separately if needed)
            s = 0.0;
            t = 0.0;
            return false;
        }

        s = Math.Clamp((b * f - c * e) / denom, 0.0, 1.0);
        t = (b * s + f) / e;
        if (t < 0.0)
        {
            t = 0.0;
            s = Math.Clamp(-c / a, 0.0, 1.0);
        }
        else if (t > 1.0)
        {
            t = 1.0;
            s = Math.Clamp((b - c) / a, 0.0, 1.0);
        }

        double cx = p1[0] + s * d1x - (p2[0] + t * d2x);
        double cy = p1[1] + s * d1y - (p2[1] + t * d2y);
        double cz = p1[2] + s * d1z - (p2[2] + t * d2z);
        double distSq = cx * cx + cy * cy + cz * cz;
        return distSq <= tol * tol;
    }

    private static string ResolveMemberRole(RawLineElement line)
    {
        if (line.UserText.TryGetValue("str.role", out string? roleVal) && !string.IsNullOrWhiteSpace(roleVal))
        {
            string norm = roleVal.Trim().ToLowerInvariant();
            if (norm is "column" or "beam" or "brace" or "truss" or "other")
            {
                return norm;
            }
        }

        string layer = line.LayerName.ToLowerInvariant();
        if (layer.Contains("column") || layer.Contains("col") || layer.Contains("柱"))
            return "column";
        if (layer.Contains("brace") || layer.Contains("支撑"))
            return "brace";
        if (layer.Contains("truss") || layer.Contains("网架") || layer.Contains("桁架"))
            return "truss";
        if (layer.Contains("beam") || layer.Contains("梁"))
            return "beam";

        double dx = line.End[0] - line.Start[0];
        double dy = line.End[1] - line.Start[1];
        double dz = line.End[2] - line.Start[2];
        double horiz = Math.Sqrt(dx * dx + dy * dy);
        double len = Math.Sqrt(dx * dx + dy * dy + dz * dz);
        return horiz < 1.0e-3 * Math.Max(len, 1.0) ? "column" : "beam";
    }

    private static string ResolveAreaType(RawAreaElement area)
    {
        if (area.UserText.TryGetValue("str.role", out string? roleVal) && !string.IsNullOrWhiteSpace(roleVal))
        {
            string norm = roleVal.Trim().ToLowerInvariant();
            if (norm is "slab" or "wall" or "membrane")
            {
                return norm;
            }
        }

        string layer = area.LayerName.ToLowerInvariant();
        if (layer.Contains("wall") || layer.Contains("墙"))
            return "wall";
        if (layer.Contains("membrane"))
            return "membrane";
        if (layer.Contains("slab") || layer.Contains("板"))
            return "slab";

        // Inspect polygon normal Z component
        var n = ComputePolygonNormal(area.Vertices);
        return Math.Abs(n[2]) < 0.35 ? "wall" : "slab";
    }

    private static double ResolveAreaThickness(RawAreaElement area, string areaType, string sectionId)
    {
        if (area.UserText.TryGetValue("str.thickness", out string? thStr)
            && double.TryParse(thStr, NumberStyles.Float, CultureInfo.InvariantCulture, out double thVal)
            && thVal > 0.0)
        {
            return thVal > 5.0 ? thVal * 0.001 : thVal;
        }
        if (SectionCatalog.TryParseSection(sectionId, "TMP", out var sec)
            && sec != null
            && sec.Dims.TryGetValue("thickness", out double secTh))
        {
            return secTh;
        }
        return areaType == "wall" ? 0.25 : 0.12;
    }

    private static UsmLoadPattern ParsePatternMetadata(string patternId, string spec)
    {
        string[] parts = spec.Split(':', 2, StringSplitOptions.TrimEntries);
        string pType = parts[0].ToLowerInvariant();
        if (pType is not ("dead" or "live" or "wind" or "seismic" or "other"))
        {
            pType = InferLoadPattern(patternId).Type;
        }
        double sw = parts.Length > 1 && double.TryParse(parts[1], NumberStyles.Float, CultureInfo.InvariantCulture, out double parsedSw)
            ? parsedSw
            : (pType == "dead" ? 1.0 : 0.0);
        return new UsmLoadPattern
        {
            Id = patternId,
            Type = pType,
            SelfWeightFactor = sw,
        };
    }

    private static UsmLoadPattern InferLoadPattern(string patternId)
    {
        string upper = patternId.Trim().ToUpperInvariant();
        if (upper.StartsWith("DEAD") || upper == "DL" || upper == "G")
        {
            return new UsmLoadPattern { Id = patternId, Type = "dead", SelfWeightFactor = 1.0 };
        }
        if (upper.StartsWith("LIVE") || upper == "LL" || upper == "Q")
        {
            return new UsmLoadPattern { Id = patternId, Type = "live", SelfWeightFactor = 0.0 };
        }
        if (upper.StartsWith("WIND") || upper.StartsWith("WX") || upper.StartsWith("WY"))
        {
            return new UsmLoadPattern { Id = patternId, Type = "wind", SelfWeightFactor = 0.0 };
        }
        if (upper.StartsWith("SEISMIC") || upper.StartsWith("EQ") || upper.StartsWith("EX") || upper.StartsWith("EY"))
        {
            return new UsmLoadPattern { Id = patternId, Type = "seismic", SelfWeightFactor = 0.0 };
        }
        return new UsmLoadPattern { Id = patternId, Type = "other", SelfWeightFactor = 0.0 };
    }

    private static double[] ScalePoint(double[] p, double scale)
        => new[] { p[0] * scale, p[1] * scale, p[2] * scale };

    private static double[] Lerp(double[] a, double[] b, double t)
        => new[] { a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t };

    private static double Distance3D(double[] a, double[] b)
    {
        double dx = b[0] - a[0];
        double dy = b[1] - a[1];
        double dz = b[2] - a[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static double[] ComputePolygonNormal(IReadOnlyList<double[]> pts)
    {
        double nx = 0, ny = 0, nz = 0;
        for (int i = 0; i < pts.Count; i++)
        {
            var curr = pts[i];
            var next = pts[(i + 1) % pts.Count];
            nx += (curr[1] - next[1]) * (curr[2] + next[2]);
            ny += (curr[2] - next[2]) * (curr[0] + next[0]);
            nz += (curr[0] - next[0]) * (curr[1] + next[1]);
        }
        double norm = Math.Sqrt(nx * nx + ny * ny + nz * nz);
        return norm > 1e-12 ? new[] { nx / norm, ny / norm, nz / norm } : new[] { 0.0, 0.0, 1.0 };
    }

    private static string NextUniqueId(string prefix, ref int seq, HashSet<string> used)
    {
        while (true)
        {
            string candidate = $"{prefix}_{seq++}";
            if (used.Add(candidate))
            {
                return candidate;
            }
        }
    }
}
