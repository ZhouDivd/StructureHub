using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

internal static class EtabsResultExtractor
{
    internal static UsmResults ExtractResults(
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
        List<string> finishedModalCases = EtabsLoadConfigurator.FilterFinishedModalCases(sap, mapping.ModalCases);
        EtabsProcessHelpers.CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (modal)");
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
            EtabsProcessHelpers.CheckRet(retModal, "Results.ModalPeriod");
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
        EtabsProcessHelpers.CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (static/combo)");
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
            EtabsProcessHelpers.CheckRet(retBase, "Results.BaseReact");
            for (int i = 0; i < nRes; i++)
            {
                string key = EtabsProcessHelpers.MapOutputCase(lc[i], etabsToUsm);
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
            Dictionary<string, List<string>> etabsPtToUsmIds = EtabsProcessHelpers.BuildReverseMap(mapping.NodeToEtabs);
            bool extracted = TryExtractJointDispl(sap, "All", eItemTypeElm.GroupElm, etabsPtToUsmIds, etabsToUsm, results)
                || EtabsProcessHelpers.RunWithAllSelected(sap, () =>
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
            Dictionary<string, List<string>> etabsFrameToUsmIds = EtabsProcessHelpers.BuildReverseMap(mapping.MemberToEtabs);
            bool extracted = TryExtractFrameForce(sap, "All", eItemTypeElm.GroupElm, etabsFrameToUsmIds, etabsToUsm, results)
                || EtabsProcessHelpers.RunWithAllSelected(sap, () =>
                    TryExtractFrameForce(sap, string.Empty, eItemTypeElm.SelectionElm, etabsFrameToUsmIds, etabsToUsm, results));
            if (!extracted)
            {
                foreach (string etabsFrame in etabsFrameToUsmIds.Keys)
                {
                    TryExtractFrameForce(sap, etabsFrame, eItemTypeElm.ObjectElm, etabsFrameToUsmIds, etabsToUsm, results);
                }
            }
            NormalizeExtractedMemberForces(sap, model, mapping, results);
        }

        // 5. Story drifts (skip non-story space structures)
        if (hasStaticOutputs && UsmStructureClassifier.HasStoryConcept(model))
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
                    string key = EtabsProcessHelpers.MapOutputCase(lc[i], etabsToUsm);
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
        List<string> finishedBucklingCases = EtabsLoadConfigurator.FilterFinishedModalCases(sap, mapping.BucklingCases);
        if (finishedBucklingCases.Count > 0)
        {
            EtabsProcessHelpers.CheckRet(sap.Results.Setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput (buckling)");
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

        Dictionary<string, List<string>> etabsFrameToUsmIds = EtabsProcessHelpers.BuildReverseMap(mapping.MemberToEtabs);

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

            string key = EtabsProcessHelpers.MapOutputCase(lc[i], etabsToUsm);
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

            string key = EtabsProcessHelpers.MapOutputCase(lc[i], etabsToUsm);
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

    private static void NormalizeExtractedMemberForces(
        cSapModel sap,
        UsmModel model,
        EtabsSessionMapping mapping,
        UsmResults results)
    {
        if (results.MemberForces.Count == 0 || model.Members.Count == 0)
        {
            return;
        }

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz, StringComparer.Ordinal);
        foreach (UsmMember member in model.Members)
        {
            if (!nodeMap.TryGetValue(member.INode, out double[]? pI)
                || !nodeMap.TryGetValue(member.JNode, out double[]? pJ))
            {
                continue;
            }

            LocalAxes usmAxes = member.LocalAxes ?? LocalAxesCalculator.ComputeCsiAxes(pI, pJ, member.Beta);
            bool isReversed;
            LocalAxes etabsAxes;

            if (mapping.MemberToEtabs.TryGetValue(member.Id, out string? etabsFrame)
                && EtabsFrameOrientation.TryQueryEtabsFrameAxes(sap, etabsFrame, out _, out _, out etabsAxes))
            {
                double dot1 = etabsAxes.E1[0] * usmAxes.E1[0]
                            + etabsAxes.E1[1] * usmAxes.E1[1]
                            + etabsAxes.E1[2] * usmAxes.E1[2];
                isReversed = dot1 < 0.0;
            }
            else if (mapping.ReversedMembers.Contains(member.Id))
            {
                isReversed = true;
                double betaE = EtabsFrameOrientation.ResolveEtabsBetaDeg(member, pI, pJ, isReversed: true);
                etabsAxes = LocalAxesCalculator.ComputeCsiAxes(pJ, pI, betaE);
            }
            else
            {
                continue;
            }

            foreach (Dictionary<string, MemberForceResult> memMap in results.MemberForces.Values)
            {
                if (memMap.TryGetValue(member.Id, out MemberForceResult? mf))
                {
                    EtabsFrameOrientation.NormalizeFrameForces(mf, etabsAxes, usmAxes, isReversed);
                }
            }
        }
    }
}
