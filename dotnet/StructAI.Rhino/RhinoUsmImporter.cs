using System.Drawing;
using System.Globalization;
using Rhino;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using StructAI.Core;

namespace StructAI.Rhino;

/// <summary>
/// Imports a USM model into a Rhino 9 document (<see cref="RhinoDoc"/>) with structural layers and <c>str.*</c> UserText.
/// </summary>
public static class RhinoUsmImporter
{
    private const string RootLayer = "StructAI";

    public static void BuildInDoc(RhinoDoc doc, UsmModel model, bool clearExisting = false)
    {
        ArgumentNullException.ThrowIfNull(doc);
        ArgumentNullException.ThrowIfNull(model);

        if (clearExisting)
        {
            ClearDocument(doc);
        }

        if (doc.ModelUnitSystem != UnitSystem.Meters)
        {
            doc.AdjustModelUnitSystem(UnitSystem.Meters, scale: false);
        }

        EnsureLayer(doc, RootLayer, Color.DimGray);
        int columnsLayer = EnsureLayer(doc, $"{RootLayer}::Columns", Color.FromArgb(30, 90, 200));
        int beamsLayer = EnsureLayer(doc, $"{RootLayer}::Beams", Color.FromArgb(34, 139, 34));
        int bracesLayer = EnsureLayer(doc, $"{RootLayer}::Braces", Color.FromArgb(230, 120, 0));
        int trussLayer = EnsureLayer(doc, $"{RootLayer}::Truss", Color.FromArgb(200, 40, 60));
        int slabsLayer = EnsureLayer(doc, $"{RootLayer}::Slabs", Color.FromArgb(95, 158, 160));
        int wallsLayer = EnsureLayer(doc, $"{RootLayer}::Walls", Color.FromArgb(106, 90, 205));
        int supportsLayer = EnsureLayer(doc, $"{RootLayer}::Supports", Color.FromArgb(200, 0, 180));
        int nodeLoadsLayer = EnsureLayer(doc, $"{RootLayer}::NodeLoads", Color.FromArgb(218, 165, 32));

        if (!string.IsNullOrWhiteSpace(model.Meta.Project))
        {
            doc.Strings.SetString("str.project", model.Meta.Project);
        }

        foreach (UsmLoadPattern pat in model.LoadPatterns)
        {
            if (!string.IsNullOrWhiteSpace(pat.Id))
            {
                doc.Strings.SetString(
                    $"str.pattern.{pat.Id}",
                    $"{pat.Type}:{pat.SelfWeightFactor.ToString(CultureInfo.InvariantCulture)}");
            }
        }

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, StringComparer.Ordinal);
        var materialMap = model.Materials.ToDictionary(m => m.Id, StringComparer.OrdinalIgnoreCase);
        var sectionMap = model.Sections.ToDictionary(s => s.Id, StringComparer.Ordinal);

        var lineLoadsByMember = model.Loads.Line
            .GroupBy(l => l.MemberId, StringComparer.Ordinal)
            .ToDictionary(g => g.Key, g => g.ToList(), StringComparer.Ordinal);
        var areaLoadsByArea = model.Loads.Area
            .GroupBy(a => a.AreaId, StringComparer.Ordinal)
            .ToDictionary(g => g.Key, g => g.ToList(), StringComparer.Ordinal);
        var pointLoadsByNode = model.Loads.Point
            .GroupBy(p => p.NodeId, StringComparer.Ordinal)
            .ToDictionary(g => g.Key, g => g.ToList(), StringComparer.Ordinal);

        AddMembers(doc, model.Members, nodeMap, sectionMap, materialMap, lineLoadsByMember,
            columnsLayer, beamsLayer, bracesLayer, trussLayer);
        AddAreas(doc, model.Areas, nodeMap, materialMap, areaLoadsByArea, slabsLayer, wallsLayer);
        AddNodes(doc, model.Nodes, pointLoadsByNode, supportsLayer, nodeLoadsLayer);

