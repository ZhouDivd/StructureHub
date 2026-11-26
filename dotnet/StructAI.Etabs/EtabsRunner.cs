using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

/// <summary>
/// Headless ETABS 22 OAPI adapter executing USM models and extracting structural results.
/// </summary>
public sealed class EtabsRunner : ICsiAdapter
{
    private const string StageRoot = @"C:\Temp\structai_run";

    private readonly string? _lockPath;

    public EtabsRunner()
        : this(null)
    {
    }

    public EtabsRunner(string? lockPath)
    {
        _lockPath = lockPath;
    }

    private sealed class EtabsSessionMapping
    {
        public Dictionary<string, string> PatMap { get; } = new(StringComparer.OrdinalIgnoreCase);
        public Dictionary<string, string> NodeToEtabs { get; } = new(StringComparer.Ordinal);
        public Dictionary<string, string> MemberToEtabs { get; } = new(StringComparer.Ordinal);
        public Dictionary<string, string> AreaToEtabs { get; } = new(StringComparer.Ordinal);
        public List<string> ModalCases { get; } = new();
        public List<string> BucklingCases { get; } = new();
    }

    public string Push(UsmModel model, string edbOutputPath, bool keepOpen = false)
    {
        ArgumentNullException.ThrowIfNull(model);
        if (string.IsNullOrWhiteSpace(edbOutputPath))
        {
            throw new ArgumentException("Output .edb path must not be empty.", nameof(edbOutputPath));
        }

        UsmValidator.AssertValid(model);
        EnsureWindows();

        string destPath = Path.GetFullPath(edbOutputPath);
        return ExecuteInEtabsSession(model.Meta.Project, keepOpen, (sap, stageEdb) =>
        {
            BuildModelInEtabs(sap, model);
            CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
            CopyFileToDestination(stageEdb, destPath);
            return destPath;
        });
    }

    public UsmModel Run(UsmModel model, string? saveEdbPath = null, bool keepOpen = false)
    {
        ArgumentNullException.ThrowIfNull(model);
        UsmValidator.AssertValid(model);
        EnsureWindows();

        return ExecuteInEtabsSession(model.Meta.Project, keepOpen, (sap, stageEdb) =>
        {
            EtabsSessionMapping mapping = BuildModelInEtabs(sap, model);

            CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
            CheckRet(sap.Analyze.RunAnalysis(), "Analyze.RunAnalysis");

            // Extract results BEFORE post-run File.Save because ETABS clears output selection/state on Save.
            CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits post-run");
            UsmResults results = ExtractResults(sap, model, mapping);

            if (!string.IsNullOrWhiteSpace(saveEdbPath))
            {
                CheckRet(sap.File.Save(stageEdb), $"File.Save post-run ({stageEdb})");
                CopyFileToDestination(stageEdb, Path.GetFullPath(saveEdbPath));
            }

            return CloneWithResults(model, results);
        });
    }

    public UsmModel Pull(UsmModel baseModel, string edbPath, bool keepOpen = false)
    {
        ArgumentNullException.ThrowIfNull(baseModel);
        if (string.IsNullOrWhiteSpace(edbPath))
        {
            throw new ArgumentException("Input .edb path must not be empty.", nameof(edbPath));
        }

        string fullEdbPath = Path.GetFullPath(edbPath);
        if (!File.Exists(fullEdbPath))
        {
            throw new FileNotFoundException($"ETABS model file not found: {fullEdbPath}", fullEdbPath);
        }

        UsmValidator.AssertValid(baseModel);
        EnsureWindows();

        string stageBase = Path.GetFileNameWithoutExtension(fullEdbPath);
        if (string.IsNullOrWhiteSpace(stageBase))
        {
            stageBase = baseModel.Meta.Project;
        }

        return ExecuteInEtabsSession(stageBase, keepOpen, (sap, stageEdb) =>
        {
            CopyEdbWithSidecars(fullEdbPath, stageEdb);
            CheckRet(sap.File.OpenFile(stageEdb), $"File.OpenFile({stageEdb})");

            string ySidecar = Path.ChangeExtension(stageEdb, ".Y_");
            if (!File.Exists(ySidecar) || !AreAllCasesFinished(sap))
            {
                sap.SetModelIsLocked(false);
                CheckRet(sap.Analyze.RunAnalysis(), "Analyze.RunAnalysis (pull fallback)");
            }

            CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits");

            EtabsSessionMapping mapping = ReconstructMapping(sap, baseModel);
            UsmResults results = ExtractResults(sap, baseModel, mapping);
            return CloneWithResults(baseModel, results);
        });
    }

