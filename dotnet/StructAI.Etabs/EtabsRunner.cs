using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

/// <summary>
/// Headless ETABS 22 OAPI runner executing USM models and extracting structural results.
/// </summary>
public sealed class EtabsRunner
{
    private const string StageRoot = @"C:\Temp\structai_run";

    public static UsmModel Run(UsmModel model, string? saveEdbPath = null, bool keepOpen = false)
    {
        UsmValidator.AssertValid(model);
        if (!OperatingSystem.IsWindows())
        {
            throw new PlatformNotSupportedException("ETABS OAPI requires Windows.");
        }

        cOAPI? etabs = null;
        bool launchedByUs = false;
        var spawnedPids = new List<int>();

        Directory.CreateDirectory(StageRoot);
        string runDir = Path.Combine(StageRoot, $"run_{Guid.NewGuid():N}");
        Directory.CreateDirectory(runDir);
        string safeBase = SanitizeAsciiName(model.Meta.Project);
        string stageEdb = Path.Combine(runDir, $"{safeBase}.edb");

        try
        {
            cHelper helper = new Helper();
            try
            {
                etabs = helper.GetObject("CSI.ETABS.API.ETABSObject");
            }
            catch
            {
                etabs = null;
            }

            if (etabs == null)
            {
                var beforePids = GetEtabsPids();
                etabs = helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject")
                    ?? throw new InvalidOperationException("Failed to create ETABS COM object.");
                int startRet = etabs.ApplicationStart();
                CheckRet(startRet, "ApplicationStart");
                launchedByUs = true;
                spawnedPids = GetEtabsPids().Where(pid => !beforePids.Contains(pid)).ToList();
            }

            cSapModel sap = etabs.SapModel
                ?? throw new InvalidOperationException("ETABS SapModel returned null.");

            BuildModelInEtabs(sap, model);

            CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
            CheckRet(sap.Analyze.RunAnalysis(), "Analyze.RunAnalysis");

            // Extract results BEFORE post-run File.Save because ETABS clears output selection/state on Save.
            CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits post-run");
            var results = ExtractResults(sap, model, out _);

            if (!string.IsNullOrWhiteSpace(saveEdbPath))
            {
                CheckRet(sap.File.Save(stageEdb), $"File.Save post-run ({stageEdb})");
                string dest = Path.GetFullPath(saveEdbPath);
                string? destDir = Path.GetDirectoryName(dest);
                if (!string.IsNullOrEmpty(destDir))
                {
                    Directory.CreateDirectory(destDir);
                }
                File.Copy(stageEdb, dest, overwrite: true);
            }

            var output = CloneWithResults(model, results);
            return output;
        }
        finally
        {
            if (etabs != null && launchedByUs && !keepOpen)
            {
                try
                {
                    etabs.ApplicationExit(false);
                }
                catch
                {
                    // Ignore exit errors during teardown.
                }
                try
                {
                    Marshal.FinalReleaseComObject(etabs);
                }
                catch
                {
                    // Ignore COM release errors.
                }

                WaitForProcessesToExit(spawnedPids, timeoutMs: 20_000);
            }

            if (!launchedByUs || keepOpen)
            {
                // Leave staging intact if ETABS remains attached/open.
            }
            else
            {
                TryDeleteDirectory(runDir);
            }
        }
    }

    private static Dictionary<string, string> _lastPatMap = new(StringComparer.OrdinalIgnoreCase);
    private static Dictionary<string, string> _lastNodeToEtabs = new(StringComparer.Ordinal);
    private static Dictionary<string, string> _lastMemberToEtabs = new(StringComparer.Ordinal);
    private static Dictionary<string, string> _lastAreaToEtabs = new(StringComparer.Ordinal);
    private static List<string> _lastModalCases = new();

