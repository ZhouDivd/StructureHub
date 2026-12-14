using System.Drawing;
using Rhino;
using Rhino.DocObjects;
using StructAI.Core;

namespace StructAI.Rhino;

internal readonly record struct ResolvedAppearance(
    string LayerName,
    byte R,
    byte G,
    byte B,
    float Alpha,
    float Metallic,
    float Roughness,
    bool HasVertexColors);

internal readonly record struct AppearanceBatchKey(
    string LayerName,
    byte Rq,
    byte Gq,
    byte Bq,
    int AlphaQ,
    int MetallicQ,
    int RoughnessQ,
    bool HasVertexColors);

internal sealed class MeshBatchBuilder(ResolvedAppearance appearance)
{
    public ResolvedAppearance Appearance { get; } = appearance;
    public List<float> Positions { get; } = new();
    public List<float> Normals { get; } = new();
    public List<float> Colors { get; } = new();
}

/// <summary>
/// Resolves live RhinoCommon layer/object/material/PBR colors and batches extracted meshes into <see cref="GlbMeshGroup"/>s.
/// </summary>
internal sealed class RhinoSceneAppearance(RhinoDoc doc)
{
    private static readonly Color DefaultArchGray = Color.FromArgb(255, 203, 213, 225);

    private readonly RhinoDoc _doc = doc;
    private readonly Dictionary<AppearanceBatchKey, MeshBatchBuilder> _batches = new();

    public ResolvedAppearance ResolveAppearance(
        RhinoObject obj,
        Layer? layer,
        RhinoObject? parentObj,
        Layer? parentLayer)
    {
        string layerName = ResolveLayerName(layer ?? parentLayer);
        Material? mat = ResolveMaterial(obj, layer, parentObj, parentLayer);
        bool useMaterialColor = obj.Attributes.ColorSource == ObjectColorSource.ColorFromMaterial;

        if (mat != null && !mat.IsDeleted && mat.IsPhysicallyBased)
        {
            return ResolvePhysicallyBasedAppearance(layerName, mat, useMaterialColor, obj.Attributes, layer, parentObj?.Attributes, parentLayer);
        }

        if (mat != null && !mat.IsDeleted && (!mat.IsDefaultMaterial || mat.Transparency > 0.01 || useMaterialColor))
        {
            return ResolveLegacyMaterialAppearance(layerName, mat, obj.Attributes, layer, parentObj?.Attributes, parentLayer);
        }

        Color fallback = ResolveDisplayColor(obj.Attributes, layer, parentObj?.Attributes, parentLayer);
        return new ResolvedAppearance(
            layerName,
            fallback.R,
            fallback.G,
            fallback.B,
            Alpha: 1.0f,
            Metallic: 0.05f,
            Roughness: 0.72f,
            HasVertexColors: false);
    }

