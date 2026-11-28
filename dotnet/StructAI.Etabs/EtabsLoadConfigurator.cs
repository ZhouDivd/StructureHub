using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

internal static class EtabsLoadConfigurator
{
    internal static void ConfigureLoadPatterns(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> patMap)
    {
        Dictionary<string, string> existingCaseInsensitive = GetExistingLoadPatterns(sap);

        foreach (UsmLoadPattern pat in model.LoadPatterns)
        {
            if (existingCaseInsensitive.TryGetValue(pat.Id, out string? existingName))
            {
                EtabsProcessHelpers.CheckRet(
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
                EtabsProcessHelpers.CheckRet(
                    sap.LoadPatterns.Add(pat.Id, lpType, pat.SelfWeightFactor, true),
                    $"LoadPatterns.Add({pat.Id})");
                patMap[pat.Id] = pat.Id;
            }
        }
    }

    internal static void ReconcileLoadPatterns(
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
        EtabsProcessHelpers.CheckRet(sap.LoadPatterns.GetNameList(ref nPat, ref existing), "LoadPatterns.GetNameList");

        var lookup = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < nPat; i++)
        {
            lookup[existing[i]] = existing[i];
        }
        return lookup;
    }

    internal static void ApplyLoads(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping)
    {
        foreach (PointLoad pl in model.Loads.Point)
        {
            double[] forces = (double[])pl.Forces.Clone();
            EtabsProcessHelpers.CheckRet(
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
            int dir = EtabsProcessHelpers.MapLoadDirection(ll.Direction);
            bool isReversed = mapping.ReversedMembers.Contains(ll.MemberId);
            double distI = isReversed ? Math.Clamp(1.0 - ll.DistJ, 0.0, 1.0) : ll.DistI;
            double distJ = isReversed ? Math.Clamp(1.0 - ll.DistI, 0.0, 1.0) : ll.DistJ;
            double valI = isReversed ? ll.ValJ : ll.ValI;
            double valJ = isReversed ? ll.ValI : ll.ValJ;
            if (isReversed && (dir == 1 || dir == 3))
            {
                valI = -valI;
                valJ = -valJ;
            }
            EtabsProcessHelpers.CheckRet(
                sap.FrameObj.SetLoadDistributed(
                    mapping.MemberToEtabs[ll.MemberId],
                    mapping.PatMap[ll.Pattern],
                    1,
                    dir,
                    distI,
                    distJ,
                    valI,
                    valJ,
                    "Global",
                    true,
                    false,
                    eItemType.Objects),
                $"FrameObj.SetLoadDistributed({ll.MemberId}, {ll.Pattern})");
        }

        foreach (AreaLoad al in model.Loads.Area)
        {
            int dir = EtabsProcessHelpers.MapLoadDirection(al.Direction);
            EtabsProcessHelpers.CheckRet(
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
                EtabsProcessHelpers.CheckRet(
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
                EtabsProcessHelpers.CheckRet(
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

    internal static void ConfigureCombinations(
        cSapModel sap,
        UsmModel model,
        Dictionary<string, string> patMap)
    {
        int nCases = 0;
        string[] caseNames = Array.Empty<string>();
        EtabsProcessHelpers.CheckRet(sap.LoadCases.GetNameList(ref nCases, ref caseNames, eLoadCaseType.LinearStatic), "LoadCases.GetNameList");
        var caseLookup = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < nCases; i++)
        {
            caseLookup[caseNames[i]] = caseNames[i];
        }

        foreach (UsmCombination comb in model.Combinations)
        {
            EtabsProcessHelpers.CheckRet(sap.RespCombo.Add(comb.Id, comb.IsEnvelope ? 1 : 0), $"RespCombo.Add({comb.Id})");
            foreach (KeyValuePair<string, double> kv in comb.Factors)
            {
                string targetKey = patMap.TryGetValue(kv.Key, out string? mapped) ? mapped : kv.Key;
                string caseName = caseLookup.TryGetValue(targetKey, out string? cName) ? cName : targetKey;
                eCNameType cnameType = eCNameType.LoadCase;
                EtabsProcessHelpers.CheckRet(
                    sap.RespCombo.SetCaseList(comb.Id, ref cnameType, caseName, kv.Value),
                    $"RespCombo.SetCaseList({comb.Id}, {caseName})");
            }
        }
    }

    internal static List<string> FindBucklingCases(cSapModel sap)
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

    internal static void ConfigurePDelta(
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

        EtabsProcessHelpers.CheckRet(sap.LoadCases.StaticNonlinear.SetCase(pDeltaCase), $"StaticNonlinear.SetCase({pDeltaCase})");
        int nlGeomType = opts.PDeltaLargeDisp ? 2 : 1; // 1 = P-Delta, 2 = P-Delta + Large Displacements
        EtabsProcessHelpers.CheckRet(
            sap.LoadCases.StaticNonlinear.SetGeometricNonlinearity(pDeltaCase, nlGeomType),
            $"StaticNonlinear.SetGeometricNonlinearity({pDeltaCase}, {nlGeomType})");
        EtabsProcessHelpers.CheckRet(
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

    internal static void ConfigureBuckling(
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

    internal static List<string> FindModalCases(cSapModel sap)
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

    internal static List<string> FilterFinishedModalCases(cSapModel sap, List<string> modalCases)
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
}
