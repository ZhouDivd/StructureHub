using ACadSharp;
using ACadSharp.Entities;
using ACadSharp.IO;
using ACadSharp.Tables;
using ACadSharp.Types.Units;
using CSMath;

namespace StructAI.Cad;

/// <summary>
/// Headless DWG/DXF parser backed by ACadSharp that extracts model-space vectors,
/// closed polygons, points, and text annotations normalized to meters.
/// </summary>
public static class CadDocumentReader
{
    private const int MaxBlockRecursionDepth = 8;

    public static CadInspectReport Inspect(
        string filePath,
        string unitOverride = "auto",
        bool includeHidden = false)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(filePath);
        if (!File.Exists(filePath))
        {
            throw new FileNotFoundException($"CAD file not found: '{filePath}'.", filePath);
        }

        string ext = Path.GetExtension(filePath).ToLowerInvariant();
        var warnings = new List<string>();
        NotificationEventHandler onNotice = (_, e) =>
        {
            if (!string.IsNullOrWhiteSpace(e.Message))
            {
                warnings.Add(e.Message);
            }
        };

        CadDocument doc = ext switch
        {
            ".dwg" => DwgReader.Read(filePath, onNotice),
            ".dxf" => DxfReader.Read(filePath, onNotice),
            _ => throw new NotSupportedException($"Unsupported CAD extension '{ext}'. Expected .dwg or .dxf."),
        };

        double scale = ResolveScaleToMeters(doc, unitOverride);
        var report = new CadInspectReport
        {
            SourceFile = Path.GetFullPath(filePath),
            Format = ext.TrimStart('.'),
            DetectedInsUnits = doc.Header.InsUnits.ToString(),
            AppliedScaleToMeters = scale,
            Warnings = warnings.Distinct(StringComparer.Ordinal).Take(30).ToList(),
        };

        var layerMap = new Dictionary<string, CadLayerSummary>(StringComparer.OrdinalIgnoreCase);
        foreach (Layer layer in doc.Layers)
        {
            bool visible = IsLayerVisible(layer);
            layerMap[layer.Name] = new CadLayerSummary
            {
                Name = layer.Name,
                Visible = visible,
            };
        }

        CadLayerSummary EnsureLayerSummary(string layerName, bool visible)
        {
            if (!layerMap.TryGetValue(layerName, out var summary))
            {
                summary = new CadLayerSummary { Name = layerName, Visible = visible };
                layerMap[layerName] = summary;
            }
            return summary;
        }

        foreach (Entity entity in doc.Entities)
        {
            ExtractEntity(
                entity,
                IdentityTransform,
                inheritedLayer: null,
                includeHidden,
                scale,
                depth: 0,
                report,
                EnsureLayerSummary);
        }

