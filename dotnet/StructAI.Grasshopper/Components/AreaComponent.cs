using System.Drawing;
using System.Globalization;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Rhino.Geometry;
using StructAI.Core;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component converting planar Breps or Meshes into StructAI slab/wall area payloads.
/// </summary>
public sealed class AreaComponent : GH_Component
{
    public AreaComponent()
        : base(
            "StructAI Area",
            "Area",
            "Create StructAI slab or wall area elements from Brep or Mesh geometry",
            "StructAI",
            "1. Elements")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B102");

    protected override Bitmap Icon => IconFactory.Create("ARE", Color.FromArgb(46, 139, 130));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddGeometryParameter("Geometry", "Geometry", "Planar Brep or Mesh representing slab/wall area(s)", GH_ParamAccess.item);
        pManager.AddTextParameter("Role", "Role", "Area role (slab, wall, membrane)", GH_ParamAccess.item, "slab");
        pManager.AddTextParameter("Section", "Section", "Section ID (e.g. SLAB_120, WALL_250)", GH_ParamAccess.item, "");
        pManager.AddTextParameter("Material", "Material", "Material grade (e.g. C30, C35)", GH_ParamAccess.item, "");
        pManager.AddNumberParameter("Thickness", "Thickness", "Shell thickness in meters (0 = infer from section)", GH_ParamAccess.item, 0.0);
        pManager.AddTextParameter("Loads", "Loads", "Semicolon-separated area loads (e.g. DEAD:1.5;LIVE:2.0)", GH_ParamAccess.item, "");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("Elements", "Elements", "StructAI area element payloads", GH_ParamAccess.list);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        IGH_GeometricGoo? geom = null;
        if (!DA.GetData(0, ref geom) || geom == null)
        {
            return;
        }

        string role = "slab";
        string section = string.Empty;
        string material = string.Empty;
        double thickness = 0.0;
        string loads = string.Empty;

        DA.GetData(1, ref role);
        DA.GetData(2, ref section);
        DA.GetData(3, ref material);
        DA.GetData(4, ref thickness);
        DA.GetData(5, ref loads);

        string normalizedRole = string.IsNullOrWhiteSpace(role) ? "slab" : role.Trim();
        string layerName = normalizedRole.Equals("wall", StringComparison.OrdinalIgnoreCase)
            ? "StructAI::Walls"
            : "StructAI::Slabs";

