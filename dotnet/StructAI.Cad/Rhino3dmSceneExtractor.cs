using System.Drawing;
using System.Text.Json.Serialization;
using Rhino;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using StructAI.Core;

namespace StructAI.Cad;

public sealed class SceneBoundsYup
{
    [JsonPropertyName("min")]
    public double[] Min { get; set; } = [0.0, 0.0, 0.0];

    [JsonPropertyName("max")]
    public double[] Max { get; set; } = [0.0, 0.0, 0.0];
}

public sealed class SceneExtractReport
{
    [JsonPropertyName("ok")]
    public bool Ok { get; set; }

    [JsonPropertyName("input_path")]
    public string InputPath { get; set; } = string.Empty;

    [JsonPropertyName("output_glb")]
    public string OutputGlb { get; set; } = string.Empty;

    [JsonPropertyName("unit_scale_to_m")]
    public double UnitScaleToM { get; set; } = 1.0;

    [JsonPropertyName("mesh_count")]
    public int MeshCount { get; set; }

    [JsonPropertyName("triangle_count")]
    public int TriangleCount { get; set; }

    [JsonPropertyName("vertex_count")]
    public int VertexCount { get; set; }

    [JsonPropertyName("breps_with_render_mesh")]
    public int BrepsWithRenderMesh { get; set; }

    [JsonPropertyName("breps_missing_render_mesh")]
    public int BrepsMissingRenderMesh { get; set; }

    [JsonPropertyName("layers")]
    public List<string> Layers { get; set; } = new();

    [JsonPropertyName("bounds_yup")]
    public SceneBoundsYup? BoundsYup { get; set; }

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; set; } = new();
}

/// <summary>
/// Offline Rhino .3dm to glTF 2.0 binary (.glb) scene extractor using Rhino3dm (openNURBS).
/// </summary>
public static class Rhino3dmSceneExtractor
{
    private const int MaxInstanceRecursionDepth = 8;

    public static SceneExtractReport ExtractToGlb(string inputPath, string outputGlbPath)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(inputPath);
        ArgumentException.ThrowIfNullOrWhiteSpace(outputGlbPath);

        string fullIn = Path.GetFullPath(inputPath);
        string fullOut = Path.GetFullPath(outputGlbPath);

        if (!File.Exists(fullIn))
        {
            throw new FileNotFoundException($"Rhino .3dm file not found: '{fullIn}'.", fullIn);
        }

        using File3dm? file3dm = File3dm.Read(fullIn);
        if (file3dm == null)
        {
            throw new InvalidDataException($"Failed to read Rhino .3dm file: '{fullIn}'.");
        }

        double unitScaleToM = ResolveUnitScaleToMeters(file3dm.Settings.ModelUnitSystem);

        var ctx = new ExtractionContext(file3dm, unitScaleToM);
        foreach (File3dmObject obj in file3dm.Objects)
        {
            if (obj == null || obj.IsDeleted || obj.Geometry == null || obj.Attributes == null)
            {
                continue;
            }
            if (obj.Attributes.IsInstanceDefinitionObject || !obj.Attributes.Visible || obj.Attributes.Space == ActiveSpace.PageSpace)
            {
                continue;
            }

            Layer? layer = ctx.GetLayer(obj.Attributes.LayerIndex);
            if (!ctx.IsLayerVisible(layer))
            {
                continue;
            }

            ctx.ExtractGeometry(obj.Geometry, obj.Attributes, layer, null, null, Transform.Identity, depth: 0);
        }

        var report = new SceneExtractReport
        {
            InputPath = fullIn,
            OutputGlb = fullOut,
            UnitScaleToM = unitScaleToM,
            BrepsWithRenderMesh = ctx.BrepsWithRenderMesh,
            BrepsMissingRenderMesh = ctx.BrepsMissingRenderMesh,
        };

        if (ctx.BrepsMissingRenderMesh > 0)
        {
            report.Warnings.Add(
                $"{ctx.BrepsMissingRenderMesh} Brep/Extrusion object(s) lacked cached render meshes and were skipped. " +
                "Open the .3dm in Shaded view in Rhino and re-save, or use Rhino 9 live scene export.");
        }
        report.Warnings.AddRange(ctx.Warnings);

        List<GlbMeshGroup> groups = ctx.BuildMeshGroups(out int totalTriangles, out int totalVertices, out List<string> usedLayers);
        report.MeshCount = groups.Count;
        report.TriangleCount = totalTriangles;
        report.VertexCount = totalVertices;
        report.Layers = usedLayers;