        report.Layers = layerMap.Values
            .OrderBy(l => l.Name, StringComparer.OrdinalIgnoreCase)
            .ToList();
        return report;
    }

    public static double ResolveScaleToMeters(CadDocument doc, string unitOverride)
    {
        string norm = (unitOverride ?? "auto").Trim().ToLowerInvariant();
        if (norm is not ("auto" or ""))
        {
            return norm switch
            {
                "mm" or "millimeter" or "millimeters" => 0.001,
                "cm" or "centimeter" or "centimeters" => 0.01,
                "dm" or "decimeter" or "decimeters" => 0.1,
                "m" or "meter" or "meters" => 1.0,
                "in" or "inch" or "inches" => 0.0254,
                "ft" or "foot" or "feet" => 0.3048,
                _ => throw new ArgumentException($"Unsupported CAD unit override '{unitOverride}'."),
            };
        }

        return doc.Header.InsUnits switch
        {
            UnitsType.Millimeters => 0.001,
            UnitsType.Centimeters => 0.01,
            UnitsType.Decimeters => 0.1,
            UnitsType.Meters => 1.0,
            UnitsType.Kilometers => 1000.0,
            UnitsType.Inches => 0.0254,
            UnitsType.Feet => 0.3048,
            UnitsType.Yards => 0.9144,
            // Most Chinese structural DWG drawings leave InsUnits=Unitless while drafting in mm.
            UnitsType.Unitless => InferScaleFromModelBounds(doc),
            _ => 0.001,
        };
    }

    private static double InferScaleFromModelBounds(CadDocument doc)
    {
        double maxSpan = 0.0;
        double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
        double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
        int sampled = 0;

        void Touch(XYZ p)
        {
            minX = Math.Min(minX, p.X);
            maxX = Math.Max(maxX, p.X);
            minY = Math.Min(minY, p.Y);
            maxY = Math.Max(maxY, p.Y);
            sampled++;
        }

        foreach (Entity entity in doc.Entities)
        {
            if (entity is Line l)
            {
                Touch(l.StartPoint);
                Touch(l.EndPoint);
            }
            else if (entity is LwPolyline lwp)
            {
                foreach (var v in lwp.Vertices)
                {
                    Touch(new XYZ(v.Location.X, v.Location.Y, lwp.Elevation));
                }
            }
            else if (entity is Insert ins)
            {
                Touch(ins.InsertPoint);
            }
            if (sampled >= 200)
            {
                break;
            }
        }

        if (sampled > 0)
        {
            maxSpan = Math.Max(maxX - minX, maxY - minY);
        }

        // Heuristic: spans > 250 units in CAD space are almost certainly millimeters.
        return maxSpan > 250.0 ? 0.001 : 1.0;
    }

    private static bool IsLayerVisible(Layer? layer)
    {
        if (layer == null)
        {
            return true;
        }
        return layer.IsOn && !layer.Flags.HasFlag(LayerFlags.Frozen);
    }

    private static void ExtractEntity(
        Entity entity,
        Transform2D3D transform,
        string? inheritedLayer,
        bool includeHidden,
        double scale,
        int depth,
        CadInspectReport report,
        Func<string, bool, CadLayerSummary> ensureLayer)
    {
        if (entity.IsInvisible && !includeHidden)
        {
            return;
        }

        Layer? layerObj = entity.Layer;
        bool layerVisible = IsLayerVisible(layerObj);
        if (!layerVisible && !includeHidden)
        {
            return;
        }

        string layerName = string.IsNullOrWhiteSpace(layerObj?.Name)
            ? (inheritedLayer ?? "0")
            : (layerObj!.Name == "0" && !string.IsNullOrWhiteSpace(inheritedLayer) ? inheritedLayer : layerObj.Name);

        var summary = ensureLayer(layerName, layerVisible);

        switch (entity)
        {
            case Line line:
            {
                double[] p0 = ScaleToMeters(transform.Apply(line.StartPoint), scale);
                double[] p1 = ScaleToMeters(transform.Apply(line.EndPoint), scale);
                if (Distance3D(p0, p1) > 1.0e-6)
                {
                    report.Lines.Add(new CadLineRecord { Layer = layerName, Start = p0, End = p1 });
                    summary.LineCount++;
                }
                break;
            }

            case LwPolyline lwp:
            {
                var pts = lwp.Vertices
                    .Select(v => ScaleToMeters(transform.Apply(new XYZ(v.Location.X, v.Location.Y, lwp.Elevation)), scale))
                    .ToList();
                RecordPolyline(pts, lwp.IsClosed, layerName, report, summary);
                break;
            }

            case Polyline2D pl2:
            {
                var pts = pl2.Vertices
                    .Select(v => ScaleToMeters(transform.Apply(new XYZ(v.Location.X, v.Location.Y, v.Location.Z != 0 ? v.Location.Z : pl2.Elevation)), scale))
                    .ToList();
                RecordPolyline(pts, pl2.IsClosed, layerName, report, summary);
                break;
            }

            case Polyline3D pl3:
            {
                var pts = pl3.Vertices
                    .Select(v => ScaleToMeters(transform.Apply(v.Location), scale))
                    .ToList();
                RecordPolyline(pts, pl3.IsClosed, layerName, report, summary);
                break;
            }

            case TextEntity txt:
            {
                string val = (txt.Value ?? string.Empty).Trim();
                if (!string.IsNullOrEmpty(val))
                {
                    double[] pos = ScaleToMeters(transform.Apply(txt.InsertPoint), scale);
                    report.Texts.Add(new CadTextRecord { Layer = layerName, Text = val, Position = pos });
                    summary.TextCount++;
                }
                break;
            }

            case MText mtxt:
            {
                string val = NormalizeMText(mtxt.PlainText ?? mtxt.Value ?? string.Empty);
                if (!string.IsNullOrEmpty(val))
                {
                    double[] pos = ScaleToMeters(transform.Apply(mtxt.InsertPoint), scale);
                    report.Texts.Add(new CadTextRecord { Layer = layerName, Text = val, Position = pos });
                    summary.TextCount++;
                }
                break;
            }

            case Point pt:
            {
                double[] pos = ScaleToMeters(transform.Apply(pt.Location), scale);
                report.Points.Add(new CadPointRecord { Layer = layerName, Position = pos });
                summary.PointCount++;
                break;
            }

            case Insert insert when depth < MaxBlockRecursionDepth && insert.Block != null:
            {
                var childXform = transform.Compose(Transform2D3D.FromInsert(insert));
                foreach (Entity child in insert.Block.Entities)
                {
                    ExtractEntity(
                        child,
                        childXform,
                        layerName,
                        includeHidden,
                        scale,
                        depth + 1,
                        report,
                        ensureLayer);
                }
                break;
            }
        }
    }

    private static void RecordPolyline(
        List<double[]> pts,
        bool isClosedFlag,
        string layerName,
        CadInspectReport report,
        CadLayerSummary summary)
    {
        if (pts.Count < 2)
        {
            return;
        }

        bool closedByCoincidence = pts.Count >= 4 && Distance3D(pts[0], pts[^1]) < 1.0e-4;
        if (closedByCoincidence)
        {
            pts.RemoveAt(pts.Count - 1);
        }

        bool isClosed = (isClosedFlag || closedByCoincidence) && pts.Count >= 3;
        if (isClosed)
        {
            var (centroid, widthM, depthM) = ComputePolygonStats(pts);
            report.ClosedPolygons.Add(new CadClosedPolygonRecord
            {
                Layer = layerName,
                Vertices = pts,
                Centroid = centroid,
                WidthM = widthM,
                DepthM = depthM,
            });
            summary.ClosedPolygonCount++;
            return;
        }

        for (int i = 0; i < pts.Count - 1; i++)
        {
            if (Distance3D(pts[i], pts[i + 1]) > 1.0e-6)
            {
                report.Lines.Add(new CadLineRecord
                {
                    Layer = layerName,
                    Start = pts[i],
                    End = pts[i + 1],
                });
                summary.LineCount++;
            }
        }
    }

    private static (double[] Centroid, double WidthM, double DepthM) ComputePolygonStats(List<double[]> pts)
    {
        double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
        double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
        double sumX = 0, sumY = 0, sumZ = 0;

        foreach (double[] p in pts)
        {
            minX = Math.Min(minX, p[0]);
            maxX = Math.Max(maxX, p[0]);
            minY = Math.Min(minY, p[1]);
            maxY = Math.Max(maxY, p[1]);
            sumX += p[0];
            sumY += p[1];
            sumZ += p[2];
        }

        int n = pts.Count;
        return (
            new[] { sumX / n, sumY / n, sumZ / n },
            Math.Round(maxX - minX, 6),
            Math.Round(maxY - minY, 6)
        );
    }

    private static string NormalizeMText(string raw)
    {
        string cleaned = raw.Replace(@"\P", " ").Replace("\r\n", " ").Replace('\n', ' ').Trim();
        return string.Join(' ', cleaned.Split(' ', StringSplitOptions.RemoveEmptyEntries));
    }

    private static double[] ScaleToMeters(XYZ p, double scale)
        => new[] { Math.Round(p.X * scale, 6), Math.Round(p.Y * scale, 6), Math.Round(p.Z * scale, 6) };

    private static double Distance3D(double[] a, double[] b)
    {
        double dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private readonly record struct Transform2D3D(
        double Ox, double Oy, double Oz,
        double Sx, double Sy, double Sz,
        double CosR, double SinR)
    {
        public static Transform2D3D Identity => new(0, 0, 0, 1, 1, 1, 1, 0);

        public static Transform2D3D FromInsert(Insert ins)
        {
            double sx = Math.Abs(ins.XScale) > 1e-12 ? ins.XScale : 1.0;
            double sy = Math.Abs(ins.YScale) > 1e-12 ? ins.YScale : 1.0;
            double sz = Math.Abs(ins.ZScale) > 1e-12 ? ins.ZScale : 1.0;
            double cos = Math.Cos(ins.Rotation);
            double sin = Math.Sin(ins.Rotation);
            return new Transform2D3D(ins.InsertPoint.X, ins.InsertPoint.Y, ins.InsertPoint.Z, sx, sy, sz, cos, sin);
        }

        public XYZ Apply(XYZ p)
        {
            double lx = p.X * Sx;
            double ly = p.Y * Sy;
            double lz = p.Z * Sz;
            double rx = lx * CosR - ly * SinR + Ox;
            double ry = lx * SinR + ly * CosR + Oy;
            double rz = lz + Oz;
            return new XYZ(rx, ry, rz);
        }

        public Transform2D3D Compose(Transform2D3D inner)
        {
            // Apply inner first, then this outer transform (supports non-shearing hierarchical blocks cleanly).
            XYZ origin = Apply(new XYZ(inner.Ox, inner.Oy, inner.Oz));
            double c = CosR * inner.CosR - SinR * inner.SinR;
            double s = SinR * inner.CosR + CosR * inner.SinR;
            return new Transform2D3D(
                origin.X, origin.Y, origin.Z,
                Sx * inner.Sx, Sy * inner.Sy, Sz * inner.Sz,
                c, s);
        }
    }

    private static readonly Transform2D3D IdentityTransform = Transform2D3D.Identity;
}