        doc.Views.Redraw();
    }

    public static bool Save3dm(RhinoDoc doc, string path)
    {
        ArgumentNullException.ThrowIfNull(doc);
        ArgumentException.ThrowIfNullOrWhiteSpace(path);

        string fullPath = Path.GetFullPath(path);
        string? dir = Path.GetDirectoryName(fullPath);
        if (!string.IsNullOrEmpty(dir))
        {
            Directory.CreateDirectory(dir);
        }

        using var writeOptions = new FileWriteOptions
        {
            SuppressDialogBoxes = true,
        };
        return doc.WriteFile(fullPath, writeOptions);
    }

    private static void ClearDocument(RhinoDoc doc)
    {
        var allObjects = doc.Objects.GetObjectList(new ObjectEnumeratorSettings
        {
            HiddenObjects = true,
            IncludeLights = false,
            IncludeGrips = false,
            ReferenceObjects = false,
        }).ToArray();

        foreach (RhinoObject obj in allObjects)
        {
            doc.Objects.Delete(obj, quiet: true);
        }

        var strKeys = new List<string>();
        for (int i = 0; i < doc.Strings.Count; i++)
        {
            string? key = doc.Strings.GetKey(i);
            if (!string.IsNullOrWhiteSpace(key) && key.StartsWith("str.", StringComparison.OrdinalIgnoreCase))
            {
                strKeys.Add(key);
            }
        }

        foreach (string key in strKeys)
        {
            doc.Strings.Delete(key);
        }
    }

    private static int EnsureLayer(RhinoDoc doc, string fullPath, Color color)
    {
        int idx = doc.Layers.FindByFullPath(fullPath, RhinoMath.UnsetIntIndex);
        if (idx != RhinoMath.UnsetIntIndex && idx >= 0)
        {
            return idx;
        }

        int created = doc.Layers.AddPath(fullPath, color);
        return created != RhinoMath.UnsetIntIndex && created >= 0 ? created : 0;
    }

    private static void AddMembers(
        RhinoDoc doc,
        List<UsmMember> members,
        Dictionary<string, UsmNode> nodeMap,
        Dictionary<string, UsmSection> sectionMap,
        Dictionary<string, UsmMaterial> materialMap,
        Dictionary<string, List<LineLoad>> lineLoadsByMember,
        int columnsLayer,
        int beamsLayer,
        int bracesLayer,
        int trussLayer)
    {
        foreach (UsmMember m in members)
        {
            if (!nodeMap.TryGetValue(m.INode, out UsmNode? iNode)
                || !nodeMap.TryGetValue(m.JNode, out UsmNode? jNode)
                || iNode.Xyz.Length != 3
                || jNode.Xyz.Length != 3)
            {
                continue;
            }

            var pI = new Point3d(iNode.Xyz[0], iNode.Xyz[1], iNode.Xyz[2]);
            var pJ = new Point3d(jNode.Xyz[0], jNode.Xyz[1], jNode.Xyz[2]);
            if (pI.DistanceToSquared(pJ) < 1.0e-12)
            {
                continue;
            }

            string role = m.Role.Trim().ToLowerInvariant();
            int layerIdx = role switch
            {
                "column" => columnsLayer,
                "brace" => bracesLayer,
                "truss" => trussLayer,
                _ => beamsLayer,
            };

            var attrs = new ObjectAttributes
            {
                LayerIndex = layerIdx,
                Name = m.Id,
            };
            attrs.SetUserString("str.id", m.Id);
            attrs.SetUserString("str.role", m.Role);
            attrs.SetUserString("str.section", m.SectionId);

            if (sectionMap.TryGetValue(m.SectionId, out UsmSection? sec) && !string.IsNullOrWhiteSpace(sec.MaterialId))
            {
                string matToken = materialMap.TryGetValue(sec.MaterialId, out UsmMaterial? mat) && !string.IsNullOrWhiteSpace(mat.Grade)
                    ? mat.Grade
                    : sec.MaterialId;
                attrs.SetUserString("str.material", matToken);
            }

            if (Math.Abs(m.Beta) > 1.0e-12)
            {
                attrs.SetUserString("str.beta", m.Beta.ToString(CultureInfo.InvariantCulture));
            }

            if (!string.IsNullOrWhiteSpace(m.Group))
            {
                attrs.SetUserString("str.group", m.Group);
            }

            string? releaseSpec = FormatReleases(m.ReleasesI, m.ReleasesJ);
            if (!string.IsNullOrEmpty(releaseSpec))
            {
                attrs.SetUserString("str.release", releaseSpec);
            }

            if (lineLoadsByMember.TryGetValue(m.Id, out List<LineLoad>? memberLoads))
            {
                foreach (var patGroup in memberLoads.GroupBy(l => l.Pattern, StringComparer.OrdinalIgnoreCase))
                {
                    LineLoad first = patGroup.First();
                    string dir = string.IsNullOrWhiteSpace(first.Direction) ? "gravity" : first.Direction;
                    var matching = patGroup.Where(l => string.Equals(
                        string.IsNullOrWhiteSpace(l.Direction) ? "gravity" : l.Direction,
                        dir,
                        StringComparison.OrdinalIgnoreCase));
                    double valI = matching.Sum(l => l.ValI);
                    double valJ = matching.Sum(l => l.ValJ);
                    string spec = Math.Abs(valI - valJ) < 1.0e-12
                        ? $"{valI.ToString(CultureInfo.InvariantCulture)}@{dir}"
                        : $"{valI.ToString(CultureInfo.InvariantCulture)},{valJ.ToString(CultureInfo.InvariantCulture)}@{dir}";
                    attrs.SetUserString($"str.load.{first.Pattern}", spec);
                }
            }

            doc.Objects.AddLine(pI, pJ, attrs);
        }
    }

    private static void AddAreas(
        RhinoDoc doc,
        List<UsmArea> areas,
        Dictionary<string, UsmNode> nodeMap,
        Dictionary<string, UsmMaterial> materialMap,
        Dictionary<string, List<AreaLoad>> areaLoadsByArea,
        int slabsLayer,
        int wallsLayer)
    {
        foreach (UsmArea area in areas)
        {
            var pts = new List<Point3d>(area.NodeIds.Count);
            foreach (string nid in area.NodeIds)
            {
                if (nodeMap.TryGetValue(nid, out UsmNode? node) && node.Xyz.Length == 3)
                {
                    pts.Add(new Point3d(node.Xyz[0], node.Xyz[1], node.Xyz[2]));
                }
            }

            if (pts.Count < 3)
            {
                continue;
            }

            var closedPts = new List<Point3d>(pts.Count + 1);
            closedPts.AddRange(pts);
            closedPts.Add(pts[0]);

            using var boundary = new PolylineCurve(closedPts);
            Brep[]? breps = Brep.CreatePlanarBreps(boundary, 1.0e-4);
            Brep? brep = breps is { Length: > 0 } ? breps[0] : null;
            if (brep == null && pts.Count == 3)
            {
                brep = Brep.CreateFromCornerPoints(pts[0], pts[1], pts[2], 1.0e-4);
            }
            else if (brep == null && pts.Count == 4)
            {
                brep = Brep.CreateFromCornerPoints(pts[0], pts[1], pts[2], pts[3], 1.0e-4);
            }

            if (brep == null)
            {
                continue;
            }

            int layerIdx = string.Equals(area.Type, "wall", StringComparison.OrdinalIgnoreCase)
                ? wallsLayer
                : slabsLayer;

            var attrs = new ObjectAttributes
            {
                LayerIndex = layerIdx,
                Name = area.Id,
            };
            attrs.SetUserString("str.id", area.Id);
            attrs.SetUserString("str.role", area.Type);
            if (!string.IsNullOrWhiteSpace(area.SectionId))
            {
                attrs.SetUserString("str.section", area.SectionId);
            }

            if (!string.IsNullOrWhiteSpace(area.MaterialId))
            {
                string matToken = materialMap.TryGetValue(area.MaterialId, out UsmMaterial? mat) && !string.IsNullOrWhiteSpace(mat.Grade)
                    ? mat.Grade
                    : area.MaterialId;
                attrs.SetUserString("str.material", matToken);
            }

            attrs.SetUserString("str.thickness", area.Thickness.ToString(CultureInfo.InvariantCulture));

            if (areaLoadsByArea.TryGetValue(area.Id, out List<AreaLoad>? areaLoads))
            {
                foreach (var patGroup in areaLoads.GroupBy(a => a.Pattern, StringComparer.OrdinalIgnoreCase))
                {
                    AreaLoad first = patGroup.First();
                    string dir = string.IsNullOrWhiteSpace(first.Direction) ? "gravity" : first.Direction;
                    double value = patGroup
                        .Where(a => string.Equals(
                            string.IsNullOrWhiteSpace(a.Direction) ? "gravity" : a.Direction,
                            dir,
                            StringComparison.OrdinalIgnoreCase))
                        .Sum(a => a.Value);
                    attrs.SetUserString(
                        $"str.load.{first.Pattern}",
                        $"{value.ToString(CultureInfo.InvariantCulture)}@{dir}");
                }
            }

            doc.Objects.AddBrep(brep, attrs);
        }
    }

    private static void AddNodes(
        RhinoDoc doc,
        List<UsmNode> nodes,
        Dictionary<string, List<PointLoad>> pointLoadsByNode,
        int supportsLayer,
        int nodeLoadsLayer)
    {
        foreach (UsmNode node in nodes)
        {
            if (node.Xyz.Length != 3)
            {
                continue;
            }

            bool isRestrained = node.Restraint.Any(r => r);
            bool hasPointLoads = pointLoadsByNode.TryGetValue(node.Id, out List<PointLoad>? nodeLoads) && nodeLoads.Count > 0;
            if (!isRestrained && !hasPointLoads)
            {
                continue;
            }

            var attrs = new ObjectAttributes
            {
                LayerIndex = isRestrained ? supportsLayer : nodeLoadsLayer,
                Name = node.Id,
            };
            attrs.SetUserString("str.id", node.Id);
            attrs.SetUserString("str.role", isRestrained ? "support" : "node_load");

            if (isRestrained)
            {
                attrs.SetUserString("str.restraint", string.Concat(node.Restraint.Select(r => r ? '1' : '0')));
            }

            if (hasPointLoads && nodeLoads != null)
            {
                foreach (var patGroup in nodeLoads.GroupBy(p => p.Pattern, StringComparer.OrdinalIgnoreCase))
                {
                    var summed = new double[6];
                    foreach (PointLoad pl in patGroup)
                    {
                        for (int k = 0; k < Math.Min(6, pl.Forces.Length); k++)
                        {
                            summed[k] += pl.Forces[k];
                        }
                    }

                    string spec = string.Join(",", summed.Select(v => v.ToString(CultureInfo.InvariantCulture)));
                    attrs.SetUserString($"str.load.{patGroup.First().Pattern}", spec);
                }
            }

            doc.Objects.AddPoint(new Point3d(node.Xyz[0], node.Xyz[1], node.Xyz[2]), attrs);
        }
    }

    private static string? FormatReleases(bool[] relI, bool[] relJ)
    {
        var parts = new List<string>(2);
        if (relI.Length == 6 && relI.Any(b => b))
        {
            parts.Add("i:" + string.Concat(relI.Select(b => b ? '1' : '0')));
        }
        if (relJ.Length == 6 && relJ.Any(b => b))
        {
            parts.Add("j:" + string.Concat(relJ.Select(b => b ? '1' : '0')));
        }
        return parts.Count > 0 ? string.Join(';', parts) : null;
    }
}
