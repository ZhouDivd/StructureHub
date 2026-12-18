using System.Runtime.InteropServices;
using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

/// <summary>
/// Headless ETABS 22 OAPI adapter executing USM models and extracting structural results.
/// </summary>
public sealed class EtabsRunner : ICsiAdapter
{
    private readonly string? _lockPath;

    public EtabsRunner()
        : this(null)
    {
    }

    public EtabsRunner(string? lockPath)
    {
        _lockPath = lockPath;
    }

    public string Push(UsmModel model, string edbOutputPath, bool keepOpen = false)
    {
        ArgumentNullException.ThrowIfNull(model);
        if (string.IsNullOrWhiteSpace(edbOutputPath))
        {
            throw new ArgumentException("Output .edb path must not be empty.", nameof(edbOutputPath));
        }

        UsmValidator.AssertValid(model);
        EtabsProcessHelpers.EnsureWindows();

        string destPath = Path.GetFullPath(edbOutputPath);
        return ExecuteInEtabsSession(model.Meta.Project, keepOpen, (sap, stageEdb, launchedByUs) =>
        {
            EtabsModelBuilder.BuildModelInEtabs(sap, model);
            SaveAndSyncEdb(sap, stageEdb, destPath, keepOpen || !launchedByUs);
            return destPath;
        });
    }

    public UsmModel Run(UsmModel model, string? saveEdbPath = null, bool keepOpen = false)
    {
        ArgumentNullException.ThrowIfNull(model);
        UsmValidator.AssertValid(model);
        EtabsProcessHelpers.EnsureWindows();

        string? destPath = string.IsNullOrWhiteSpace(saveEdbPath) ? null : Path.GetFullPath(saveEdbPath);
        return ExecuteInEtabsSession(model.Meta.Project, keepOpen, (sap, stageEdb, launchedByUs) =>
        {
            EtabsSessionMapping mapping = EtabsModelBuilder.BuildModelInEtabs(sap, model);

            string workingEdb = ResolvePreSolveEdbPath(sap, stageEdb, destPath, out bool savedDirect);
            EtabsProcessHelpers.CheckRet(sap.Analyze.RunAnalysis(), "Analyze.RunAnalysis");

            // Extract results BEFORE post-run File.Save because ETABS clears output selection/state on Save.
            EtabsProcessHelpers.CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits post-run");
            UsmResults results = EtabsResultExtractor.ExtractResults(sap, model, mapping);

            if (destPath != null)
            {
                bool keepUiOpen = keepOpen || !launchedByUs;
                if (savedDirect)
                {
                    EtabsProcessHelpers.CheckRet(sap.File.Save(workingEdb), $"File.Save post-run ({workingEdb})");
                    if (keepUiOpen)
                    {
                        sap.View.RefreshView(0, false);
                    }
                }
                else
                {
                    EtabsProcessHelpers.CheckRet(sap.File.Save(stageEdb), $"File.Save post-run ({stageEdb})");
                    EtabsProcessHelpers.CopyEdbWithSidecars(stageEdb, destPath);
                    if (keepUiOpen)
                    {
                        ReopenSavedEdb(sap, destPath);
                    }
                }
            }

            return EtabsProcessHelpers.CloneWithResults(model, results);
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
        EtabsProcessHelpers.EnsureWindows();

        string stageBase = Path.GetFileNameWithoutExtension(fullEdbPath);
        if (string.IsNullOrWhiteSpace(stageBase))
        {
            stageBase = baseModel.Meta.Project;
        }

        return ExecuteInEtabsSession(stageBase, keepOpen, (sap, stageEdb, _) =>
        {
            EtabsProcessHelpers.CopyEdbWithSidecars(fullEdbPath, stageEdb);
            EtabsProcessHelpers.CheckRet(sap.File.OpenFile(stageEdb), $"File.OpenFile({stageEdb})");

            string ySidecar = Path.ChangeExtension(stageEdb, ".Y_");
            if (!File.Exists(ySidecar) || !EtabsProcessHelpers.AreAllCasesFinished(sap))
            {
                sap.SetModelIsLocked(false);
                EtabsProcessHelpers.CheckRet(sap.Analyze.RunAnalysis(), "Analyze.RunAnalysis (pull fallback)");
            }

            EtabsProcessHelpers.CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits");

            EtabsSessionMapping mapping = EtabsModelBuilder.ReconstructMapping(sap, baseModel);
            UsmResults results = EtabsResultExtractor.ExtractResults(sap, baseModel, mapping);
            return EtabsProcessHelpers.CloneWithResults(baseModel, results);
        });
    }

    private static string ResolvePreSolveEdbPath(
        cSapModel sap,
        string stageEdb,
        string? destPath,
        out bool savedDirect)
    {
        if (!string.IsNullOrWhiteSpace(destPath))
        {
            string? destDir = Path.GetDirectoryName(destPath);
            if (!string.IsNullOrWhiteSpace(destDir))
            {
                Directory.CreateDirectory(destDir);
            }

            if (sap.File.Save(destPath) == 0)
            {
                savedDirect = true;
                return destPath;
            }
        }

        savedDirect = false;
        EtabsProcessHelpers.CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
        return stageEdb;
    }

    private static void SaveAndSyncEdb(cSapModel sap, string stageEdb, string destPath, bool keepUiOpen)
    {
        string? destDir = Path.GetDirectoryName(destPath);
        if (!string.IsNullOrWhiteSpace(destDir))
        {
            Directory.CreateDirectory(destDir);
        }

        if (sap.File.Save(destPath) == 0)
        {
            if (keepUiOpen)
            {
                sap.View.RefreshView(0, false);
            }
            return;
        }

        EtabsProcessHelpers.CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
        EtabsProcessHelpers.CopyEdbWithSidecars(stageEdb, destPath);
        if (keepUiOpen)
        {
            ReopenSavedEdb(sap, destPath);
        }
    }

    private static void ReopenSavedEdb(cSapModel sap, string destPath)
    {
        if (File.Exists(destPath) && sap.File.OpenFile(destPath) == 0)
        {
            sap.View.RefreshView(0, false);
        }
    }

    private T ExecuteInEtabsSession<T>(
        string stageBaseName,
        bool keepOpen,
        Func<cSapModel, string, bool, T> action)
    {
        using ComProcessLock comLock = ComProcessLock.Acquire(_lockPath);

        cOAPI? etabs = null;
        bool launchedByUs = false;
        var spawnedPids = new List<int>();

        Directory.CreateDirectory(EtabsProcessHelpers.StageRoot);
        string runDir = Path.Combine(EtabsProcessHelpers.StageRoot, $"run_{Guid.NewGuid():N}");
        Directory.CreateDirectory(runDir);
        string safeBase = EtabsProcessHelpers.SanitizeAsciiName(stageBaseName);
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
                HashSet<int> beforePids = EtabsProcessHelpers.GetEtabsPids();
                etabs = helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject")
                    ?? throw new InvalidOperationException("Failed to create ETABS COM object.");
                int startRet = etabs.ApplicationStart();
                EtabsProcessHelpers.CheckRet(startRet, "ApplicationStart");
                launchedByUs = true;
                spawnedPids = EtabsProcessHelpers.GetEtabsPids().Where(pid => !beforePids.Contains(pid)).ToList();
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

            return action(sap, stageEdb, launchedByUs);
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

                EtabsProcessHelpers.WaitForProcessesToExit(spawnedPids, timeoutMs: 20_000);
            }

            if (!keepOpen)
            {
                EtabsProcessHelpers.TryDeleteDirectory(runDir);
            }
        }
    }
}
