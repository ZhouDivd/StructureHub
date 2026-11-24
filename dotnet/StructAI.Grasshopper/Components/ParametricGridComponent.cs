using System.Drawing;
using Grasshopper.Kernel;
using Rhino.Geometry;
using StructAI.Core;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component generating a parametric double-layer space truss grid in SI meters.
/// </summary>
public sealed class ParametricGridComponent : GH_Component
{
    public ParametricGridComponent()
        : base(
            "StructAI Parametric Grid",
            "ParaGrid",
            "Generate parametric double-layer space truss grid elements in SI meters",
            "StructAI",
            "2. Parametric")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B202");

    protected override Bitmap Icon => IconFactory.Create("GRD", Color.FromArgb(20, 130, 95));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddNumberParameter("SpanX", "SpanX", "Total span along X (m)", GH_ParamAccess.item, 20.0);
        pManager.AddNumberParameter("SpanY", "SpanY", "Total span along Y (m)", GH_ParamAccess.item, 20.0);
        pManager.AddIntegerParameter("Nx", "Nx", "Grid divisions along X (>= 2)", GH_ParamAccess.item, 10);
        pManager.AddIntegerParameter("Ny", "Ny", "Grid divisions along Y (>= 2)", GH_ParamAccess.item, 10);
        pManager.AddNumberParameter("Depth", "Depth", "Truss structural depth (m)", GH_ParamAccess.item, 1.5);
        pManager.AddNumberParameter("LiveLoad", "LiveLoad", "Downward nodal live load at top chord nodes (kN)", GH_ParamAccess.item, 2.0);
        pManager.AddTextParameter("TopSec", "TopSec", "Top chord pipe section ID", GH_ParamAccess.item, "P108x8");
        pManager.AddTextParameter("BotSec", "BotSec", "Bottom chord pipe section ID", GH_ParamAccess.item, "P89x6");
        pManager.AddTextParameter("WebSec", "WebSec", "Web diagonal pipe section ID", GH_ParamAccess.item, "P76x5");
        pManager.AddTextParameter("Material", "Material", "Steel material grade", GH_ParamAccess.item, "Q355");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("Elements", "Elements", "StructAI metadata and grid element payloads", GH_ParamAccess.list);
        pManager.AddLineParameter("Lines", "Lines", "Preview truss member centerlines", GH_ParamAccess.list);
        pManager.AddPointParameter("Supports", "Supports", "Preview perimeter support points", GH_ParamAccess.list);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        double spanX = 20.0;
        double spanY = 20.0;
        int nx = 10;
        int ny = 10;
        double depth = 1.5;
        double liveLoad = 2.0;
        string topSec = "P108x8";
        string botSec = "P89x6";
        string webSec = "P76x5";
        string material = "Q355";

        DA.GetData(0, ref spanX);
        DA.GetData(1, ref spanY);
        DA.GetData(2, ref nx);
        DA.GetData(3, ref ny);
        DA.GetData(4, ref depth);
        DA.GetData(5, ref liveLoad);
        DA.GetData(6, ref topSec);
        DA.GetData(7, ref botSec);
        DA.GetData(8, ref webSec);
        DA.GetData(9, ref material);

        ParametricRawGeometry raw;
        try
        {
            raw = ParametricBuilders.BuildGridRaw(new ParametricGridSpec
            {
                SpanX = spanX,
                SpanY = spanY,
                Nx = nx,
                Ny = ny,
                Depth = depth,
                LiveNodeLoad = liveLoad,
                TopSection = topSec,
                BotSection = botSec,
                WebSection = webSec,
                Material = material,
            });
        }
        catch (Exception ex)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
            return;
        }

        var elements = new List<StructAIElementGoo>(1 + raw.Lines.Count + raw.Points.Count);
        var previewLines = new List<Line>(raw.Lines.Count);
        var supportPoints = new List<Point3d>();

        elements.Add(new StructAIElementGoo(new StructAIElementPayload
        {
            Metadata = raw.DocumentMetadata,
        }));

        foreach (RawLineElement line in raw.Lines)
        {
            var ghLine = new Line(
                new Point3d(line.Start[0], line.Start[1], line.Start[2]),
                new Point3d(line.End[0], line.End[1], line.End[2]));
            previewLines.Add(ghLine);
            elements.Add(new StructAIElementGoo(new StructAIElementPayload
            {
                Line = line,
                PreviewLine = ghLine,
            }));
        }

        foreach (RawPointElement pt in raw.Points)
        {
            var pt3d = new Point3d(pt.Point[0], pt.Point[1], pt.Point[2]);
            if (pt.UserText.TryGetValue("str.role", out string? role)
                && role.Equals("support", StringComparison.OrdinalIgnoreCase))
            {
                supportPoints.Add(pt3d);
            }
            elements.Add(new StructAIElementGoo(new StructAIElementPayload
            {
                Point = pt,
                PreviewPoint = pt3d,
            }));
        }

        DA.SetDataList(0, elements);
        DA.SetDataList(1, previewLines);
        DA.SetDataList(2, supportPoints);
    }
}