    private static void CopyEdbWithSidecars(string sourceEdbPath, string stageEdbPath)
    {
        File.Copy(sourceEdbPath, stageEdbPath, overwrite: true);
        string? srcDir = Path.GetDirectoryName(sourceEdbPath);
        string? dstDir = Path.GetDirectoryName(stageEdbPath);
        if (string.IsNullOrEmpty(srcDir) || string.IsNullOrEmpty(dstDir))
        {
            return;
        }

        string srcStem = Path.GetFileNameWithoutExtension(sourceEdbPath);
        string dstStem = Path.GetFileNameWithoutExtension(stageEdbPath);
        foreach (string sidecar in Directory.GetFiles(srcDir, $"{srcStem}.*"))
        {
            string ext = Path.GetExtension(sidecar);
            if (ext.Equals(".edb", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }
            string destSidecar = Path.Combine(dstDir, $"{dstStem}{ext}");
            File.Copy(sidecar, destSidecar, overwrite: true);
        }
    }

    private static bool AreAllCasesFinished(cSapModel sap)
    {
        int n = 0;
        string[] caseNames = Array.Empty<string>();
        int[] statuses = Array.Empty<int>();
        if (sap.Analyze.GetCaseStatus(ref n, ref caseNames, ref statuses) != 0 || n == 0)
        {
            return false;
        }
        return statuses.Take(n).All(s => s == 4);
    }

    private T ExecuteInEtabsSession<T>(
        string stageBaseName,
        bool keepOpen,
        Func<cSapModel, string, T> action)
    {
        using ComProcessLock comLock = ComProcessLock.Acquire(_lockPath);

        cOAPI? etabs = null;
        bool launchedByUs = false;
        var spawnedPids = new List<int>();

        Directory.CreateDirectory(StageRoot);
        string runDir = Path.Combine(StageRoot, $"run_{Guid.NewGuid():N}");
        Directory.CreateDirectory(runDir);
        string safeBase = SanitizeAsciiName(stageBaseName);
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
                HashSet<int> beforePids = GetEtabsPids();
                etabs = helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject")
                    ?? throw new InvalidOperationException("Failed to create ETABS COM object.");
                int startRet = etabs.ApplicationStart();
                CheckRet(startRet, "ApplicationStart");
                launchedByUs = true;
                spawnedPids = GetEtabsPids().Where(pid => !beforePids.Contains(pid)).ToList();
                if (!keepOpen)
                {
                    try
                    {
                        etabs.Hide();
                    }
                    catch
                    {
                        // Non-fatal: continue solving even if Hide() fails.
                    }
                }
            }

            cSapModel sap = etabs.SapModel
                ?? throw new InvalidOperationException("ETABS SapModel returned null.");

            return action(sap, stageEdb);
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

            if (launchedByUs && !keepOpen)
            {
                TryDeleteDirectory(runDir);
            }
        }
    }

    private static EtabsSessionMapping BuildModelInEtabs(cSapModel sap, UsmModel model)
    {
        CheckRet(sap.InitializeNewModel(eUnits.kN_m_C), "InitializeNewModel");
        CheckRet(sap.File.NewBlank(), "File.NewBlank");
        CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits");

        ConfigureStories(sap, model);
        DefineMaterials(sap, model);
        DefineSections(sap, model, out Dictionary<string, string> areaPropMap);

        var mapping = new EtabsSessionMapping();
        CreateNodes(sap, model, mapping.NodeToEtabs);
        CreateMembers(sap, model, mapping.MemberToEtabs);
        CreateAreas(sap, model, areaPropMap, mapping.AreaToEtabs);

        // Reconcile joint names via actual ETABS coordinates so merged joints never break mapping.
        ReconcileNodeNames(sap, model, mapping.NodeToEtabs);
        ApplyRestraints(sap, model, mapping.NodeToEtabs);

        ConfigureLoadPatterns(sap, model, mapping.PatMap);
        ApplyLoads(sap, model, mapping);
        ConfigureCombinations(sap, model, mapping.PatMap);
        mapping.ModalCases.AddRange(FindModalCases(sap));

        ConfigurePDelta(sap, model, mapping);
        ConfigureBuckling(sap, model, mapping);
        mapping.BucklingCases.AddRange(FindBucklingCases(sap));

        return mapping;
    }

    private static EtabsSessionMapping ReconstructMapping(cSapModel sap, UsmModel baseModel)
    {
        var mapping = new EtabsSessionMapping();
        ReconcileNodeNames(sap, baseModel, mapping.NodeToEtabs);
        ReconcileMemberNames(sap, baseModel, mapping.MemberToEtabs);
        ReconcileLoadPatterns(sap, baseModel, mapping.PatMap);
        mapping.ModalCases.AddRange(FindModalCases(sap));
        mapping.BucklingCases.AddRange(FindBucklingCases(sap));
        return mapping;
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
        foreach (UsmMaterial mat in model.Materials)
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

        foreach (UsmSection sec in model.Sections)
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
                    double defaultRadius = Math.Min(1.5 * Math.Max(tf, tw), 0.45 * Math.Min(h, b));
                    double radius = Math.Max(0.005, sec.Dims.GetValueOrDefault("radius", defaultRadius));
                    CheckRet(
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
                        CheckRet(
                            sap.PropFrame.SetISection(startName, sec.MaterialId, hi, bfi, tf, tw, bfbi, tfb, -1, string.Empty, string.Empty),
                            $"SetISection({startName})");
                        CheckRet(
                            sap.PropFrame.SetISection(endName, sec.MaterialId, hj, bfj, tf, tw, bfbj, tfb, -1, string.Empty, string.Empty),
                            $"SetISection({endName})");
                    }
                    else
                    {
                        double bi = sec.Dims.GetValueOrDefault("b_i", sec.Dims.GetValueOrDefault("b", sec.Dims.GetValueOrDefault("bf", 0.3)));
                        double bj = sec.Dims.GetValueOrDefault("b_j", bi);
                        CheckRet(
                            sap.PropFrame.SetRectangle(startName, sec.MaterialId, hi, bi, -1, string.Empty, string.Empty),
                            $"SetRectangle({startName})");
                        CheckRet(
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
                    CheckRet(
                        sap.PropFrame.SetNonPrismatic(
                            sec.Id, 1, ref startSecs, ref endSecs, ref lengths, ref myTypes, ref ei33, ref ei22,
                            -1, string.Empty, string.Empty),
                        $"SetNonPrismatic({sec.Id})");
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

    private static void CreateNodes(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> nodeToEtabs)
    {
        foreach (UsmNode node in model.Nodes)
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
            nodeToEtabs[node.Id] = name;
        }
    }

    private static void CreateMembers(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> memberToEtabs)
    {
        var nodeCoords = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz, StringComparer.Ordinal);

        foreach (UsmMember m in model.Members)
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
            memberToEtabs[m.Id] = etabsName;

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
            CheckRet(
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
        CheckRet(sap.PointObj.GetNameList(ref nPts, ref ptNames), "PointObj.GetNameList");

        var coordToPt = new Dictionary<(long, long, long), string>();
        var exactNames = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        for (int i = 0; i < nPts; i++)
        {
            string ptName = ptNames[i];
            exactNames[ptName] = ptName;
            double x = 0, y = 0, z = 0;
            if (sap.PointObj.GetCoordCartesian(ptName, ref x, ref y, ref z, "Global") == 0)
            {
                coordToPt[Quantize(x, y, z)] = ptName;
            }
        }

        foreach (UsmNode node in model.Nodes)
        {
            (long, long, long) key = Quantize(node.Xyz[0], node.Xyz[1], node.Xyz[2]);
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
        Dictionary<string, string> memberToEtabs)
    {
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
                    ptCoords[ptNames[i]] = Quantize(x, y, z);
                }
            }
        }

        int nFrames = 0;
        string[] frameNames = Array.Empty<string>();
        CheckRet(sap.FrameObj.GetNameList(ref nFrames, ref frameNames), "FrameObj.GetNameList");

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
            n => Quantize(n.Xyz[0], n.Xyz[1], n.Xyz[2]),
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
            }
            else if (endpointMap.TryGetValue((qI, qJ), out string? forwardMatch))
            {
                memberToEtabs[member.Id] = forwardMatch;
            }
            else if (endpointMap.TryGetValue((qJ, qI), out string? reverseMatch))
            {
                memberToEtabs[member.Id] = reverseMatch;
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
            quantized = Quantize(x, y, z);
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
                CheckRet(
                    sap.PointObj.SetRestraint(etabsPt, ref free, eItemType.Objects),
                    $"PointObj.SetRestraint({node.Id})");
                continue;
            }
            bool[] rest = (bool[])node.Restraint.Clone();
            CheckRet(
                sap.PointObj.SetRestraint(etabsPt, ref rest, eItemType.Objects),
                $"PointObj.SetRestraint({node.Id})");
        }
    }

    private static void ConfigureLoadPatterns(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> patMap)
    {
        Dictionary<string, string> existingCaseInsensitive = GetExistingLoadPatterns(sap);

        foreach (UsmLoadPattern pat in model.LoadPatterns)
        {
            if (existingCaseInsensitive.TryGetValue(pat.Id, out string? existingName))
            {
                CheckRet(
                    sap.LoadPatterns.SetSelfWTMultiplier(existingName, pat.SelfWeightFactor),
                    $"LoadPatterns.SetSelfWTMultiplier({existingName})");
                patMap[pat.Id] = existingName;
            }
            else
            {
                eLoadPatternType lpType = pat.Type.ToLowerInvariant() switch
                {
                    "dead" => eLoadPatternType.Dead,
                    "live" => eLoadPatternType.Live,
                    "wind" => eLoadPatternType.Wind,
                    "seismic" => eLoadPatternType.Quake,
                    "temperature" => eLoadPatternType.Temperature,
                    _ => eLoadPatternType.Other,
                };
                CheckRet(
                    sap.LoadPatterns.Add(pat.Id, lpType, pat.SelfWeightFactor, true),
                    $"LoadPatterns.Add({pat.Id})");
                patMap[pat.Id] = pat.Id;
            }
        }
    }

    private static void ReconcileLoadPatterns(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> patMap)
    {
        Dictionary<string, string> existingCaseInsensitive = GetExistingLoadPatterns(sap);
        foreach (UsmLoadPattern pat in model.LoadPatterns)
        {
            if (existingCaseInsensitive.TryGetValue(pat.Id, out string? existingName))
            {
                patMap[pat.Id] = existingName;
            }
        }
    }

    private static Dictionary<string, string> GetExistingLoadPatterns(cSapModel sap)
    {
        int nPat = 0;
        string[] existing = Array.Empty<string>();
        CheckRet(sap.LoadPatterns.GetNameList(ref nPat, ref existing), "LoadPatterns.GetNameList");

        var lookup = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < nPat; i++)
        {
            lookup[existing[i]] = existing[i];
        }
        return lookup;
    }

    private static void ApplyLoads(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        foreach (PointLoad pl in model.Loads.Point)
        {
            double[] forces = (double[])pl.Forces.Clone();
            CheckRet(
                sap.PointObj.SetLoadForce(
                    mapping.NodeToEtabs[pl.NodeId],
                    mapping.PatMap[pl.Pattern],
                    ref forces,
                    false,
                    "Global",
                    eItemType.Objects),
                $"PointObj.SetLoadForce({pl.NodeId}, {pl.Pattern})");
        }

        foreach (LineLoad ll in model.Loads.Line)
        {
            int dir = MapLoadDirection(ll.Direction);
            CheckRet(
                sap.FrameObj.SetLoadDistributed(
                    mapping.MemberToEtabs[ll.MemberId],
                    mapping.PatMap[ll.Pattern],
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

        foreach (AreaLoad al in model.Loads.Area)
        {
            int dir = MapLoadDirection(al.Direction);
            CheckRet(
                sap.AreaObj.SetLoadUniform(
                    mapping.AreaToEtabs[al.AreaId],
                    mapping.PatMap[al.Pattern],
                    al.Value,
                    dir,
                    false,
                    "Global",
                    eItemType.Objects),
                $"AreaObj.SetLoadUniform({al.AreaId}, {al.Pattern})");
        }

        foreach (TemperatureLoad tl in model.Loads.Temperature)
        {
            int myType = tl.LoadType.ToLowerInvariant() switch
            {
                "grad_2" => 2,
                "grad_3" => 3,
                _ => 1,
            };
            string etabsPat = mapping.PatMap[tl.Pattern];
            if (tl.TargetType.Equals("area", StringComparison.OrdinalIgnoreCase))
            {
                CheckRet(
                    sap.AreaObj.SetLoadTemperature(
                        mapping.AreaToEtabs[tl.TargetId],
                        etabsPat,
                        myType,
                        tl.DeltaTC,
                        string.Empty,
                        false,
                        eItemType.Objects),
                    $"AreaObj.SetLoadTemperature({tl.TargetId}, {tl.Pattern})");
            }
            else
            {
                CheckRet(
                    sap.FrameObj.SetLoadTemperature(
                        mapping.MemberToEtabs[tl.TargetId],
                        etabsPat,
                        myType,
                        tl.DeltaTC,
                        string.Empty,
                        false,
                        eItemType.Objects),
                    $"FrameObj.SetLoadTemperature({tl.TargetId}, {tl.Pattern})");
            }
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

        foreach (UsmCombination comb in model.Combinations)
        {
            CheckRet(sap.RespCombo.Add(comb.Id, comb.IsEnvelope ? 1 : 0), $"RespCombo.Add({comb.Id})");
            foreach (KeyValuePair<string, double> kv in comb.Factors)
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

    private static List<string> FindBucklingCases(cSapModel sap)
    {
        int n = 0;
        string[] names = Array.Empty<string>();
        int ret = sap.LoadCases.GetNameList(ref n, ref names, eLoadCaseType.Buckling);
        if (ret != 0 || n == 0)
        {
            return new List<string>();
        }
        return names.Take(n).ToList();
    }

    private static (string[] Types, string[] Names, double[] Factors) ResolvePatternFactors(
        UsmModel model,
        Dictionary<string, string> patMap,
        Dictionary<string, double>? requestedFactors,
        double defaultDeadFactor,
        double defaultLiveFactor)
    {
        var types = new List<string>();
        var names = new List<string>();
        var factors = new List<double>();

        if (requestedFactors != null && requestedFactors.Count > 0)
        {
            foreach (KeyValuePair<string, double> kv in requestedFactors)
            {
                if (Math.Abs(kv.Value) < 1e-12)
                {
                    continue;
                }
                if (patMap.TryGetValue(kv.Key, out string? etabsPat))
                {
                    types.Add("Load");
                    names.Add(etabsPat);
                    factors.Add(kv.Value);
                }
            }
        }

        if (names.Count == 0)
        {
            foreach (UsmLoadPattern pat in model.LoadPatterns)
            {
                if (!patMap.TryGetValue(pat.Id, out string? etabsPat))
                {
                    continue;
                }
                string pType = pat.Type.Trim().ToLowerInvariant();
                if (pType == "dead" && Math.Abs(defaultDeadFactor) > 1e-12)
                {
                    types.Add("Load");
                    names.Add(etabsPat);
                    factors.Add(defaultDeadFactor);
                }
                else if (pType == "live" && Math.Abs(defaultLiveFactor) > 1e-12)
                {
                    types.Add("Load");
                    names.Add(etabsPat);
                    factors.Add(defaultLiveFactor);
                }
            }
        }

        return (types.ToArray(), names.ToArray(), factors.ToArray());
    }

    private static void ConfigurePDelta(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        AnalysisOptions? opts = model.AnalysisOptions;
        if (opts == null || !opts.PDelta)
        {
            return;
        }

        const string pDeltaCase = "PDELTA_GRAV";
        (string[] loadTypes, string[] loadNames, double[] sfs) = ResolvePatternFactors(
            model, mapping.PatMap, opts.PDeltaFactors, 1.2, 0.5);
        if (loadNames.Length == 0)
        {
            return;
        }

        CheckRet(sap.LoadCases.StaticNonlinear.SetCase(pDeltaCase), $"StaticNonlinear.SetCase({pDeltaCase})");
        int nlGeomType = opts.PDeltaLargeDisp ? 2 : 1; // 1 = P-Delta, 2 = P-Delta + Large Displacements
        CheckRet(
            sap.LoadCases.StaticNonlinear.SetGeometricNonlinearity(pDeltaCase, nlGeomType),
            $"StaticNonlinear.SetGeometricNonlinearity({pDeltaCase}, {nlGeomType})");
        CheckRet(
            sap.LoadCases.StaticNonlinear.SetLoads(pDeltaCase, loadNames.Length, ref loadTypes, ref loadNames, ref sfs),
            $"StaticNonlinear.SetLoads({pDeltaCase})");

        // Chain linear static load cases and modal eigen cases off the P-Delta gravity stiffness state.
        int nLinear = 0;
        string[] linearCases = Array.Empty<string>();
        if (sap.LoadCases.GetNameList(ref nLinear, ref linearCases, eLoadCaseType.LinearStatic) == 0 && nLinear > 0)
        {
            for (int i = 0; i < nLinear; i++)
            {
                try
                {
                    sap.LoadCases.StaticLinear.SetInitialCase(linearCases[i], pDeltaCase);
                }
                catch
                {
                    // Non-fatal if a specific linear case cannot chain initial stiffness.
                }
            }
        }

        foreach (string modalCase in mapping.ModalCases)
        {
            try
            {
                sap.LoadCases.ModalEigen.SetInitialCase(modalCase, pDeltaCase);
            }
            catch
            {
                // Non-fatal if modal case is Ritz or unsupported.
            }
        }
    }

    private static void ConfigureBuckling(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        AnalysisOptions? opts = model.AnalysisOptions;
        if (opts == null || !opts.Buckling)
        {
            return;
        }

        (string[] _, string[] loadNames, double[] sfs) = ResolvePatternFactors(
            model, mapping.PatMap, opts.BucklingFactors, 1.0, 1.0);
        if (loadNames.Length == 0)
        {
            return;
        }

        int nModes = Math.Max(1, opts.BucklingModes);
        const string bucklingCase = "BUCKLING";

        try
        {
            int nTables = 0;
            string[] tableKeys = Array.Empty<string>();
            string[] tableNames = Array.Empty<string>();
            int[] importTypes = Array.Empty<int>();
            bool[] isEmpty = Array.Empty<bool>();
            if (sap.DatabaseTables.GetAllTables(ref nTables, ref tableKeys, ref tableNames, ref importTypes, ref isEmpty) != 0 || nTables == 0)
            {
                return;
            }

            string? bucklingTableKey = null;
            for (int i = 0; i < nTables; i++)
            {
                if (tableKeys[i].Contains("Buckling", StringComparison.OrdinalIgnoreCase)
                    && tableKeys[i].Contains("Load Case", StringComparison.OrdinalIgnoreCase))
                {
                    bucklingTableKey = tableKeys[i];
                    break;
                }
            }

            if (string.IsNullOrEmpty(bucklingTableKey))
            {
                return;
            }

            int tableVersion = 0;
            int numFields = 0;
            string[] fieldKeys = Array.Empty<string>();
            string[] fieldNames = Array.Empty<string>();
            string[] descriptions = Array.Empty<string>();
            string[] units = Array.Empty<string>();
            bool[] isImportable = Array.Empty<bool>();
            if (sap.DatabaseTables.GetAllFieldsInTable(
                bucklingTableKey, ref tableVersion, ref numFields, ref fieldKeys, ref fieldNames,
                ref descriptions, ref units, ref isImportable) != 0 || numFields == 0)
            {
                return;
            }

            var fields = fieldKeys.Take(numFields).ToArray();
            var rows = new List<string>();
            for (int r = 0; r < loadNames.Length; r++)
            {
                for (int c = 0; c < fields.Length; c++)
                {
                    string fk = fields[c];
                    if (fk.Equals("Name", StringComparison.OrdinalIgnoreCase) || fk.Equals("Case", StringComparison.OrdinalIgnoreCase))
                    {
                        rows.Add(bucklingCase);
                    }
                    else if (fk.Contains("NumModes", StringComparison.OrdinalIgnoreCase) || fk.Contains("Modes", StringComparison.OrdinalIgnoreCase))
                    {
                        rows.Add(r == 0 ? nModes.ToString(System.Globalization.CultureInfo.InvariantCulture) : string.Empty);
                    }
                    else if (fk.Contains("LoadType", StringComparison.OrdinalIgnoreCase))
                    {
                        rows.Add("Load pattern");
                    }
                    else if (fk.Contains("LoadName", StringComparison.OrdinalIgnoreCase))
                    {
                        rows.Add(loadNames[r]);
                    }
                    else if (fk.Contains("LoadSF", StringComparison.OrdinalIgnoreCase) || fk.Contains("SF", StringComparison.OrdinalIgnoreCase))
                    {
                        rows.Add(sfs[r].ToString(System.Globalization.CultureInfo.InvariantCulture));
                    }
                    else if (fk.Contains("Initial", StringComparison.OrdinalIgnoreCase))
                    {
                        rows.Add(r == 0 ? "Zero" : string.Empty);
                    }
                    else
                    {
                        rows.Add(string.Empty);
                    }
                }
            }

            string[] tableData = rows.ToArray();
            int setRet = sap.DatabaseTables.SetTableForEditingArray(
                bucklingTableKey, ref tableVersion, ref fields, loadNames.Length, ref tableData);
            if (setRet == 0)
            {
                int nFatal = 0, nErr = 0, nWarn = 0, nInfo = 0;
                string importLog = string.Empty;
                sap.DatabaseTables.ApplyEditedTables(true, ref nFatal, ref nErr, ref nWarn, ref nInfo, ref importLog);
            }
        }
        catch
        {
            // Non-fatal: some ETABS licenses/versions omit the interactive buckling table.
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

    private static List<string> FilterFinishedModalCases(cSapModel sap, List<string> modalCases)
    {
        if (modalCases.Count == 0)
        {
            return modalCases;
        }

        int n = 0;
        string[] caseNames = Array.Empty<string>();
        int[] statuses = Array.Empty<int>();
        if (sap.Analyze.GetCaseStatus(ref n, ref caseNames, ref statuses) != 0 || n == 0)
        {
            return modalCases;
        }

        var statusLookup = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < n; i++)
        {
            statusLookup[caseNames[i]] = statuses[i];
        }

        return modalCases
            .Where(mc => !statusLookup.TryGetValue(mc, out int status) || status == 4)
            .ToList();
    }

    private static UsmResults ExtractResults(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        var results = new UsmResults();
        var etabsToUsm = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        foreach (UsmLoadPattern pat in model.LoadPatterns)
        {
            if (mapping.PatMap.TryGetValue(pat.Id, out string? etabsName))
            {
                etabsToUsm[etabsName] = pat.Id;
            }
        }
        foreach (UsmCombination comb in model.Combinations)
        {
            etabsToUsm[comb.Id] = comb.Id;
        }

        // 1. Modal periods (select only finished modal cases first)
        List<string> finishedModalCases = FilterFinishedModalCases(sap, mapping.ModalCases);
        CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (modal)");
        foreach (string modalCase in finishedModalCases)
        {
            sap.Results.Setup.SetCaseSelectedForOutput(modalCase, true);
        }
        if (finishedModalCases.Count > 0)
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
        foreach (string etabsPat in mapping.PatMap.Values.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            sap.Results.Setup.SetCaseSelectedForOutput(etabsPat, true);
        }
        foreach (UsmCombination comb in model.Combinations)
        {
            sap.Results.Setup.SetComboSelectedForOutput(comb.Id, true);
        }

        bool hasStaticOutputs = mapping.PatMap.Count > 0 || model.Combinations.Count > 0;

        // 2. Base reactions
        if (hasStaticOutputs)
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

        // 3. Node displacements (bulk via Group "All" -> SelectionElm -> per-node ObjectElm fallback)
        if (hasStaticOutputs && mapping.NodeToEtabs.Count > 0)
        {
            Dictionary<string, List<string>> etabsPtToUsmIds = BuildReverseMap(mapping.NodeToEtabs);
            bool extracted = TryExtractJointDispl(sap, "All", eItemTypeElm.GroupElm, etabsPtToUsmIds, etabsToUsm, results)
                || RunWithAllSelected(sap, () =>
                    TryExtractJointDispl(sap, string.Empty, eItemTypeElm.SelectionElm, etabsPtToUsmIds, etabsToUsm, results));
            if (!extracted)
            {
                foreach (string etabsPt in etabsPtToUsmIds.Keys)
                {
                    TryExtractJointDispl(sap, etabsPt, eItemTypeElm.ObjectElm, etabsPtToUsmIds, etabsToUsm, results);
                }
            }
        }

        // 4. Member forces (bulk via Group "All" -> SelectionElm -> per-member ObjectElm fallback)
        if (hasStaticOutputs && mapping.MemberToEtabs.Count > 0)
        {
            Dictionary<string, List<string>> etabsFrameToUsmIds = BuildReverseMap(mapping.MemberToEtabs);
            bool extracted = TryExtractFrameForce(sap, "All", eItemTypeElm.GroupElm, etabsFrameToUsmIds, etabsToUsm, results)
                || RunWithAllSelected(sap, () =>
                    TryExtractFrameForce(sap, string.Empty, eItemTypeElm.SelectionElm, etabsFrameToUsmIds, etabsToUsm, results));
            if (!extracted)
            {
                foreach (string etabsFrame in etabsFrameToUsmIds.Keys)
                {
                    TryExtractFrameForce(sap, etabsFrame, eItemTypeElm.ObjectElm, etabsFrameToUsmIds, etabsToUsm, results);
                }
            }
        }

        // 5. Story drifts (guard against empty/unsupported structures such as 2-level space grids)
        if (hasStaticOutputs)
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
                ref dir, ref drift, ref label, ref x, ref y, ref z) == 0 && nRes > 0)
            {
                for (int i = 0; i < nRes; i++)
                {
                    string key = MapOutputCase(lc[i], etabsToUsm);
                    if (!results.StoryDrifts.TryGetValue(key, out List<StoryDriftResult>? driftList))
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

        // 6. Eigenvalue buckling factors (when any buckling load case exists and finished)
        List<string> finishedBucklingCases = FilterFinishedModalCases(sap, mapping.BucklingCases);
        if (finishedBucklingCases.Count > 0)
        {
            CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (buckling)");
            foreach (string bCase in finishedBucklingCases)
            {
                sap.Results.Setup.SetCaseSelectedForOutput(bCase, true);
            }

            int nRes = 0;
            string[] lc = Array.Empty<string>();
            string[] st = Array.Empty<string>();
            double[] sn = Array.Empty<double>();
            double[] factor = Array.Empty<double>();
            if (sap.Results.BucklingFactor(ref nRes, ref lc, ref st, ref sn, ref factor) == 0 && nRes > 0)
            {
                for (int i = 0; i < nRes; i++)
                {
                    results.Buckling.Add(new BucklingResult
                    {
                        CaseName = lc[i],
                        Mode = Math.Max(1, (int)Math.Round(sn[i])),
                        Factor = factor[i],
                    });
                }
            }
        }

        // 7. Native ETABS Steel & Concrete Design Results (optional, controlled by analysis_options)
        ExtractNativeDesignResults(sap, model, mapping, results);

        return results;
    }

    private static void ExtractNativeDesignResults(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping,
        UsmResults results)
    {
        AnalysisOptions? opts = model.AnalysisOptions;
        if (opts == null || mapping.MemberToEtabs.Count == 0)
        {
            return;
        }

        Dictionary<string, List<string>> etabsFrameToUsmIds = BuildReverseMap(mapping.MemberToEtabs);

        if (opts.RunSteelDesign)
        {
            try
            {
                if (!string.IsNullOrWhiteSpace(opts.SteelDesignCode))
                {
                    sap.DesignSteel.SetCode(opts.SteelDesignCode.Trim());
                }
                if (sap.DesignSteel.StartDesign() == 0)
                {
                    ExtractSteelDesignSummary(sap, etabsFrameToUsmIds, results);
                }
            }
            catch
            {
                // Non-fatal: continue returning analysis results even if steel design fails.
            }
        }

        if (opts.RunConcreteDesign)
        {
            try
            {
                if (!string.IsNullOrWhiteSpace(opts.ConcreteDesignCode))
                {
                    sap.DesignConcrete.SetCode(opts.ConcreteDesignCode.Trim());
                }
                if (sap.DesignConcrete.StartDesign() == 0)
                {
                    ExtractConcreteDesignSummary(sap, etabsFrameToUsmIds, results);
                }
            }
            catch
            {
                // Non-fatal: continue returning analysis results even if concrete design fails.
            }
        }
    }

    private static void ExtractSteelDesignSummary(
        cSapModel sap,
        Dictionary<string, List<string>> etabsFrameToUsmIds,
        UsmResults results)
    {
        int nItems = 0;
        string[] frameName = Array.Empty<string>();
        eFrameDesignOrientation[] frameType = Array.Empty<eFrameDesignOrientation>();
        string[] designSect = Array.Empty<string>();
        string[] status = Array.Empty<string>();
        string[] pmmCombo = Array.Empty<string>();
        double[] pmmRatio = Array.Empty<double>();
        double[] pRatio = Array.Empty<double>();
        double[] mMajRatio = Array.Empty<double>();
        double[] mMinRatio = Array.Empty<double>();
        string[] vMajCombo = Array.Empty<string>();
        double[] vMajRatio = Array.Empty<double>();
        string[] vMinCombo = Array.Empty<string>();
        double[] vMinRatio = Array.Empty<double>();

        int ret = sap.DesignSteel.GetSummaryResults_3(
            "All", ref nItems, ref frameName, ref frameType, ref designSect, ref status,
            ref pmmCombo, ref pmmRatio, ref pRatio, ref mMajRatio, ref mMinRatio,
            ref vMajCombo, ref vMajRatio, ref vMinCombo, ref vMinRatio,
            eItemType.Group);

        if (ret != 0 || nItems == 0)
        {
            foreach (string etabsFrame in etabsFrameToUsmIds.Keys)
            {
                int nSingle = 0;
                if (sap.DesignSteel.GetSummaryResults_3(
                    etabsFrame, ref nSingle, ref frameName, ref frameType, ref designSect, ref status,
                    ref pmmCombo, ref pmmRatio, ref pRatio, ref mMajRatio, ref mMinRatio,
                    ref vMajCombo, ref vMajRatio, ref vMinCombo, ref vMinRatio,
                    eItemType.Objects) == 0 && nSingle > 0)
                {
                    RecordSteelDesignRows(
                        nSingle, frameName, designSect, status, pmmCombo, pmmRatio, pRatio,
                        mMajRatio, mMinRatio, vMajCombo, vMajRatio, vMinCombo, vMinRatio,
                        etabsFrameToUsmIds, results);
                }
            }
            return;
        }

        RecordSteelDesignRows(
            nItems, frameName, designSect, status, pmmCombo, pmmRatio, pRatio,
            mMajRatio, mMinRatio, vMajCombo, vMajRatio, vMinCombo, vMinRatio,
            etabsFrameToUsmIds, results);
    }

    private static void RecordSteelDesignRows(
        int count,
        string[] frameName,
        string[] designSect,
        string[] status,
        string[] pmmCombo,
        double[] pmmRatio,
        double[] pRatio,
        double[] mMajRatio,
        double[] mMinRatio,
        string[] vMajCombo,
        double[] vMajRatio,
        string[] vMinCombo,
        double[] vMinRatio,
        Dictionary<string, List<string>> etabsFrameToUsmIds,
        UsmResults results)
    {
        for (int i = 0; i < count; i++)
        {
            if (!etabsFrameToUsmIds.TryGetValue(frameName[i], out List<string>? usmIds))
            {
                continue;
            }
            foreach (string usmId in usmIds)
            {
                results.SteelDesign[usmId] = new SteelDesignResult
                {
                    DesignSection = designSect[i] ?? string.Empty,
                    Status = status[i] ?? string.Empty,
                    PmmCombo = pmmCombo[i] ?? string.Empty,
                    PmmRatio = pmmRatio[i],
                    PRatio = pRatio[i],
                    MMajRatio = mMajRatio[i],
                    MMinRatio = mMinRatio[i],
                    VMajCombo = vMajCombo[i] ?? string.Empty,
                    VMajRatio = vMajRatio[i],
                    VMinCombo = vMinCombo[i] ?? string.Empty,
                    VMinRatio = vMinRatio[i],
                };
            }
        }
    }

    private static void ExtractConcreteDesignSummary(
        cSapModel sap,
        Dictionary<string, List<string>> etabsFrameToUsmIds,
        UsmResults results)
    {
        // Note: ETABS present units are kN_m_C, so rebar areas returned are in m^2 (multiply by 1e4 -> cm^2).
        const double m2ToCm2 = 1.0e4;

        // 1. Concrete beams
        int nBeam = 0;
        string[] bFrame = Array.Empty<string>();
        double[] bLoc = Array.Empty<double>();
        string[] bTopCombo = Array.Empty<string>();
        double[] bTopArea = Array.Empty<double>();
        string[] bBotCombo = Array.Empty<string>();
        double[] bBotArea = Array.Empty<double>();
        string[] bVMajCombo = Array.Empty<string>();
        double[] bVMajArea = Array.Empty<double>();
        string[] bTLCombo = Array.Empty<string>();
        double[] bTLArea = Array.Empty<double>();
        string[] bTTCombo = Array.Empty<string>();
        double[] bTTArea = Array.Empty<double>();
        string[] bErr = Array.Empty<string>();
        string[] bWarn = Array.Empty<string>();

        if (sap.DesignConcrete.GetSummaryResultsBeam(
            "All", ref nBeam, ref bFrame, ref bLoc, ref bTopCombo, ref bTopArea,
            ref bBotCombo, ref bBotArea, ref bVMajCombo, ref bVMajArea,
            ref bTLCombo, ref bTLArea, ref bTTCombo, ref bTTArea,
            ref bErr, ref bWarn, eItemType.Group) == 0 && nBeam > 0)
        {
            for (int i = 0; i < nBeam; i++)
            {
                if (!etabsFrameToUsmIds.TryGetValue(bFrame[i], out List<string>? usmIds))
                {
                    continue;
                }
                double topCm2 = Math.Max(0.0, bTopArea[i] * m2ToCm2);
                double botCm2 = Math.Max(0.0, bBotArea[i] * m2ToCm2);
                double avCm2PerM = Math.Max(0.0, bVMajArea[i] * m2ToCm2);
                foreach (string usmId in usmIds)
                {
                    if (!results.ConcreteDesign.TryGetValue(usmId, out ConcreteDesignResult? rec))
                    {
                        rec = new ConcreteDesignResult { Role = "beam" };
                        results.ConcreteDesign[usmId] = rec;
                    }
                    if (topCm2 > rec.AsTopCm2)
                    {
                        rec.AsTopCm2 = topCm2;
                        if (!string.IsNullOrWhiteSpace(bTopCombo[i]))
                        {
                            rec.GoverningCombo = bTopCombo[i];
                        }
                    }
                    if (botCm2 > rec.AsBotCm2)
                    {
                        rec.AsBotCm2 = botCm2;
                        if (string.IsNullOrWhiteSpace(rec.GoverningCombo) && !string.IsNullOrWhiteSpace(bBotCombo[i]))
                        {
                            rec.GoverningCombo = bBotCombo[i];
                        }
                    }
                    if (avCm2PerM > rec.AvMajCm2PerM)
                    {
                        rec.AvMajCm2PerM = avCm2PerM;
                    }
                    if (!string.IsNullOrWhiteSpace(bErr[i]) && string.IsNullOrWhiteSpace(rec.ErrorSummary))
                    {
                        rec.ErrorSummary = bErr[i];
                    }
                    if (!string.IsNullOrWhiteSpace(bWarn[i]) && string.IsNullOrWhiteSpace(rec.WarningSummary))
                    {
                        rec.WarningSummary = bWarn[i];
                    }
                }
            }
        }

        // 2. Concrete columns
        int nCol = 0;
        string[] cFrame = Array.Empty<string>();
        int[] cOpt = Array.Empty<int>();
        double[] cLoc = Array.Empty<double>();
        string[] cPmmCombo = Array.Empty<string>();
        double[] cPmmArea = Array.Empty<double>();
        double[] cPmmRatio = Array.Empty<double>();
        string[] cVMajCombo = Array.Empty<string>();
        double[] cAVMaj = Array.Empty<double>();
        string[] cVMinCombo = Array.Empty<string>();
        double[] cAVMin = Array.Empty<double>();
        string[] cErr = Array.Empty<string>();
        string[] cWarn = Array.Empty<string>();

        if (sap.DesignConcrete.GetSummaryResultsColumn(
            "All", ref nCol, ref cFrame, ref cOpt, ref cLoc, ref cPmmCombo,
            ref cPmmArea, ref cPmmRatio, ref cVMajCombo, ref cAVMaj,
            ref cVMinCombo, ref cAVMin, ref cErr, ref cWarn, eItemType.Group) == 0 && nCol > 0)
        {
            for (int i = 0; i < nCol; i++)
            {
                if (!etabsFrameToUsmIds.TryGetValue(cFrame[i], out List<string>? usmIds))
                {
                    continue;
                }
                double colCm2 = Math.Max(0.0, cPmmArea[i] * m2ToCm2);
                double avCm2PerM = Math.Max(0.0, Math.Max(cAVMaj[i], cAVMin[i]) * m2ToCm2);
                foreach (string usmId in usmIds)
                {
                    if (!results.ConcreteDesign.TryGetValue(usmId, out ConcreteDesignResult? rec))
                    {
                        rec = new ConcreteDesignResult { Role = "column" };
                        results.ConcreteDesign[usmId] = rec;
                    }
                    if (colCm2 > rec.AsColCm2)
                    {
                        rec.AsColCm2 = colCm2;
                        if (!string.IsNullOrWhiteSpace(cPmmCombo[i]))
                        {
                            rec.GoverningCombo = cPmmCombo[i];
                        }
                    }
                    if (cPmmRatio[i] > rec.PmmRatio)
                    {
                        rec.PmmRatio = cPmmRatio[i];
                    }
                    if (avCm2PerM > rec.AvMajCm2PerM)
                    {
                        rec.AvMajCm2PerM = avCm2PerM;
                    }
                    if (!string.IsNullOrWhiteSpace(cErr[i]) && string.IsNullOrWhiteSpace(rec.ErrorSummary))
                    {
                        rec.ErrorSummary = cErr[i];
                    }
                    if (!string.IsNullOrWhiteSpace(cWarn[i]) && string.IsNullOrWhiteSpace(rec.WarningSummary))
                    {
                        rec.WarningSummary = cWarn[i];
                    }
                }
            }
        }
    }

    private static bool RunWithAllSelected(cSapModel sap, Func<bool> action)
    {
        try
        {
            sap.SelectObj.ClearSelection();
            if (sap.SelectObj.All(false) != 0)
            {
                return false;
            }
            return action();
        }
        finally
        {
            try
            {
                sap.SelectObj.ClearSelection();
            }
            catch
            {
                // Ignore selection cleanup errors.
            }
        }
    }

    private static bool TryExtractJointDispl(
        cSapModel sap,
        string name,
        eItemTypeElm itemType,
        Dictionary<string, List<string>> etabsPtToUsmIds,
        Dictionary<string, string> etabsToUsm,
        UsmResults results)
    {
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
            name, itemType,
            ref nRes, ref obj, ref elm, ref lc, ref st, ref sn,
            ref u1, ref u2, ref u3, ref r1, ref r2, ref r3) != 0 || nRes == 0)
        {
            return false;
        }

        int matched = 0;
        for (int i = 0; i < nRes; i++)
        {
            if (string.IsNullOrEmpty(obj[i]) || !etabsPtToUsmIds.TryGetValue(obj[i], out List<string>? usmNodeIds))
            {
                continue;
            }

            string key = MapOutputCase(lc[i], etabsToUsm);
            if (!results.NodeDisplacements.TryGetValue(key, out Dictionary<string, DisplacementResult>? nodeMap))
            {
                nodeMap = new Dictionary<string, DisplacementResult>(StringComparer.Ordinal);
                results.NodeDisplacements[key] = nodeMap;
            }

            foreach (string usmNodeId in usmNodeIds)
            {
                if (!nodeMap.ContainsKey(usmNodeId))
                {
                    nodeMap[usmNodeId] = new DisplacementResult
                    {
                        U1 = u1[i],
                        U2 = u2[i],
                        U3 = u3[i],
                        R1 = r1[i],
                        R2 = r2[i],
                        R3 = r3[i],
                    };
                    matched++;
                }
            }
        }

        return matched > 0;
    }

    private static bool TryExtractFrameForce(
        cSapModel sap,
        string name,
        eItemTypeElm itemType,
        Dictionary<string, List<string>> etabsFrameToUsmIds,
        Dictionary<string, string> etabsToUsm,
        UsmResults results)
    {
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
            name, itemType,
            ref nRes, ref obj, ref objSta, ref elm, ref elmSta,
            ref lc, ref st, ref sn,
            ref p, ref v2, ref v3, ref t, ref m2, ref m3) != 0 || nRes == 0)
        {
            return false;
        }

        int matched = 0;
        for (int i = 0; i < nRes; i++)
        {
            if (string.IsNullOrEmpty(obj[i]) || !etabsFrameToUsmIds.TryGetValue(obj[i], out List<string>? usmMemberIds))
            {
                continue;
            }

            string key = MapOutputCase(lc[i], etabsToUsm);
            if (!results.MemberForces.TryGetValue(key, out Dictionary<string, MemberForceResult>? memMap))
            {
                memMap = new Dictionary<string, MemberForceResult>(StringComparer.Ordinal);
                results.MemberForces[key] = memMap;
            }

            foreach (string usmMemberId in usmMemberIds)
            {
                if (!memMap.TryGetValue(usmMemberId, out MemberForceResult? mf))
                {
                    mf = new MemberForceResult();
                    memMap[usmMemberId] = mf;
                }
                mf.Stations.Add(objSta[i]);
                mf.P.Add(p[i]);
                mf.V2.Add(v2[i]);
                mf.V3.Add(v3[i]);
                mf.T.Add(t[i]);
                mf.M2.Add(m2[i]);
                mf.M3.Add(m3[i]);
                matched++;
            }
        }

        return matched > 0;
    }

    private static Dictionary<string, List<string>> BuildReverseMap(Dictionary<string, string> usmToEtabs)
    {
        var reverse = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        foreach (KeyValuePair<string, string> kv in usmToEtabs)
        {
            if (!reverse.TryGetValue(kv.Value, out List<string>? ids))
            {
                ids = new List<string>(1);
                reverse[kv.Value] = ids;
            }
            ids.Add(kv.Key);
        }
        return reverse;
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

    private static void EnsureWindows()
    {
        if (!OperatingSystem.IsWindows())
        {
            throw new PlatformNotSupportedException("ETABS OAPI requires Windows.");
        }
    }

    private static void CopyFileToDestination(string sourcePath, string destPath)
    {
        string? destDir = Path.GetDirectoryName(destPath);
        if (!string.IsNullOrEmpty(destDir))
        {
            Directory.CreateDirectory(destDir);
        }
        File.Copy(sourcePath, destPath, overwrite: true);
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
            AnalysisOptions = model.AnalysisOptions,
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
                using Process proc = Process.GetProcessById(pid);
                proc.WaitForExit(timeoutMs);
            }
            catch
            {
                // Process already exited.
            }
        }
    }
}