    private static ResolvedAppearance ResolvePhysicallyBasedAppearance(
        string layerName,
        Material mat,
        bool useMaterialColor,
        ObjectAttributes attrs,
        Layer? layer,
        ObjectAttributes? parentAttrs,
        Layer? parentLayer)
    {
        PhysicallyBasedMaterial pbr = mat.PhysicallyBased;
        global::Rhino.Display.Color4f bc = pbr.BaseColor;
        bool isDefaultWhitePbr = mat.IsDefaultMaterial
            && pbr.Opacity >= 0.99
            && pbr.Alpha >= 0.99
            && pbr.Metallic <= 0.01
            && bc.R >= 0.99f && bc.G >= 0.99f && bc.B >= 0.99f;

        if (isDefaultWhitePbr && !useMaterialColor)
        {
            Color c = ResolveDisplayColor(attrs, layer, parentAttrs, parentLayer);
            return new ResolvedAppearance(layerName, c.R, c.G, c.B, 1.0f, 0.05f, 0.72f, HasVertexColors: false);
        }

        byte r;
        byte g;
        byte b;
        if (bc.A <= 0.0f && bc.R <= 0.0f && bc.G <= 0.0f && bc.B <= 0.0f)
        {
            Color diff = ResolveDisplayColor(attrs, layer, parentAttrs, parentLayer);
            r = diff.R;
            g = diff.G;
            b = diff.B;
        }
        else
        {
            r = (byte)Math.Round(Math.Clamp(bc.R, 0.0f, 1.0f) * 255.0f);
            g = (byte)Math.Round(Math.Clamp(bc.G, 0.0f, 1.0f) * 255.0f);
            b = (byte)Math.Round(Math.Clamp(bc.B, 0.0f, 1.0f) * 255.0f);
        }

        double rawAlpha = Math.Clamp(pbr.Opacity, 0.0, 1.0) * Math.Clamp(pbr.Alpha, 0.0, 1.0);
        float alpha = (float)Math.Clamp(rawAlpha, 0.08, 1.0);
        float metallic = (float)Math.Clamp(pbr.Metallic, 0.0, 1.0);
        float roughness = (float)Math.Clamp(pbr.Roughness, 0.05, 1.0);
        return new ResolvedAppearance(layerName, r, g, b, alpha, metallic, roughness, HasVertexColors: false);
    }

    private static ResolvedAppearance ResolveLegacyMaterialAppearance(
        string layerName,
        Material mat,
        ObjectAttributes attrs,
        Layer? layer,
        ObjectAttributes? parentAttrs,
        Layer? parentLayer)
    {
        Color diff = mat.DiffuseColor;
        if (diff.IsEmpty || (diff.A == 0 && diff.R == 0 && diff.G == 0 && diff.B == 0))
        {
            diff = ResolveDisplayColor(attrs, layer, parentAttrs, parentLayer);
        }

        double rawAlpha = 1.0 - Math.Clamp(mat.Transparency, 0.0, 1.0);
        float alpha = (float)Math.Clamp(rawAlpha, 0.08, 1.0);
        float metallic;
        float roughness;

        if (alpha < 0.95f)
        {
            roughness = 0.12f;
            metallic = 0.10f;
        }
        else
        {
            double refl = Math.Clamp(mat.Reflectivity, 0.0, 1.0);
            double shineNorm = Math.Clamp(mat.Shine / Math.Max(Material.MaxShine, 1.0), 0.0, 1.0);
            metallic = refl >= 0.4
                ? (float)Math.Clamp(0.30 + 0.60 * refl, 0.05, 0.90)
                : (float)Math.Clamp(0.05 + 0.25 * refl, 0.05, 0.35);
            roughness = (float)Math.Clamp(0.82 - 0.55 * Math.Max(refl, shineNorm), 0.15, 0.88);
        }

        return new ResolvedAppearance(layerName, diff.R, diff.G, diff.B, alpha, metallic, roughness, HasVertexColors: false);
    }

    private Material? ResolveMaterial(
        RhinoObject obj,
        Layer? layer,
        RhinoObject? parentObj,
        Layer? parentLayer)
    {
        ObjectAttributes attrs = obj.Attributes;
        if (attrs.MaterialSource == ObjectMaterialSource.MaterialFromParent && parentObj != null)
        {
            return ResolveMaterial(parentObj, parentLayer, null, null);
        }

        int matIdx = attrs.MaterialSource switch
        {
            ObjectMaterialSource.MaterialFromObject => attrs.MaterialIndex,
            ObjectMaterialSource.MaterialFromLayer => layer?.RenderMaterialIndex ?? -1,
            _ => layer?.RenderMaterialIndex ?? -1,
        };

        if (matIdx >= 0 && matIdx < _doc.Materials.Count)
        {
            return _doc.Materials[matIdx];
        }

        return obj.GetMaterial(true);
    }

