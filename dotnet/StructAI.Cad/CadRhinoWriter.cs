using System.Drawing;
using System.Globalization;
using Rhino;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using StructAI.Core;

namespace StructAI.Cad;

internal static class CadRhinoWriter
{
    internal static void WriteRhino3dm(
        string output3dmPath,
        UsmModel model,
        IReadOnlyList<RawLineElement> rawLines,
        IReadOnlyList<RawAreaElement> rawAreas,
        IReadOnlyList<RawPointElement> rawPoints,
        IReadOnlyList<CadTextRecord> cadTexts,
        double defaultElevation)
    {
        string? parent = Path.GetDirectoryName(Path.GetFullPath(output3dmPath));
        if (!string.IsNullOrEmpty(parent))
        {
            Directory.CreateDirectory(parent);
        }

        using var file3dm = new File3dm();
        file3dm.Settings.ModelUnitSystem = UnitSystem.Meters;
        file3dm.Settings.ModelAbsoluteTolerance = 1.0e-3;

        var layerIndexCache = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        int EnsureLayer(string name, Color color)
        {
            if (!layerIndexCache.TryGetValue(name, out int idx))
            {
                idx = file3dm.AllLayers.AddLayer(name, color);
                layerIndexCache[name] = idx;
            }
            return idx;
        }

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, StringComparer.Ordinal);
        int beamLayer = EnsureLayer("Beam", Color.RoyalBlue);
        int colLayer = EnsureLayer("Column", Color.IndianRed);
        int braceLayer = EnsureLayer("Brace", Color.DarkOrange);
        int trussLayer = EnsureLayer("Truss", Color.Teal);
        int slabLayer = EnsureLayer("Slab", Color.SeaGreen);
        int wallLayer = EnsureLayer("Wall", Color.SlateGray);
        int supportLayer = EnsureLayer("Support", Color.ForestGreen);
        int textLayer = EnsureLayer("CadAnnotations", Color.Gray);

        foreach (UsmMember m in model.Members)
        {
            if (!nodeMap.TryGetValue(m.INode, out var nI) || !nodeMap.TryGetValue(m.JNode, out var nJ))
            {
                continue;
            }

            var attrs = new ObjectAttributes
            {
                Name = m.Id,
                LayerIndex = m.Role switch
                {
                    "column" => colLayer,
                    "brace" => braceLayer,
                    "truss" => trussLayer,
                    _ => beamLayer,
                },
            };
            attrs.SetUserString("str.id", m.Id);
            attrs.SetUserString("str.role", m.Role);
            attrs.SetUserString("str.section", m.SectionId);
            if (model.Sections.FirstOrDefault(s => s.Id == m.SectionId) is { MaterialId: var matId })
            {
                attrs.SetUserString("str.material", matId);
            }
            if (Math.Abs(m.Beta) > 1.0e-6)
            {
                attrs.SetUserString("str.beta", m.Beta.ToString(CultureInfo.InvariantCulture));
            }
            if (!string.IsNullOrWhiteSpace(m.Group))
            {
                attrs.SetUserString("str.group", m.Group);
            }
            string? formattedRelease = CadAnnotationParser.FormatMemberRelease(m.ReleasesI, m.ReleasesJ);
            if (!string.IsNullOrEmpty(formattedRelease))
            {
                attrs.SetUserString("str.release", formattedRelease);
            }
            if (m.CardinalPoint != 10)
            {
                attrs.SetUserString("str.cardinal", m.CardinalPoint.ToString(CultureInfo.InvariantCulture));
            }
            if (m.OffsetLocal.Any(v => Math.Abs(v) > 1.0e-5))
            {
                attrs.SetUserString("str.offset", string.Join(',', m.OffsetLocal.Select(v => v.ToString("0.####", CultureInfo.InvariantCulture))));
            }

            file3dm.Objects.AddLine(
                new Point3d(nI.Xyz[0], nI.Xyz[1], nI.Xyz[2]),
                new Point3d(nJ.Xyz[0], nJ.Xyz[1], nJ.Xyz[2]),
                attrs);
        }

        foreach (UsmArea a in model.Areas)
        {
            var polyPts = new List<Point3d>();
            foreach (string nid in a.NodeIds)
            {
                if (nodeMap.TryGetValue(nid, out var node))
                {
                    polyPts.Add(new Point3d(node.Xyz[0], node.Xyz[1], node.Xyz[2]));
                }
            }
            if (polyPts.Count < 3)
            {
                continue;
            }
            polyPts.Add(polyPts[0]);

            var attrs = new ObjectAttributes
            {
                Name = a.Id,
                LayerIndex = a.Type == "wall" ? wallLayer : slabLayer,
            };
            attrs.SetUserString("str.id", a.Id);
            attrs.SetUserString("str.role", a.Type);
            if (!string.IsNullOrWhiteSpace(a.SectionId))
            {
                attrs.SetUserString("str.section", a.SectionId);
            }
            if (!string.IsNullOrWhiteSpace(a.MaterialId))
            {
                attrs.SetUserString("str.material", a.MaterialId);
            }
            if (a.Thickness > 0.0)
            {
                attrs.SetUserString("str.thickness", a.Thickness.ToString(CultureInfo.InvariantCulture));
            }

            file3dm.Objects.AddPolyline(polyPts, attrs);
        }

        foreach (UsmNode n in model.Nodes.Where(n => n.Restraint.Any(b => b)))
        {
            var attrs = new ObjectAttributes
            {
                Name = n.Id,
                LayerIndex = supportLayer,
            };
            attrs.SetUserString("str.id", n.Id);
            attrs.SetUserString("str.restraint", string.Concat(n.Restraint.Select(b => b ? '1' : '0')));
            file3dm.Objects.AddPoint(new Point3d(n.Xyz[0], n.Xyz[1], n.Xyz[2]), attrs);
        }

        foreach (CadTextRecord t in cadTexts)
        {
            double z = t.Position[2] == 0.0 ? defaultElevation : t.Position[2];
            var attrs = new ObjectAttributes { LayerIndex = textLayer };
            file3dm.Objects.AddTextDot(t.Text, new Point3d(t.Position[0], t.Position[1], z), attrs);
        }

        if (!file3dm.Write(output3dmPath, 7))
        {
            throw new IOException($"Failed to write Rhino 3DM file to '{output3dmPath}'.");
        }
    }
}
