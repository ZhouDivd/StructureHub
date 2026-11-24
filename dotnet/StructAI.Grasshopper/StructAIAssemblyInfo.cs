using System.Drawing;
using Grasshopper.Kernel;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper;

/// <summary>
/// Grasshopper assembly metadata for the StructAI Hub plugin.
/// </summary>
public sealed class StructAIAssemblyInfo : GH_AssemblyInfo
{
    public override string Name => "StructAI";

    public override Bitmap Icon => IconFactory.Create("SA", Color.FromArgb(30, 90, 200));

    public override string Description => "StructAI Hub Grasshopper 1 structural modeling & ETABS bridge";

    public override Guid Id => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B001");

    public override string AuthorName => "StructAI Hub";

    public override string AuthorContact => "https://github.com/StructAI-Hub";

    public override string Version => "0.1.5";
}