    private static Color ResolveDisplayColor(
        ObjectAttributes attrs,
        Layer? layer,
        ObjectAttributes? parentAttrs,
        Layer? parentLayer)
    {
        Color chosen = attrs.ColorSource switch
        {
            ObjectColorSource.ColorFromObject => attrs.ObjectColor,
            ObjectColorSource.ColorFromParent when parentAttrs != null =>
                parentAttrs.ColorSource == ObjectColorSource.ColorFromObject
                    ? parentAttrs.ObjectColor
                    : (parentLayer?.Color ?? DefaultArchGray),
            _ => layer?.Color ?? DefaultArchGray,
        };

        if (chosen.IsEmpty || chosen.A == 0)
        {
            return DefaultArchGray;
        }
        if (chosen.R == 0 && chosen.G == 0 && chosen.B == 0 && attrs.ColorSource != ObjectColorSource.ColorFromObject)
        {
            return DefaultArchGray;
        }
        return chosen;
    }

    private static string ResolveLayerName(Layer? layer)
    {
        if (layer == null)
        {
            return "Default";
        }
        if (!string.IsNullOrWhiteSpace(layer.FullPath))
        {
            return layer.FullPath;
        }
        if (!string.IsNullOrWhiteSpace(layer.Name))
        {
            return layer.Name;
        }
        return $"Layer_{layer.Index}";
    }

    public MeshBatchBuilder GetOrCreateBatch(ResolvedAppearance app)
    {
        var key = new AppearanceBatchKey(
            app.LayerName,
            (byte)(app.R >> 2),
            (byte)(app.G >> 2),
            (byte)(app.B >> 2),
            (int)Math.Round(app.Alpha * 20.0f),
            (int)Math.Round(app.Metallic * 10.0f),
            (int)Math.Round(app.Roughness * 10.0f),
            app.HasVertexColors);

        if (!_batches.TryGetValue(key, out MeshBatchBuilder? builder))
        {
            builder = new MeshBatchBuilder(app);
            _batches[key] = builder;
        }
        return builder;
    }

    public List<GlbMeshGroup> BuildMeshGroups(
        out int totalTriangles,
        out int totalVertices,
        out List<string> usedLayers)
    {
        var nonEmpty = _batches.Values.Where(b => b.Positions.Count >= 9).ToList();
        var countsByLayer = nonEmpty
            .GroupBy(b => b.Appearance.LayerName, StringComparer.Ordinal)
            .ToDictionary(g => g.Key, g => g.Count(), StringComparer.Ordinal);
        var indexByLayer = new Dictionary<string, int>(StringComparer.Ordinal);
        var layerSet = new SortedSet<string>(StringComparer.Ordinal);

        var groups = new List<GlbMeshGroup>(nonEmpty.Count);
        totalTriangles = 0;
        totalVertices = 0;

        foreach (MeshBatchBuilder batch in nonEmpty)
        {
            string layerName = batch.Appearance.LayerName;
            layerSet.Add(layerName);

            string nodeName;
            if (countsByLayer[layerName] == 1)
            {
                nodeName = layerName;
            }
            else
            {
                indexByLayer.TryGetValue(layerName, out int idx);
                indexByLayer[layerName] = idx + 1;
                nodeName = $"{layerName}_{idx}";
            }

            int verts = batch.Positions.Count / 3;
            totalVertices += verts;
            totalTriangles += verts / 3;

            groups.Add(new GlbMeshGroup
            {
                Name = nodeName,
                Positions = batch.Positions.ToArray(),
                Normals = batch.Normals.ToArray(),
                Colors = batch.Appearance.HasVertexColors && batch.Colors.Count == verts * 4
                    ? batch.Colors.ToArray()
                    : null,
                BaseColorRgbaLinear = GlbBinaryWriter.SrgbToLinearRgba(
                    batch.Appearance.R,
                    batch.Appearance.G,
                    batch.Appearance.B,
                    batch.Appearance.Alpha),
                Metallic = batch.Appearance.Metallic,
                Roughness = batch.Appearance.Roughness,
                DoubleSided = true,
            });
        }

        usedLayers = layerSet.ToList();
        return groups;
    }
}
