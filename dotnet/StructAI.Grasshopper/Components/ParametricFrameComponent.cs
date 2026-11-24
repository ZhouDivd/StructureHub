using System.Drawing;
using Grasshopper.Kernel;
using Rhino.Geometry;
using StructAI.Core;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component generating a parametric multi-story RC frame in SI meters.
/// </summary>
public sealed class ParametricFrameComponent : GH_Component
{
    public ParametricFrameComponent()
        : base(
            "StructAI Parametric Frame",
            "ParaFrame",
            "Generate parametric RC frame structural elements in SI meters",
            "StructAI",
            "2. Parametric")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B201");

    protected override Bitmap Icon => IconFactory.Create("FRM", Color.FromArgb(34, 120, 75));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddNumberParameter("BayX", "BayX", "Bay spacing along X (m)", GH_ParamAccess.item, 6.0);
        pManager.AddNumberParameter("BayY", "BayY", "Bay spacing along Y (m)", GH_ParamAccess.item, 6.0);
        pManager.AddIntegerParameter("CountX", "CountX", "Number of bays along X", GH_ParamAccess.item, 2);
        pManager.AddIntegerParameter("CountY", "CountY", "Number of bays along Y", GH_ParamAccess.item, 2);
        pManager.AddIntegerParameter("Stories", "Stories", "Number of stories", GH_ParamAccess.item, 3);
        pManager.AddNumberParameter("StoryHeight", "StoryHeight", "Story height (m)", GH_ParamAccess.item, 3.6);
        pManager.AddTextParameter("ColSec", "ColSec", "Column section ID", GH_ParamAccess.item, "COL_500x500");
        pManager.AddTextParameter("BeamSec", "BeamSec", "Beam section ID", GH_ParamAccess.item, "BEAM_300x600");
        pManager.AddNumberParameter("SlabThick", "SlabThick", "Slab thickness (m)", GH_ParamAccess.item, 0.12);
        pManager.AddTextParameter("Material", "Material", "Concrete material grade", GH_ParamAccess.item, "C30");
        pManager.AddNumberParameter("LiveLoad", "LiveLoad", "Slab live area load (kN/m^2)", GH_ParamAccess.item, 2.0);
        pManager.AddNumberParameter("WindX", "WindX", "Lateral windward nodal load along +X (kN)", GH_ParamAccess.item, 20.0);
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("Elements", "Elements", "StructAI metadata and element payloads", GH_ParamAccess.list);
        pManager.AddLineParameter("Lines", "Lines", "Preview member centerlines", GH_ParamAccess.list);
        pManager.AddBrepParameter("Breps", "Breps", "Preview slab breps", GH_ParamAccess.list);
        pManager.AddPointParameter("Points", "Points", "Preview support and nodal load points", GH_ParamAccess.list);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        double bayX = 6.0;
        double bayY = 6.0;
        int countX = 2;
        int countY = 2;
        int stories = 3;
        double storyHeight = 3.6;
        string colSec = "COL_500x500";
        string beamSec = "BEAM_300x600";
        double slabThick = 0.12;
        string material = "C30";
        double liveLoad = 2.0;
        double windX = 20.0;

        DA.GetData(0, ref bayX);
        DA.GetData(1, ref bayY);
        DA.GetData(2, ref countX);
        DA.GetData(3, ref countY);
        DA.GetData(4, ref stories);
        DA.GetData(5, ref storyHeight);
        DA.GetData(6, ref colSec);
        DA.GetData(7, ref beamSec);
        DA.GetData(8, ref slabThick);
        DA.GetData(9, ref material);
        DA.GetData(10, ref liveLoad);
        DA.GetData(11, ref windX);

        ParametricRawGeometry raw;
        try
        {
            raw = ParametricBuilders.BuildFrameRaw(new ParametricFrameSpec
            {
                BayX = bayX,
                BayY = bayY,
                CountX = countX,
                CountY = countY,
                Stories = stories,
                StoryHeight = storyHeight,
                ColSection = colSec,
                BeamSection = beamSec,
                SlabThickness = slabThick,
                Material = material,
                LiveAreaLoad = liveLoad,
                WindXNodeLoad = windX,
            });
        }
        catch (Exception ex)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
            return;
        }

        var elements = new List<StructAIElementGoo>(1 + raw.Lines.Count + raw.Areas.Count + raw.Points.Count);
        var previewLines = new List<Line>(raw.Lines.Count);
        var previewBreps = new List<Brep>(raw.Areas.Count);
        var previewPoints = new List<Point3d>(raw.Points.Count);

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

        foreach (RawAreaElement area in raw.Areas)
        {
            Brep? brep = CreatePlanarBrepFromVertices(area.Vertices);
            if (brep != null)
            {
                previewBreps.Add(brep);
            }
            elements.Add(new StructAIElementGoo(new StructAIElementPayload
            {
                Area = area,
                PreviewBrep = brep,
            }));
        }

        foreach (RawPointElement pt in raw.Points)
        {
            var pt3d = new Point3d(pt.Point[0], pt.Point[1], pt.Point[2]);
            previewPoints.Add(pt3d);
            elements.Add(new StructAIElementGoo(new StructAIElementPayload
            {
                Point = pt,
                PreviewPoint = pt3d,
            }));
        }

        DA.SetDataList(0, elements);
        DA.SetDataList(1, previewLines);
        DA.SetDataList(2, previewBreps);
        DA.SetDataList(3, previewPoints);
    }

    private static Brep? CreatePlanarBrepFromVertices(List<double[]> vertices)
    {
        if (vertices.Count < 3)
        {
            return null;
        }

        var pts = vertices.Select(v => new Point3d(v[0], v[1], v[2])).ToList();
        if (pts.Count == 3)
        {
            return Brep.CreateFromCornerPoints(pts[0], pts[1], pts[2], 1.0e-4);
        }
        if (pts.Count == 4)
        {
            return Brep.CreateFromCornerPoints(pts[0], pts[1], pts[2], pts[3], 1.0e-4);
        }

        pts.Add(pts[0]);
        using var boundary = new PolylineCurve(pts);
        Brep[]? breps = Brep.CreatePlanarBreps(boundary, 1.0e-4);
        return breps is { Length: > 0 } ? breps[0] : null;
    }
}
