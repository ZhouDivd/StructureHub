using System.Globalization;
using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

internal static class EtabsModelBuilder
{
    internal static EtabsSessionMapping BuildModelInEtabs(cSapModel sap, UsmModel model)
    {
        EtabsProcessHelpers.CheckRet(sap.InitializeNewModel(eUnits.kN_m_C), "InitializeNewModel");
        InitializeModelExtents(sap, model);
        EtabsProcessHelpers.CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits");

        ConfigureStories(sap, model);
        ConfigureGridLines(sap, model);
        DefineMaterials(sap, model);
        DefineSections(sap, model, out Dictionary<string, string> areaPropMap);

        var mapping = new EtabsSessionMapping();
        CreateNodes(sap, model, mapping.NodeToEtabs);
        CreateMembers(sap, model, mapping);
        CreateAreas(sap, model, areaPropMap, mapping.AreaToEtabs);

        // Reconcile joint names via actual ETABS coordinates so merged joints never break mapping.
        ReconcileNodeNames(sap, model, mapping.NodeToEtabs);
        ApplyRestraints(sap, model, mapping.NodeToEtabs);
        ConfigureSpaceStructureAnalysis(sap, model);

        EtabsLoadConfigurator.ConfigureLoadPatterns(sap, model, mapping.PatMap);
        EtabsLoadConfigurator.ApplyLoads(sap, model, mapping);
        EtabsLoadConfigurator.ConfigureCombinations(sap, model, mapping.PatMap);
        mapping.ModalCases.AddRange(EtabsLoadConfigurator.FindModalCases(sap));

        EtabsLoadConfigurator.ConfigurePDelta(sap, model, mapping);
        EtabsLoadConfigurator.ConfigureBuckling(sap, model, mapping);
        mapping.BucklingCases.AddRange(EtabsLoadConfigurator.FindBucklingCases(sap));

        sap.View.RefreshView(0, false);
        return mapping;
    }

    internal static EtabsSessionMapping ReconstructMapping(cSapModel sap, UsmModel baseModel)
    {
        var mapping = new EtabsSessionMapping();
        ReconcileNodeNames(sap, baseModel, mapping.NodeToEtabs);
        ReconcileMemberNames(sap, baseModel, mapping);
        EtabsLoadConfigurator.ReconcileLoadPatterns(sap, baseModel, mapping.PatMap);
        mapping.ModalCases.AddRange(EtabsLoadConfigurator.FindModalCases(sap));
        mapping.BucklingCases.AddRange(EtabsLoadConfigurator.FindBucklingCases(sap));
        return mapping;
    }

    private static void ConfigureExplicitStories(cSapModel sap, List<UsmStory> stories)
    {
        var sorted = stories
            .OrderBy(s => s.BottomZ)
            .ThenBy(s => s.No)
            .ToList();

        double baseElev = sorted[0].BottomZ;
        int numStories = sorted.Count;
        var names = new string[numStories];
        var heights = new double[numStories];
        var isMaster = new bool[numStories];
        var similarTo = new string[numStories];
        var spliceAbove = new bool[numStories];
        var spliceHeight = new double[numStories];
        var colors = new int[numStories];

        var masterByStdFlr = new Dictionary<int, (int No, string Name)>();
        foreach (var s in sorted.OrderBy(x => x.No))
        {
            int stdNo = s.StdFlrNo > 0 ? s.StdFlrNo : s.No;
            string storyName = !string.IsNullOrWhiteSpace(s.Name) ? s.Name : $"Story{s.No}";
            masterByStdFlr.TryAdd(stdNo, (s.No, storyName));
        }

        for (int i = 0; i < numStories; i++)
        {
            var s = sorted[i];
            int stdNo = s.StdFlrNo > 0 ? s.StdFlrNo : s.No;
            string storyName = !string.IsNullOrWhiteSpace(s.Name) ? s.Name : $"Story{s.No}";
            var masterInfo = masterByStdFlr[stdNo];
            bool master = s.No == masterInfo.No;

            names[i] = storyName;
            heights[i] = Math.Max(0.1, s.Height);
            isMaster[i] = master;
            similarTo[i] = master ? "None" : masterInfo.Name;
            spliceAbove[i] = false;
            spliceHeight[i] = 0.0;
            colors[i] = 0;
        }

        EtabsProcessHelpers.CheckRet(
            sap.Story.SetStories_2(
                baseElev,
                numStories,
                ref names,
                ref heights,
                ref isMaster,
                ref similarTo,
                ref spliceAbove,
                ref spliceHeight,
                ref colors),
            "Story.SetStories_2");
    }

