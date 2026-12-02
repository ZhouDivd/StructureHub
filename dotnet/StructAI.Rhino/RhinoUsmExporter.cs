using Rhino;
using Rhino.DocObjects;
using Rhino.Geometry;
using StructAI.Core;

namespace StructAI.Rhino;

/// <summary>
/// Exports a Rhino 9 document (<see cref="RhinoDoc"/>) into a validated USM model via <see cref="TopologyBuilder"/>.
/// </summary>
public static class RhinoUsmExporter
{
    public static TopologyBuildResult Export(RhinoDoc doc, TopologyBuildOptions? options = null)
    {
        ArgumentNullException.ThrowIfNull(doc);

        var effectiveOptions = NormalizeOptions(doc, options);
        var lines = new List<RawLineElement>();
        var areas = new List<RawAreaElement>();
        var points = new List<RawPointElement>();

        double linearTol = doc.ModelAbsoluteTolerance > 0.0 ? doc.ModelAbsoluteTolerance : 1.0e-6;
        double planarTol = Math.Max(doc.ModelAbsoluteTolerance, 1.0e-4);

        foreach (RhinoObject obj in doc.Objects)
        {
            if (obj == null || obj.IsDeleted || !obj.Visible)
            {
                continue;
            }

            int layerIndex = obj.Attributes.LayerIndex;
            Layer? layer = layerIndex >= 0 && layerIndex < doc.Layers.Count
                ? doc.Layers[layerIndex]
                : null;
            if (layer != null && (layer.IsDeleted || !layer.IsVisible))
            {
                continue;
            }

            string layerName = layer?.FullPath ?? string.Empty;
            string? objName = string.IsNullOrWhiteSpace(obj.Attributes.Name) ? null : obj.Attributes.Name;
            Dictionary<string, string> userText = ExtractUserStrings(obj.Attributes);

            switch (obj.Geometry)
            {
                case Curve curve:
                    ExtractCurve(curve, linearTol, userText, layerName, objName, lines);
                    break;

                case Brep brep:
                    ExtractBrep(brep, planarTol, userText, layerName, objName, areas);
                    break;

                case Mesh mesh:
                    ExtractMesh(mesh, userText, layerName, objName, areas);
                    break;

                case global::Rhino.Geometry.Point pt:
                    points.Add(new RawPointElement(ToArray(pt.Location), userText, layerName, objName));
                    break;
            }
        }

        var docScale = RhinoUnitHelper.GetScaleToMeters(doc.ModelUnitSystem);
        var (effectiveScale, scaleWarning) = TopologyBuilder.ResolveEffectiveScaleToMeters(
            lines,
            areas,
            docScale,
            effectiveOptions.ExplicitUnitScaleToMeters);
        effectiveOptions.UnitScaleToMeters = effectiveScale;

        using var spatialIndex = new RhinoRTreeIndex();
        var result = TopologyBuilder.Build(lines, areas, points, effectiveOptions, spatialIndex);
        if (!string.IsNullOrWhiteSpace(scaleWarning))
        {
            result.Diagnostics.Warnings.Insert(0, scaleWarning);
        }
        return result;
    }

    public static TopologyBuildResult ExportToFile(RhinoDoc doc, string outputPath, TopologyBuildOptions? options = null)
    {
        ArgumentNullException.ThrowIfNull(doc);
        ArgumentException.ThrowIfNullOrWhiteSpace(outputPath);

        TopologyBuildResult result = Export(doc, options);
        UsmSerializer.Save(result.Model, outputPath);
        return result;
    }

    private static TopologyBuildOptions NormalizeOptions(RhinoDoc doc, TopologyBuildOptions? options)
    {
        var effective = options == null
            ? new TopologyBuildOptions()
            : new TopologyBuildOptions
            {
                ProjectName = options.ProjectName,
                Source = options.Source,
                CreatedBy = options.CreatedBy,
                NodeMergeToleranceM = options.NodeMergeToleranceM,
                MinMemberLengthM = options.MinMemberLengthM,
                SplitIntersections = options.SplitIntersections,
                AutoGenerateGb50009Combos = options.AutoGenerateGb50009Combos,
                UnitScaleToMeters = options.UnitScaleToMeters,
                ExplicitUnitScaleToMeters = options.ExplicitUnitScaleToMeters,
                DocumentMetadata = options.DocumentMetadata != null
                    ? new Dictionary<string, string>(options.DocumentMetadata, StringComparer.OrdinalIgnoreCase)
                    : null,
            };

        effective.UnitScaleToMeters = RhinoUnitHelper.GetScaleToMeters(doc.ModelUnitSystem);

        var docMetadata = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < doc.Strings.Count; i++)
        {
            string? key = doc.Strings.GetKey(i);
            string? val = doc.Strings.GetValue(i);
            if (!string.IsNullOrWhiteSpace(key) && val != null)
            {
                docMetadata[key] = val;
            }
        }

