using StructAI.Core;

namespace StructAI.Etabs;

/// <summary>
/// Adapter contract for pushing, running, and pulling USM structural models against a CSI solver.
/// </summary>
public interface ICsiAdapter
{
    /// <summary>
    /// Build a USM model in ETABS and save the resulting model file to <paramref name="edbOutputPath"/> without running analysis.
    /// </summary>
    string Push(UsmModel model, string edbOutputPath, bool keepOpen = false);

    /// <summary>
    /// Build a USM model in ETABS, execute structural analysis, extract results into a cloned USM model, and optionally save the <c>.edb</c> file.
    /// </summary>
    UsmModel Run(UsmModel model, string? saveEdbPath = null, bool keepOpen = false);

    /// <summary>
    /// Open an existing analyzed ETABS <c>.edb</c> file, reconcile entities against <paramref name="baseModel"/>, and extract results into a cloned USM model.
    /// </summary>
    UsmModel Pull(UsmModel baseModel, string edbPath, bool keepOpen = false);
}
