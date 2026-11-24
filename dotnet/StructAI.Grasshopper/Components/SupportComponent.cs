using System.Drawing;
using Grasshopper.Kernel;
using Rhino.Geometry;
using StructAI.Core;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component creating a StructAI nodal support or nodal load element from a point.
/// </summary>
public sealed class SupportComponent : GH_Component
{
    public SupportComponent()
        : base(
            "StructAI Support",
            "Support",
            "Create a StructAI nodal support or nodal load element from a point",
            "StructAI",
            "1. Elements")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B103");

    protected override Bitmap Icon => IconFactory.Create("SUP", Color.FromArgb(180, 40, 140));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddPointParameter("Point", "Point", "Support or nodal load point location", GH_ParamAccess.item);
        pManager.AddTextParameter("Restraint", "Restraint", "6-DOF restraint code (e.g. 111111, 111000, fixed, pinned, or empty)", GH_ParamAccess.item, "111111");
        pManager.AddTextParameter("Loads", "Loads", "Semicolon-separated nodal loads (e.g. DEAD:0,0,-20,0,0,0)", GH_ParamAccess.item, "");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("Element", "Element", "StructAI point element payload", GH_ParamAccess.item);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        Point3d pt = Point3d.Unset;
        if (!DA.GetData(0, ref pt) || !pt.IsValid)
        {
            return;
        }

        string restraint = "111111";
        string loads = string.Empty;
        DA.GetData(1, ref restraint);
        DA.GetData(2, ref loads);

        bool hasRestraint = !string.IsNullOrWhiteSpace(restraint);
        var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["str.role"] = hasRestraint ? "support" : "node_load",
        };
        if (hasRestraint)
        {
            ut["str.restraint"] = restraint.Trim();
        }
        ParametricBuilders.ApplyMultiLoadString(ut, loads);

        string layerName = hasRestraint ? "StructAI::Supports" : "StructAI::NodeLoads";
        var rawPoint = new RawPointElement(new[] { pt.X, pt.Y, pt.Z }, ut, layerName);

        DA.SetData(0, new StructAIElementGoo(new StructAIElementPayload
        {
            Point = rawPoint,
            PreviewPoint = pt,
        }));
    }
}