    private static void ConfigureStories(cSapModel sap, UsmModel model)
    {
        if (model.Stories.Count > 0)
        {
            ConfigureExplicitStories(sap, model.Stories);
            return;
        }

        if (model.Nodes.Count == 0)
        {
            return;
        }

        if (!UsmStructureClassifier.HasStoryConcept(model))
        {
            double zMin = model.Nodes.Min(n => n.Xyz[2]);
            double zMax = model.Nodes.Max(n => n.Xyz[2]);
            var envNames = new[] { "SpaceStructure" };
            var envHeights = new[] { Math.Max(zMax - zMin, 3.0) };
            var envMaster = new[] { true };
            var envSimilar = new[] { "None" };
            var envSpliceAbove = new[] { false };
            var envSpliceHeight = new[] { 0.0 };
            var envColors = new[] { 0 };

            EtabsProcessHelpers.CheckRet(
                sap.Story.SetStories_2(
                    zMin,
                    1,
                    ref envNames,
                    ref envHeights,
                    ref envMaster,
                    ref envSimilar,
                    ref envSpliceAbove,
                    ref envSpliceHeight,
                    ref envColors),
                "Story.SetStories_2");
            return;
        }

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, StringComparer.Ordinal);
        var anchorIds = new HashSet<string>(StringComparer.Ordinal);
        foreach (UsmMember m in model.Members)
        {
            if (string.Equals(m.Role?.Trim(), "column", StringComparison.OrdinalIgnoreCase))
            {
                anchorIds.Add(m.INode);
                anchorIds.Add(m.JNode);
            }
        }
        foreach (UsmArea a in model.Areas)
        {
            if (string.Equals(a.Type?.Trim(), "wall", StringComparison.OrdinalIgnoreCase)
                || string.Equals(a.Type?.Trim(), "slab", StringComparison.OrdinalIgnoreCase))
            {
                foreach (string nid in a.NodeIds)
                {
                    anchorIds.Add(nid);
                }
            }
        }

        var anchorLevels = anchorIds
            .Where(nodeMap.ContainsKey)
            .Select(id => Math.Round(nodeMap[id].Xyz[2], 4))
            .Distinct()
            .OrderBy(z => z)
            .ToList();

        var allLevels = model.Nodes
            .Select(n => Math.Round(n.Xyz[2], 4))
            .Distinct()
            .OrderBy(z => z)
            .ToList();

        var zLevels = (anchorLevels.Count >= 2 || allLevels.Count < 2) ? anchorLevels : allLevels;

        if (zLevels.Count < 2)
        {
            return;
        }

        double baseElev = zLevels[0];
        int numStories = zLevels.Count - 1;
        var names = new string[numStories];
        var heights = new double[numStories];
        var isMaster = new bool[numStories];
        var similarTo = new string[numStories];
        var spliceAbove = new bool[numStories];
        var spliceHeight = new double[numStories];
        var colors = new int[numStories];

        for (int i = 0; i < numStories; i++)
        {
            names[i] = $"Story{i + 1}";
            heights[i] = zLevels[i + 1] - zLevels[i];
            isMaster[i] = i == 0;
            similarTo[i] = i == 0 ? "None" : "Story1";
            spliceAbove[i] = false;
            spliceHeight[i] = 0.0;
            colors[i] = 0;
        }