        if (effective.DocumentMetadata != null)
        {
            foreach (var kv in effective.DocumentMetadata)
            {
                if (!string.IsNullOrWhiteSpace(kv.Key) && kv.Value != null)
                {
                    docMetadata[kv.Key] = kv.Value;
                }
            }
        }
        effective.DocumentMetadata = docMetadata;

        docMetadata.TryGetValue("str.project", out string? strProject);
        if (effective.ProjectName == "Rhino_Model"
            && string.IsNullOrWhiteSpace(strProject)
            && !string.IsNullOrWhiteSpace(doc.Name))
        {
            string fileStem = Path.GetFileNameWithoutExtension(doc.Name);
            if (!string.IsNullOrWhiteSpace(fileStem))
            {
                effective.ProjectName = fileStem;
            }
        }

        return effective;
    }

    private static Dictionary<string, string> ExtractUserStrings(ObjectAttributes attributes)
    {
        var userText = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var nvc = attributes.GetUserStrings();
        if (nvc == null)
        {
            return userText;
        }

        foreach (string? key in nvc.AllKeys)
        {
            if (string.IsNullOrWhiteSpace(key))
            {
                continue;
            }

            string? val = nvc.Get(key);
            if (val != null)
            {
                userText[key] = val;
            }
        }

        return userText;
    }

    private static void ExtractCurve(
        Curve curve,
        double linearTol,
        Dictionary<string, string> userText,
        string layerName,
        string? objName,
        List<RawLineElement> lines)
    {
        if (curve is LineCurve lc)
        {
            lines.Add(new RawLineElement(
                ToArray(lc.Line.From),
                ToArray(lc.Line.To),
                CloneDict(userText),
                layerName,
                objName));
            return;
        }

        if (curve.TryGetPolyline(out Polyline pl) && pl.SegmentCount > 0)
        {
            for (int i = 0; i < pl.SegmentCount; i++)
            {
                Line seg = pl.SegmentAt(i);
                lines.Add(new RawLineElement(
                    ToArray(seg.From),
                    ToArray(seg.To),
                    CloneDict(userText),
                    layerName,
                    objName));
            }
            return;
        }

        if (curve.IsLinear(linearTol))
        {
            lines.Add(new RawLineElement(
                ToArray(curve.PointAtStart),
                ToArray(curve.PointAtEnd),
                CloneDict(userText),
                layerName,
                objName));
        }
    }

    private static void ExtractBrep(
        Brep brep,
        double planarTol,
        Dictionary<string, string> userText,
        string layerName,
        string? objName,
        List<RawAreaElement> areas)
    {
        foreach (BrepFace face in brep.Faces)
        {
            if (!face.IsPlanar(planarTol))
            {
                continue;
            }

            BrepLoop? outerLoop = face.OuterLoop;
            if (outerLoop == null)
            {
                continue;
            }

            var vertices = ExtractLoopVertices(outerLoop);
            if (vertices.Count >= 3)
            {
                areas.Add(new RawAreaElement(vertices, CloneDict(userText), layerName, objName));
            }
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
                vertices.Add(ToArray(poly[i]));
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
                vertices.Add(ToArray(startPt));
            }
        }

        if (vertices.Count > 1 && DistanceBetween(vertices[0], vertices[^1]) < 1.0e-6)
        {
            vertices.RemoveAt(vertices.Count - 1);
        }

        return vertices;
    }

    private static void ExtractMesh(
        Mesh mesh,
        Dictionary<string, string> userText,
        string layerName,
        string? objName,
        List<RawAreaElement> areas)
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

            if (mf.IsTriangle)
            {
                var vertices = new List<double[]>(3)
                {
                    ToArray(mesh.Vertices.Point3dAt(mf.A)),
                    ToArray(mesh.Vertices.Point3dAt(mf.B)),
                    ToArray(mesh.Vertices.Point3dAt(mf.C)),
                };
                areas.Add(new RawAreaElement(vertices, CloneDict(userText), layerName, objName));
            }
            else if (mf.IsQuad && mf.D >= 0 && mf.D < vertexCount)
            {
                var vertices = new List<double[]>(4)
                {
                    ToArray(mesh.Vertices.Point3dAt(mf.A)),
                    ToArray(mesh.Vertices.Point3dAt(mf.B)),
                    ToArray(mesh.Vertices.Point3dAt(mf.C)),
                    ToArray(mesh.Vertices.Point3dAt(mf.D)),
                };
                areas.Add(new RawAreaElement(vertices, CloneDict(userText), layerName, objName));
            }
        }
    }

    private static Dictionary<string, string> CloneDict(Dictionary<string, string> source)
        => new(source, StringComparer.OrdinalIgnoreCase);

    private static double[] ToArray(Point3d pt) => new[] { pt.X, pt.Y, pt.Z };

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