        var baseUt = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["str.role"] = normalizedRole,
        };
        if (!string.IsNullOrWhiteSpace(section))
        {
            baseUt["str.section"] = section.Trim();
        }
        if (!string.IsNullOrWhiteSpace(material))
        {
            baseUt["str.material"] = material.Trim();
        }
        if (thickness > 0.0)
        {
            baseUt["str.thickness"] = thickness.ToString(CultureInfo.InvariantCulture);
        }
        ParametricBuilders.ApplyMultiLoadString(baseUt, loads);

        var results = new List<StructAIElementGoo>();
        if (geom is GH_Brep ghBrep && ghBrep.Value != null)
        {
            ExtractFromBrep(ghBrep.Value, baseUt, layerName, results);
        }
        else if (geom is GH_Mesh ghMesh && ghMesh.Value != null)
        {
            ExtractFromMesh(ghMesh.Value, baseUt, layerName, results);
        }
        else if (geom.CastTo(out Brep castBrep) && castBrep != null)
        {
            ExtractFromBrep(castBrep, baseUt, layerName, results);
        }
        else if (geom.CastTo(out Mesh castMesh) && castMesh != null)
        {
            ExtractFromMesh(castMesh, baseUt, layerName, results);
        }
        else
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Geometry must be a Brep or Mesh.");
            return;
        }

        if (results.Count == 0)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "No planar faces could be extracted from geometry.");
            return;
        }

        DA.SetDataList(0, results);
    }

    private static void ExtractFromBrep(
        Brep brep,
        Dictionary<string, string> baseUt,
        string layerName,
        List<StructAIElementGoo> results)
    {
        foreach (BrepFace face in brep.Faces)
        {
            if (!face.IsPlanar(1.0e-4))
            {
                continue;
            }

            BrepLoop? outerLoop = face.OuterLoop;
            if (outerLoop == null)
            {
                continue;
            }

            List<double[]> vertices = ExtractLoopVertices(outerLoop);
            if (vertices.Count < 3)
            {
                continue;
            }

            var rawArea = new RawAreaElement(
                vertices,
                new Dictionary<string, string>(baseUt, StringComparer.OrdinalIgnoreCase),
                layerName);

            Brep? previewBrep = face.DuplicateFace(false);
            results.Add(new StructAIElementGoo(new StructAIElementPayload
            {
                Area = rawArea,
                PreviewBrep = previewBrep,
            }));
        }
    }

    private static List<double[]> ExtractLoopVertices(BrepLoop outerLoop)
    {
        var vertices = new List<double[]>();
        using Curve? loopCurve = outerLoop.To3dCurve();
        if (loopCurve != null && loopCurve.TryGetPolyline(out Polyline poly) && poly.Count >= 3)
        {
            int count = poly.Count;
            if (count > 1 && poly[0].DistanceTo(poly[count - 1]) < 1.0e-6)
            {
                count--;
            }

            for (int i = 0; i < count; i++)
            {
                Point3d pt = poly[i];
                vertices.Add(new[] { pt.X, pt.Y, pt.Z });
            }
            return vertices;
        }

        foreach (BrepTrim trim in outerLoop.Trims)
        {
            if (trim.Edge == null)
            {
                continue;
            }

            Point3d startPt = trim.IsReversed() ? trim.Edge.PointAtEnd : trim.Edge.PointAtStart;
            if (vertices.Count == 0 || DistanceToArray(startPt, vertices[^1]) >= 1.0e-6)
            {
                vertices.Add(new[] { startPt.X, startPt.Y, startPt.Z });
            }
        }

        if (vertices.Count > 1 && DistanceBetween(vertices[0], vertices[^1]) < 1.0e-6)
        {
            vertices.RemoveAt(vertices.Count - 1);
        }

        return vertices;
    }

    private static void ExtractFromMesh(
        Mesh mesh,
        Dictionary<string, string> baseUt,
        string layerName,
        List<StructAIElementGoo> results)
    {
        int vertexCount = mesh.Vertices.Count;
        foreach (MeshFace mf in mesh.Faces)
        {
            if (mf.A < 0 || mf.A >= vertexCount
                || mf.B < 0 || mf.B >= vertexCount
                || mf.C < 0 || mf.C >= vertexCount)
            {
                continue;
            }

            Point3d pA = mesh.Vertices.Point3dAt(mf.A);
            Point3d pB = mesh.Vertices.Point3dAt(mf.B);
            Point3d pC = mesh.Vertices.Point3dAt(mf.C);

            if (mf.IsTriangle)
            {
                var vertices = new List<double[]>(3)
                {
                    new[] { pA.X, pA.Y, pA.Z },
                    new[] { pB.X, pB.Y, pB.Z },
                    new[] { pC.X, pC.Y, pC.Z },
                };
                var rawArea = new RawAreaElement(
                    vertices,
                    new Dictionary<string, string>(baseUt, StringComparer.OrdinalIgnoreCase),
                    layerName);
                Brep? previewBrep = Brep.CreateFromCornerPoints(pA, pB, pC, 1.0e-4);
                results.Add(new StructAIElementGoo(new StructAIElementPayload
                {
                    Area = rawArea,
                    PreviewBrep = previewBrep,
                }));
            }
            else if (mf.IsQuad && mf.D >= 0 && mf.D < vertexCount)
            {
                Point3d pD = mesh.Vertices.Point3dAt(mf.D);
                var vertices = new List<double[]>(4)
                {
                    new[] { pA.X, pA.Y, pA.Z },
                    new[] { pB.X, pB.Y, pB.Z },
                    new[] { pC.X, pC.Y, pC.Z },
                    new[] { pD.X, pD.Y, pD.Z },
                };
                var rawArea = new RawAreaElement(
                    vertices,
                    new Dictionary<string, string>(baseUt, StringComparer.OrdinalIgnoreCase),
                    layerName);
                Brep? previewBrep = Brep.CreateFromCornerPoints(pA, pB, pC, pD, 1.0e-4);
                results.Add(new StructAIElementGoo(new StructAIElementPayload
                {
                    Area = rawArea,
                    PreviewBrep = previewBrep,
                }));
            }
        }
    }

    private static double DistanceToArray(Point3d pt, double[] arr)
    {
        double dx = pt.X - arr[0];
        double dy = pt.Y - arr[1];
        double dz = pt.Z - arr[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static double DistanceBetween(double[] a, double[] b)
    {
        double dx = a[0] - b[0];
        double dy = a[1] - b[1];
        double dz = a[2] - b[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }
}