        if (totalTriangles == 0 || groups.Count == 0)
        {
            report.Ok = false;
            report.Warnings.Add(
                "未提取到任何三角网格 (0 triangles extracted). 可能所有 Brep 均缺少缓存渲染网格 — " +
                "请在 Rhino 中切换到 Shaded 视图重新保存 .3dm，或使用 Rhino 9 实时导出功能 (live scene export).");
            return report;
        }

        GlbBinaryWriter.WriteGlb(fullOut, groups, out double[]? boundsMin, out double[]? boundsMax);
        report.Ok = true;
        if (boundsMin != null && boundsMax != null)
        {
            report.BoundsYup = new SceneBoundsYup { Min = boundsMin, Max = boundsMax };
        }

        return report;
    }

    public static double ResolveUnitScaleToMeters(UnitSystem unitSystem)
    {
        return unitSystem switch
        {
            UnitSystem.Millimeters => 0.001,
            UnitSystem.Centimeters => 0.01,
            UnitSystem.Decimeters => 0.1,
            UnitSystem.Meters => 1.0,
            UnitSystem.Inches => 0.0254,
            UnitSystem.Feet => 0.3048,
            UnitSystem.None or UnitSystem.Unset => 1.0,
            _ => FallbackUnitScale(unitSystem),
        };
    }

    private static double FallbackUnitScale(UnitSystem unitSystem)
    {
        double scale = RhinoMath.UnitScale(unitSystem, UnitSystem.Meters);
        return double.IsFinite(scale) && scale > 0.0 ? scale : 1.0;
    }

    private sealed class ExtractionContext
    {
        private readonly File3dm _file3dm;
        private readonly double _unitScaleToM;
        private readonly Rhino3dmAppearanceResolver _appearance;
        private readonly Dictionary<int, Layer> _layersByIndex = new();
        private readonly Dictionary<Guid, Layer> _layersById = new();
        private readonly Dictionary<Guid, InstanceDefinitionGeometry> _idefsById = new();
        private readonly Dictionary<Guid, File3dmObject> _objectsById = new();
        private bool _depthWarningAdded;

        public int BrepsWithRenderMesh { get; private set; }
        public int BrepsMissingRenderMesh { get; private set; }
        public List<string> Warnings { get; } = new();

        public ExtractionContext(File3dm file3dm, double unitScaleToM)
        {
            _file3dm = file3dm;
            _unitScaleToM = unitScaleToM;
            _appearance = new Rhino3dmAppearanceResolver(file3dm);

            foreach (Layer layer in file3dm.AllLayers)
            {
                if (layer == null) continue;
                _layersByIndex[layer.Index] = layer;
                if (layer.Id != Guid.Empty)
                {
                    _layersById[layer.Id] = layer;
                }
            }

            foreach (InstanceDefinitionGeometry idef in file3dm.AllInstanceDefinitions)
            {
                if (idef == null || idef.IsDeleted) continue;
                _idefsById[idef.Id] = idef;
            }

            foreach (File3dmObject obj in file3dm.Objects)
            {
                if (obj == null || obj.IsDeleted || obj.Attributes == null) continue;
                Guid id = obj.Attributes.ObjectId != Guid.Empty ? obj.Attributes.ObjectId : obj.Id;
                if (id != Guid.Empty)
                {
                    _objectsById[id] = obj;
                }
            }
        }

        public Layer? GetLayer(int layerIndex)
        {
            return _layersByIndex.TryGetValue(layerIndex, out Layer? layer)
                ? layer
                : _file3dm.AllLayers.FindIndex(layerIndex);
        }

        public bool IsLayerVisible(Layer? layer)
        {
            Layer? current = layer;
            int guard = 0;
            while (current != null && guard++ < 32)
            {
                if (current.IsDeleted || !current.IsVisible)
                {
                    return false;
                }
                if (current.ParentLayerId == Guid.Empty)
                {
                    break;
                }
                _layersById.TryGetValue(current.ParentLayerId, out current);
            }
            return true;
        }

        public List<GlbMeshGroup> BuildMeshGroups(
            out int totalTriangles,
            out int totalVertices,
            out List<string> usedLayers)
        {
            return _appearance.BuildMeshGroups(out totalTriangles, out totalVertices, out usedLayers);
        }

        public void ExtractGeometry(
            GeometryBase geometry,
            ObjectAttributes attrs,
            Layer? layer,
            ObjectAttributes? parentAttrs,
            Layer? parentLayer,
            Transform xform,
            int depth)
        {
            if (depth > MaxInstanceRecursionDepth)
            {
                if (!_depthWarningAdded)
                {
                    _depthWarningAdded = true;
                    Warnings.Add($"Instance block recursion exceeded max depth ({MaxInstanceRecursionDepth}); deeper instances were skipped.");
                }
                return;
            }

            switch (geometry)
            {
                case Mesh mesh:
                {
                    ResolvedAppearance app = _appearance.ResolveAppearance(attrs, layer, parentAttrs, parentLayer);
                    AppendMesh(mesh, xform, app);
                    break;
                }

                case Brep brep:
                {
                    ResolvedAppearance app = _appearance.ResolveAppearance(attrs, layer, parentAttrs, parentLayer);
                    int extractedMeshes = 0;
                    foreach (BrepFace face in brep.Faces)
                    {
                        Mesh? faceMesh = face.GetMesh(MeshType.Render) ?? face.GetMesh(MeshType.Any);
                        if (faceMesh != null && faceMesh.Faces.Count > 0)
                        {
                            AppendMesh(faceMesh, xform, app);
                            extractedMeshes++;
                        }
                    }
                    if (extractedMeshes > 0) BrepsWithRenderMesh++;
                    else BrepsMissingRenderMesh++;
                    break;
                }

                case Extrusion extrusion:
                {
                    ResolvedAppearance app = _appearance.ResolveAppearance(attrs, layer, parentAttrs, parentLayer);
                    Mesh? extMesh = extrusion.GetMesh(MeshType.Render) ?? extrusion.GetMesh(MeshType.Any);
                    if (extMesh != null && extMesh.Faces.Count > 0)
                    {
                        AppendMesh(extMesh, xform, app);
                        BrepsWithRenderMesh++;
                    }
                    else
                    {
                        BrepsMissingRenderMesh++;
                    }
                    break;
                }

                case SubD subd:
                {
                    ResolvedAppearance app = _appearance.ResolveAppearance(attrs, layer, parentAttrs, parentLayer);
                    Mesh? subdMesh = ExtractSubDMesh(subd);
                    if (subdMesh != null && subdMesh.Faces.Count > 0)
                    {
                        AppendMesh(subdMesh, xform, app);
                    }
                    else
                    {
                        Warnings.Add("Skipped a SubD object that could not be converted to a control-net mesh offline.");
                    }
                    break;
                }

                case InstanceReferenceGeometry iref:
                {
                    ExtractInstanceReference(iref, attrs, layer, xform, depth);
                    break;
                }
            }
        }

        private void ExtractInstanceReference(
            InstanceReferenceGeometry iref,
            ObjectAttributes attrs,
            Layer? layer,
            Transform xform,
            int depth)
        {
            if (!_idefsById.TryGetValue(iref.ParentIdefId, out InstanceDefinitionGeometry? idef) || idef.IsDeleted)
            {
                return;
            }

            Transform childXform = xform * iref.Xform;
            foreach (Guid childId in idef.GetObjectIds())
            {
                if (!_objectsById.TryGetValue(childId, out File3dmObject? childObj))
                {
                    continue;
                }
                if (childObj.IsDeleted || childObj.Geometry == null || childObj.Attributes == null || !childObj.Attributes.Visible)
                {
                    continue;
                }
                Layer? childLayer = GetLayer(childObj.Attributes.LayerIndex);
                if (!IsLayerVisible(childLayer))
                {
                    continue;
                }
                ExtractGeometry(childObj.Geometry, childObj.Attributes, childLayer ?? layer, attrs, layer, childXform, depth + 1);
            }
        }

        private static Mesh? ExtractSubDMesh(SubD subd)
        {
            try
            {
                if (subd.Duplicate() is SubD copy)
                {
                    using (copy)
                    {
                        if (copy.Faces.Count > 0 && copy.Faces.Count < 4000)
                        {
                            copy.Subdivide(1);
                        }
                        Mesh? smoothMesh = Mesh.CreateFromSubDControlNet(copy);
                        if (smoothMesh != null && smoothMesh.Faces.Count > 0)
                        {
                            return smoothMesh;
                        }
                    }
                }
            }
            catch
            {
                // Fall back to direct control-net extraction below.
            }

            try
            {
                return Mesh.CreateFromSubDControlNet(subd);
            }
            catch
            {
                return null;
            }
        }

        private void AppendMesh(Mesh mesh, Transform xform, ResolvedAppearance app)
        {
            if (mesh.Vertices.Count == 0 || mesh.Faces.Count == 0)
            {
                return;
            }

            bool applyXform = !xform.IsIdentity;
            bool flipWinding = applyXform && xform.Determinant < 0.0;
            Transform normalXform = applyXform
                ? (xform.TryGetInverse(out Transform inv) ? inv.Transpose() : xform)
                : Transform.Identity;

            bool hasVertexNormals = mesh.Normals.Count == mesh.Vertices.Count;
            bool hasVertexColors = mesh.VertexColors.Count == mesh.Vertices.Count;
            ResolvedAppearance effectiveApp = hasVertexColors
                ? app with { R = 255, G = 255, B = 255, HasVertexColors = true }
                : app;
            MeshBatchBuilder batch = _appearance.GetOrCreateBatch(effectiveApp);
            int vertCount = mesh.Vertices.Count;

            for (int f = 0; f < mesh.Faces.Count; f++)
            {
                MeshFace face = mesh.Faces[f];
                EmitTriangle(mesh, face.A, face.B, face.C, vertCount, applyXform, xform, normalXform, flipWinding, hasVertexNormals, hasVertexColors, batch);
                if (face.IsQuad)
                {
                    EmitTriangle(mesh, face.A, face.C, face.D, vertCount, applyXform, xform, normalXform, flipWinding, hasVertexNormals, hasVertexColors, batch);
                }
            }
        }

        private void EmitTriangle(
            Mesh mesh, int i0, int i1, int i2, int vertCount,
            bool applyXform, Transform xform, Transform normalXform,
            bool flipWinding, bool hasVertexNormals, bool hasVertexColors, MeshBatchBuilder batch)
        {
            if ((uint)i0 >= (uint)vertCount || (uint)i1 >= (uint)vertCount || (uint)i2 >= (uint)vertCount)
            {
                return;
            }
            if (flipWinding)
            {
                (i1, i2) = (i2, i1);
            }

            Point3d p0 = mesh.Vertices[i0];
            Point3d p1 = mesh.Vertices[i1];
            Point3d p2 = mesh.Vertices[i2];
            if (applyXform)
            {
                p0.Transform(xform);
                p1.Transform(xform);
                p2.Transform(xform);
            }

            (float x0, float y0, float z0) = GlbBinaryWriter.RhinoToGltfPosition(p0.X, p0.Y, p0.Z, _unitScaleToM);
            (float x1, float y1, float z1) = GlbBinaryWriter.RhinoToGltfPosition(p1.X, p1.Y, p1.Z, _unitScaleToM);
            (float x2, float y2, float z2) = GlbBinaryWriter.RhinoToGltfPosition(p2.X, p2.Y, p2.Z, _unitScaleToM);

            if (!GlbBinaryWriter.TryComputeTriangleNormal(x0, y0, z0, x1, y1, z1, x2, y2, z2, out float fx, out float fy, out float fz))
            {
                return;
            }

            float n0x = fx, n0y = fy, n0z = fz;
            float n1x = fx, n1y = fy, n1z = fz;
            float n2x = fx, n2y = fy, n2z = fz;
            if (hasVertexNormals)
            {
                ResolveVertexNormal(mesh.Normals[i0], applyXform, normalXform, fx, fy, fz, out n0x, out n0y, out n0z);
                ResolveVertexNormal(mesh.Normals[i1], applyXform, normalXform, fx, fy, fz, out n1x, out n1y, out n1z);
                ResolveVertexNormal(mesh.Normals[i2], applyXform, normalXform, fx, fy, fz, out n2x, out n2y, out n2z);
            }

            batch.Positions.AddRange([x0, y0, z0, x1, y1, z1, x2, y2, z2]);
            batch.Normals.AddRange([n0x, n0y, n0z, n1x, n1y, n1z, n2x, n2y, n2z]);

            if (hasVertexColors)
            {
                AddVertexColor(batch.Colors, mesh.VertexColors[i0]);
                AddVertexColor(batch.Colors, mesh.VertexColors[i1]);
                AddVertexColor(batch.Colors, mesh.VertexColors[i2]);
            }
        }

        private static void AddVertexColor(List<float> dest, Color c)
        {
            dest.Add(GlbBinaryWriter.SrgbChannelToLinear(c.R));
            dest.Add(GlbBinaryWriter.SrgbChannelToLinear(c.G));
            dest.Add(GlbBinaryWriter.SrgbChannelToLinear(c.B));
            dest.Add(Math.Clamp(c.A / 255.0f, 0.0f, 1.0f));
        }

        private static void ResolveVertexNormal(
            Vector3f rawNormal, bool applyXform, Transform normalXform,
            float fx, float fy, float fz, out float nx, out float ny, out float nz)
        {
            var vn = new Vector3d(rawNormal.X, rawNormal.Y, rawNormal.Z);
            if (applyXform)
            {
                vn.Transform(normalXform);
            }
            if (GlbBinaryWriter.TryRhinoToGltfNormal(vn.X, vn.Y, vn.Z, out float gx, out float gy, out float gz) &&
                gx * fx + gy * fy + gz * fz > 0.05f)
            {
                nx = gx;
                ny = gy;
                nz = gz;
                return;
            }
            nx = fx;
            ny = fy;
            nz = fz;
        }
    }
}