        EtabsProcessHelpers.CheckRet(
            sap.Story.SetStories_2(
                baseElev,
                numStories,
                ref names,
                ref heights,
                ref isMaster,
                ref similarTo,
                ref spliceAbove,
                ref spliceHeight,
                ref colors),
            "Story.SetStories_2");
    }

    private static void DefineMaterials(cSapModel sap, UsmModel model)
    {
        foreach (UsmMaterial mat in model.Materials)
        {
            eMatType matType = mat.Type.ToLowerInvariant() switch
            {
                "concrete" => eMatType.Concrete,
                "steel" => eMatType.Steel,
                _ => eMatType.NoDesign,
            };
            double alpha = matType == eMatType.Steel ? 1.2e-5 : 1.0e-5;

            EtabsProcessHelpers.CheckRet(sap.PropMaterial.SetMaterial(mat.Id, matType, -1, string.Empty, string.Empty), $"SetMaterial({mat.Id})");
            EtabsProcessHelpers.CheckRet(sap.PropMaterial.SetMPIsotropic(mat.Id, mat.E, mat.Nu, alpha, 0.0), $"SetMPIsotropic({mat.Id})");
            EtabsProcessHelpers.CheckRet(sap.PropMaterial.SetWeightAndMass(mat.Id, 1, mat.Density, 0.0), $"SetWeightAndMass({mat.Id})");
        }
    }

    private static void DefineSections(
        cSapModel sap,
        UsmModel model,
        out Dictionary<string, string> areaPropMap)
    {
        areaPropMap = new Dictionary<string, string>(StringComparer.Ordinal);
        var definedSlabs = new HashSet<string>(StringComparer.Ordinal);

        foreach (UsmSection sec in model.Sections)
        {
            string shape = sec.Shape.ToLowerInvariant();
            switch (shape)
            {
                case "rect":
                {
                    double h = sec.Dims.TryGetValue("h", out double hv) ? hv : sec.Dims.GetValueOrDefault("t3", 0.5);
                    double b = sec.Dims.TryGetValue("b", out double bv) ? bv : sec.Dims.GetValueOrDefault("t2", 0.3);
                    EtabsProcessHelpers.CheckRet(
                        sap.PropFrame.SetRectangle(sec.Id, sec.MaterialId, h, b, -1, string.Empty, string.Empty),
                        $"SetRectangle({sec.Id})");
                    break;
                }
                case "i_section":
                {
                    double h = sec.Dims.GetValueOrDefault("h", 0.4);
                    double bf = sec.Dims.GetValueOrDefault("bf", 0.2);
                    double tf = sec.Dims.GetValueOrDefault("tf", 0.014);
                    double tw = sec.Dims.GetValueOrDefault("tw", 0.008);
                    double bfb = sec.Dims.GetValueOrDefault("bfb", bf);
                    double tfb = sec.Dims.GetValueOrDefault("tfb", tf);
                    EtabsProcessHelpers.CheckRet(
                        sap.PropFrame.SetISection(sec.Id, sec.MaterialId, h, bf, tf, tw, bfb, tfb, -1, string.Empty, string.Empty),
                        $"SetISection({sec.Id})");
                    break;
                }
                case "pipe":
                {
                    double od = sec.Dims.GetValueOrDefault("od", sec.Dims.GetValueOrDefault("d", 0.4));
                    double tw = sec.Dims.GetValueOrDefault("tw", sec.Dims.GetValueOrDefault("t", 0.01));
                    EtabsProcessHelpers.CheckRet(
                        sap.PropFrame.SetPipe(sec.Id, sec.MaterialId, od, tw, -1, string.Empty, string.Empty),
                        $"SetPipe({sec.Id})");
                    break;
                }
                case "box":
                {
                    double h = sec.Dims.GetValueOrDefault("h", 0.4);
                    double b = sec.Dims.GetValueOrDefault("b", 0.4);
                    double tf = sec.Dims.GetValueOrDefault("tf", 0.016);
                    double tw = sec.Dims.GetValueOrDefault("tw", tf);
                    double defaultRadius = Math.Min(1.5 * Math.Max(tf, tw), 0.45 * Math.Min(h, b));
                    double radius = Math.Max(0.005, sec.Dims.GetValueOrDefault("radius", defaultRadius));
                    EtabsProcessHelpers.CheckRet(
                        sap.PropFrame.SetTube_1(sec.Id, sec.MaterialId, h, b, tf, tw, radius, -1, string.Empty, string.Empty),
                        $"SetTube_1({sec.Id})");
                    break;
                }
                case "tapered":
                {
                    double hi = sec.Dims.GetValueOrDefault("h_i", sec.Dims.GetValueOrDefault("h", 0.5));
                    double hj = sec.Dims.GetValueOrDefault("h_j", hi);
                    double tf = sec.Dims.GetValueOrDefault("tf", 0.0);
                    double tw = sec.Dims.GetValueOrDefault("tw", 0.0);
                    string startName = $"{sec.Id}__I";
                    string endName = $"{sec.Id}__J";
                    if (tf > 0.0 && tw > 0.0)
                    {
                        double bfi = sec.Dims.GetValueOrDefault("bf_i", sec.Dims.GetValueOrDefault("bf", sec.Dims.GetValueOrDefault("b", 0.25)));
                        double bfj = sec.Dims.GetValueOrDefault("bf_j", bfi);
                        double bfbi = sec.Dims.GetValueOrDefault("bfb_i", sec.Dims.GetValueOrDefault("bfb", bfi));
                        double bfbj = sec.Dims.GetValueOrDefault("bfb_j", sec.Dims.GetValueOrDefault("bfb", bfj));
                        double tfb = sec.Dims.GetValueOrDefault("tfb", tf);
                        EtabsProcessHelpers.CheckRet(
                            sap.PropFrame.SetISection(startName, sec.MaterialId, hi, bfi, tf, tw, bfbi, tfb, -1, string.Empty, string.Empty),
                            $"SetISection({startName})");
                        EtabsProcessHelpers.CheckRet(
                            sap.PropFrame.SetISection(endName, sec.MaterialId, hj, bfj, tf, tw, bfbj, tfb, -1, string.Empty, string.Empty),
                            $"SetISection({endName})");
                    }
                    else
                    {
                        double bi = sec.Dims.GetValueOrDefault("b_i", sec.Dims.GetValueOrDefault("b", sec.Dims.GetValueOrDefault("bf", 0.3)));
                        double bj = sec.Dims.GetValueOrDefault("b_j", bi);
                        EtabsProcessHelpers.CheckRet(
                            sap.PropFrame.SetRectangle(startName, sec.MaterialId, hi, bi, -1, string.Empty, string.Empty),
                            $"SetRectangle({startName})");
                        EtabsProcessHelpers.CheckRet(
                            sap.PropFrame.SetRectangle(endName, sec.MaterialId, hj, bj, -1, string.Empty, string.Empty),
                            $"SetRectangle({endName})");
                    }
                    int ei33Var = (int)Math.Clamp(Math.Round(sec.Dims.GetValueOrDefault("ei33_var", 3.0)), 1.0, 3.0);
                    int ei22Var = (int)Math.Clamp(Math.Round(sec.Dims.GetValueOrDefault("ei22_var", 1.0)), 1.0, 3.0);
                    string[] startSecs = new[] { startName };
                    string[] endSecs = new[] { endName };
                    double[] lengths = new[] { 1.0 };
                    int[] myTypes = new[] { 1 }; // 1 = Variable (Relative length)
                    int[] ei33 = new[] { ei33Var };
                    int[] ei22 = new[] { ei22Var };
                    EtabsProcessHelpers.CheckRet(
                        sap.PropFrame.SetNonPrismatic(
                            sec.Id, 1, ref startSecs, ref endSecs, ref lengths, ref myTypes, ref ei33, ref ei22,
                            -1, string.Empty, string.Empty),
                        $"SetNonPrismatic({sec.Id})");
                    break;
                }
                case "slab":
                {
                    double t = sec.Dims.GetValueOrDefault("thickness", sec.Dims.GetValueOrDefault("t", 0.12));
                    EtabsProcessHelpers.CheckRet(
                        sap.PropArea.SetSlab(sec.Id, eSlabType.Slab, eShellType.ShellThin, sec.MaterialId, t, -1, string.Empty, string.Empty),
                        $"SetSlab({sec.Id})");
                    definedSlabs.Add(sec.Id);
                    break;
                }
                case "wall":
                {
                    double t = sec.Dims.GetValueOrDefault("thickness", sec.Dims.GetValueOrDefault("t", 0.25));
                    EtabsProcessHelpers.CheckRet(
                        sap.PropArea.SetWall(sec.Id, eWallPropType.Specified, eShellType.ShellThin, sec.MaterialId, t, -1, string.Empty, string.Empty),
                        $"SetWall({sec.Id})");
                    definedSlabs.Add(sec.Id);
                    break;
                }
                default:
                    throw new NotSupportedException($"Unsupported USM section shape '{sec.Shape}' on section '{sec.Id}'.");
            }
        }

        foreach (UsmArea area in model.Areas)
        {
            if (!string.IsNullOrWhiteSpace(area.SectionId) && definedSlabs.Contains(area.SectionId))
            {
                areaPropMap[area.Id] = area.SectionId;
                continue;
            }

            string propName = !string.IsNullOrWhiteSpace(area.SectionId)
                ? area.SectionId
                : $"AUTO_AREA_{area.MaterialId}_{Math.Round(area.Thickness * 1000)}";
            if (!definedSlabs.Contains(propName))
            {
                if (area.Type.Equals("wall", StringComparison.OrdinalIgnoreCase))
                {
                    EtabsProcessHelpers.CheckRet(
                        sap.PropArea.SetWall(propName, eWallPropType.Specified, eShellType.ShellThin, area.MaterialId, area.Thickness, -1, string.Empty, string.Empty),
                        $"SetWall({propName})");
                }
                else
                {
                    eShellType shellType = area.Type.Equals("membrane", StringComparison.OrdinalIgnoreCase)
                        ? eShellType.Membrane
                        : eShellType.ShellThin;
                    EtabsProcessHelpers.CheckRet(
                        sap.PropArea.SetSlab(propName, eSlabType.Slab, shellType, area.MaterialId, area.Thickness, -1, string.Empty, string.Empty),
                        $"SetSlab({propName})");
                }
                definedSlabs.Add(propName);
            }
            areaPropMap[area.Id] = propName;
        }
    }

    private static void CreateNodes(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        foreach (UsmNode node in model.Nodes)
        {
            string name = string.Empty;
            EtabsProcessHelpers.CheckRet(
                sap.PointObj.AddCartesian(
                    node.Xyz[0],
                    node.Xyz[1],
                    node.Xyz[2],
                    ref name,
                    node.Id,
                    "Global",
                    false,
                    0),
                $"PointObj.AddCartesian({node.Id})");
            nodeToEtabs[node.Id] = name;
        }
    }

    private static void CreateMembers(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        var nodeCoords = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz, StringComparer.Ordinal);
        var ptCoordCache = new Dictionary<string, (long, long, long)>(StringComparer.Ordinal);

        foreach (UsmMember m in model.Members)
        {
            double[] p1 = nodeCoords[m.INode];
            double[] p2 = nodeCoords[m.JNode];
            string etabsName = string.Empty;
            EtabsProcessHelpers.CheckRet(
                sap.FrameObj.AddByCoord(
                    p1[0], p1[1], p1[2],
                    p2[0], p2[1], p2[2],
                    ref etabsName,
                    m.SectionId,
                    m.Id,
                    "Global"),
                $"FrameObj.AddByCoord({m.Id})");
            mapping.MemberToEtabs[m.Id] = etabsName;

            bool isReversed = false;
            string pt1 = string.Empty;
            string pt2 = string.Empty;
            if (sap.FrameObj.GetPoints(etabsName, ref pt1, ref pt2) == 0
                && TryGetPointQuantized(sap, pt1, ptCoordCache, out var q1)
                && TryGetPointQuantized(sap, pt2, ptCoordCache, out var q2))
            {
                var qI = EtabsProcessHelpers.Quantize(p1[0], p1[1], p1[2]);
                var qJ = EtabsProcessHelpers.Quantize(p2[0], p2[1], p2[2]);
                isReversed = q1.Equals(qJ) && q2.Equals(qI) && !qI.Equals(qJ);
                if (isReversed)
                {
                    mapping.ReversedMembers.Add(m.Id);
                }
            }

            double targetBeta = EtabsFrameOrientation.ResolveEtabsBetaDeg(m, p1, p2, isReversed);
            if (Math.Abs(targetBeta) > 1.0e-9)
            {
                EtabsProcessHelpers.CheckRet(sap.FrameObj.SetLocalAxes(etabsName, targetBeta, eItemType.Objects), $"FrameObj.SetLocalAxes({m.Id})");
            }

            if (m.ReleasesI.Any(r => r) || m.ReleasesJ.Any(r => r))
            {
                bool[] relI = (bool[])(isReversed ? m.ReleasesJ : m.ReleasesI).Clone();
                bool[] relJ = (bool[])(isReversed ? m.ReleasesI : m.ReleasesJ).Clone();
                double[] startFix = new double[6];
                double[] endFix = new double[6];
                EtabsProcessHelpers.CheckRet(
                    sap.FrameObj.SetReleases(etabsName, ref relI, ref relJ, ref startFix, ref endFix, eItemType.Objects),
                    $"FrameObj.SetReleases({m.Id})");
            }

            bool hasOffset = m.OffsetLocal != null && m.OffsetLocal.Length == 3 && m.OffsetLocal.Any(v => Math.Abs(v) > 1.0e-6);
            if (m.CardinalPoint != 10 || hasOffset)
            {
                double[] off1 = hasOffset ? (double[])m.OffsetLocal!.Clone() : new double[3];
                double[] off2 = hasOffset ? (double[])m.OffsetLocal!.Clone() : new double[3];
                EtabsProcessHelpers.CheckRet(
                    sap.FrameObj.SetInsertionPoint(etabsName, m.CardinalPoint, false, true, ref off1, ref off2, "Local", eItemType.Objects),
                    $"FrameObj.SetInsertionPoint({m.Id})");
            }
        }
    }

    private static void CreateAreas(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> areaPropMap,
        Dictionary<string, string> areaToEtabs)
    {
        var nodeCoords = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz, StringComparer.Ordinal);

        foreach (UsmArea area in model.Areas)
        {
            int n = area.NodeIds.Count;
            var xs = new double[n];
            var ys = new double[n];
            var zs = new double[n];
            for (int i = 0; i < n; i++)
            {
                double[] xyz = nodeCoords[area.NodeIds[i]];
                xs[i] = xyz[0];
                ys[i] = xyz[1];
                zs[i] = xyz[2];
            }

            string etabsName = string.Empty;
            string propName = areaPropMap[area.Id];
            EtabsProcessHelpers.CheckRet(
                sap.AreaObj.AddByCoord(n, ref xs, ref ys, ref zs, ref etabsName, propName, area.Id, "Global"),
                $"AreaObj.AddByCoord({area.Id})");
            areaToEtabs[area.Id] = etabsName;
        }
    }

    private static void ReconcileNodeNames(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        if (model.Nodes.Count == 0)
        {
            return;
        }

        int nPts = 0;
        string[] ptNames = Array.Empty<string>();
        EtabsProcessHelpers.CheckRet(sap.PointObj.GetNameList(ref nPts, ref ptNames), "PointObj.GetNameList");

        var coordToPt = new Dictionary<(long, long, long), string>();
        var exactNames = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        for (int i = 0; i < nPts; i++)
        {
            string ptName = ptNames[i];
            exactNames[ptName] = ptName;
            double x = 0, y = 0, z = 0;
            if (sap.PointObj.GetCoordCartesian(ptName, ref x, ref y, ref z, "Global") == 0)
            {
                coordToPt[EtabsProcessHelpers.Quantize(x, y, z)] = ptName;
            }
        }

        foreach (UsmNode node in model.Nodes)
        {
            (long, long, long) key = EtabsProcessHelpers.Quantize(node.Xyz[0], node.Xyz[1], node.Xyz[2]);
            if (coordToPt.TryGetValue(key, out string? found))
            {
                nodeToEtabs[node.Id] = found;
            }
            else if (exactNames.TryGetValue(node.Id, out string? exact))
            {
                nodeToEtabs[node.Id] = exact;
            }
        }
    }

    private static void ReconcileMemberNames(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        Dictionary<string, string> memberToEtabs = mapping.MemberToEtabs;
        if (model.Members.Count == 0)
        {
            return;
        }

        int nPts = 0;
        string[] ptNames = Array.Empty<string>();
        var ptCoords = new Dictionary<string, (long, long, long)>(StringComparer.Ordinal);
        if (sap.PointObj.GetNameList(ref nPts, ref ptNames) == 0)
        {
            for (int i = 0; i < nPts; i++)
            {
                double x = 0, y = 0, z = 0;
                if (sap.PointObj.GetCoordCartesian(ptNames[i], ref x, ref y, ref z, "Global") == 0)
                {
                    ptCoords[ptNames[i]] = EtabsProcessHelpers.Quantize(x, y, z);
                }
            }
        }

        int nFrames = 0;
        string[] frameNames = Array.Empty<string>();
        EtabsProcessHelpers.CheckRet(sap.FrameObj.GetNameList(ref nFrames, ref frameNames), "FrameObj.GetNameList");

        var exactNames = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var endpointMap = new Dictionary<((long, long, long), (long, long, long)), string>();
        var frameEndpoints = new Dictionary<string, ((long, long, long), (long, long, long))>(StringComparer.Ordinal);

        for (int i = 0; i < nFrames; i++)
        {
            string frameName = frameNames[i];
            exactNames[frameName] = frameName;

            string pt1 = string.Empty;
            string pt2 = string.Empty;
            if (sap.FrameObj.GetPoints(frameName, ref pt1, ref pt2) == 0
                && TryGetPointQuantized(sap, pt1, ptCoords, out var q1)
                && TryGetPointQuantized(sap, pt2, ptCoords, out var q2))
            {
                endpointMap.TryAdd((q1, q2), frameName);
                frameEndpoints[frameName] = (q1, q2);
            }
        }

        var nodeCoords = model.Nodes.ToDictionary(
            n => n.Id,
            n => EtabsProcessHelpers.Quantize(n.Xyz[0], n.Xyz[1], n.Xyz[2]),
            StringComparer.Ordinal);

        foreach (UsmMember member in model.Members)
        {
            bool hasExact = exactNames.TryGetValue(member.Id, out string? exact);
            if (!nodeCoords.TryGetValue(member.INode, out var qI) ||
                !nodeCoords.TryGetValue(member.JNode, out var qJ))
            {
                if (hasExact && exact != null)
                {
                    memberToEtabs[member.Id] = exact;
                }
                continue;
            }

            if (hasExact && exact != null &&
                frameEndpoints.TryGetValue(exact, out var eps) &&
                (eps == (qI, qJ) || eps == (qJ, qI)))
            {
                memberToEtabs[member.Id] = exact;
                if (eps == (qJ, qI) && qI != qJ)
                {
                    mapping.ReversedMembers.Add(member.Id);
                }
            }
            else if (endpointMap.TryGetValue((qI, qJ), out string? forwardMatch))
            {
                memberToEtabs[member.Id] = forwardMatch;
            }
            else if (endpointMap.TryGetValue((qJ, qI), out string? reverseMatch))
            {
                memberToEtabs[member.Id] = reverseMatch;
                if (qI != qJ)
                {
                    mapping.ReversedMembers.Add(member.Id);
                }
            }
            else if (hasExact && exact != null)
            {
                memberToEtabs[member.Id] = exact;
            }
        }
    }

    private static bool TryGetPointQuantized(
        cSapModel sap,
        string pointName,
        Dictionary<string, (long, long, long)> cache,
        out (long, long, long) quantized)
    {
        if (cache.TryGetValue(pointName, out quantized))
        {
            return true;
        }

        double x = 0, y = 0, z = 0;
        if (sap.PointObj.GetCoordCartesian(pointName, ref x, ref y, ref z, "Global") == 0)
        {
            quantized = EtabsProcessHelpers.Quantize(x, y, z);
            cache[pointName] = quantized;
            return true;
        }

        quantized = default;
        return false;
    }

    private static void ApplyRestraints(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        foreach (UsmNode node in model.Nodes)
        {
            string etabsPt = nodeToEtabs[node.Id];
            if (!node.Restraint.Any(r => r))
            {
                // ETABS auto-pins joints created at Base elevation (Z = baseElev); explicitly clear unrestrained joints.
                sap.PointObj.DeleteRestraint(etabsPt, eItemType.Objects);
                bool[] free = new bool[6];
                EtabsProcessHelpers.CheckRet(
                    sap.PointObj.SetRestraint(etabsPt, ref free, eItemType.Objects),
                    $"PointObj.SetRestraint({node.Id})");
                continue;
            }
            bool[] rest = (bool[])node.Restraint.Clone();
            EtabsProcessHelpers.CheckRet(
                sap.PointObj.SetRestraint(etabsPt, ref rest, eItemType.Objects),
                $"PointObj.SetRestraint({node.Id})");
        }
    }

    private static void InitializeModelExtents(cSapModel sap, UsmModel model)
    {
        if (model.Nodes.Count == 0)
        {
            EtabsProcessHelpers.CheckRet(sap.File.NewBlank(), "File.NewBlank");
            return;
        }

        double xMin = model.Nodes.Min(n => n.Xyz[0]);
        double xMax = model.Nodes.Max(n => n.Xyz[0]);
        double yMin = model.Nodes.Min(n => n.Xyz[1]);
        double yMax = model.Nodes.Max(n => n.Xyz[1]);
        double zMin = model.Nodes.Min(n => n.Xyz[2]);
        double zMax = model.Nodes.Max(n => n.Xyz[2]);

        double spanX = Math.Max(xMax - xMin, 1.0);
        double spanY = Math.Max(yMax - yMin, 1.0);
        double spanZ = Math.Max(zMax - zMin, 3.0);

        if (sap.File.NewGridOnly(1, spanZ, spanZ, 2, 2, spanX, spanY) != 0)
        {
            EtabsProcessHelpers.CheckRet(sap.File.NewBlank(), "File.NewBlank");
        }
    }

    private static void ConfigureGridLines(cSapModel sap, UsmModel model)
    {
        if (model.Nodes.Count == 0)
        {
            return;
        }

        try
        {
            (double[] xs, double[] ys) = ComputeGridOrdinates(model.Nodes);
            if (xs.Length == 0 && ys.Length == 0)
            {
                return;
            }

            if (!TryGetTableForEditing(
                    sap,
                    "Grid Definitions - Grid Lines",
                    out int tableVersion,
                    out string[] fields,
                    out int numRecords,
                    out string[] tableData))
            {
                return;
            }

            int idxName = Array.IndexOf(fields, "Name");
            int idxLineType = Array.IndexOf(fields, "LineType");
            int idxId = Array.IndexOf(fields, "ID");
            int idxOrdinate = Array.IndexOf(fields, "Ordinate");
            int idxBubble = Array.IndexOf(fields, "BubbleLoc");
            int idxVisible = Array.IndexOf(fields, "Visible");
            if (idxName < 0 || idxLineType < 0 || idxId < 0 || idxOrdinate < 0 || idxVisible < 0)
            {
                return;
            }

            string gridSysName = "G1";
            string xLineType = "X (Cartesian)";
            string yLineType = "Y (Cartesian)";
            string bubbleLoc = "End";
            string visibleToken = "Yes";

            int nCols = fields.Length;
            for (int r = 0; r < numRecords; r++)
            {
                int rowOffset = r * nCols;
                if (rowOffset + nCols > tableData.Length)
                {
                    break;
                }

                string rowName = tableData[rowOffset + idxName];
                if (!string.IsNullOrWhiteSpace(rowName))
                {
                    gridSysName = rowName;
                }

                string rowType = tableData[rowOffset + idxLineType];
                if (rowType.StartsWith("X", StringComparison.OrdinalIgnoreCase))
                {
                    xLineType = rowType;
                }
                else if (rowType.StartsWith("Y", StringComparison.OrdinalIgnoreCase))
                {
                    yLineType = rowType;
                }

                if (idxBubble >= 0 && !string.IsNullOrWhiteSpace(tableData[rowOffset + idxBubble]))
                {
                    bubbleLoc = tableData[rowOffset + idxBubble];
                }

                string rowVisible = tableData[rowOffset + idxVisible];
                if (!string.IsNullOrWhiteSpace(rowVisible))
                {
                    visibleToken = rowVisible is "是" or "否" ? "是" : "Yes";
                }
            }

            int totalRows = xs.Length + ys.Length;
            string[] newData = new string[totalRows * nCols];
            Array.Fill(newData, string.Empty);

            int cursor = 0;
            for (int i = 0; i < xs.Length; i++)
            {
                int off = cursor++ * nCols;
                newData[off + idxName] = gridSysName;
                newData[off + idxLineType] = xLineType;
                newData[off + idxId] = ToExcelColumnLabel(i);
                newData[off + idxOrdinate] = xs[i].ToString("0.####", CultureInfo.InvariantCulture);
                if (idxBubble >= 0)
                {
                    newData[off + idxBubble] = bubbleLoc;
                }
                newData[off + idxVisible] = visibleToken;
            }

            for (int i = 0; i < ys.Length; i++)
            {
                int off = cursor++ * nCols;
                newData[off + idxName] = gridSysName;
                newData[off + idxLineType] = yLineType;
                newData[off + idxId] = (i + 1).ToString(CultureInfo.InvariantCulture);
                newData[off + idxOrdinate] = ys[i].ToString("0.####", CultureInfo.InvariantCulture);
                if (idxBubble >= 0)
                {
                    newData[off + idxBubble] = bubbleLoc;
                }
                newData[off + idxVisible] = visibleToken;
            }

            if (sap.DatabaseTables.SetTableForEditingArray(
                    "Grid Definitions - Grid Lines",
                    ref tableVersion,
                    ref fields,
                    totalRows,
                    ref newData) == 0)
            {
                ApplyEditedTablesIgnoringWarnings(sap);
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"[StructAI.Etabs] Grid lines configuration skipped: {ex.Message}");
        }
    }

    private static void ConfigureSpaceStructureAnalysis(cSapModel sap, UsmModel model)
    {
        if (!UsmStructureClassifier.HasStoryConcept(model))
        {
            ConfigureFull3DMassSource(sap);
        }

        if (IsPurePinJointedSpaceTruss(model))
        {
            // Pin-jointed trusses have zero rotational stiffness at nodes; suppress RX/RY/RZ globally
            // to eliminate spurious negative-eigenvalue warnings caused by free rotational DOFs.
            bool[] dof = [true, true, true, false, false, false];
            EtabsProcessHelpers.CheckRet(sap.Analyze.SetActiveDOF(ref dof), "Analyze.SetActiveDOF");
        }
    }

    private static void ConfigureFull3DMassSource(cSapModel sap)
    {
        try
        {
            if (!TryGetTableForEditing(
                    sap,
                    "Mass Source Definition",
                    out int tableVersion,
                    out string[] fields,
                    out int numRecords,
                    out string[] tableData) || numRecords == 0)
            {
                return;
            }

            int idxIsDefault = Array.IndexOf(fields, "IsDefault");
            int idxIncLat = Array.IndexOf(fields, "IncLateral");
            int idxIncVert = Array.IndexOf(fields, "IncVertical");
            int idxLump = Array.IndexOf(fields, "LumpMass");
            if (idxIncLat < 0 || idxIncVert < 0 || idxLump < 0)
            {
                return;
            }

            bool isChinese = tableData.Any(cell => cell is "是" or "否");
            string yesToken = isChinese ? "是" : "Yes";
            string noToken = isChinese ? "否" : "No";

            int nCols = fields.Length;
            bool modified = false;
            bool hasDefaultRow = idxIsDefault >= 0 && Enumerable.Range(0, numRecords).Any(r =>
            {
                int off = r * nCols + idxIsDefault;
                return off < tableData.Length && string.Equals(tableData[off], yesToken, StringComparison.OrdinalIgnoreCase);
            });

            for (int r = 0; r < numRecords; r++)
            {
                int off = r * nCols;
                if (off + nCols > tableData.Length)
                {
                    break;
                }

                bool targetRow = !hasDefaultRow && r == 0
                    || (idxIsDefault >= 0 && string.Equals(tableData[off + idxIsDefault], yesToken, StringComparison.OrdinalIgnoreCase));
                if (!targetRow)
                {
                    continue;
                }

                tableData[off + idxIncLat] = yesToken;
                tableData[off + idxIncVert] = yesToken;
                tableData[off + idxLump] = noToken;
                modified = true;
            }

            if (modified && sap.DatabaseTables.SetTableForEditingArray(
                    "Mass Source Definition",
                    ref tableVersion,
                    ref fields,
                    numRecords,
                    ref tableData) == 0)
            {
                ApplyEditedTablesIgnoringWarnings(sap);
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"[StructAI.Etabs] Mass source configuration skipped: {ex.Message}");
        }
    }

    private static bool TryGetTableForEditing(
        cSapModel sap,
        string tableKey,
        out int tableVersion,
        out string[] fields,
        out int numRecords,
        out string[] tableData)
    {
        tableVersion = 1;
        fields = [];
        numRecords = 0;
        tableData = [];

        if (sap.DatabaseTables.GetTableForEditingArray(
                tableKey,
                "All",
                ref tableVersion,
                ref fields,
                ref numRecords,
                ref tableData) == 0)
        {
            return true;
        }

        tableVersion = 1;
        fields = [];
        numRecords = 0;
        tableData = [];
        return sap.DatabaseTables.GetTableForEditingArray(
            tableKey,
            string.Empty,
            ref tableVersion,
            ref fields,
            ref numRecords,
            ref tableData) == 0;
    }

    private static void ApplyEditedTablesIgnoringWarnings(cSapModel sap)
    {
        int fatal = 0, errors = 0, warnings = 0, info = 0;
        string importLog = string.Empty;
        sap.DatabaseTables.ApplyEditedTables(false, ref fatal, ref errors, ref warnings, ref info, ref importLog);
    }

    internal static (double[] Xs, double[] Ys) ComputeGridOrdinates(
        IReadOnlyList<UsmNode> nodes,
        double clusterTol = 0.05,
        int maxLinesPerAxis = 12)
    {
        if (nodes.Count == 0)
        {
            return ([], []);
        }

        return (
            ClusterAxisOrdinates(nodes.Select(n => n.Xyz[0]), clusterTol, maxLinesPerAxis),
            ClusterAxisOrdinates(nodes.Select(n => n.Xyz[1]), clusterTol, maxLinesPerAxis));
    }

    private static double[] ClusterAxisOrdinates(IEnumerable<double> values, double clusterTol, int maxLinesPerAxis)
    {
        var sorted = values.OrderBy(v => v).ToList();
        if (sorted.Count == 0)
        {
            return [];
        }

        var clusters = new List<double>();
        double sum = sorted[0];
        int count = 1;
        double anchor = sorted[0];

        for (int i = 1; i < sorted.Count; i++)
        {
            if (sorted[i] - anchor <= clusterTol)
            {
                sum += sorted[i];
                count++;
            }
            else
            {
                clusters.Add(Math.Round(sum / count, 4));
                sum = sorted[i];
                count = 1;
                anchor = sorted[i];
            }
        }
        clusters.Add(Math.Round(sum / count, 4));

        if (clusters.Count <= maxLinesPerAxis)
        {
            return clusters.ToArray();
        }

        int lineCount = Math.Max(2, Math.Min(7, maxLinesPerAxis));
        double minVal = clusters[0];
        double maxVal = clusters[^1];
        if (Math.Abs(maxVal - minVal) < 1e-6)
        {
            return [minVal];
        }

        var sampled = new double[lineCount];
        for (int i = 0; i < lineCount; i++)
        {
            double t = (double)i / (lineCount - 1);
            sampled[i] = Math.Round(minVal + t * (maxVal - minVal), 4);
        }
        return sampled;
    }

    private static string ToExcelColumnLabel(int zeroBasedIndex)
    {
        int n = zeroBasedIndex + 1;
        string label = string.Empty;
        while (n > 0)
        {
            n--;
            label = (char)('A' + (n % 26)) + label;
            n /= 26;
        }
        return label;
    }

    internal static bool IsPurePinJointedSpaceTruss(UsmModel model)
    {
        if (model.Nodes.Count == 0 || model.Members.Count == 0 || model.Areas.Count > 0)
        {
            return false;
        }

        return model.Members.All(m =>
            string.Equals(m.Role?.Trim(), "truss", StringComparison.OrdinalIgnoreCase)
            || (m.ReleasesI is { Length: >= 6 }
                && m.ReleasesJ is { Length: >= 6 }
                && m.ReleasesI[4] && m.ReleasesI[5]
                && m.ReleasesJ[4] && m.ReleasesJ[5]));
    }
}