    private static void BuildModelInEtabs(cSapModel sap, UsmModel model)
    {
        CheckRet(sap.InitializeNewModel(eUnits.kN_m_C), "InitializeNewModel");
        CheckRet(sap.File.NewBlank(), "File.NewBlank");
        CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits");

        ConfigureStories(sap, model);
        DefineMaterials(sap, model);
        DefineSections(sap, model, out var areaPropMap);

        var nodeToEtabs = CreateNodes(sap, model);
        var memberToEtabs = CreateMembers(sap, model, nodeToEtabs);
        var areaToEtabs = CreateAreas(sap, model, nodeToEtabs, areaPropMap);

        // Reconcile joint names via actual ETABS coordinates so merged joints never break mapping.
        ReconcileNodeNames(sap, model, nodeToEtabs);
        ApplyRestraints(sap, model, nodeToEtabs);

        var patMap = ConfigureLoadPatterns(sap, model);
        ApplyLoads(sap, model, patMap, nodeToEtabs, memberToEtabs, areaToEtabs);
        ConfigureCombinations(sap, model, patMap);

        _lastPatMap = patMap;
        _lastNodeToEtabs = nodeToEtabs;
        _lastMemberToEtabs = memberToEtabs;
        _lastAreaToEtabs = areaToEtabs;
        _lastModalCases = FindModalCases(sap);
    }

    private static void ConfigureStories(cSapModel sap, UsmModel model)
    {
        var zLevels = model.Nodes
            .Select(n => Math.Round(n.Xyz[2], 4))
            .Distinct()
            .OrderBy(z => z)
            .ToList();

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

        CheckRet(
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
        foreach (var mat in model.Materials)
        {
            eMatType matType = mat.Type.ToLowerInvariant() switch
            {
                "concrete" => eMatType.Concrete,
                "steel" => eMatType.Steel,
                _ => eMatType.NoDesign,
            };
            double alpha = matType == eMatType.Steel ? 1.2e-5 : 1.0e-5;

            CheckRet(sap.PropMaterial.SetMaterial(mat.Id, matType, -1, string.Empty, string.Empty), $"SetMaterial({mat.Id})");
            CheckRet(sap.PropMaterial.SetMPIsotropic(mat.Id, mat.E, mat.Nu, alpha, 0.0), $"SetMPIsotropic({mat.Id})");
            CheckRet(sap.PropMaterial.SetWeightAndMass(mat.Id, 1, mat.Density, 0.0), $"SetWeightAndMass({mat.Id})");
        }
    }

    private static void DefineSections(
        cSapModel sap,
        UsmModel model,
        out Dictionary<string, string> areaPropMap)
    {
        areaPropMap = new Dictionary<string, string>(StringComparer.Ordinal);
        var definedSlabs = new HashSet<string>(StringComparer.Ordinal);

        foreach (var sec in model.Sections)
        {
            string shape = sec.Shape.ToLowerInvariant();
            switch (shape)
            {
                case "rect":
                {
                    double h = sec.Dims.TryGetValue("h", out double hv) ? hv : sec.Dims.GetValueOrDefault("t3", 0.5);
                    double b = sec.Dims.TryGetValue("b", out double bv) ? bv : sec.Dims.GetValueOrDefault("t2", 0.3);
                    CheckRet(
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
                    CheckRet(
                        sap.PropFrame.SetISection(sec.Id, sec.MaterialId, h, bf, tf, tw, bfb, tfb, -1, string.Empty, string.Empty),
                        $"SetISection({sec.Id})");
                    break;
                }
                case "pipe":
                {
                    double od = sec.Dims.GetValueOrDefault("od", sec.Dims.GetValueOrDefault("d", 0.4));
                    double tw = sec.Dims.GetValueOrDefault("tw", sec.Dims.GetValueOrDefault("t", 0.01));
                    CheckRet(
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
                    CheckRet(
                        sap.PropFrame.SetTube(sec.Id, sec.MaterialId, h, b, tf, tw, -1, string.Empty, string.Empty),
                        $"SetTube({sec.Id})");
                    break;
                }
                case "slab":
                {
                    double t = sec.Dims.GetValueOrDefault("thickness", sec.Dims.GetValueOrDefault("t", 0.12));
                    CheckRet(
                        sap.PropArea.SetSlab(sec.Id, eSlabType.Slab, eShellType.ShellThin, sec.MaterialId, t, -1, string.Empty, string.Empty),
                        $"SetSlab({sec.Id})");
                    definedSlabs.Add(sec.Id);
                    break;
                }
                case "wall":
                {
                    double t = sec.Dims.GetValueOrDefault("thickness", sec.Dims.GetValueOrDefault("t", 0.25));
                    CheckRet(
                        sap.PropArea.SetWall(sec.Id, eWallPropType.Specified, eShellType.ShellThin, sec.MaterialId, t, -1, string.Empty, string.Empty),
                        $"SetWall({sec.Id})");
                    definedSlabs.Add(sec.Id);
                    break;
                }
                default:
                    throw new NotSupportedException($"Unsupported USM section shape '{sec.Shape}' on section '{sec.Id}'.");
            }
        }

        foreach (var area in model.Areas)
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
                    CheckRet(
                        sap.PropArea.SetWall(propName, eWallPropType.Specified, eShellType.ShellThin, area.MaterialId, area.Thickness, -1, string.Empty, string.Empty),
                        $"SetWall({propName})");
                }
                else
                {
                    eShellType shellType = area.Type.Equals("membrane", StringComparison.OrdinalIgnoreCase)
                        ? eShellType.Membrane
                        : eShellType.ShellThin;
                    CheckRet(
                        sap.PropArea.SetSlab(propName, eSlabType.Slab, shellType, area.MaterialId, area.Thickness, -1, string.Empty, string.Empty),
                        $"SetSlab({propName})");
                }
                definedSlabs.Add(propName);
            }
            areaPropMap[area.Id] = propName;
        }
    }

