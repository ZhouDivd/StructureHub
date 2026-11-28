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
        return ExecuteInEtabsSession(model.Meta.Project, keepOpen, (sap, stageEdb) =>
        {
            EtabsModelBuilder.BuildModelInEtabs(sap, model);
            EtabsProcessHelpers.CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
            EtabsProcessHelpers.CopyFileToDestination(stageEdb, destPath);
            return destPath;
        });
    }

    public UsmModel Run(UsmModel model, string? saveEdbPath = null, bool keepOpen = false)
    {
        ArgumentNullException.ThrowIfNull(model);
        UsmValidator.AssertValid(model);
        EtabsProcessHelpers.EnsureWindows();

        return ExecuteInEtabsSession(model.Meta.Project, keepOpen, (sap, stageEdb) =>
        {
            EtabsSessionMapping mapping = EtabsModelBuilder.BuildModelInEtabs(sap, model);

            EtabsProcessHelpers.CheckRet(sap.File.Save(stageEdb), $"File.Save({stageEdb})");
            EtabsProcessHelpers.CheckRet(sap.Analyze.RunAnalysis(), "Analyze.RunAnalysis");

            // Extract results BEFORE post-run File.Save because ETABS clears output selection/state on Save.
            EtabsProcessHelpers.CheckRet(sap.SetPresentUnits(eUnits.kN_m_C), "SetPresentUnits post-run");
            UsmResults results = EtabsResultExtractor.ExtractResults(sap, model, mapping);

            if (!string.IsNullOrWhiteSpace(saveEdbPath))
            {
                EtabsProcessHelpers.CheckRet(sap.File.Save(stageEdb), $"File.Save post-run ({stageEdb})");
                EtabsProcessHelpers.CopyFileToDestination(stageEdb, Path.GetFullPath(saveEdbPath));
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

        return ExecuteInEtabsSession(stageBase, keepOpen, (sap, stageEdb) =>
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

    private T ExecuteInEtabsSession<T>(
        string stageBaseName,
        bool keepOpen,
        Func<cSapModel, string, T> action)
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

                EtabsProcessHelpers.WaitForProcessesToExit(spawnedPids, timeoutMs: 20_000);
            }

            if (launchedByUs && !keepOpen)
            {
                EtabsProcessHelpers.TryDeleteDirectory(runDir);
            }
        }
    }
}
