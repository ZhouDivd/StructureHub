using System.Globalization;

namespace StructAI.Core;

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
    public double? ExplicitUnitScaleToMeters { get; set; }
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
/// Converts raw line/area/point geometry + UserText into a validated USM model with topology cleaning.
/// </summary>
public static class TopologyBuilder
{
    public static Dictionary<string, string> NormalizeKeys(IReadOnlyDictionary<string, string>? raw)
        => UserTextParser.NormalizeKeys(raw);

    public static (bool[] ReleasesI, bool[] ReleasesJ) ParseRelease(string? value)
        => UserTextParser.ParseRelease(value);

    public static bool[] ParseRestraint(string? value)
        => UserTextParser.ParseRestraint(value);

    public static IEnumerable<(string Pattern, string Spec)> EnumerateLoads(IReadOnlyDictionary<string, string> userText)
        => UserTextParser.EnumerateLoads(userText);

    public static (double Value, string Direction) ParseAreaLoad(string spec)
        => UserTextParser.ParseAreaLoad(spec);

    public static (double ValI, double ValJ, string Direction) ParseLineLoad(string spec)
        => UserTextParser.ParseLineLoad(spec);

    public static double[] ParsePointLoad(string spec)
        => UserTextParser.ParsePointLoad(spec);

    public static int ParseCardinalPoint(string? value)
        => UserTextParser.ParseCardinalPoint(value);

    public static double[] ParseLocalOffset(string? value)
        => UserTextParser.ParseLocalOffset(value);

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
            rawLines = LineIntersectionSplitter.SplitIntersectingLines(rawLines, tol, minLen);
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

            double rawDist = LineIntersectionSplitter.Distance3D(line.Start, line.End);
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

            int cardinalPoint = line.UserText.TryGetValue("str.cardinal", out string? cardStr)
                ? UserTextParser.ParseCardinalPoint(cardStr)
                : 10;

            double[] offsetLocal = line.UserText.TryGetValue("str.offset", out string? offStr)
                ? UserTextParser.ParseLocalOffset(offStr)
                : new double[3];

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
                CardinalPoint = cardinalPoint,
                OffsetLocal = offsetLocal,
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

    /// <summary>
    /// Guards against modeling in meters inside a Rhino Millimeters/Centimeters default template,
    /// where scaling by 0.001 shrinks 3~50 m structural members down to 3~50 mm and causes
    /// vertical columns/chords to collapse within node merge tolerance.
    /// </summary>
    public static (double Scale, string? Warning) ResolveEffectiveScaleToMeters(
        IReadOnlyList<RawLineElement> lines,
        IReadOnlyList<RawAreaElement> areas,
        double docScaleToMeters,
        double? explicitScaleOverride = null)
    {
        if (explicitScaleOverride.HasValue && explicitScaleOverride.Value > 0.0)
        {
            return (explicitScaleOverride.Value, null);
        }

        double resolved = docScaleToMeters > 0.0 ? docScaleToMeters : 1.0;
        if (resolved > 0.011 || (lines.Count == 0 && areas.Count == 0))
        {
            return (resolved, null);
        }

        var lengths = new List<double>(lines.Count);
        double minX = double.MaxValue, minY = double.MaxValue, minZ = double.MaxValue;
        double maxX = double.MinValue, maxY = double.MinValue, maxZ = double.MinValue;

        void Accumulate(double[] p)
        {
            if (p.Length < 3) return;
            if (p[0] < minX) minX = p[0];
            if (p[1] < minY) minY = p[1];
            if (p[2] < minZ) minZ = p[2];
            if (p[0] > maxX) maxX = p[0];
            if (p[1] > maxY) maxY = p[1];
            if (p[2] > maxZ) maxZ = p[2];
        }

        foreach (var l in lines)
        {
            Accumulate(l.Start);
            Accumulate(l.End);
            if (l.Start.Length >= 3 && l.End.Length >= 3)
            {
                double dist = LineIntersectionSplitter.Distance3D(l.Start, l.End);
                if (dist > 1.0e-6)
                {
                    lengths.Add(dist);
                }
            }
        }
        foreach (var a in areas)
        {
            foreach (var v in a.Vertices)
            {
                Accumulate(v);
            }
        }

        if (lengths.Count == 0 || maxX < minX)
        {
            return (resolved, null);
        }

        lengths.Sort();
        double medianLen = lengths[lengths.Count / 2];
        double diag = Math.Sqrt(
            Math.Pow(maxX - minX, 2) + Math.Pow(maxY - minY, 2) + Math.Pow(maxZ - minZ, 2));

        // Real structural mm models have lengths in thousands (~1000..30000);
        // meter models accidentally placed in an mm/cm template have lengths 1..250
        // and tiny scaled footprints (< 0.15 m median member, < 1.2 m overall diagonal).
        if (medianLen >= 1.0 && medianLen <= 250.0
            && (medianLen * resolved) < 0.15
            && (diag * resolved) < 1.2)
        {
            string warn =
                $"Auto-corrected UnitScaleToMeters from {resolved.ToString("G", CultureInfo.InvariantCulture)} to 1.0: " +
                $"detected meter-scale coordinates (median L={medianLen:F2}, bbox diag={diag:F2}) inside small-unit document.";
            return (1.0, warn);
        }

        return (resolved, null);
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