    private static Dictionary<string, string> CreateNodes(cSapModel sap, UsmModel model)
    {
        var map = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var node in model.Nodes)
        {
            string name = string.Empty;
            CheckRet(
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
            map[node.Id] = name;
        }
        return map;
    }

    private static Dictionary<string, string> CreateMembers(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        var nodeCoords = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz);
        var map = new Dictionary<string, string>(StringComparer.Ordinal);

        foreach (var m in model.Members)
        {
            double[] p1 = nodeCoords[m.INode];
            double[] p2 = nodeCoords[m.JNode];
            string etabsName = string.Empty;
            CheckRet(
                sap.FrameObj.AddByCoord(
                    p1[0], p1[1], p1[2],
                    p2[0], p2[1], p2[2],
                    ref etabsName,
                    m.SectionId,
                    m.Id,
                    "Global"),
                $"FrameObj.AddByCoord({m.Id})");
            map[m.Id] = etabsName;

            if (Math.Abs(m.Beta) > 1.0e-9)
            {
                CheckRet(sap.FrameObj.SetLocalAxes(etabsName, m.Beta, eItemType.Objects), $"FrameObj.SetLocalAxes({m.Id})");
            }

            if (m.ReleasesI.Any(r => r) || m.ReleasesJ.Any(r => r))
            {
                bool[] relI = (bool[])m.ReleasesI.Clone();
                bool[] relJ = (bool[])m.ReleasesJ.Clone();
                double[] startFix = new double[6];
                double[] endFix = new double[6];
                CheckRet(
                    sap.FrameObj.SetReleases(etabsName, ref relI, ref relJ, ref startFix, ref endFix, eItemType.Objects),
                    $"FrameObj.SetReleases({m.Id})");
            }
        }
        return map;
    }

    private static Dictionary<string, string> CreateAreas(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs,
        Dictionary<string, string> areaPropMap)
    {
        var nodeCoords = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz);
        var map = new Dictionary<string, string>(StringComparer.Ordinal);

        foreach (var area in model.Areas)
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
            CheckRet(
                sap.AreaObj.AddByCoord(n, ref xs, ref ys, ref zs, ref etabsName, propName, area.Id, "Global"),
                $"AreaObj.AddByCoord({area.Id})");
            map[area.Id] = etabsName;
        }
        return map;
    }

    private static void ReconcileNodeNames(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        int nPts = 0;
        string[] ptNames = Array.Empty<string>();
        CheckRet(sap.PointObj.GetNameList(ref nPts, ref ptNames), "PointObj.GetNameList");

        var coordToPt = new Dictionary<(long, long, long), string>();
        for (int i = 0; i < nPts; i++)
        {
            double x = 0, y = 0, z = 0;
            if (sap.PointObj.GetCoordCartesian(ptNames[i], ref x, ref y, ref z, "Global") == 0)
            {
                coordToPt[Quantize(x, y, z)] = ptNames[i];
            }
        }

        foreach (var node in model.Nodes)
        {
            var key = Quantize(node.Xyz[0], node.Xyz[1], node.Xyz[2]);
            if (coordToPt.TryGetValue(key, out string? found))
            {
                nodeToEtabs[node.Id] = found;
            }
        }
    }

    private static void ApplyRestraints(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        foreach (var node in model.Nodes)
        {
            if (!node.Restraint.Any(r => r))
            {
                continue;
            }
            bool[] rest = (bool[])node.Restraint.Clone();
            CheckRet(
                sap.PointObj.SetRestraint(nodeToEtabs[node.Id], ref rest, eItemType.Objects),
                $"PointObj.SetRestraint({node.Id})");
        }
    }

    private static Dictionary<string, string> ConfigureLoadPatterns(cSapModel sap, UsmModel model)
    {
        int nPat = 0;
        string[] existing = Array.Empty<string>();
        CheckRet(sap.LoadPatterns.GetNameList(ref nPat, ref existing), "LoadPatterns.GetNameList");

        var existingCaseInsensitive = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < nPat; i++)
        {
            existingCaseInsensitive[existing[i]] = existing[i];
        }

        var usmToEtabs = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var pat in model.LoadPatterns)
        {
            if (existingCaseInsensitive.TryGetValue(pat.Id, out string? existingName))
            {
                CheckRet(
                    sap.LoadPatterns.SetSelfWTMultiplier(existingName, pat.SelfWeightFactor),
                    $"LoadPatterns.SetSelfWTMultiplier({existingName})");
                usmToEtabs[pat.Id] = existingName;
            }
            else
            {
                eLoadPatternType lpType = pat.Type.ToLowerInvariant() switch
                {
                    "dead" => eLoadPatternType.Dead,
                    "live" => eLoadPatternType.Live,
                    "wind" => eLoadPatternType.Wind,
                    "seismic" => eLoadPatternType.Quake,
                    _ => eLoadPatternType.Other,
                };
                CheckRet(
                    sap.LoadPatterns.Add(pat.Id, lpType, pat.SelfWeightFactor, true),
                    $"LoadPatterns.Add({pat.Id})");
                usmToEtabs[pat.Id] = pat.Id;
            }
        }
        return usmToEtabs;
    }

    private static void ApplyLoads(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> patMap,
        Dictionary<string, string> nodeToEtabs,
        Dictionary<string, string> memberToEtabs,
        Dictionary<string, string> areaToEtabs)
    {
        foreach (var pl in model.Loads.Point)
        {
            double[] forces = (double[])pl.Forces.Clone();
            CheckRet(
                sap.PointObj.SetLoadForce(
                    nodeToEtabs[pl.NodeId],
                    patMap[pl.Pattern],
                    ref forces,
                    false,
                    "Global",
                    eItemType.Objects),
                $"PointObj.SetLoadForce({pl.NodeId}, {pl.Pattern})");
        }

        foreach (var ll in model.Loads.Line)
        {
            int dir = MapLoadDirection(ll.Direction);
            CheckRet(
                sap.FrameObj.SetLoadDistributed(
                    memberToEtabs[ll.MemberId],
                    patMap[ll.Pattern],
                    1,
                    dir,
                    ll.DistI,
                    ll.DistJ,
                    ll.ValI,
                    ll.ValJ,
                    "Global",
                    true,
                    false,
                    eItemType.Objects),
                $"FrameObj.SetLoadDistributed({ll.MemberId}, {ll.Pattern})");
        }

        foreach (var al in model.Loads.Area)
        {
            int dir = MapLoadDirection(al.Direction);
            CheckRet(
                sap.AreaObj.SetLoadUniform(
                    areaToEtabs[al.AreaId],
                    patMap[al.Pattern],
                    al.Value,
                    dir,
                    false,
                    "Global",
                    eItemType.Objects),
                $"AreaObj.SetLoadUniform({al.AreaId}, {al.Pattern})");
        }
    }

    private static void ConfigureCombinations(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> patMap)
    {
        int nCases = 0;
        string[] caseNames = Array.Empty<string>();
        CheckRet(sap.LoadCases.GetNameList(ref nCases, ref caseNames, eLoadCaseType.LinearStatic), "LoadCases.GetNameList");
        var caseLookup = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < nCases; i++)
        {
            caseLookup[caseNames[i]] = caseNames[i];
        }

        foreach (var comb in model.Combinations)
        {
            CheckRet(sap.RespCombo.Add(comb.Id, comb.IsEnvelope ? 1 : 0), $"RespCombo.Add({comb.Id})");
            foreach (var kv in comb.Factors)
            {
                string targetKey = patMap.TryGetValue(kv.Key, out string? mapped) ? mapped : kv.Key;
                string caseName = caseLookup.TryGetValue(targetKey, out string? cName) ? cName : targetKey;
                eCNameType cnameType = eCNameType.LoadCase;
                CheckRet(
                    sap.RespCombo.SetCaseList(comb.Id, ref cnameType, caseName, kv.Value),
                    $"RespCombo.SetCaseList({comb.Id}, {caseName})");
            }
        }
    }

    private static List<string> FindModalCases(cSapModel sap)
    {
        int n = 0;
        string[] names = Array.Empty<string>();
        int ret = sap.LoadCases.GetNameList(ref n, ref names, eLoadCaseType.Modal);
        if (ret != 0 || n == 0)
        {
            return new List<string>();
        }
        return names.Take(n).ToList();
    }

    private static UsmResults ExtractResults(cSapModel sap, UsmModel model, out Dictionary<string, string> etabsToUsm)
    {
        var results = new UsmResults();
        etabsToUsm = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        foreach (var pat in model.LoadPatterns)
        {
            if (_lastPatMap.TryGetValue(pat.Id, out string? etabsName))
            {
                etabsToUsm[etabsName] = pat.Id;
            }
        }
        foreach (var comb in model.Combinations)
        {
            etabsToUsm[comb.Id] = comb.Id;
        }

        // 1. Modal periods (select only modal cases first)
        CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (modal)");
        foreach (string modalCase in _lastModalCases)
        {
            sap.Results.Setup.SetCaseSelectedForOutput(modalCase, true);
        }
        if (_lastModalCases.Count > 0)
        {
            int nRes = 0;
            string[] lc = Array.Empty<string>();
            string[] st = Array.Empty<string>();
            double[] sn = Array.Empty<double>();
            double[] period = Array.Empty<double>();
            double[] freq = Array.Empty<double>();
            double[] circ = Array.Empty<double>();
            double[] eig = Array.Empty<double>();

            int retModal = sap.Results.ModalPeriod(ref nRes, ref lc, ref st, ref sn, ref period, ref freq, ref circ, ref eig);
            CheckRet(retModal, "Results.ModalPeriod");
            for (int i = 0; i < nRes; i++)
            {
                results.Modal.Add(new ModalResult
                {
                    Mode = (int)Math.Round(sn[i]),
                    PeriodS = period[i],
                    FrequencyHz = freq[i],
                });
            }
        }

        // Select static load cases and combinations for equilibrium, displacements, forces, and drifts.
        CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (static/combo)");
        foreach (string etabsPat in _lastPatMap.Values.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            sap.Results.Setup.SetCaseSelectedForOutput(etabsPat, true);
        }
        foreach (var comb in model.Combinations)
        {
            sap.Results.Setup.SetComboSelectedForOutput(comb.Id, true);
        }

        // 2. Base reactions
        if (_lastPatMap.Count > 0 || model.Combinations.Count > 0)
        {
            int nRes = 0;
            string[] lc = Array.Empty<string>();
            string[] st = Array.Empty<string>();
            double[] sn = Array.Empty<double>();
            double[] fx = Array.Empty<double>();
            double[] fy = Array.Empty<double>();
            double[] fz = Array.Empty<double>();
            double[] mx = Array.Empty<double>();
            double[] my = Array.Empty<double>();
            double[] mz = Array.Empty<double>();
            double gx = 0, gy = 0, gz = 0;

            int retBase = sap.Results.BaseReact(
                ref nRes, ref lc, ref st, ref sn,
                ref fx, ref fy, ref fz, ref mx, ref my, ref mz,
                ref gx, ref gy, ref gz);
            CheckRet(retBase, "Results.BaseReact");
            for (int i = 0; i < nRes; i++)
            {
                string key = MapOutputCase(lc[i], etabsToUsm);
                if (results.BaseReactions.ContainsKey(key))
                {
                    continue;
                }
                results.BaseReactions[key] = new ReactionResult
                {
                    Fx = fx[i],
                    Fy = fy[i],
                    Fz = fz[i],
                    Mx = mx[i],
                    My = my[i],
                    Mz = mz[i],
                };
            }
        }

        // 3. Node displacements
        foreach (var node in model.Nodes)
        {
            if (!_lastNodeToEtabs.TryGetValue(node.Id, out string? etabsPt))
            {
                continue;
            }
            int nRes = 0;
            string[] obj = Array.Empty<string>();
            string[] elm = Array.Empty<string>();
            string[] lc = Array.Empty<string>();
            string[] st = Array.Empty<string>();
            double[] sn = Array.Empty<double>();
            double[] u1 = Array.Empty<double>();
            double[] u2 = Array.Empty<double>();
            double[] u3 = Array.Empty<double>();
            double[] r1 = Array.Empty<double>();
            double[] r2 = Array.Empty<double>();
            double[] r3 = Array.Empty<double>();

            if (sap.Results.JointDispl(
                etabsPt, eItemTypeElm.ObjectElm,
                ref nRes, ref obj, ref elm, ref lc, ref st, ref sn,
                ref u1, ref u2, ref u3, ref r1, ref r2, ref r3) == 0)
            {
                for (int i = 0; i < nRes; i++)
                {
                    string key = MapOutputCase(lc[i], etabsToUsm);
                    if (!results.NodeDisplacements.TryGetValue(key, out var nodeMap))
                    {
                        nodeMap = new Dictionary<string, DisplacementResult>(StringComparer.Ordinal);
                        results.NodeDisplacements[key] = nodeMap;
                    }
                    if (!nodeMap.ContainsKey(node.Id))
                    {
                        nodeMap[node.Id] = new DisplacementResult
                        {
                            U1 = u1[i],
                            U2 = u2[i],
                            U3 = u3[i],
                            R1 = r1[i],
                            R2 = r2[i],
                            R3 = r3[i],
                        };
                    }
                }
            }
        }

        // 4. Member forces
        foreach (var m in model.Members)
        {
            if (!_lastMemberToEtabs.TryGetValue(m.Id, out string? etabsFrame))
            {
                continue;
            }
            int nRes = 0;
            string[] obj = Array.Empty<string>();
            double[] objSta = Array.Empty<double>();
            string[] elm = Array.Empty<string>();
            double[] elmSta = Array.Empty<double>();
            string[] lc = Array.Empty<string>();
            string[] st = Array.Empty<string>();
            double[] sn = Array.Empty<double>();
            double[] p = Array.Empty<double>();
            double[] v2 = Array.Empty<double>();
            double[] v3 = Array.Empty<double>();
            double[] t = Array.Empty<double>();
            double[] m2 = Array.Empty<double>();
            double[] m3 = Array.Empty<double>();

            if (sap.Results.FrameForce(
                etabsFrame, eItemTypeElm.ObjectElm,
                ref nRes, ref obj, ref objSta, ref elm, ref elmSta,
                ref lc, ref st, ref sn,
                ref p, ref v2, ref v3, ref t, ref m2, ref m3) == 0)
            {
                for (int i = 0; i < nRes; i++)
                {
                    string key = MapOutputCase(lc[i], etabsToUsm);
                    if (!results.MemberForces.TryGetValue(key, out var memMap))
                    {
                        memMap = new Dictionary<string, MemberForceResult>(StringComparer.Ordinal);
                        results.MemberForces[key] = memMap;
                    }
                    if (!memMap.TryGetValue(m.Id, out var mf))
                    {
                        mf = new MemberForceResult();
                        memMap[m.Id] = mf;
                    }
                    mf.Stations.Add(objSta[i]);
                    mf.P.Add(p[i]);
                    mf.V2.Add(v2[i]);
                    mf.V3.Add(v3[i]);
                    mf.T.Add(t[i]);
                    mf.M2.Add(m2[i]);
                    mf.M3.Add(m3[i]);
                }
            }
        }

        // 5. Story drifts
        {
            int nRes = 0;
            string[] story = Array.Empty<string>();
            string[] lc = Array.Empty<string>();
            string[] st = Array.Empty<string>();
            double[] sn = Array.Empty<double>();
            string[] dir = Array.Empty<string>();
            double[] drift = Array.Empty<double>();
            string[] label = Array.Empty<string>();
            double[] x = Array.Empty<double>();
            double[] y = Array.Empty<double>();
            double[] z = Array.Empty<double>();

            if (sap.Results.StoryDrifts(
                ref nRes, ref story, ref lc, ref st, ref sn,
                ref dir, ref drift, ref label, ref x, ref y, ref z) == 0)
            {
                for (int i = 0; i < nRes; i++)
                {
                    string key = MapOutputCase(lc[i], etabsToUsm);
                    if (!results.StoryDrifts.TryGetValue(key, out var driftList))
                    {
                        driftList = new List<StoryDriftResult>();
                        results.StoryDrifts[key] = driftList;
                    }
                    driftList.Add(new StoryDriftResult
                    {
                        Story = story[i],
                        Direction = dir[i],
                        Drift = drift[i],
                        Label = label[i],
                        X = x[i],
                        Y = y[i],
                        Z = z[i],
                    });
                }
            }
        }

        return results;
    }

    private static string MapOutputCase(string etabsCase, Dictionary<string, string> etabsToUsm)
        => etabsToUsm.TryGetValue(etabsCase, out string? mapped) ? mapped : etabsCase;

    private static int MapLoadDirection(string direction)
    {
        return direction.Trim().ToLowerInvariant() switch
        {
            "gravity" => 10,
            "local_1" or "local1" => 1,
            "local_2" or "local2" => 2,
            "local_3" or "local3" => 3,
            "global_x" or "x" => 4,
            "global_y" or "y" => 5,
            "global_z" or "z" => 6,
            _ => 10,
        };
    }

    private static (long, long, long) Quantize(double x, double y, double z)
        => ((long)Math.Round(x * 1000.0), (long)Math.Round(y * 1000.0), (long)Math.Round(z * 1000.0));

    private static string SanitizeAsciiName(string input)
    {
        string cleaned = Regex.Replace(input, @"[^A-Za-z0-9_\-]", "_").Trim('_');
        return string.IsNullOrEmpty(cleaned) ? "structai_model" : cleaned;
    }

    private static void CheckRet(int ret, string apiCall)
    {
        if (ret != 0)
        {
            throw new InvalidOperationException($"ETABS OAPI call '{apiCall}' failed with return code {ret}.");
        }
    }

    private static UsmModel CloneWithResults(UsmModel model, UsmResults results)
    {
        return new UsmModel
        {
            Meta = model.Meta,
            Materials = model.Materials,
            Sections = model.Sections,
            Nodes = model.Nodes,
            Members = model.Members,
            Areas = model.Areas,
            LoadPatterns = model.LoadPatterns,
            Loads = model.Loads,
            Combinations = model.Combinations,
            Results = results,
        };
    }

    private static void TryDeleteDirectory(string path)
    {
        try
        {
            if (Directory.Exists(path))
            {
                Directory.Delete(path, recursive: true);
            }
        }
        catch
        {
            // Ignore cleanup locks on transient staging files.
        }
    }

    private static HashSet<int> GetEtabsPids()
    {
        return Process.GetProcesses()
            .Where(p => p.ProcessName.StartsWith("ETABS", StringComparison.OrdinalIgnoreCase))
            .Select(p => p.Id)
            .ToHashSet();
    }

    private static void WaitForProcessesToExit(IEnumerable<int> pids, int timeoutMs)
    {
        foreach (int pid in pids)
        {
            try
            {
                using var proc = Process.GetProcessById(pid);
                proc.WaitForExit(timeoutMs);
            }
            catch
            {
                // Process already exited.
            }
        }
    }
}
